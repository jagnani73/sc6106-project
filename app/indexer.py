"""Applies decoded chain events to the database. Every handler is idempotent through ChainEvent's
(tx_hash, log_index) unique key, so the same event can arrive from a receipt and from a log scan."""

import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import and_, func, or_, text
from sqlalchemy.exc import IntegrityError

from .chain import ChainService, DecodedEvent
from .extensions import db
from .models import ChainEvent, Company, Invoice, SyncState

log = logging.getLogger(__name__)
STATUS_NAMES = ["none", "pending", "confirmed", "rejected", "cancelled", "listed", "funded", "repaid", "defaulted"]
SYNC_KEY = "events"
MAX_ERROR_LENGTH = 1000
RETRY_BATCH = 100  # most failed events one sync retries
INDEXING_LOCK = 6106  # any constant: the Postgres advisory lock key that every indexing write takes
_retry_after_id = 0  # where the next retry batch starts, so permanent failures cannot starve newer ones


def _serialise_indexing() -> None:
    """Makes concurrent requests that index events wait for one another, until the current transaction ends.

    The handlers read the rows that earlier events of the same subject wrote. Two threads or workers that
    apply events of one subject at the same time would not see each other's uncommitted rows, and the later
    event could be stored as applied while it had no effect. SQLite (development and tests) already allows
    one writer at a time."""
    if db.session.get_bind().dialect.name == "postgresql":
        db.session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": INDEXING_LOCK})


def from_wei(value) -> Decimal:
    """Exact: building a Decimal from a string never rounds, while division rounds to 28 digits."""
    return Decimal(f"{int(value)}e-18")


def _invoice(event: DecodedEvent) -> Invoice | None:
    return db.session.execute(db.select(Invoice).filter_by(token_id=int(event.args["tokenId"]))).scalar_one_or_none()


def _registered_company(wallet: str) -> Company | None:
    """The company row of `wallet`, but only once its CompanyRegistered event is applied (verify_tx is set).

    The registry emits status and financier events only for registered wallets, yet they can reach the
    server before the registration does. A pending or rejected application must not take their effect: it
    would become "verified", with the financier flag from its own request. The replay in _rebuild applies
    them when the registration arrives."""
    company = db.session.execute(db.select(Company).filter_by(wallet=wallet)).scalar_one_or_none()
    return company if company is not None and company.verify_tx is not None else None


def matching_draft(supplier: str, buyer: str, invoice_key: str, doc_hash: str, face_value: Decimal,
                   due_at: datetime) -> Invoice | None:
    """The newest draft whose every on-chain term equals the given ones. Drafts can share an invoice key and
    document (a re-upload with another amount or due date), so the amount and due date are compared too.
    They are compared here, not in SQL, because SQLite stores amounts as text."""
    drafts = db.session.execute(
        db.select(Invoice)
        .filter_by(doc_hash=doc_hash, supplier_wallet=supplier, buyer_wallet=buyer, invoice_key=invoice_key,
                   token_id=None, status="draft")
        .order_by(Invoice.created_at.desc(), Invoice.id.desc())
    ).scalars()
    return next((d for d in drafts if d.face_value == face_value and d.due_at == due_at), None)


# ---------------------------------------------------------------- handlers


def _company_registered(e: DecodedEvent) -> None:
    """The chain is authoritative: its wallet, UEN hash and name replace whatever the application said."""
    wallet, uen_hash = e.args["wallet"], e.args["uenHash"]
    # The registry links a UEN to one wallet only, so competing applications for this UEN lose.
    rivals = db.session.execute(
        db.select(Company).where(Company.uen_hash == uen_hash, Company.wallet != wallet,
                                 Company.status.in_(("pending", "rejected")))
    ).scalars()
    for rival in rivals:
        rival.status = "rejected"
        rival.review_note = "This UEN was verified for another wallet."

    company = db.session.execute(db.select(Company).filter_by(wallet=wallet)).scalar_one_or_none()
    if company is None:
        company = Company(wallet=wallet, uen=None, uen_hash=uen_hash)
        db.session.add(company)
    elif company.uen_hash != uen_hash:
        company.uen_hash = uen_hash
        company.uen = None  # the verifier registered a different UEN than the application gave
    company.name = e.args["name"].replace("\x00", "")  # the registry accepts NUL; Postgres text does not
    company.financier = bool(e.args["financier"])
    company.status = "verified"
    company.verified_at = e.block_time
    company.verify_tx = e.tx_hash
    company.review_note = None


def _company_status_changed(e: DecodedEvent) -> None:
    company = _registered_company(e.args["wallet"])
    if company:
        company.status = "verified" if e.args["active"] else "suspended"


def _company_financier_changed(e: DecodedEvent) -> None:
    company = _registered_company(e.args["wallet"])
    if company:
        company.financier = bool(e.args["financier"])


