"""Create the append-only Mizan stress tests table.

Revision ID: 0021_mizan_tests
Revises: 0020_append_only_truncate_guard
"""

import sqlalchemy as sa
from alembic import op

revision = "0021_mizan_tests"
down_revision = "0020_append_only_truncate_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mizan_tests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("hazard", sa.String(20), nullable=False),
        sa.Column("is_synthetic", sa.Boolean(), nullable=False),
        sa.Column("uses_demo_rates", sa.Boolean(), nullable=False),
        sa.Column("method_version", sa.String(20), nullable=False),
        sa.Column("input_sha256", sa.String(64), nullable=False),
        sa.Column("result_sha256", sa.String(64), nullable=False),
        sa.Column("summary", sa.JSON(), nullable=False),
        sa.Column("rates", sa.JSON(), nullable=False),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "hazard IN ('storm_surge', 'rainfall_flood')",
            name=op.f("ck_mizan_tests_valid_hazard"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="RESTRICT",
            name=op.f("fk_mizan_tests_organization_id_organizations"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"], ["users.id"], ondelete="RESTRICT",
            name=op.f("fk_mizan_tests_created_by_user_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mizan_tests")),
    )
    op.create_index(
        "ix_mizan_tests_org_created", "mizan_tests",
        ["organization_id", "created_at"],
    )

    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            """
            CREATE FUNCTION prevent_mizan_test_change()
            RETURNS TRIGGER AS $$
            BEGIN
                RAISE EXCEPTION 'Mizan tests are append-only';
            END;
            $$ LANGUAGE plpgsql;
            """
        )
        op.execute(
            """
            CREATE TRIGGER prevent_mizan_tests_change
            BEFORE UPDATE OR DELETE ON mizan_tests
            FOR EACH ROW EXECUTE FUNCTION prevent_mizan_test_change();
            """
        )
        op.execute(
            """
            CREATE TRIGGER prevent_mizan_tests_truncate
            BEFORE TRUNCATE ON mizan_tests
            FOR EACH STATEMENT EXECUTE FUNCTION prevent_mizan_test_change();
            """
        )
    else:
        for action in ("UPDATE", "DELETE"):
            op.execute(
                f"""
                CREATE TRIGGER prevent_mizan_tests_{action.lower()}
                BEFORE {action} ON mizan_tests
                BEGIN
                    SELECT RAISE(ABORT, 'Mizan tests are append-only');
                END;
                """
            )


def downgrade() -> None:
    op.drop_table("mizan_tests")
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION prevent_mizan_test_change();")
