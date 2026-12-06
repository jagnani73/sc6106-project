"""Invoices. The supplier uploads the details here first (a draft). The response carries the hashes for
the createInvoice transaction. The InvoiceCreated event then links the draft to its token id."""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from io import BytesIO

from flask import current_app, jsonify, request, send_file
from sqlalchemy import select
from web3 import Web3

from ..auth import (ApiError, company_of, current_wallet, is_admin, login_required, normalise_wallet,
                    verified_required)
from ..chain import get_chain, invoice_key, to_hex
from ..extensions import db
from ..models import ChainEvent, DuplicateAttempt, Invoice
from . import bp
from .serialize import amount, company_names, invoice_json, iso

SGT = timezone(timedelta(hours=8))
MAX_TENOR_DAYS = 365
MAX_FACE_VALUE = Decimal("1000000000")
WEI = Decimal(10) ** 18
# Accepted document types and the leading bytes (file signature) each must start with.
ALLOWED_TYPES = {
    "application/pdf": b"%PDF-",
    "image/png": bytes.fromhex("89504e470d0a1a0a"),
    "image/jpeg": bytes.fromhex("ffd8ff"),
}


def normalise_invoice_number(value: str) -> str:
    return " ".join(value.strip().upper().split())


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
    if not parsed.is_finite() or parsed <= 0 or parsed > MAX_FACE_VALUE or parsed != parsed.quantize(Decimal("0.01")):
        raise ApiError(400, "The face value must be above 0, at most 1,000,000,000 and have at most 2 decimals.")
    return parsed


def can_view_details(inv: Invoice, wallet: str | None) -> bool:
    if not wallet:
        return False
    if is_admin(wallet) or wallet in (inv.supplier_wallet, inv.buyer_wallet, inv.financier_wallet):
        return True
    # Verified financiers may inspect a listed invoice before they fund it.
    company = company_of(wallet)
    return inv.status == "listed" and company is not None and company.status == "verified"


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

    number_hash = bytes(Web3.keccak(text=number))
    doc_hash = bytes(Web3.keccak(document))

    key = invoice_key(bytes.fromhex(supplier.uen_hash[2:]), bytes.fromhex(buyer.uen_hash[2:]), number_hash)
    chain = get_chain()
    if chain.configured:
        checks = (("invoice_number", chain.token_for_key(key)), ("document", chain.token_for_doc(doc_hash)))
        for kind, existing in checks:
            if existing:
                db.session.add(DuplicateAttempt(
                    supplier_wallet=supplier.wallet, buyer_wallet=buyer.wallet, kind=kind, existing_token_id=existing
                ))
                db.session.commit()
                what = "invoice number" if kind == "invoice_number" else "document"
                raise ApiError(409, f"This {what} already backs live invoice #{existing}. "
                                    "It cannot be financed twice.", existingTokenId=existing, kind=kind)

    inv = Invoice(
        supplier_wallet=supplier.wallet, buyer_wallet=buyer.wallet, invoice_number=number,
        invoice_number_hash=to_hex(number_hash), invoice_key=to_hex(key), doc_hash=to_hex(doc_hash), document=document,
        document_name=upload.filename[:255], document_type=upload.mimetype, description=description,
        face_value=face_value, issue_date=issue, due_at=due_timestamp(due), status="draft",
    )
    db.session.add(inv)
    db.session.commit()
    names = company_names({supplier.wallet, buyer.wallet})
    return jsonify({
        "invoice": invoice_json(inv, names, details=True),
        "createArgs": {
            "buyer": Web3.to_checksum_address(buyer.wallet),
            "invoiceNumberHash": inv.invoice_number_hash,
            "faceValueWei": str(int(face_value * WEI)),
            "dueDate": int(inv.due_at.timestamp()),
            "docHash": inv.doc_hash,
        },
    }), 201


@bp.get("/invoices")
@login_required
def list_invoices():
    """view=supplier|buyer|financier: invoices where I hold that role. view=market: listed invoices.
    view=all: every invoice (verifier only, with or without a company of its own)."""
    wallet = current_wallet()
    view = request.args.get("view", "supplier")
    if view == "all":
        if not is_admin(wallet):
            raise ApiError(403, "Only the platform verifier can list every invoice.")
    else:
        company = company_of(wallet)
        if company is None or company.status != "verified":
            raise ApiError(403, "Your company must be verified first.")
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
    invoices = db.session.execute(query.limit(200)).scalars().all()
    names = company_names({w for i in invoices for w in (i.supplier_wallet, i.buyer_wallet, i.financier_wallet)})
    return jsonify([invoice_json(i, names, details=can_view_details(i, wallet)) for i in invoices])


@bp.get("/invoices/<int:invoice_id>")
def get_invoice(invoice_id):
    inv = _get_visible(invoice_id)
    names = company_names({inv.supplier_wallet, inv.buyer_wallet, inv.financier_wallet})
    events = []
    if inv.token_id is not None:
        rows = db.session.execute(
            select(ChainEvent).where(ChainEvent.token_id == inv.token_id)
            .order_by(ChainEvent.block_number, ChainEvent.log_index)
        ).scalars().all()
        events = [{"name": e.name, "contract": e.contract, "txHash": e.tx_hash, "blockNumber": e.block_number,
                   "blockTime": iso(e.block_time), "args": e.args} for e in rows]
    return jsonify({**invoice_json(inv, names, details=True), "events": events})


@bp.get("/invoices/<int:invoice_id>/document")
def get_document(invoice_id):
    inv = _get_visible(invoice_id)
    if inv.document is None:
        raise ApiError(404, "This invoice was registered outside the app and has no stored document.")
    return send_file(BytesIO(inv.document), mimetype=inv.document_type, download_name=inv.document_name,
                     as_attachment=request.args.get("download") == "1")


@bp.delete("/invoices/<int:invoice_id>")
@verified_required
def delete_draft(invoice_id):
    inv = db.session.get(Invoice, invoice_id)
    if inv is None or inv.supplier_wallet != current_wallet():
        raise ApiError(404, "No such invoice.")
    if inv.status != "draft":
        raise ApiError(409, "Only drafts that are not on-chain can be deleted.")
    db.session.delete(inv)
    db.session.commit()
    return jsonify({"ok": True})


@bp.get("/tokens/<int:token_id>")
def token_metadata(token_id):
    """ERC-721 metadata for tokenURI. Public, so it holds only data that is already on-chain."""
    inv = db.session.execute(select(Invoice).filter_by(token_id=token_id)).scalar_one_or_none()
    if inv is None:
        raise ApiError(404, "No such token.")
    return jsonify({
        "name": f"SC6106 Invoice #{token_id}",
        "description": "A tokenised trade receivable. The holder receives the repayment at maturity.",
        "attributes": [
            {"trait_type": "Status", "value": inv.status},
            {"trait_type": "Face value (tSGD)", "value": amount(inv.face_value)},
            {"trait_type": "Due", "display_type": "date", "value": int(inv.due_at.timestamp())},
        ],
    })
