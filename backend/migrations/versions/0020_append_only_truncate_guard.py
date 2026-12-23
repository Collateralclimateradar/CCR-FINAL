"""Reject TRUNCATE on the append-only tables, not only UPDATE and DELETE.

The existing immutability triggers are row-level BEFORE UPDATE OR DELETE
triggers. TRUNCATE removes every row in one statement and fires no row-level
trigger, so it bypassed the append-only guarantee and could erase the whole
audit trail or climate-screening history. This adds statement-level
BEFORE TRUNCATE guards. PostgreSQL only; SQLite has no TRUNCATE statement.

Revision ID: 0020_append_only_truncate_guard
Revises: 0019_user_security
"""
from alembic import op

revision = "0020_append_only_truncate_guard"
down_revision = "0019_user_security"
branch_labels = None
depends_on = None

AUDIT_TABLE = "audit_logs"
CLIMATE_TABLES = (
    "climate_location_screenings",
    "climate_location_hazard_results",
)


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return

    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_audit_logs_truncate()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'Audit logs are append-only';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_climate_screening_truncate()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'Climate screening records are append-only';
        END;
        $$ LANGUAGE plpgsql;
        """
    )

    op.execute(
        f"""
        CREATE TRIGGER prevent_{AUDIT_TABLE}_truncate
        BEFORE TRUNCATE ON {AUDIT_TABLE}
        FOR EACH STATEMENT
        EXECUTE FUNCTION prevent_audit_logs_truncate();
        """
    )
    for table in CLIMATE_TABLES:
        op.execute(
            f"""
            CREATE TRIGGER prevent_{table}_truncate
            BEFORE TRUNCATE ON {table}
            FOR EACH STATEMENT
            EXECUTE FUNCTION prevent_climate_screening_truncate();
            """
        )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return

    for table in CLIMATE_TABLES:
        op.execute(
            f"DROP TRIGGER IF EXISTS prevent_{table}_truncate ON {table};"
        )
    op.execute(
        f"DROP TRIGGER IF EXISTS prevent_{AUDIT_TABLE}_truncate "
        f"ON {AUDIT_TABLE};"
    )
    op.execute(
        "DROP FUNCTION IF EXISTS prevent_climate_screening_truncate();"
    )
    op.execute("DROP FUNCTION IF EXISTS prevent_audit_logs_truncate();")
