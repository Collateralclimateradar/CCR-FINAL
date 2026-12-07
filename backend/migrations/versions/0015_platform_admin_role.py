"""Add platform_admin role for internal CCR developers.

Revision ID: 0015_platform_admin_role
Revises: 0014_collat_coords
"""

from alembic import op
import sqlalchemy as sa


revision = "0015_platform_admin_role"
down_revision = "0014_collat_coords"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_constraint("role_valid", type_="check")
        batch_op.create_check_constraint(
            "role_valid",
            "role IN ('admin', 'analyst', 'viewer', 'platform_admin')",
        )


def downgrade() -> None:
    connection = op.get_bind()
    platform_admin_count = connection.execute(
        sa.text(
            "SELECT COUNT(*) FROM users WHERE role = 'platform_admin'"
        )
    ).scalar_one()

    if platform_admin_count:
        raise RuntimeError(
            "Cannot downgrade while platform_admin users still exist."
        )

    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_constraint("role_valid", type_="check")
        batch_op.create_check_constraint(
            "role_valid",
            "role IN ('admin', 'analyst', 'viewer')",
        )
