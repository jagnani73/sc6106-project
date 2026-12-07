"""Invoices. The supplier uploads the details here first (a draft). The response carries the hashes for
the createInvoice transaction. The InvoiceCreated event then links the draft to its token id."""

import unicodedata
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from io import BytesIO

from flask import current_app, jsonify, request, send_file
from sqlalchemy import select
from web3 import Web3

from ..auth import (ApiError, company_of, current_wallet, is_admin, login_required, normalise_wallet,
                    registered_required, verified_required)
from ..chain import RPC_ERRORS, doc_key, get_chain, invoice_key, to_hex
from ..extensions import db
from ..indexer import matching_draft
from ..models import ChainEvent, DuplicateAttempt, Invoice
from . import bp
from .serialize import amount, company_parties, invoice_json, iso

SGT = timezone(timedelta(hours=8))
MAX_TENOR_DAYS = 365
# Platform minimum. The ask price must be at least 0.01 tSGD and below the face value, so a face value of
# 0.01 could never be listed; 1.00 leaves a usable range of ask prices.
MIN_FACE_VALUE = Decimal("1")
MAX_FACE_VALUE = Decimal("1000000000")
# Most rows that GET /api/invoices returns. /api/config reports it, so a page can say when a list is cut.
LIST_LIMIT = 200
ASCII_ALNUM = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")  # the characters of a canonical invoice number
# Accepted document types and the leading bytes (file signature) each must start with.
ALLOWED_TYPES = {
    "application/pdf": b"%PDF-",
    "image/png": bytes.fromhex("89504e470d0a1a0a"),
    "image/jpeg": bytes.fromhex("ffd8ff"),
}


def normalise_invoice_number(value: str) -> str:
    """The number as shown: upper case, white space trimmed and collapsed."""
    return " ".join(value.strip().upper().split())


def _folded(value: str) -> str:
    return unicodedata.normalize("NFKC", value).upper()  # NFKC maps, for example, full-width A to A


def canonical_invoice_number(value: str) -> str:
    """The form that is hashed into the invoice key: NFKC-normalised, upper case, only A-Z and 0-9. Every
    other character (space, dash, slash, dot, underscore and so on) is removed, so "INV 2026/003",
    "inv-2026-003" and "INV2026003" are the same invoice and the registry blocks the second one."""
    return "".join(ch for ch in _folded(value) if ch in ASCII_ALNUM)


def has_foreign_letters(value: str) -> bool:
    """True if the number holds a letter or digit outside A-Z and 0-9, such as a Cyrillic letter that looks
    like a Latin one. Such a number would hash differently from its look-alike, so it is refused."""
    return any(ch.isalnum() and ch not in ASCII_ALNUM for ch in _folded(value))


def invoice_number_hash(value: str) -> bytes:
    """keccak256 of the canonical number: the invoiceNumberHash argument of createInvoice."""
    return bytes(Web3.keccak(text=canonical_invoice_number(value)))


def due_timestamp(due: date) -> datetime:
    """Invoices fall due at the end of the due date, Singapore time."""
    return datetime.combine(due, time(23, 59, 59), tzinfo=SGT)


def _parse_date(value: str, field: str) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ApiError(400, f"Enter the {field} as YYYY-MM-DD.") from exc


def _parse_amount(value: str) -> Decimal:
    try:
        parsed = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ApiError(400, "Enter the face value as a number.") from exc
    if not parsed.is_finite():
        raise ApiError(400, "Enter the face value as a number.")
    if not MIN_FACE_VALUE <= parsed <= MAX_FACE_VALUE:  # before quantize, which fails on very large values
        raise ApiError(400, "The face value must be from 1.00 to 1,000,000,000 tSGD.")
    if parsed != parsed.quantize(Decimal("0.01")):
        raise ApiError(400, "Enter the face value with at most 2 decimals.")
    return parsed


def can_view_details(inv: Invoice, wallet: str | None) -> bool:
    if not wallet:
        return False
    if is_admin(wallet) or wallet == inv.supplier_wallet:
        return True
    if inv.status == "draft":
        return False  # a draft is the supplier's until it is on-chain
    if wallet in (inv.buyer_wallet, inv.financier_wallet):
        return True
    # Verified financiers (only) may inspect a listed invoice before they fund it. Other companies, which may
    # be competitors of the supplier or buyer, cannot.
    return inv.status == "listed" and _is_financier(company_of(wallet))


def _is_financier(company) -> bool:
    return company is not None and company.status == "verified" and company.financier


def _live_tokens(invoice_key_value: bytes, doc_key_value: bytes) -> list[tuple[str, int]]:
    """Live invoices that already hold this invoice key or document key, read from the registry."""
    chain = get_chain()
    if not chain.configured:
        return []
    try:
        found = (("invoice_number", chain.token_for_key(invoice_key_value)),
                 ("document", chain.token_for_doc(doc_key_value)))
    except RPC_ERRORS as exc:  # node outage
        raise ApiError(502, "The blockchain node did not respond. Try again shortly.") from exc
    return [(kind, token) for kind, token in found if token]