def _invoice_created(e: DecodedEvent) -> None:
    """Links the matching draft to its token. A draft matches only if every on-chain term equals it, so a
    token can never show off-chain details (number, document, description) that its key does not back."""
    a = e.args
    inv = _invoice(e)  # set when the invoice is rebuilt from its events
    if inv is None:
        face_value = from_wei(a["faceValue"])
        due_at = datetime.fromtimestamp(int(a["dueDate"]), tz=timezone.utc)
        inv = matching_draft(a["supplier"], a["buyer"], a["invoiceKey"], a["docHash"], face_value, due_at)
        if inv is None:
            inv = Invoice(supplier_wallet=a["supplier"], buyer_wallet=a["buyer"], doc_hash=a["docHash"],
                          invoice_key=a["invoiceKey"], face_value=face_value, due_at=due_at)
            db.session.add(inv)
    inv.token_id = int(a["tokenId"])
    inv.status = "pending"  # createInvoice always starts an invoice in Pending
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
    "CompanyFinancierChanged": _company_financier_changed,
    "InvoiceCreated": _invoice_created,
    "InvoiceStatusChanged": _invoice_status_changed,
    "InvoiceListed": _invoice_listed,
    "InvoiceDelisted": _invoice_delisted,
    "InvoiceFunded": _invoice_funded,
    "InvoiceRepaid": _invoice_repaid,
}
INVOICE_EVENTS = frozenset(name for name in HANDLERS if name.startswith("Invoice"))
COMPANY_EVENTS = frozenset(name for name in HANDLERS if name.startswith("Company"))

# Events can arrive out of chain order: a receipt reported through /api/tx can come before a log scan reaches
# an earlier transaction. The handlers assume chain order, so when an event arrives after a later event of
# the same subject (one invoice, or one company wallet), the subject is rebuilt from all its stored events.


def _decoded(row: ChainEvent) -> DecodedEvent:
    return DecodedEvent(contract=row.contract, name=row.name, args=row.args, tx_hash=row.tx_hash,
                        log_index=row.log_index, block_number=row.block_number, block_time=row.block_time)


def _has_subject(e: DecodedEvent) -> bool:
    return e.name in COMPANY_EVENTS or (e.name in INVOICE_EVENTS and e.args.get("tokenId") is not None)


def _subject_events(e: DecodedEvent, after: DecodedEvent | None = None) -> list[ChainEvent]:
    """Stored events about the same invoice or company as `e`, in chain order (only those after `after`)."""
    if e.name in INVOICE_EVENTS:
        query = db.select(ChainEvent).where(ChainEvent.token_id == int(e.args["tokenId"]),
                                            ChainEvent.name.in_(INVOICE_EVENTS))
    else:
        query = db.select(ChainEvent).where(ChainEvent.name.in_(COMPANY_EVENTS))
    if after is not None:
        query = query.where(or_(
            ChainEvent.block_number > after.block_number,
            and_(ChainEvent.block_number == after.block_number, ChainEvent.log_index > after.log_index),
        ))
    rows = db.session.execute(query.order_by(ChainEvent.block_number, ChainEvent.log_index)).scalars().all()
    if e.name in COMPANY_EVENTS:  # company events are few; match the wallet here to stay portable
        rows = [r for r in rows if r.args.get("wallet") == e.args["wallet"]]
    return rows


def _run_handler(row: ChainEvent) -> bool:
    """Applies one stored event in a savepoint. A failure undoes only this event's effects, so indexing
    goes on, and is recorded on the row: every sync retries it, and /api/stats counts it."""
    try:
        with db.session.begin_nested():
            HANDLERS[row.name](_decoded(row))
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"[:MAX_ERROR_LENGTH]
        if row.error is None:
            log.exception("Handler for %s in %s (log %s) failed", row.name, row.tx_hash, row.log_index)
        else:  # a retry that fails again: one line, so a permanent failure does not flood the log
            log.warning("Handler for %s in %s (log %s) still fails: %s", row.name, row.tx_hash, row.log_index,
                        error.splitlines()[0])
        row.error = error
        return False
    row.error = None
    return True


def _rebuild(e: DecodedEvent) -> None:
    """Replays every stored event of e's invoice or company in chain order. Each event runs in its own
    savepoint, so one failing event does not undo the others."""
    if e.name in INVOICE_EVENTS:
        with db.session.begin_nested():  # keeps the transaction usable if this flush fails; the error still ends the batch
            inv = _invoice(e)
            if inv is not None:
                inv.ask_price = inv.fee = inv.financier_wallet = inv.repaid_late = None
                inv.confirmed_at = inv.listed_at = inv.funded_at = inv.settled_at = None
    for row in _subject_events(e):
        _run_handler(row)


# ---------------------------------------------------------------- entry points


