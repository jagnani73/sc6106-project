"""Applies decoded chain events to the database. Every handler is idempotent through ChainEvent's
(tx_hash, log_index) unique key, so the same event can arrive from a receipt and from a log scan."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.exc import IntegrityError

from .chain import ChainService, DecodedEvent
from .extensions import db
from .models import ChainEvent, Company, Invoice, SyncState

STATUS_NAMES = ["none", "pending", "confirmed", "rejected", "cancelled", "listed", "funded", "repaid", "defaulted"]
SYNC_KEY = "events"
WEI = Decimal(10) ** 18


def from_wei(value) -> Decimal:
    return Decimal(int(value)) / WEI


def _invoice(event: DecodedEvent) -> Invoice | None:
    return db.session.execute(db.select(Invoice).filter_by(token_id=int(event.args["tokenId"]))).scalar_one_or_none()


# ---------------------------------------------------------------- handlers


def _company_registered(e: DecodedEvent) -> None:
    wallet = e.args["wallet"]
    company = db.session.execute(db.select(Company).filter_by(wallet=wallet)).scalar_one_or_none()
    if company is None:
        company = Company(wallet=wallet, name=e.args["name"], uen=None, uen_hash=e.args["uenHash"])
        db.session.add(company)
    elif company.uen_hash != e.args["uenHash"]:
        company.uen_hash = e.args["uenHash"]
        company.uen = None  # the verifier registered a different UEN than the application gave
    company.status = "verified"
    company.verified_at = e.block_time
    company.verify_tx = e.tx_hash
    company.review_note = None


def _company_status_changed(e: DecodedEvent) -> None:
    company = db.session.execute(db.select(Company).filter_by(wallet=e.args["wallet"])).scalar_one_or_none()
    if company:
        company.status = "verified" if e.args["active"] else "suspended"


def _invoice_created(e: DecodedEvent) -> None:
    a = e.args
    draft = db.session.execute(
        db.select(Invoice)
        .filter_by(doc_hash=a["docHash"], supplier_wallet=a["supplier"], token_id=None, status="draft")
        .order_by(Invoice.created_at.desc())
    ).scalars().first()
    inv = draft or Invoice(supplier_wallet=a["supplier"], doc_hash=a["docHash"])
    if draft is None:
        db.session.add(inv)
    inv.token_id = int(a["tokenId"])
    inv.buyer_wallet = a["buyer"]
    inv.face_value = from_wei(a["faceValue"])  # the chain value wins over the draft
    inv.due_at = datetime.fromtimestamp(int(a["dueDate"]), tz=timezone.utc)
    inv.registered_at = e.block_time
    inv.registered_tx = e.tx_hash


def _invoice_status_changed(e: DecodedEvent) -> None:
    inv = _invoice(e)
    if inv is None:
        return
    new = STATUS_NAMES[int(e.args["to"])]
    inv.status = new
    if new == "confirmed" and STATUS_NAMES[int(e.args["from"])] == "pending":
        inv.confirmed_at = e.block_time
    elif new == "listed":
        inv.listed_at = e.block_time
    elif new == "funded":
        inv.funded_at = e.block_time
    elif new in ("repaid", "defaulted"):
        inv.settled_at = e.block_time


def _invoice_listed(e: DecodedEvent) -> None:
    inv = _invoice(e)
    if inv:
        inv.ask_price = from_wei(e.args["askPrice"])


def _invoice_delisted(e: DecodedEvent) -> None:
    inv = _invoice(e)
    if inv:
        inv.ask_price = None
        inv.listed_at = None


def _invoice_funded(e: DecodedEvent) -> None:
    inv = _invoice(e)
    if inv:
        inv.financier_wallet = e.args["financier"]
        inv.ask_price = from_wei(e.args["price"])
        inv.fee = from_wei(e.args["fee"])


def _invoice_repaid(e: DecodedEvent) -> None:
    inv = _invoice(e)
    if inv:
        inv.repaid_late = bool(e.args["late"])


HANDLERS = {
    "CompanyRegistered": _company_registered,
    "CompanyStatusChanged": _company_status_changed,
    "InvoiceCreated": _invoice_created,
    "InvoiceStatusChanged": _invoice_status_changed,
    "InvoiceListed": _invoice_listed,
    "InvoiceDelisted": _invoice_delisted,
    "InvoiceFunded": _invoice_funded,
    "InvoiceRepaid": _invoice_repaid,
}


# ---------------------------------------------------------------- entry points


def apply_events(events: list[DecodedEvent], attempts: int = 3) -> int:
    """Stores and applies events not seen before. Returns how many were new.

    If a concurrent request stores one of the same events first, the unique key rejects the batch. The
    batch then runs again and skips the events that are now stored.
    """
    for attempt in range(attempts):
        try:
            return _apply_once(events)
        except IntegrityError:
            db.session.rollback()
            if attempt == attempts - 1:
                raise
    return 0


def _apply_once(events: list[DecodedEvent]) -> int:
    new = 0
    for e in events:
        seen = db.session.execute(
            db.select(ChainEvent.id).filter_by(tx_hash=e.tx_hash, log_index=e.log_index)
        ).first()
        if seen:
            continue
        token_id = e.args.get("tokenId")
        db.session.add(ChainEvent(
            tx_hash=e.tx_hash, log_index=e.log_index, block_number=e.block_number, block_time=e.block_time,
            contract=e.contract, name=e.name, token_id=int(token_id) if token_id is not None else None,
            args=e.args,
        ))
        handler = HANDLERS.get(e.name)
        if handler:
            handler(e)
        db.session.flush()
        new += 1
    db.session.commit()
    return new


def sync(chain: ChainService, chunk_blocks: int, max_chunks: int) -> dict:
    """Scans contract logs from the last synced block towards the chain head."""
    state = db.session.get(SyncState, SYNC_KEY)
    if state is None:
        state = SyncState(key=SYNC_KEY, last_block=chain.start_block - 1)
        db.session.add(state)
        db.session.commit()
    latest = chain.latest_block()
    applied = 0
    for _ in range(max_chunks):
        start = state.last_block + 1
        if start > latest:
            break
        end = min(start + chunk_blocks - 1, latest)
        applied += apply_events(chain.events_between(start, end))
        state.last_block = end
        db.session.commit()
    if state.last_block >= latest:
        state.updated_at = datetime.now(timezone.utc)  # mark the check even when no block was new
        db.session.commit()
    return {"lastBlock": state.last_block, "latestBlock": latest, "behind": latest - state.last_block,
            "applied": applied}


def sync_due(min_interval: int) -> bool:
    state = db.session.get(SyncState, SYNC_KEY)
    if state is None:
        return True
    updated = state.updated_at if state.updated_at.tzinfo else state.updated_at.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - updated >= timedelta(seconds=min_interval)
