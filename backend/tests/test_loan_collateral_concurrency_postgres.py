
"""PostgreSQL concurrency test for loan-collateral allocations."""

import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from threading import Event

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.orm import sessionmaker

from ccr.models import (
    Collateral,
    Loan,
    LoanCollateral,
    Organization,
)
from ccr.services.loan_collateral_allocation import (
    LoanAllocationValidationError,
    create_loan_collateral_allocation,
)


def test_concurrent_allocations_cannot_exceed_loan_balance():
    """Concurrent allocations must serialize on the PostgreSQL loan lock."""

    database_url = os.environ.get("DATABASE_URL")

    if not database_url:
        pytest.skip("DATABASE_URL is not configured.")

    from sqlalchemy import create_engine

    engine = create_engine(database_url)

    if engine.dialect.name != "postgresql":
        engine.dispose()
        pytest.skip("This test requires PostgreSQL.")

    session_factory = sessionmaker(
        bind=engine,
        expire_on_commit=False,
    )

    organization_id = uuid.uuid4()
    loan_id = uuid.uuid4()
    collateral_ids = [uuid.uuid4(), uuid.uuid4()]

    lock_acquired = Event()
    release_lock = Event()
    workers_started = [Event(), Event()]

    application_names = [
        f"ccr-allocation-{uuid.uuid4().hex[:12]}",
        f"ccr-allocation-{uuid.uuid4().hex[:12]}",
    ]

    try:
        with session_factory() as session:
            organization = Organization(
                id=organization_id,
                name=f"Allocation Concurrency {uuid.uuid4().hex[:8]}",
                is_active=True,
            )
            session.add(organization)
            session.flush()

            loan = Loan(
                id=loan_id,
                organization_id=organization_id,
                external_ref=f"LOAN-{uuid.uuid4().hex[:12]}",
                borrower_reference="BORROWER-CONCURRENCY",
                original_amount=Decimal("1000000.00"),
                outstanding_balance=Decimal("800000.00"),
                currency="AED",
                origination_date=date(2025, 1, 1),
                maturity_date=date(2030, 1, 1),
                status="active",
                is_synthetic=True,
            )

            collaterals = [
                Collateral(
                    id=collateral_id,
                    organization_id=organization_id,
                    external_ref=f"COL-{uuid.uuid4().hex[:12]}",
                    property_type="residential",
                    country_code="AE",
                    region="Dubai",
                    city="Dubai",
                    is_synthetic=True,
                )
                for collateral_id in collateral_ids
            ]

            session.add(loan)
            session.add_all(collaterals)
            session.commit()

        def hold_loan_lock():
            with session_factory() as session:
                session.execute(
                    select(Loan)
                    .where(
                        Loan.id == loan_id,
                        Loan.organization_id == organization_id,
                    )
                    .with_for_update()
                ).scalar_one()

                lock_acquired.set()

                if not release_lock.wait(timeout=20):
                    raise TimeoutError(
                        "Timed out waiting to release the loan lock."
                    )

                session.commit()

        def attempt_allocation(index):
            with session_factory() as session:
                session.execute(
                    text(
                        "SELECT set_config("
                        "'application_name', :name, false)"
                    ),
                    {"name": application_names[index]},
                )

                workers_started[index].set()

                try:
                    create_loan_collateral_allocation(
                        session,
                        organization_id=organization_id,
                        loan_id=loan_id,
                        collateral_id=collateral_ids[index],
                        allocated_exposure_amount=Decimal("500000.00"),
                        actor_user_id=None,
                    )
                    return "success"

                except LoanAllocationValidationError:
                    return "rejected"

        with ThreadPoolExecutor(max_workers=3) as executor:
            locker = executor.submit(hold_loan_lock)

            assert lock_acquired.wait(timeout=5), (
                "The test could not acquire the initial loan lock."
            )

            first = executor.submit(attempt_allocation, 0)
            second = executor.submit(attempt_allocation, 1)

            assert workers_started[0].wait(timeout=5)
            assert workers_started[1].wait(timeout=5)

            waiting_workers = set()
            deadline = time.monotonic() + 10

            while time.monotonic() < deadline:
                with engine.connect() as connection:
                    waiting = connection.execute(
                        text(
                            """
                            SELECT application_name
                            FROM pg_stat_activity
                            WHERE application_name IN (:first, :second)
                              AND wait_event_type = 'Lock'
                              AND state = 'active'
                            """
                        ),
                        {
                            "first": application_names[0],
                            "second": application_names[1],
                        },
                    ).scalars().all()

                waiting_workers.update(waiting)

                if len(waiting_workers) == 2:
                    break

                if first.done() or second.done():
                    break

                time.sleep(0.05)

            release_lock.set()

            locker.result(timeout=10)
            results = [
                first.result(timeout=15),
                second.result(timeout=15),
            ]

        assert len(waiting_workers) == 2, (
            "Both allocation requests were not observed waiting "
            "for the same PostgreSQL loan lock."
        )

        assert results.count("success") == 1, results
        assert results.count("rejected") == 1, results

        with session_factory() as session:
            allocations = session.execute(
                select(LoanCollateral).where(
                    LoanCollateral.organization_id == organization_id,
                    LoanCollateral.loan_id == loan_id,
                )
            ).scalars().all()

            total_allocated = sum(
                (
                    allocation.allocated_exposure_amount
                    for allocation in allocations
                ),
                Decimal("0.00"),
            )

            assert len(allocations) == 1
            assert total_allocated == Decimal("500000.00")
            assert total_allocated <= Decimal("800000.00")

    finally:
        release_lock.set()

        with session_factory() as session:
            session.execute(
                delete(LoanCollateral).where(
                    LoanCollateral.organization_id == organization_id,
                    LoanCollateral.loan_id == loan_id,
                )
            )
            session.execute(
                delete(Loan).where(Loan.id == loan_id)
            )
            session.execute(
                delete(Collateral).where(
                    Collateral.organization_id == organization_id,
                    Collateral.id.in_(collateral_ids),
                )
            )
            session.execute(
                delete(Organization).where(
                    Organization.id == organization_id
                )
            )
            session.commit()

        engine.dispose()
