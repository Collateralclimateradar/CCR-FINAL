
"""Make climate screening records append-only.

Revision ID: 0009_climate_screening_immutable
Revises: 0008_location_hazard_results
"""

from alembic import op


revision = "0009_climate_screening_immutable"
down_revision = "0008_location_hazard_results"
branch_labels = None
depends_on = None


TABLES = (
    "climate_location_screenings",
    "climate_location_hazard_results",
)


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION
            prevent_climate_screening_mutation()
            RETURNS TRIGGER AS $$
            BEGIN
                RAISE EXCEPTION
                    'Climate screening records are append-only';
            END;
            $$ LANGUAGE plpgsql;
            """
        )

        for table in TABLES:
            op.execute(
                f"""
                CREATE TRIGGER
                prevent_{table}_mutation
                BEFORE UPDATE OR DELETE ON {table}
                FOR EACH ROW
                EXECUTE FUNCTION
                prevent_climate_screening_mutation();
                """
            )

    elif dialect == "sqlite":
        for table in TABLES:
            op.execute(
                f"""
                CREATE TRIGGER
                prevent_{table}_update
                BEFORE UPDATE ON {table}
                BEGIN
                    SELECT RAISE(
                        ABORT,
                        'Climate screening records are append-only'
                    );
                END;
                """
            )

            op.execute(
                f"""
                CREATE TRIGGER
                prevent_{table}_delete
                BEFORE DELETE ON {table}
                BEGIN
                    SELECT RAISE(
                        ABORT,
                        'Climate screening records are append-only'
                    );
                END;
                """
            )

    else:
        raise RuntimeError(
            f"Append-only migration does not support: {dialect}"
        )


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name

    if dialect == "postgresql":
        for table in TABLES:
            op.execute(
                f"DROP TRIGGER IF EXISTS "
                f"prevent_{table}_mutation ON {table};"
            )

        op.execute(
            """
            DROP FUNCTION IF EXISTS
            prevent_climate_screening_mutation();
            """
        )

    elif dialect == "sqlite":
        for table in TABLES:
            op.execute(
                f"DROP TRIGGER IF EXISTS "
                f"prevent_{table}_update;"
            )
            op.execute(
                f"DROP TRIGGER IF EXISTS "
                f"prevent_{table}_delete;"
            )

    else:
        raise RuntimeError(
            f"Append-only migration does not support: {dialect}"
        )
