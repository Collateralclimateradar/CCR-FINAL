"""Add two-step sign-in to users and organizations.

Revision ID: 0024_two_step_sign_in
Revises: 0023_coverage_plans
"""

import sqlalchemy as sa
from alembic import op

revision = "0024_two_step_sign_in"
down_revision = "0023_coverage_plans"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("mfa_secret", sa.String(255)))
    op.add_column(
        "users", sa.Column("mfa_enabled_at", sa.DateTime(timezone=True))
    )
    op.add_column("users", sa.Column("mfa_last_step", sa.BigInteger()))
    op.add_column("users", sa.Column("mfa_recovery_hashes", sa.JSON()))
    op.add_column(
        "organizations",
        sa.Column(
            "require_two_step", sa.Boolean(),
            server_default=sa.false(), nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("organizations", "require_two_step")
    for name in (
        "mfa_recovery_hashes", "mfa_last_step", "mfa_enabled_at", "mfa_secret",
    ):
        op.drop_column("users", name)
