"""Require paid-off loans to have zero outstanding balance.

Revision ID: 0016_paid_off_balance_zero
Revises: 0015_platform_admin_role
"""

from alembic import op
import sqlalchemy as sa


revision = "0016_paid_off_balance_zero"
down_revision = "0015_platform_admin_role"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()

    invalid_count = connection.execute(
        sa.text(
            """
            SELECT COUNT(*)
            FROM loans
            WHERE status = 'paid_off'
              AND outstanding_balance <> 0
            """
        )
    ).scalar_one()

    if invalid_count:
        raise RuntimeError(
            "Cannot apply migration 0016: "
            f"{invalid_count} paid_off loans have a non-zero "
            "outstanding balance. Review these records before retrying."
        )

    with op.batch_alter_table("loans") as batch_op:
        batch_op.create_check_constraint(
            "paid_off_balance_zero",
            "status != 'paid_off' OR outstanding_balance = 0",
        )


def downgrade() -> None:
    with op.batch_alter_table("loans") as batch_op:
        batch_op.drop_constraint(
            "paid_off_balance_zero",
            type_="check",
        )
