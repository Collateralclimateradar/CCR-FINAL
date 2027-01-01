"""Deleting everything CCR holds about one bank, and nothing else."""

import os
import uuid
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import JSON, Boolean, Date, DateTime, Uuid, create_engine, text
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError

from alembic import command
from alembic.config import Config
from ccr.db.base import Base
from scripts import delete_bank

BANK, OTHER, CCR = "Leaving Bank", "Staying Bank", "CCR Internal"
TABLES = Base.metadata.tables
SHARED = {"login_throttles"}
NOW = datetime(2027, 1, 1, tzinfo=timezone.utc)
VALUES = {
    "currency": "AED", "role": "analyst", "risk_level": "low", "level": "low",
    "hazard_type": "flood", "scope": "all", "risk_score": 1,
    "original_amount": 2, "outstanding_balance": 1, "latitude": 25,
    "longitude": 55, "allocated_exposure_amount": 1, "value_amount": 1,
    "total_count": 1,
}


def _value(column):
    if column.name == "hazard":
        mizan = column.table.name == "mizan_tests"
        return "storm_surge" if mizan else "flood"
    if column.name in VALUES:
        return VALUES[column.name]
    if isinstance(column.type, Uuid):
        return uuid.uuid4()
    if isinstance(column.type, Boolean):
        return True
    if isinstance(column.type, DateTime):
        return NOW
    if isinstance(column.type, Date):
        return date(2027, 1, 1)
    if isinstance(column.type, JSON):
        return {}
    return uuid.uuid4().hex[:20]


def _add_bank(connection, name, *, active):
    """One row in every table, so a new table cannot be forgotten."""
    rows = {}
    for table in Base.metadata.sorted_tables:
        if table.name in SHARED:
            continue
        row = {
            c.name: _value(c) for c in table.c
            if not c.nullable and c.default is None and c.server_default is None
        }
        row["id"] = uuid.uuid4()
        for constraint in table.foreign_key_constraints:
            for element in constraint.elements:
                target = element.column
                row[element.parent.name] = rows[target.table.name][target.name]
        if table.name == "organizations":
            row.update(name=name, is_active=active)
        if table.name == "collaterals":
            row.update(latitude=25, longitude=55)
        connection.execute(table.insert().values(row))
        rows[table.name] = row
    return {name: row["id"] for name, row in rows.items()}


def _count(connection, name, bank_id):
    table = TABLES[name]
    query = select(func.count()).select_from(table)
    if name == "organizations":
        query = query.where(table.c.id == bank_id)
    elif name == "valuations":
        home = TABLES["collaterals"]
        query = query.join(home).where(home.c.organization_id == bank_id)
    else:
        query = query.where(table.c.organization_id == bank_id)
    return connection.scalar(query)


def _counts(engine, bank_id):
    with engine.connect() as c:
        return {n: _count(c, n, bank_id) for n in TABLES if n not in SHARED}


def _reset(engine):
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    config = Config("alembic.ini")
    config.set_main_option("script_location", "migrations")
    command.upgrade(config, "head")


@pytest.fixture
def banks(monkeypatch):
    url = os.environ.get("DATABASE_URL", "")
    if "postgresql" not in url:
        pytest.skip("This test requires PostgreSQL.")
    engine = create_engine(url)
    _reset(engine)
    with engine.begin() as c:
        ids = {
            BANK: _add_bank(c, BANK, active=False),
            OTHER: _add_bank(c, OTHER, active=True),
            CCR: _add_bank(c, CCR, active=True),
        }
        c.execute(update(TABLES["users"]).where(
            TABLES["users"].c.id == ids[CCR]["users"]
        ).values(role="platform_admin"))
        c.execute(TABLES["login_throttles"].insert().values(
            key="x" * 64, attempts=1, window_started_at=NOW,
        ))
    monkeypatch.setenv("CCR_DELETE_BANK_NAME", BANK)
    monkeypatch.setenv("CCR_DELETE_BANK_ACTION", "DELETE_BANK")
    yield engine, {name: rows["organizations"] for name, rows in ids.items()}
    _reset(engine)
    engine.dispose()


