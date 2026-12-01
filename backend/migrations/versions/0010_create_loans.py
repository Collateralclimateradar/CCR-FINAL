
"""Create organization-scoped bank loans.

Revision ID: 0010_create_loans
Revises: 0009_climate_screening_immutable
"""

from alembic import op
import sqlalchemy as sa


revision = "0010_create_loans"
down_revision = "0009_climate_screening_immutable"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "loans",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("external_ref", sa.String(length=100), nullable=False),
        sa.Column("borrower_reference", sa.String(length=100), nullable=True),
        sa.Column("original_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column("outstanding_balance", sa.Numeric(18, 2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("origination_date", sa.Date(), nullable=False),
        sa.Column("maturity_date", sa.Date(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default="active",
            nullable=False,
        ),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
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
            "original_amount > 0",
            name="ck_loans_original_amount_positive",
        ),
        sa.CheckConstraint(
            "outstanding_balance >= 0",
            name="ck_loans_outstanding_balance_not_negative",
        ),
        sa.CheckConstraint(
            "outstanding_balance <= original_amount",
            name="ck_loans_outstanding_not_above_original",
        ),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_loans_currency_iso_format",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'closed', 'defaulted', 'paid_off')",
            name="ck_loans_loan_status_valid",
        ),
        sa.CheckConstraint(
            "maturity_date IS NULL OR maturity_date >= origination_date",
            name="ck_loans_loan_maturity_after_origination",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name="fk_loans_organization_id_organizations",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name="pk_loans",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "external_ref",
            name="org_loan_external_ref",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "id",
            name="org_loan_id",
        ),
    )

    op.create_index(
        "ix_loans_organization_id",
        "loans",
        ["organization_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_loans_organization_id",
        table_name="loans",
    )
    op.drop_table("loans")
