"""Create the daily brief tables.

Revision ID: 0022_daily_briefs
Revises: 0021_mizan_tests
"""

import sqlalchemy as sa
from alembic import op

revision = "0022_daily_briefs"
down_revision = "0021_mizan_tests"
branch_labels = None
depends_on = None


def _create(table: str, unique: tuple[str, list[str]], *columns) -> None:
    op.create_table(
        table,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        *columns,
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="RESTRICT",
            name=op.f(f"fk_{table}_organization_id_organizations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
        sa.UniqueConstraint(*unique[1], name=unique[0]),
    )


def upgrade() -> None:
    _create(
        "daily_briefs",
        ("uq_daily_briefs_org_date", ["organization_id", "brief_date"]),
        sa.Column("brief_date", sa.Date(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("narratives", sa.JSON(), nullable=False),
    )
    _create(
        "hidden_brief_tasks",
        ("uq_hidden_brief_tasks_org_code", ["organization_id", "code"]),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("hidden_until", sa.Date(), nullable=False),
        sa.Column("keys", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("hidden_brief_tasks")
    op.drop_table("daily_briefs")
