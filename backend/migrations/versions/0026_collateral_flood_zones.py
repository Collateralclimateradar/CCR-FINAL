"""Keep the bank's own flood zones with each property.

Revision ID: 0026_collateral_flood_zones
Revises: 0025_temporary_password_expiry
"""

from alembic import op

revision = "0026_collateral_flood_zones"
down_revision = "0025_temporary_password_expiry"
branch_labels = None
depends_on = None

ZONES = ("storm_surge_zone", "rainfall_flood_zone")


def upgrade() -> None:
    for name in ZONES:
        # Written out, because SQLite can only add a check with its column.
        op.execute(
            f"ALTER TABLE collaterals ADD COLUMN {name} SMALLINT "
            f"CONSTRAINT ck_collaterals_{name}_range "
            f"CHECK ({name} BETWEEN 1 AND 5)"
        )


def downgrade() -> None:
    for name in ZONES:
        op.drop_column("collaterals", name)
