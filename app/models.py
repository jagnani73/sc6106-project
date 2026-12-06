"""Off-chain data. The chain is the source of truth for status; these tables cache it and hold the
confidential invoice details (number, document, description) that never go on-chain."""

from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import JSON, BigInteger, Date, Index, LargeBinary, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, deferred, mapped_column

from .extensions import db
from .types import ExactDecimal, UTCDateTime


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


REGISTERED = text("status IN ('verified', 'suspended')")

# The largest values the id columns hold on both databases. URL converters (app/__init__.py) refuse larger
# ids, so they give a 404 (405 for DELETE) instead of an overflow: OverflowError on SQLite, "out of range" on
# Postgres.
MAX_ROW_ID = 2**31 - 1  # Integer primary keys
MAX_TOKEN_ID = 2**63 - 1  # BigInteger token ids


class Company(db.Model):
    """One row per wallet. Several wallets may apply with the same UEN; the verifier decides, and the chain
    then links the UEN to exactly one wallet. So only verified or suspended rows must have a unique UEN."""

    __tablename__ = "companies"
    __table_args__ = (
        Index("uq_companies_uen_hash_registered", "uen_hash", unique=True,
              postgresql_where=REGISTERED, sqlite_where=REGISTERED),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    wallet: Mapped[str] = mapped_column(String(42), unique=True)  # lowercase hex
    # The on-chain name once verified. Text, because the registry does not cap its length.
    name: Mapped[str] = mapped_column(Text)
    uen: Mapped[str | None] = mapped_column(String(10), index=True)  # None when registered outside the app
    uen_hash: Mapped[str] = mapped_column(String(66), index=True)
    # Requested at application; once verified, the on-chain flag. Only financiers may fund invoices.
    financier: Mapped[bool] = mapped_column(default=False)
    email: Mapped[str | None] = mapped_column(String(254))
    # pending -> verified (on-chain CompanyRegistered) | rejected (off-chain review)
    # verified <-> suspended (on-chain CompanyStatusChanged)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    review_note: Mapped[str | None] = mapped_column(String(500))
    applied_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    verify_tx: Mapped[str | None] = mapped_column(String(66))


class Invoice(db.Model):
    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    supplier_wallet: Mapped[str] = mapped_column(String(42), index=True)
    buyer_wallet: Mapped[str] = mapped_column(String(42), index=True)
    financier_wallet: Mapped[str | None] = mapped_column(String(42), index=True)

    invoice_number: Mapped[str | None] = mapped_column(String(64))
    invoice_number_hash: Mapped[str | None] = mapped_column(String(66))
    # keccak256(supplier UEN hash, buyer UEN hash, invoice number hash), the registry's duplicate key
    invoice_key: Mapped[str | None] = mapped_column(String(66))
    doc_hash: Mapped[str] = mapped_column(String(66), index=True)
    document: Mapped[bytes | None] = deferred(mapped_column(LargeBinary))
    document_name: Mapped[str | None] = mapped_column(String(255))
    document_type: Mapped[str | None] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(Text)

    # Amounts in tSGD (18 decimals), stored exactly.
    face_value: Mapped[Decimal] = mapped_column(ExactDecimal)
    ask_price: Mapped[Decimal | None] = mapped_column(ExactDecimal)
    fee: Mapped[Decimal | None] = mapped_column(ExactDecimal)
    issue_date: Mapped[date | None] = mapped_column(Date)
    due_at: Mapped[datetime] = mapped_column(UTCDateTime)

    # draft (off-chain only) -> pending -> confirmed -> listed -> funded -> repaid | defaulted
    # pending -> rejected; pending | confirmed -> cancelled; listed -> confirmed (delisted); defaulted -> repaid
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    repaid_late: Mapped[bool | None] = mapped_column()

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    registered_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    registered_tx: Mapped[str | None] = mapped_column(String(66))
    confirmed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    listed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    funded_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    settled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class ChainEvent(db.Model):
    """Every decoded log from the registry and market. The audit trail behind each invoice page."""

    __tablename__ = "chain_events"
    __table_args__ = (UniqueConstraint("tx_hash", "log_index", name="uq_chain_events_tx_log"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tx_hash: Mapped[str] = mapped_column(String(66))
    log_index: Mapped[int] = mapped_column()
    block_number: Mapped[int] = mapped_column(BigInteger, index=True)
    block_time: Mapped[datetime] = mapped_column(UTCDateTime)
    contract: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(40))
    token_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    args: Mapped[dict] = mapped_column(JSON)
    # Set while the event's handler fails. Every sync retries such events; /api/stats counts them.
    error: Mapped[str | None] = mapped_column(Text)


class DuplicateAttempt(db.Model):
    """A blocked attempt to register an invoice whose number or document is already live on-chain."""

    __tablename__ = "duplicate_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_wallet: Mapped[str] = mapped_column(String(42))
    buyer_wallet: Mapped[str] = mapped_column(String(42))
    kind: Mapped[str] = mapped_column(String(20))  # invoice_number | document
    existing_token_id: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class SyncState(db.Model):
    __tablename__ = "sync_state"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    last_block: Mapped[int] = mapped_column(BigInteger)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
