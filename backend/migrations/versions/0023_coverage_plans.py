"""Create the coverage plans table.

Revision ID: 0023_coverage_plans
Revises: 0022_daily_briefs
"""

import sqlalchemy as sa
from alembic import op

revision = "0023_coverage_plans"
down_revision = "0022_daily_briefs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    def link(column: str, table: str):
        return sa.ForeignKeyConstraint(
            [column], [f"{table}.id"], ondelete="RESTRICT",
            name=op.f(f"fk_coverage_plans_{column}_{table}"),
        )

    op.create_table(
        "coverage_plans",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("mizan_test_id", sa.Uuid(), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("goal", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("memo", sa.Text(), nullable=False),
        sa.Column("reviews", sa.JSON(), nullable=False),
        sa.Column("ai_calls", sa.Integer(), nullable=False),
        sa.Column("approved_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        link("organization_id", "organizations"),
        link("mizan_test_id", "mizan_tests"),
        link("created_by_user_id", "users"),
        link("approved_by_user_id", "users"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coverage_plans")),
    )
    op.create_index(
        "ix_coverage_plans_org_test", "coverage_plans",
        ["organization_id", "mizan_test_id"],
    )


def downgrade() -> None:
    op.drop_table("coverage_plans")