def _get_visible(invoice_id: int) -> Invoice:
    inv = db.session.get(Invoice, invoice_id)
    if inv is None or not can_view_details(inv, current_wallet()):
        raise ApiError(404, "No such invoice.")
    return inv


@bp.post("/invoices")
@verified_required
def create_invoice():
    supplier = company_of(current_wallet())
    form = request.form
    buyer = company_of(normalise_wallet(form.get("buyer")))
    if buyer is None or buyer.status != "verified":
        raise ApiError(400, "The buyer must be a verified company.")
    if buyer.wallet == supplier.wallet:
        raise ApiError(400, "You cannot invoice your own company.")

    number = normalise_invoice_number(form.get("invoiceNumber", ""))
    if not 1 <= len(number) <= 64:
        raise ApiError(400, "Enter the invoice number (up to 64 characters).")
    if has_foreign_letters(number):
        raise ApiError(400, "Write the invoice number with the letters A to Z, the digits 0 to 9 and separators.")
    if not canonical_invoice_number(number):
        raise ApiError(400, "The invoice number must contain at least one letter or digit.")
    face_value = _parse_amount(form.get("faceValue", ""))
    issue = _parse_date(form.get("issueDate"), "issue date")
    due = _parse_date(form.get("dueDate"), "due date")
    today = datetime.now(SGT).date()
    if issue > today:
        raise ApiError(400, "The issue date cannot be in the future.")
    if not today <= due <= today + timedelta(days=MAX_TENOR_DAYS - 1):
        raise ApiError(400, f"The due date must be between today and {MAX_TENOR_DAYS - 1} days from today.")
    description = form.get("description", "").strip()[:1000] or None

    upload = request.files.get("document")
    if upload is None or not upload.filename:
        raise ApiError(400, "Attach the invoice document (PDF, PNG or JPEG).")
    if upload.mimetype not in ALLOWED_TYPES:
        raise ApiError(400, "The document must be a PDF, PNG or JPEG file.")
    document = upload.read(current_app.config["MAX_DOCUMENT_BYTES"] + 1)
    if len(document) > current_app.config["MAX_DOCUMENT_BYTES"]:
        raise ApiError(400, "The document must be 2 MB or smaller.")
    if not document.startswith(ALLOWED_TYPES[upload.mimetype]):
        raise ApiError(400, "The file content does not match its type. Upload a real PDF, PNG or JPEG.")

    number_hash = invoice_number_hash(number)  # canonical: separators do not make a new invoice key
    doc_hash = bytes(Web3.keccak(document))

    supplier_uen = bytes.fromhex(supplier.uen_hash[2:])
    key = invoice_key(supplier_uen, bytes.fromhex(buyer.uen_hash[2:]), number_hash)
    for kind, existing in _live_tokens(key, doc_key(supplier_uen, doc_hash))[:1]:
        db.session.add(DuplicateAttempt(
            supplier_wallet=supplier.wallet, buyer_wallet=buyer.wallet, kind=kind, existing_token_id=existing
        ))
        db.session.commit()
        # The same wording as DuplicateInvoice and DuplicateDocument in app.js. The registry keeps a key until
        # the invoice is rejected or cancelled, so the existing invoice may already be repaid or defaulted.
        held = (f"This invoice number already backs invoice #{existing} for this buyer." if kind == "invoice_number"
                else f"This document already backs invoice #{existing}.")
        raise ApiError(409, f"{held} It cannot be financed twice.", existingTokenId=existing, kind=kind)

    # A draft with exactly these on-chain terms is this invoice saved again, for example after a reverted or
    # abandoned registration. It is updated, so a retry adds no second draft, and a transaction already sent
    # for it still links to it. A draft with other terms is never deleted here: its createInvoice may still
    # wait to be mined, and the token would then lose its invoice number and document. The supplier deletes
    # such a draft (DELETE /api/invoices/<id>) once it is an orphan.
    due_at = due_timestamp(due)
    inv = matching_draft(supplier.wallet, buyer.wallet, to_hex(key), to_hex(doc_hash), face_value, due_at)
    created = inv is None
    if created:
        inv = Invoice(supplier_wallet=supplier.wallet, buyer_wallet=buyer.wallet,
                      invoice_number_hash=to_hex(number_hash), invoice_key=to_hex(key), doc_hash=to_hex(doc_hash),
                      face_value=face_value, due_at=due_at, status="draft")
        db.session.add(inv)
    inv.invoice_number = number  # as typed; a re-upload may write it with other separators
    inv.document, inv.document_name, inv.document_type = document, upload.filename[:255], upload.mimetype
    inv.description, inv.issue_date = description, issue
    db.session.commit()
    parties = company_parties({supplier.wallet, buyer.wallet})
    return jsonify({
        "invoice": invoice_json(inv, parties, details=True),
        "createArgs": {
            "buyer": Web3.to_checksum_address(buyer.wallet),
            "invoiceNumberHash": inv.invoice_number_hash,
            "faceValueWei": str(int(face_value * 100) * 10**16),  # exact: the face value has at most 2 decimals
            "dueDate": int(inv.due_at.timestamp()),
            "docHash": inv.doc_hash,
        },
    }), 201 if created else 200


