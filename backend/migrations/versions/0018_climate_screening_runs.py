"""Add portfolio climate screening runs.

Revision ID: 0018_climate_screening_runs
Revises: 0017_climate_screening_policy
"""

from alembic import op
import sqlalchemy as sa


revision = "0018_climate_screening_runs"
down_revision = "0017_climate_screening_policy"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "climate_screening_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("scope", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("total_count", sa.Integer(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "scope IN ('needing', 'all')", name="valid_scope"
        ),
        sa.CheckConstraint(
            "status IN ('active', 'completed', 'cancelled')",
            name="valid_status",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id", "id", name="uq_climate_screening_runs_org_id"
        ),
    )
    op.create_index(
        "uq_climate_screening_runs_one_active",
        "climate_screening_runs",
        ["organization_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
        sqlite_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "climate_screening_run_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("collateral_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("reason_code", sa.String(50), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("screening_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN "
            "('pending', 'processing', 'succeeded', 'failed', 'skipped')",
            name="valid_status",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "run_id"],
            [
                "climate_screening_runs.organization_id",
                "climate_screening_runs.id",
            ],
            name="fk_screening_run_items_run",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "collateral_id"],
            ["collaterals.organization_id", "collaterals.id"],
            name="fk_screening_run_items_collateral",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "collateral_id", "screening_id"],
            [
                "climate_location_screenings.organization_id",
                "climate_location_screenings.collateral_id",
                "climate_location_screenings.id",
            ],
            name="fk_screening_run_items_screening",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "run_id",
            "collateral_id",
            name="uq_screening_run_items_run_collateral",
        ),
    )
    op.create_index(
        "ix_screening_run_items_run_status",
        "climate_screening_run_items",
        ["run_id", "status"],
    )


def downgrade() -> None:
    op.drop_table("climate_screening_run_items")
    op.drop_table("climate_screening_runs")
