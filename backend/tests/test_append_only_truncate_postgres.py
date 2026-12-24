"""The append-only tables must reject TRUNCATE, not only UPDATE and DELETE.

A row-level BEFORE UPDATE OR DELETE trigger does nothing against TRUNCATE,
which empties a table in one statement. Without a separate guard, the whole
audit trail or climate-screening history could be erased, defeating the
append-only guarantee these tables exist to provide. PostgreSQL only;
SQLite has no TRUNCATE statement.
"""
import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from alembic import command
from alembic.config import Config

APPEND_ONLY_MESSAGES = {
    "audit_logs": "Audit logs are append-only",
    "climate_location_screenings": "Climate screening records are append-only",
    "climate_location_hazard_results": (
        "Climate screening records are append-only"
    ),
    "mizan_tests": "Mizan tests are append-only",
}
POSTGRES_RAISE_EXCEPTION = "P0001"


def _reset_to_migrated_schema(engine):
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    cfg = Config("alembic.ini")
    cfg.set_main_option("script_location", "migrations")
    command.upgrade(cfg, "head")


@pytest.fixture(scope="module")
def migrated_engine():
    url = os.environ.get("DATABASE_URL", "")
    if "postgresql" not in url:
        pytest.skip("This test requires PostgreSQL.")
    engine = create_engine(url)
    _reset_to_migrated_schema(engine)
    _seed(engine)
    try:
        yield engine
    finally:
        # Leave the database migrated and empty, as later CI steps expect.
        _reset_to_migrated_schema(engine)
        engine.dispose()


def _seed(engine):
    with engine.begin() as c:
        c.execute(text(
            "INSERT INTO organizations (id, name, is_active, created_at, "
            "updated_at) VALUES ('00000000-0000-0000-0000-000000000001', "
            "'Org', true, now(), now())"
        ))
        c.execute(text(
            "INSERT INTO collaterals (id, organization_id, external_ref, "
            "property_type, is_synthetic, created_at, updated_at) VALUES "
            "('00000000-0000-0000-0000-000000000002', "
            "'00000000-0000-0000-0000-000000000001', 'R-1', 'residential', "
            "true, now(), now())"
        ))
        c.execute(text(
            "INSERT INTO climate_location_screenings (id, organization_id, "
            "collateral_id, latitude, longitude, screened_at, retrieved_at, "
            "is_synthetic, created_at, updated_at) VALUES "
            "('00000000-0000-0000-0000-000000000003', "
            "'00000000-0000-0000-0000-000000000001', "
            "'00000000-0000-0000-0000-000000000002', 25.2, 55.27, now(), "
            "now(), true, now(), now())"
        ))
        c.execute(text(
            "INSERT INTO climate_location_hazard_results (id, "
            "organization_id, collateral_id, screening_id, hazard, level, "
            "source, retrieved_at, latitude, longitude, assessment_scope, "
            "created_at, updated_at) VALUES "
            "('00000000-0000-0000-0000-000000000004', "
            "'00000000-0000-0000-0000-000000000001', "
            "'00000000-0000-0000-0000-000000000002', "
            "'00000000-0000-0000-0000-000000000003', 'flood', 'high', 'seed', "
            "now(), 25.2, 55.27, 'administrative_area', now(), now())"
        ))
        c.execute(text(
            "INSERT INTO audit_logs (id, organization_id, action, "
            "entity_type, entity_id, created_at) VALUES "
            "('00000000-0000-0000-0000-000000000005', "
            "'00000000-0000-0000-0000-000000000001', 'seed', 'organization', "
            "'00000000-0000-0000-0000-000000000001', now())"
        ))
        c.execute(text(
            "INSERT INTO users (id, organization_id, email, full_name, role, "
            "is_active, created_at, updated_at) VALUES "
            "('00000000-0000-0000-0000-000000000006', "
            "'00000000-0000-0000-0000-000000000001', 'a@example.com', 'A', "
            "'analyst', true, now(), now())"
        ))
        c.execute(text(
            "INSERT INTO mizan_tests (id, organization_id, "
            "created_by_user_id, name, hazard, is_synthetic, "
            "uses_demo_rates, method_version, input_sha256, result_sha256, "
            "summary, rates, items, created_at) VALUES "
            "('00000000-0000-0000-0000-000000000007', "
            "'00000000-0000-0000-0000-000000000001', "
            "'00000000-0000-0000-0000-000000000006', 'T', 'storm_surge', "
            "true, true, 'm', 'i', 'r', '{}', '[]', '[]', now())"
        ))


@pytest.mark.parametrize("table", list(APPEND_ONLY_MESSAGES))
def test_truncate_is_rejected(migrated_engine, table):
    with migrated_engine.connect() as connection:
        with pytest.raises(DBAPIError) as caught:
            connection.execute(text(f"TRUNCATE {table} CASCADE"))
            connection.commit()
        connection.rollback()

    message = str(caught.value.orig)
    assert APPEND_ONLY_MESSAGES[table] in message, message
    sqlstate = getattr(caught.value.orig, "sqlstate", None) or getattr(
        caught.value.orig, "pgcode", None
    )
    assert sqlstate == POSTGRES_RAISE_EXCEPTION, sqlstate

    with migrated_engine.connect() as connection:
        remaining = connection.execute(
            text(f"SELECT count(*) FROM {table}")  # noqa: S608 - fixed names
        ).scalar_one()
    assert remaining == 1


@pytest.mark.parametrize("statement", [
    "UPDATE mizan_tests SET name = 'x'", "DELETE FROM mizan_tests",
])
def test_a_saved_mizan_test_cannot_be_changed(migrated_engine, statement):
    with pytest.raises(DBAPIError, match="Mizan tests are append-only"):
        with migrated_engine.begin() as connection:
            connection.execute(text(statement))
