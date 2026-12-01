"""Create organization-scoped loan-to-collateral allocations.

Revision ID: 0011_loan_collaterals
Revises: 0010_create_loans
"""

from alembic import op
import sqlalchemy as sa


revision = "0011_loan_collaterals"
down_revision = "0010_create_loans"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "loan_collaterals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("loan_id", sa.Uuid(), nullable=False),
        sa.Column("collateral_id", sa.Uuid(), nullable=False),
        sa.Column(
            "allocated_exposure_amount",
            sa.Numeric(18, 2),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.CheckConstraint(
            "allocated_exposure_amount > 0",
            name="ck_loan_collaterals_allocated_exposure_positive",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "loan_id"],
            ["loans.organization_id", "loans.id"],
            name="fk_loan_collateral_loan_org",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "collateral_id"],
            ["collaterals.organization_id", "collaterals.id"],
            name="fk_loan_collateral_collateral_org",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name="pk_loan_collaterals",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "loan_id",
            "collateral_id",
            name="uq_loan_collateral_allocation",
        ),
    )

    op.create_index(
        "ix_loan_collaterals_org_loan",
        "loan_collaterals",
        ["organization_id", "loan_id"],
    )

    op.create_index(
        "ix_loan_collaterals_org_collateral",
        "loan_collaterals",
        ["organization_id", "collateral_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_loan_collaterals_org_collateral",
        table_name="loan_collaterals",
    )

    op.drop_index(
        "ix_loan_collaterals_org_loan",
        table_name="loan_collaterals",
    )

    op.drop_table("loan_collaterals")
