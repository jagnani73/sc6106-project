"""Column types that behave the same on Postgres (production) and SQLite (local development and tests)."""

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import DateTime, Numeric, String
from sqlalchemy.types import TypeDecorator


class UTCDateTime(TypeDecorator):
    """Timezone-aware datetimes, stored in UTC. SQLite has no time zones, so it stores naive UTC values
    and this type adds the UTC zone back on read. Naive values are refused."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("UTCDateTime needs a timezone-aware datetime")
        value = value.astimezone(timezone.utc)
        return value.replace(tzinfo=None) if dialect.name == "sqlite" else value

    def process_result_value(self, value: datetime | None, dialect):
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value


class ExactDecimal(TypeDecorator):
    """Decimals that never lose digits: NUMERIC(78, 18) on Postgres, text on SQLite (which would store
    NUMERIC as a float). tSGD has 18 decimals. The contracts do not cap amounts, and 78 digits hold any
    uint256 wei value, so every amount the chain accepts fits."""

    impl = Numeric
    cache_ok = True

    def __init__(self, precision: int = 78, scale: int = 18):
        super().__init__(precision=precision, scale=scale)

    def load_dialect_impl(self, dialect):
        # Honour the precision given in a migration (ExactDecimal(38, 18) in the initial schema), so each
        # revision creates the columns it describes.
        if dialect.name == "sqlite":
            return dialect.type_descriptor(String(self.impl.precision + 2))  # the digits and the decimal point
        return dialect.type_descriptor(Numeric(self.impl.precision, self.impl.scale))

    def process_bind_param(self, value: Decimal | None, dialect):
        if value is None or dialect.name != "sqlite":
            return value
        return format(Decimal(value), "f")

    def process_result_value(self, value, dialect):
        return None if value is None else Decimal(value)
