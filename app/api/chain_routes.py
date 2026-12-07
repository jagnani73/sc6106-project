"""Chain configuration, transaction reporting, log sync and impact statistics."""

import re
import threading
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from math import ceil

from flask import current_app, jsonify, request
from sqlalchemy import func, select

from ..auth import ApiError, current_wallet, is_admin, login_required
from ..chain import RPC_ERRORS, TransactionFailed, get_chain
from ..extensions import db
from ..indexer import apply_events, failed_event_count, sync, sync_due
from ..models import Company, DuplicateAttempt, Invoice
from ..ratelimit import client_key
from . import bp
from .invoices import LIST_LIMIT
from .serialize import amount

TX_HASH_RE = re.compile(r"^0x[0-9a-fA-F]{64}$")
FINANCED = ("funded", "repaid", "defaulted")
NODE_DOWN = "The blockchain node did not respond. Try again shortly."
# One sync at a time in each worker process. Without it, every page load during a long catch-up would start
# another scan of the same blocks.
_sync_lock = threading.Lock()
FORCED_SYNC_WAIT = 30  # seconds the verifier's forced sync waits for a running sync


@bp.get("/config")
def config():
    return jsonify({**get_chain().public_config(), "abiBase": "/static/abi/", "listLimit": LIST_LIMIT})


@bp.post("/tx")
@login_required
def report_tx():
    """The browser reports each mined transaction. The server reads the receipt itself, so a client
    cannot inject events: only logs emitted by the deployed contracts are applied."""
    cfg = current_app.config
    wait = current_app.extensions["tx_limiter"].hit({
        f"wallet:{current_wallet()}": cfg["TX_RATE_LIMIT_WALLET"],
        client_key(request.remote_addr): cfg["TX_RATE_LIMIT_IP"],
    })
    if wait:
        return (jsonify({"error": "Too many transaction reports. Wait a minute, then refresh the page."}), 429,
                {"Retry-After": str(ceil(wait))})
    tx_hash = str((request.get_json(silent=True) or {}).get("txHash", ""))
    if not TX_HASH_RE.match(tx_hash):
        raise ApiError(400, "Invalid transaction hash.")
    chain = get_chain()
    if not chain.configured:
        raise ApiError(503, "The contracts are not deployed yet.")
    try:
        events = chain.receipt_events(tx_hash)
    except TransactionFailed as exc:
        raise ApiError(422, "The transaction reverted on-chain.") from exc
    except RPC_ERRORS as exc:  # connection error, timeout or an RPC error response; other errors are bugs
        current_app.logger.warning("receipt read for %s failed: %r", tx_hash, exc)
        raise ApiError(502, NODE_DOWN) from exc
    if events is None:  # not mined yet, or the node that answered has not seen its block yet
        return jsonify({"pending": True}), 202
    applied, failed = apply_events(events)
    return jsonify({"pending": False, "applied": applied, "failed": failed, "events": [e.name for e in events]})


@bp.post("/sync")
def run_sync():
    """Catches up with events sent outside the app (for example from Remix). Throttled per server.

    A background sync (page load) scans a few block ranges inside the request, and is skipped while another
    sync runs in this process. The verifier's forced sync scans more, and waits up to FORCED_SYNC_WAIT
    seconds for a running sync to finish."""
    chain = get_chain()
    if not chain.configured:
        return jsonify({"configured": False})
    cfg = current_app.config
    force = bool((request.get_json(silent=True) or {}).get("force")) and is_admin(current_wallet())
    if not force and not sync_due(cfg["SYNC_MIN_INTERVAL"]):
        return jsonify({"configured": True, "skipped": True})
    if not (_sync_lock.acquire(timeout=FORCED_SYNC_WAIT) if force else _sync_lock.acquire(blocking=False)):
        if force:
            raise ApiError(503, "Another sync is still running. Try again in a minute.")
        return jsonify({"configured": True, "skipped": True})
    try:
        result = sync(chain, cfg["SYNC_CHUNK_BLOCKS"], cfg["SYNC_MAX_CHUNKS" if force else "SYNC_BACKGROUND_CHUNKS"],
                      cfg["SYNC_CONFIRMATIONS"], cfg["SYNC_OVERLAP_BLOCKS"],
                      cfg["SYNC_FORCED_RETRIES" if force else "SYNC_BACKGROUND_RETRIES"])
    except RPC_ERRORS as exc:  # node outages; other errors are bugs and reach the 500 handler
        current_app.logger.warning("sync failed: %r", exc)
        raise ApiError(502, NODE_DOWN) from exc
    finally:
        _sync_lock.release()
    return jsonify({"configured": True, "skipped": False, **result})


def _hours(start: datetime | None, end: datetime | None) -> float | None:
    if start is None or end is None:
        return None
    return (end - start).total_seconds() / 3600


def _mean(values: list[float]) -> float | None:
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), 2) if values else None


@bp.get("/stats")
def stats():
    """Platform figures for the impact evaluation. Computed from the indexed chain data."""
    invoices = db.session.execute(select(Invoice).where(Invoice.token_id.is_not(None))).scalars().all()
    by_status: dict[str, int] = {}
    for inv in invoices:
        by_status[inv.status] = by_status.get(inv.status, 0) + 1

    financed = [i for i in invoices if i.status in FINANCED and i.ask_price is not None and i.funded_at]
    repaid = by_status.get("repaid", 0)
    defaulted = by_status.get("defaulted", 0)
    now = datetime.now(timezone.utc)

    def yield_apr(inv: Invoice) -> float:
        days = max((inv.due_at - inv.funded_at).total_seconds() / 86400, 1 / 24)
        return float((inv.face_value - inv.ask_price) / inv.ask_price) * 365 / days * 100

    with localcontext() as exact:  # the default 28 digits would round sums of uint256-sized amounts
        exact.prec = 200
        financed_volume = sum((i.ask_price for i in financed), Decimal(0))
        repaid_volume = sum((i.face_value for i in invoices if i.status == "repaid"), Decimal(0))

    return jsonify({
        "generatedAt": now.isoformat(),
        "invoicesRegistered": len(invoices),
        "byStatus": by_status,
        "financedCount": len(financed),
        "financedVolume": amount(financed_volume),
        "repaidVolume": amount(repaid_volume),
        "avgDiscountPct": _mean([float((i.face_value - i.ask_price) / i.face_value * 100) for i in financed]),
        "avgYieldApr": _mean([yield_apr(i) for i in financed]),
        "avgHoursToConfirm": _mean([_hours(i.registered_at, i.confirmed_at) for i in invoices]),
        "avgHoursListedToFunded": _mean([_hours(i.listed_at, i.funded_at) for i in financed]),
        "avgDaysPaidEarly": _mean([(i.due_at - i.funded_at).total_seconds() / 86400 for i in financed]),
        "repaymentRatePct": round(repaid / (repaid + defaulted) * 100, 2) if repaid + defaulted else None,
        "lateRepayments": sum(1 for i in invoices if i.repaid_late),
        # Distinct (supplier, kind, live invoice), so repeating the same upload does not inflate the figure.
        "duplicateAttemptsBlocked": db.session.scalar(select(func.count()).select_from(
            select(DuplicateAttempt.supplier_wallet, DuplicateAttempt.kind, DuplicateAttempt.existing_token_id)
            .distinct().subquery()
        )),
        "verifiedCompanies": db.session.scalar(select(func.count(Company.id)).where(Company.status == "verified")),
        # Chain events whose handler failed. Every sync retries them; the server log holds each error.
        "failedEvents": failed_event_count(),
    })
