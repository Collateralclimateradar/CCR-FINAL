
"""Enforce valuation currency format.

Revision ID: 0013_valuation_currency_check
Revises: 0012_audit_logs_immutable
"""

from alembic import op
import sqlalchemy as sa


revision = "0013_valuation_currency_check"
down_revision = "0012_audit_logs_immutable"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_valuations_currency_iso_format",
        "valuations",
        "length(currency) = 3 AND currency = upper(currency)",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_valuations_currency_iso_format",
        "valuations",
        type_="check",
    )