@bp.get("/invoices")
@login_required
def list_invoices():
    """view=supplier|buyer|financier: invoices where I hold that role. view=market: listed invoices.
    view=all: every invoice (verifier only, with or without a company of its own).

    A suspended company keeps its own views: the contracts still let it repay and mark defaults."""
    wallet = current_wallet()
    view = request.args.get("view", "supplier")
    if view == "all":
        if not is_admin(wallet):
            raise ApiError(403, "Only the platform verifier can list every invoice.")
    else:
        company = company_of(wallet)
        if company is None or company.status not in ("verified", "suspended"):
            raise ApiError(403, "Your company must be verified first.")
        if view == "market" and not _is_financier(company):
            raise ApiError(403, "Only verified financier companies can browse the marketplace.")
    query = select(Invoice).order_by(Invoice.created_at.desc())
    if view == "supplier":
        query = query.where(Invoice.supplier_wallet == wallet)
    elif view == "buyer":
        query = query.where(Invoice.buyer_wallet == wallet, Invoice.status != "draft")
    elif view == "financier":
        query = query.where(Invoice.financier_wallet == wallet)
    elif view == "market":
        query = select(Invoice).where(Invoice.status == "listed").order_by(Invoice.due_at)
    elif view == "all":
        pass
    else:
        raise ApiError(400, "Unknown view.")
    invoices = db.session.execute(query.limit(LIST_LIMIT)).scalars().all()
    parties = company_parties({w for i in invoices for w in (i.supplier_wallet, i.buyer_wallet, i.financier_wallet)})
    return jsonify([invoice_json(i, parties, details=can_view_details(i, wallet)) for i in invoices])


@bp.get("/invoices/<row_id:invoice_id>")
def get_invoice(invoice_id):
    inv = _get_visible(invoice_id)
    parties = company_parties({inv.supplier_wallet, inv.buyer_wallet, inv.financier_wallet})
    events = []
    if inv.token_id is not None:
        rows = db.session.execute(
            select(ChainEvent).where(ChainEvent.token_id == inv.token_id)
            .order_by(ChainEvent.block_number, ChainEvent.log_index)
        ).scalars().all()
        events = [{"name": e.name, "contract": e.contract, "txHash": e.tx_hash, "blockNumber": e.block_number,
                   "blockTime": iso(e.block_time), "args": e.args} for e in rows]
    return jsonify({**invoice_json(inv, parties, details=True), "events": events})


@bp.get("/invoices/<row_id:invoice_id>/document")
def get_document(invoice_id):
    inv = _get_visible(invoice_id)
    if inv.document is None:
        raise ApiError(404, "This invoice was registered outside the app and has no stored document.")
    return send_file(BytesIO(inv.document), mimetype=inv.document_type, download_name=inv.document_name,
                     as_attachment=request.args.get("download") == "1")


@bp.delete("/invoices/<row_id:invoice_id>")
@registered_required  # drafts are off-chain, so a suspended supplier may still delete its own
def delete_draft(invoice_id):
    inv = db.session.get(Invoice, invoice_id)
    if inv is None or inv.supplier_wallet != current_wallet():
        raise ApiError(404, "No such invoice.")
    if inv.status != "draft":
        raise ApiError(409, "Only drafts that are not on-chain can be deleted.")
    # The server may not have indexed this draft's registration yet. Ask the registry before deleting the only
    # copy of the invoice number and document. A live token that another row already holds is a different
    # registration of the same invoice, so this draft is an orphan and may go.
    supplier_uen = bytes.fromhex(company_of(inv.supplier_wallet).uen_hash[2:])
    live = _live_tokens(bytes.fromhex(inv.invoice_key[2:]), doc_key(supplier_uen, bytes.fromhex(inv.doc_hash[2:])))
    for _, token in live:
        if db.session.execute(select(Invoice.id).filter_by(token_id=token)).first() is None:
            raise ApiError(409, "This invoice is already registered on-chain. "
                                "Refresh in a minute instead of deleting it.")
    db.session.delete(inv)
    db.session.commit()
    return jsonify({"ok": True})


@bp.get("/tokens/<token_id:token_id>")
def token_metadata(token_id):
    """ERC-721 metadata for tokenURI. Public, so it holds only data that is already on-chain."""
    inv = db.session.execute(select(Invoice).filter_by(token_id=token_id)).scalar_one_or_none()
    if inv is None:
        raise ApiError(404, "No such token.")
    return jsonify({
        "name": f"SC6106 Invoice #{token_id}",
        "description": "A tokenised trade receivable. The token holder receives the repayment.",
        "attributes": [
            {"trait_type": "Status", "value": inv.status},
            {"trait_type": "Face value (tSGD)", "value": amount(inv.face_value)},
            {"trait_type": "Due", "display_type": "date", "value": int(inv.due_at.timestamp())},
        ],
    })
