
"""Require collateral latitude and longitude together.

Revision ID: 0014_collateral_coordinates_together
Revises: 0013_valuation_currency_check
"""

from alembic import op


revision = "0014_collateral_coordinates_together"
down_revision = "0013_valuation_currency_check"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("collaterals") as batch_op:
        batch_op.create_check_constraint(
            "coordinates_together",
            """
            (latitude IS NULL AND longitude IS NULL)
            OR
            (latitude IS NOT NULL AND longitude IS NOT NULL)
            """,
        )


def downgrade() -> None:
    with op.batch_alter_table("collaterals") as batch_op:
        batch_op.drop_constraint(
            "coordinates_together",
            type_="check",
        )