def _nothing_changed(engine, ids):
    return all(set(_counts(engine, i).values()) == {1} for i in ids.values())


def test_everything_of_the_bank_goes_and_the_others_stay(banks, capsys):
    engine, ids = banks
    delete_bank.main()
    assert set(_counts(engine, ids[BANK]).values()) == {0}
    assert set(_counts(engine, ids[OTHER]).values()) == {1}
    with engine.connect() as c:
        assert c.scalar(select(func.count()).select_from(
            TABLES["login_throttles"])) == 0
    # The logs of the workflow are public.
    printed = capsys.readouterr()
    assert BANK not in printed.out + printed.err
    assert str(ids[BANK]) not in printed.out + printed.err


def test_ccr_keeps_a_proof_without_the_name(banks):
    engine, ids = banks
    delete_bank.main()
    log = TABLES["audit_logs"]
    with engine.connect() as c:
        rows = c.execute(select(log).where(log.c.action == "bank.deleted")).all()
    assert len(rows) == 1
    assert rows[0].organization_id == ids[CCR]
    assert rows[0].entity_id == str(ids[BANK])
    assert rows[0].before_data is None
    assert rows[0].after_data == {"deleted_records": len(TABLES) - len(SHARED)}


def test_the_records_are_protected_again_afterwards(banks):
    engine, _ = banks
    delete_bank.main()
    for table in ("audit_logs", "mizan_tests", "climate_location_screenings",
                  "climate_location_hazard_results"):
        with pytest.raises(DBAPIError, match="append-only"):
            with engine.begin() as connection:
                connection.execute(TABLES[table].delete())


def test_a_preview_deletes_nothing(banks, monkeypatch, capsys):
    engine, ids = banks
    monkeypatch.setenv("CCR_DELETE_BANK_ACTION", "PREVIEW")
    delete_bank.main()
    assert _nothing_changed(engine, ids)
    assert "Nothing was deleted" in capsys.readouterr().out


@pytest.mark.parametrize("name, value", [
    ("CCR_DELETE_BANK_NAME", OTHER),  # not suspended
    ("CCR_DELETE_BANK_NAME", CCR),
    ("CCR_DELETE_BANK_NAME", "Leaving"),
    ("CCR_DELETE_BANK_NAME", "%"),
    ("CCR_DELETE_BANK_NAME", " "),
    ("CCR_DELETE_BANK_ACTION", "delete"),
])
def test_it_refuses_and_changes_nothing(banks, monkeypatch, name, value):
    engine, ids = banks
    monkeypatch.setenv(name, value)
    with pytest.raises((delete_bank.Refused, ValueError)):
        delete_bank.main()
    assert _nothing_changed(engine, ids)


def test_it_never_deletes_the_home_of_a_platform_administrator(
    banks, monkeypatch
):
    engine, ids = banks
    bank = TABLES["organizations"]
    with engine.begin() as c:
        c.execute(update(bank).where(bank.c.id == ids[CCR]).values(
            name="Renamed", is_active=False))
    monkeypatch.setenv("CCR_DELETE_BANK_NAME", "Renamed")
    with pytest.raises(delete_bank.Refused):
        delete_bank.main()
    assert _nothing_changed(engine, ids)


def test_a_failure_half_way_changes_nothing(banks, monkeypatch):
    engine, ids = banks

    def fail(*args, **kwargs):
        raise RuntimeError("stop")

    monkeypatch.setattr(delete_bank, "record_audit_event", fail)
    with pytest.raises(RuntimeError, match="stop"):
        delete_bank.main()
    assert _nothing_changed(engine, ids)
    with pytest.raises(DBAPIError, match="append-only"):
        with engine.begin() as connection:
            connection.execute(TABLES["audit_logs"].delete())


def test_another_database_version_is_refused(banks):
    engine, ids = banks
    with engine.begin() as c:
        c.execute(text("UPDATE alembic_version SET version_num = '0001'"))
    with pytest.raises(delete_bank.Refused):
        delete_bank.main()
    assert _nothing_changed(engine, ids)
