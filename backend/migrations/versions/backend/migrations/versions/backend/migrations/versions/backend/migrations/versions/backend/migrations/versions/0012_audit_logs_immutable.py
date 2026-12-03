
"""Make audit logs append-only.

Revision ID: 0012_audit_logs_immutable
Revises: 0011_loan_collaterals
"""

from alembic import op


revision = "0012_audit_logs_immutable"
down_revision = "0011_loan_collaterals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION
            prevent_audit_log_mutation()
            RETURNS TRIGGER AS $$
            BEGIN
                RAISE EXCEPTION
                    'Audit logs are append-only';
            END;
            $$ LANGUAGE plpgsql;
            """
        )

        op.execute(
            """
            CREATE TRIGGER prevent_audit_logs_mutation
            BEFORE UPDATE OR DELETE ON audit_logs
            FOR EACH ROW
            EXECUTE FUNCTION prevent_audit_log_mutation();
            """
        )

    elif dialect == "sqlite":
        op.execute(
            """
            CREATE TRIGGER prevent_audit_logs_update
            BEFORE UPDATE ON audit_logs
            BEGIN
                SELECT RAISE(
                    ABORT,
                    'Audit logs are append-only'
                );
            END;
            """
        )

        op.execute(
            """
            CREATE TRIGGER prevent_audit_logs_delete
            BEFORE DELETE ON audit_logs
            BEGIN
                SELECT RAISE(
                    ABORT,
                    'Audit logs are append-only'
                );
            END;
            """
        )

    else:
        raise RuntimeError(
            f"Audit log append-only migration "
            f"does not support: {dialect}"
        )


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == "postgresql":
        op.execute(
            """
            DROP TRIGGER IF EXISTS
            prevent_audit_logs_mutation ON audit_logs;
            """
        )

        op.execute(
            """
            DROP FUNCTION IF EXISTS
            prevent_audit_log_mutation();
            """
        )

    elif dialect == "sqlite":
        op.execute(
            """
            DROP TRIGGER IF EXISTS
            prevent_audit_logs_update;
            """
        )

        op.execute(
            """
            DROP TRIGGER IF EXISTS
            prevent_audit_logs_delete;
            """
        )

    else:
        raise RuntimeError(
            f"Audit log append-only migration "
            f"does not support: {dialect}"
        )
