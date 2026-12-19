
"""Add organization-specific climate screening freshness policy.

Revision ID: 0017_climate_screening_policy
Revises: 0016_paid_off_balance_zero
"""

from alembic import op
import sqlalchemy as sa


revision = "0017_climate_screening_policy"
down_revision = "0016_paid_off_balance_zero"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("organizations") as batch_op:
        batch_op.add_column(
            sa.Column(
                "climate_screening_max_age_days",
                sa.Integer(),
                nullable=True,
            )
        )

        batch_op.create_check_constraint(
            "climate_screening_max_age_days_positive",
            (
                "climate_screening_max_age_days IS NULL "
                "OR climate_screening_max_age_days >= 1"
            ),
        )


def downgrade() -> None:
    with op.batch_alter_table("organizations") as batch_op:
        batch_op.drop_constraint(
            "climate_screening_max_age_days_positive",
            type_="check",
        )

        batch_op.drop_column("climate_screening_max_age_days")
