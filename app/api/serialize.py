"""JSON views of the models. Confidential invoice fields go only to viewers allowed to see them."""

from datetime import datetime, timezone
from decimal import Decimal

from ..extensions import db
from ..models import Company, Invoice


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def amount(value: Decimal | None) -> str | None:
    """Exact decimal string without trailing zeros. Decimal.normalize() would round to 28 digits."""
    if value is None:
        return None
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def company_json(c: Company, full: bool = False) -> dict:
    data = {"wallet": c.wallet, "name": c.name, "status": c.status, "financier": c.financier}
    if full:
        data.update({
            "id": c.id, "uen": c.uen, "uenHash": c.uen_hash, "email": c.email, "reviewNote": c.review_note,
            "appliedAt": iso(c.applied_at), "verifiedAt": iso(c.verified_at), "verifyTx": c.verify_tx,
        })
    return data


def company_parties(wallets: set[str]) -> dict[str, dict]:
    """The company name and status of each wallet that has a company row, by wallet."""
    wallets = {w for w in wallets if w}
    if not wallets:
        return {}
    rows = db.session.execute(
        db.select(Company.wallet, Company.name, Company.status).where(Company.wallet.in_(wallets))).all()
    return {w: {"name": n, "status": s} for w, n, s in rows}


def party_json(wallet: str, parties: dict[str, dict]) -> dict:
    """A wallet with its company name and status (pending, verified, rejected or suspended). Both are null
    when the wallet has no company row. The status lets a page flag a suspended party."""
    found = parties.get(wallet, {})
    return {"wallet": wallet, "name": found.get("name"), "status": found.get("status")}


def pricing(inv: Invoice, now: datetime | None = None) -> dict:
    """Discount and annualised yield of the ask price, measured from now (or from funding) to maturity."""
    if inv.ask_price is None or not inv.face_value:
        return {"discountPct": None, "yieldApr": None}
    start = inv.funded_at or now or datetime.now(timezone.utc)
    due = inv.due_at if inv.due_at.tzinfo else inv.due_at.replace(tzinfo=timezone.utc)
    days = max((due - start).total_seconds() / 86400, 1 / 24)
    gain = inv.face_value - inv.ask_price
    return {
        "discountPct": round(float(gain / inv.face_value * 100), 2),
        "yieldApr": round(float(gain / inv.ask_price) * 365 / days * 100, 2),
    }


def invoice_json(inv: Invoice, parties: dict[str, dict], details: bool) -> dict:
    data = {
        "id": inv.id,
        "tokenId": inv.token_id,
        "status": inv.status,
        "supplier": party_json(inv.supplier_wallet, parties),
        "buyer": party_json(inv.buyer_wallet, parties),
        "financier": party_json(inv.financier_wallet, parties) if inv.financier_wallet else None,
        "faceValue": amount(inv.face_value),
        "askPrice": amount(inv.ask_price),
        "fee": amount(inv.fee),
        "dueAt": iso(inv.due_at),
        "docHash": inv.doc_hash,
        "repaidLate": inv.repaid_late,
        "createdAt": iso(inv.created_at),
        "registeredAt": iso(inv.registered_at),
        "registeredTx": inv.registered_tx,
        "confirmedAt": iso(inv.confirmed_at),
        "listedAt": iso(inv.listed_at),
        "fundedAt": iso(inv.funded_at),
        "settledAt": iso(inv.settled_at),
        **pricing(inv),
    }
    if details:
        data.update({
            "invoiceNumber": inv.invoice_number,
            "invoiceNumberHash": inv.invoice_number_hash,
            "invoiceKey": inv.invoice_key,
            "description": inv.description,
            "issueDate": inv.issue_date.isoformat() if inv.issue_date else None,
            "documentName": inv.document_name,
            "hasDocument": inv.document_name is not None,
        })
    return data
