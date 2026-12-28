"""Let temporary passwords expire.

Revision ID: 0025_temporary_password_expiry
Revises: 0024_two_step_sign_in
"""

from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from alembic import op

revision = "0025_temporary_password_expiry"
down_revision = "0024_two_step_sign_in"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "temporary_password_expires_at", sa.DateTime(timezone=True)
        ),
    )
    # Those that were already handed out get the full time from now.
    users = sa.table(
        "users",
        sa.column("must_change_password", sa.Boolean()),
        sa.column("temporary_password_expires_at", sa.DateTime(timezone=True)),
    )
    op.execute(
        users.update()
        .where(users.c.must_change_password.is_(sa.true()))
        .values(
            temporary_password_expires_at=(
                datetime.now(timezone.utc) + timedelta(days=3)
            )
        )
    )


def downgrade() -> None:
    op.drop_column("users", "temporary_password_expires_at")
