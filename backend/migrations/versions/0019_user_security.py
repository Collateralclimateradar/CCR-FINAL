"""Add token revocation, temporary passwords and login throttling.

Revision ID: 0019_user_security
Revises: 0018_climate_screening_runs
"""

import sqlalchemy as sa
from alembic import op


revision = "0019_user_security"
down_revision = "0018_climate_screening_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(
            sa.Column(
                "token_version",
                sa.Integer(),
                nullable=False,
                server_default="0",
            )
        )
        batch_op.add_column(
            sa.Column(
                "must_change_password",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )

    op.create_table(
        "login_throttles",
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column(
            "window_started_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("key", name="pk_login_throttles"),
    )
    op.create_index(
        "ix_login_throttles_window_started_at",
        "login_throttles",
        ["window_started_at"],
    )


def downgrade() -> None:
    op.drop_table("login_throttles")
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("must_change_password")
        batch_op.drop_column("token_version")
