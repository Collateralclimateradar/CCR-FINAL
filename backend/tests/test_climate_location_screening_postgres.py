
"""Real PostgreSQL concurrency tests for climate location screening."""

import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from sqlalchemy import create_engine, delete, select, text, update
from sqlalchemy.orm import sessionmaker

from ccr.models import Collateral, Organization


def test_postgres_for_update_blocks_concurrent_collateral_update():
    """A FOR UPDATE lock must block another transaction's collateral update."""

    database_url = os.environ.get("DATABASE_URL")

    if not database_url:
        pytest.skip("DATABASE_URL is not configured.")

    engine = create_engine(database_url)

    if engine.dialect.name != "postgresql":
        engine.dispose()
        pytest.skip("This concurrency test requires PostgreSQL.")

    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    organization_id = uuid.uuid4()
    collateral_id = uuid.uuid4()
    external_ref = f"PG-LOCK-{uuid.uuid4().hex[:12]}"
    application_name = f"screen-lock-{uuid.uuid4().hex[:12]}"

    lock_acquired = Event()
    release_lock = Event()
    update_started = Event()

    try:
        with session_factory() as session:
            organization = Organization(
                id=organization_id,
                name=f"PostgreSQL Lock Test {uuid.uuid4()}",
                is_active=True,
            )
            session.add(organization)
            session.flush()

            collateral = Collateral(
                id=collateral_id,
                organization_id=organization_id,
                external_ref=external_ref,
                property_type="residential",
                latitude=25.2048,
                longitude=55.2708,
                is_synthetic=True,
            )
            session.add(collateral)
            session.commit()

        def hold_collateral_lock():
            with session_factory() as session:
                session.execute(
                    select(Collateral)
                    .where(Collateral.id == collateral_id)
                    .with_for_update()
                ).scalar_one()

                lock_acquired.set()

                if not release_lock.wait(timeout=15):
                    raise TimeoutError(
                        "Timed out waiting to release row lock."
                    )

                session.commit()

        def update_collateral():
            with session_factory() as session:
                session.execute(
                    text(
                        "SELECT set_config("
                        "'application_name', :name, false)"
                    ),
                    {"name": application_name},
                )

                update_started.set()

                session.execute(
                    update(Collateral)
                    .where(Collateral.id == collateral_id)
                    .values(latitude=26.0)
                )
                session.commit()

        with ThreadPoolExecutor(max_workers=2) as executor:
            locker = executor.submit(hold_collateral_lock)

            assert lock_acquired.wait(timeout=5), (
                "The first transaction did not acquire the row lock."
            )

            updater = executor.submit(update_collateral)

            assert update_started.wait(timeout=5), (
                "The concurrent update did not start."
            )

            blocked_by_lock = False
            deadline = time.monotonic() + 5

            while time.monotonic() < deadline:
                with engine.connect() as connection:
                    waiting = connection.execute(
                        text(
                            """
                            SELECT EXISTS (
                                SELECT 1
                                FROM pg_stat_activity
                                WHERE application_name = :name
                                  AND wait_event_type = 'Lock'
                                  AND state = 'active'
                            )
                            """
                        ),
                        {"name": application_name},
                    ).scalar_one()

                if waiting:
                    blocked_by_lock = True
                    break

                if updater.done():
                    break

                time.sleep(0.05)

            release_lock.set()

            locker.result(timeout=10)
            updater.result(timeout=10)

        assert blocked_by_lock, (
            "The concurrent UPDATE was not observed waiting for "
            "the PostgreSQL row lock."
        )

        with session_factory() as session:
            updated_collateral = session.execute(
                select(Collateral).where(
                    Collateral.id == collateral_id
                )
            ).scalar_one()

            assert float(updated_collateral.latitude) == 26.0

    finally:
        release_lock.set()

        with session_factory() as session:
            session.execute(
                delete(Collateral).where(
                    Collateral.id == collateral_id
                )
            )
            session.execute(
                delete(Organization).where(
                    Organization.id == organization_id
                )
            )
            session.commit()

        engine.dispose()
