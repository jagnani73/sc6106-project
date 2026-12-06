"""Chain configuration, transaction reporting, log sync and impact statistics."""

import re
from datetime import datetime, timezone
from decimal import Decimal

from flask import current_app, jsonify, request
from sqlalchemy import func, select

from ..auth import ApiError, current_wallet, is_admin, login_required
from ..chain import TransactionFailed, get_chain
from ..extensions import db
from ..indexer import apply_events, sync, sync_due
from ..models import Company, DuplicateAttempt, Invoice
from . import bp
from .serialize import amount

TX_HASH_RE = re.compile(r"^0x[0-9a-fA-F]{64}$")
FINANCED = ("funded", "repaid", "defaulted")


@bp.get("/config")
def config():
    return jsonify({**get_chain().public_config(), "abiBase": "/static/abi/"})


@bp.post("/tx")
@login_required
def report_tx():
    """The browser reports each mined transaction. The server reads the receipt itself, so a client
    cannot inject events: only logs emitted by the deployed contracts are applied."""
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
    if events is None:
        return jsonify({"pending": True}), 202
    applied = apply_events(events)
    return jsonify({"pending": False, "applied": applied, "events": [e.name for e in events]})


@bp.post("/sync")
def run_sync():
    """Catches up with events sent outside the app (for example from Remix). Throttled per server."""
    chain = get_chain()
    if not chain.configured:
        return jsonify({"configured": False})
    force = bool((request.get_json(silent=True) or {}).get("force")) and is_admin(current_wallet())
    if not force and not sync_due(current_app.config["SYNC_MIN_INTERVAL"]):
        return jsonify({"configured": True, "skipped": True})
    try:
        result = sync(chain, current_app.config["SYNC_CHUNK_BLOCKS"], current_app.config["SYNC_MAX_CHUNKS"],
                      current_app.config["SYNC_CONFIRMATIONS"])
    except Exception as exc:  # RPC outages must not break page loads
        current_app.logger.warning("sync failed: %s", exc)
        raise ApiError(502, "The blockchain node did not respond. Try again shortly.") from exc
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

    return jsonify({
        "generatedAt": now.isoformat(),
        "invoicesRegistered": len(invoices),
        "byStatus": by_status,
        "financedCount": len(financed),
        "financedVolume": amount(sum((i.ask_price for i in financed), Decimal(0))),
        "repaidVolume": amount(sum((i.face_value for i in invoices if i.status == "repaid"), Decimal(0))),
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
    })
