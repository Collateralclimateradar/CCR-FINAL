
"""Create persisted hazard results for climate location screenings.

Revision ID: 0008_climate_location_hazard_results
Revises: 0007_climate_location_screenings
"""

from alembic import op
import sqlalchemy as sa


revision = "0008_climate_location_hazard_results"
down_revision = "0007_climate_location_screenings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "climate_location_hazard_results",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("collateral_id", sa.Uuid(), nullable=False),
        sa.Column("screening_id", sa.Uuid(), nullable=False),
        sa.Column("hazard", sa.String(length=30), nullable=False),
        sa.Column("level", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=255), nullable=False),
        sa.Column(
            "retrieved_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "latitude",
            sa.Numeric(precision=9, scale=6),
            nullable=False,
        ),
        sa.Column(
            "longitude",
            sa.Numeric(precision=9, scale=6),
            nullable=False,
        ),
        sa.Column("raw_category", sa.String(length=255), nullable=True),
        sa.Column("reference_url", sa.String(length=2048), nullable=True),
        sa.Column(
            "assessment_scope",
            sa.String(length=30),
            nullable=False,
        ),
        sa.Column(
            "administrative_area",
            sa.String(length=255),
            nullable=True,
        ),
        sa.Column(
            "administrative_level",
            sa.String(length=50),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "hazard IN ('flood', 'coastal', 'extreme_heat')",
            name="ck_climate_location_hazard_results_valid_hazard",
        ),
        sa.CheckConstraint(
            "level IN ('low', 'moderate', 'high', 'very_high', 'unknown')",
            name="ck_climate_location_hazard_results_valid_level",
        ),
        sa.CheckConstraint(
            "assessment_scope IN "
            "('unspecified', 'point', 'administrative_area')",
            name="ck_climate_location_hazard_results_valid_assessment_scope",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "collateral_id", "screening_id"],
            [
                "climate_location_screenings.organization_id",
                "climate_location_screenings.collateral_id",
                "climate_location_screenings.id",
            ],
            name="fk_location_hazard_results_screening",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name="pk_climate_location_hazard_results",
        ),
        sa.UniqueConstraint(
            "screening_id",
            "hazard",
            name="uq_location_hazard_result_screening_hazard",
        ),
    )

    op.create_index(
        "ix_location_hazard_results_org_hazard_time",
        "climate_location_hazard_results",
        ["organization_id", "hazard", "retrieved_at"],
    )

    op.create_index(
        "ix_location_hazard_results_screening",
        "climate_location_hazard_results",
        ["screening_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_location_hazard_results_screening",
        table_name="climate_location_hazard_results",
    )

    op.drop_index(
        "ix_location_hazard_results_org_hazard_time",
        table_name="climate_location_hazard_results",
    )

    op.drop_table("climate_location_hazard_results")