def apply_events(events: list[DecodedEvent], attempts: int = 3) -> tuple[int, int]:
    """Stores and applies events not seen before. Returns (new, failed): how many were new, and how many of
    those failed to apply (they stay stored with an error, and later syncs retry them).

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
    return 0, 0


def _apply_once(events: list[DecodedEvent]) -> tuple[int, int]:
    _serialise_indexing()
    new = failed = 0
    for e in events:
        seen = db.session.execute(
            db.select(ChainEvent.id).filter_by(tx_hash=e.tx_hash, log_index=e.log_index)
        ).first()
        if seen:
            continue  # already applied, for example by an earlier receipt or the scan's overlap
        token_id = e.args.get("tokenId")
        row = ChainEvent(
            tx_hash=e.tx_hash, log_index=e.log_index, block_number=e.block_number, block_time=e.block_time,
            contract=e.contract, name=e.name, token_id=int(token_id) if token_id is not None else None,
            args=e.args,
        )
        db.session.add(row)
        db.session.flush()  # a duplicate (tx_hash, log_index) raises here and goes to the retry in apply_events
        if e.name in HANDLERS:
            if _has_subject(e) and _subject_events(e, after=e):
                _rebuild(e)
            else:
                _run_handler(row)
            failed += row.error is not None
        new += 1
    db.session.commit()
    return new, failed


def retry_failed(limit: int = RETRY_BATCH) -> None:
    """Applies again up to `limit` events whose handler failed. Later events of the same subject were applied
    without the failed one, so the whole subject is replayed. A passing outage, or a fix to the code or the
    schema, then heals the data on the next sync. Each batch starts after the last one (by row id) and wraps
    around, so events that keep failing cannot keep the others from a retry."""
    global _retry_after_id
    _serialise_indexing()
    failed = db.select(ChainEvent).where(ChainEvent.error.is_not(None), ChainEvent.name.in_(HANDLERS))
    rows = db.session.execute(
        failed.where(ChainEvent.id > _retry_after_id).order_by(ChainEvent.id).limit(limit)).scalars().all()
    if len(rows) < limit:  # wrap around to the start
        seen = {row.id for row in rows}
        rows += [row for row in db.session.execute(failed.order_by(ChainEvent.id).limit(limit - len(rows))).scalars()
                 if row.id not in seen]
    for row in rows:
        if row.error is None:
            continue  # healed by a replay earlier in this loop
        e = _decoded(row)
        if _has_subject(e):
            _rebuild(e)
        else:
            _run_handler(row)
    _retry_after_id = rows[-1].id if rows else 0
    db.session.commit()


def failed_event_count() -> int:
    return db.session.scalar(db.select(func.count(ChainEvent.id)).where(ChainEvent.error.is_not(None)))


def sync(chain: ChainService, chunk_blocks: int, max_chunks: int, confirmations: int = 0, overlap: int = 0,
         retry_limit: int = RETRY_BATCH) -> dict:
    """Scans contract logs from the last synced block up to `confirmations` blocks below the chain head,
    so a short reorganisation at the head is not indexed by the scan.

    Each run first scans the last `overlap` blocks again. A load-balanced node that lags the one that
    reported the head can return no logs for its newest blocks; the next run then picks them up. The rescan
    also adds events of blocks that a reorganisation deeper than `confirmations` replaced, but it does not
    remove events of the orphaned blocks. Events already stored are skipped and do not count as new.

    Then up to `retry_limit` failed events are retried. Page-load syncs pass a small limit, so that failures
    which keep failing cannot hold the indexing lock on every page load."""
    state = db.session.get(SyncState, SYNC_KEY)
    if state is None:
        state = SyncState(key=SYNC_KEY, last_block=chain.start_block - 1)
        db.session.add(state)
        db.session.commit()
    latest = chain.latest_block()
    target = latest - confirmations
    applied = 0
    start = max(state.last_block + 1 - overlap, chain.start_block)
    for _ in range(max_chunks):
        if start > target:
            break
        end = min(start + chunk_blocks - 1, target)
        applied += apply_events(chain.events_between(start, end))[0]
        state.last_block = max(state.last_block, end)  # the overlap and a lagging head never move it back
        db.session.commit()
        start = end + 1
    if state.last_block >= target:
        state.updated_at = datetime.now(timezone.utc)  # mark the check even when no block was new
        db.session.commit()
    retry_failed(retry_limit)
    return {"lastBlock": state.last_block, "latestBlock": latest, "safeBlock": target,
            "behind": max(target - state.last_block, 0), "applied": applied, "failedEvents": failed_event_count()}


def sync_due(min_interval: int) -> bool:
    state = db.session.get(SyncState, SYNC_KEY)
    if state is None:
        return True
    updated = state.updated_at if state.updated_at.tzinfo else state.updated_at.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - updated >= timedelta(seconds=min_interval)
