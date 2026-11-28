"""Create climate location screening runs.

Revision ID: 0007_climate_location_screenings
Revises: 0006_owner_reference
"""

from alembic import op
import sqlalchemy as sa


revision = "0007_climate_location_screenings"
down_revision = "0006_owner_reference"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "climate_location_screenings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("collateral_id", sa.Uuid(), nullable=False),
        sa.Column("latitude", sa.Numeric(precision=9, scale=6), nullable=False),
        sa.Column("longitude", sa.Numeric(precision=9, scale=6), nullable=False),
        sa.Column(
            "screened_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "retrieved_at",
            sa.DateTime(timezone=True),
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
        sa.ForeignKeyConstraint(
            ["organization_id", "collateral_id"],
            ["collaterals.organization_id", "collaterals.id"],
            name="fk_location_screenings_org_collateral",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name="pk_climate_location_screenings",
        ),
        sa.UniqueConstraint(
            "organization_id",
            "collateral_id",
            "id",
            name="uq_location_screenings_org_collateral_id",
        ),
    )

    op.create_index(
        "ix_location_screenings_org_collateral_time",
        "climate_location_screenings",
        [
            "organization_id",
            "collateral_id",
            "screened_at",
        ],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_location_screenings_org_collateral_time",
        table_name="climate_location_screenings",
    )

    op.drop_table("climate_location_screenings")
