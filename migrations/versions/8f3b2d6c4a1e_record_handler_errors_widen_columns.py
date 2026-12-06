"""record handler errors and widen columns the contracts do not cap

Revision ID: 8f3b2d6c4a1e
Revises: 211fcf0d2f76
Create Date: 2026-12-06 23:10:00.000000

"""
from alembic import op
import sqlalchemy as sa

import app.types  # custom column types (UTCDateTime, ExactDecimal) used by the models


# revision identifiers, used by Alembic.
revision = '8f3b2d6c4a1e'
down_revision = '211fcf0d2f76'
branch_labels = None
depends_on = None

AMOUNT_COLUMNS = (('face_value', False), ('ask_price', True), ('fee', True))


def _amount_type(precision: int):
    """ExactDecimal's storage type: NUMERIC on Postgres, text on SQLite. Explicit here, so this migration
    does not change when app.types changes."""
    if op.get_context().dialect.name == 'sqlite':
        return sa.String(length=precision + 2)  # digits, the decimal point and room for a sign
    return sa.Numeric(precision=precision, scale=18)


def upgrade():
    # A handler failure is stored on its event, retried by later syncs and counted for the verifier.
    with op.batch_alter_table('chain_events', schema=None) as batch_op:
        batch_op.add_column(sa.Column('error', sa.Text(), nullable=True))

    # The contracts cap neither the company name nor amounts (uint256). NUMERIC(78, 18) holds any uint256
    # wei value as tSGD with 18 decimals.
    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.alter_column('name', existing_type=sa.String(length=200), type_=sa.Text(),
                              existing_nullable=False)

    with op.batch_alter_table('invoices', schema=None) as batch_op:
        for column, nullable in AMOUNT_COLUMNS:
            batch_op.alter_column(column, existing_type=_amount_type(38), type_=_amount_type(78),
                                  existing_nullable=nullable)


def downgrade():
    # Fails if a stored name or amount no longer fits the narrower column.
    with op.batch_alter_table('invoices', schema=None) as batch_op:
        for column, nullable in AMOUNT_COLUMNS:
            batch_op.alter_column(column, existing_type=_amount_type(78), type_=_amount_type(38),
                                  existing_nullable=nullable)

    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.alter_column('name', existing_type=sa.Text(), type_=sa.String(length=200),
                              existing_nullable=False)

    with op.batch_alter_table('chain_events', schema=None) as batch_op:
        batch_op.drop_column('error')
