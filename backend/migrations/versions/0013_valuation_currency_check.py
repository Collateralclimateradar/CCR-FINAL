
"""Enforce valuation currency format.

Revision ID: 0013_valuation_currency_check
Revises: 0012_audit_logs_immutable
"""

from alembic import op


revision = "0013_valuation_currency_check"
down_revision = "0012_audit_logs_immutable"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("valuations") as batch_op:
        batch_op.create_check_constraint(
            "currency_iso_format",
            "length(currency) = 3 AND currency = upper(currency)",
        )


def downgrade() -> None:
    with op.batch_alter_table("valuations") as batch_op:
        batch_op.drop_constraint(
            "currency_iso_format",
            type_="check",
        )
