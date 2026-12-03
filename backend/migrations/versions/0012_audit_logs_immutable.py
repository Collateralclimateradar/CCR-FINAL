
"""Make audit logs append-only while preserving actor deletion.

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
                IF
                    (to_jsonb(NEW) - 'actor_user_id')
                    IS DISTINCT FROM
                    (to_jsonb(OLD) - 'actor_user_id')
                    OR (
                        OLD.actor_user_id IS DISTINCT FROM
                        NEW.actor_user_id
                        AND NEW.actor_user_id IS NOT NULL
                    )
                THEN
                    RAISE EXCEPTION
                        'Audit logs are append-only';
                END IF;

                RETURN NEW;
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
            WHEN
                OLD.id IS NOT NEW.id
                OR OLD.organization_id IS NOT NEW.organization_id
                OR OLD.action IS NOT NEW.action
                OR OLD.entity_type IS NOT NEW.entity_type
                OR OLD.entity_id IS NOT NEW.entity_id
                OR OLD.before_data IS NOT NEW.before_data
                OR OLD.after_data IS NOT NEW.after_data
                OR OLD.created_at IS NOT NEW.created_at
                OR (
                    OLD.actor_user_id IS NOT NEW.actor_user_id
                    AND NEW.actor_user_id IS NOT NULL
                )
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
