"""Race conditions between loans, allocations and collateral (PostgreSQL)."""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from ccr.api.v1.collaterals import archive_collateral
from ccr.models import (
    Collateral,
    Loan,
    LoanCollateral,
    Organization,
    User,
)
from ccr.services.loan_collateral_allocation import (
    LoanAllocationNotFoundError,
    LoanAllocationValidationError,
    create_loan_collateral_allocation,
    update_loan_collateral_allocation,
)
from ccr.services.loan_register import LoanConflictError, update_loan


@pytest.fixture
def pg():
    url = os.environ.get("DATABASE_URL", "")
    if "postgresql" not in url:
        pytest.skip("This test requires PostgreSQL.")
    engine = create_engine(url)
    org_id = uuid.uuid4()
    with Session(engine) as db:
        db.add(Organization(id=org_id, name=f"Race {org_id}"))
        db.flush()
        loan = Loan(
            organization_id=org_id,
            external_ref="L1",
            original_amount=Decimal("1000"),
            outstanding_balance=Decimal("800"),
            currency="AED",
            origination_date=date(2025, 1, 1),
            is_synthetic=True,
        )
        collateral = Collateral(
            organization_id=org_id,
            external_ref="C1",
            property_type="villa",
            is_synthetic=True,
        )
        db.add_all([loan, collateral])
        db.commit()
        ids = {"org": org_id, "loan": loan.id, "collateral": collateral.id}

    yield engine, ids
    # Audit rows are append-only by design, so the test bank is left behind.
    engine.dispose()


def allocate(db, ids, amount):
    return create_loan_collateral_allocation(
        db,
        organization_id=ids["org"],
        loan_id=ids["loan"],
        collateral_id=ids["collateral"],
        allocated_exposure_amount=Decimal(amount),
        actor_user_id=None,
    )


def wait_until_blocked(engine):
    """Return once some backend is waiting for a lock."""
    with engine.connect() as connection:
        for _ in range(200):
            waiting = connection.execute(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() "
                    "AND wait_event_type = 'Lock'"
                )
            ).scalar_one()
            connection.rollback()
            if waiting:
                return
            connection.execute(text("SELECT pg_sleep(0.02)"))
    raise AssertionError("The competing transaction never waited for a lock.")


def test_allocation_uses_balance_current_at_lock_time(pg):
    """A loan read before the lock must not supply an outdated balance."""
    engine, ids = pg
    with Session(engine) as db:
        allocation_id = allocate(db, ids, "100").id

    with Session(engine) as request_session, Session(engine) as other:
        # Keep a reference: SQLAlchemy forgets objects nobody holds.
        loaded = request_session.get(Loan, ids["loan"])
        assert loaded.outstanding_balance == Decimal("800")

        update_loan(
            other,
            organization_id=ids["org"],
            loan_id=ids["loan"],
            changes={"outstanding_balance": Decimal("200")},
            actor_user_id=None,
            can_change_ended_loan=False,
        )

        with pytest.raises(LoanAllocationValidationError):
            update_loan_collateral_allocation(
                request_session,
                organization_id=ids["org"],
                allocation_id=allocation_id,
                allocated_exposure_amount=Decimal("700"),
                actor_user_id=None,
            )


def test_collateral_cannot_be_allocated_while_being_archived(pg):
    engine, ids = pg

    def compete():
        with Session(engine) as db:
            return allocate(db, ids, "100")

    with Session(engine) as archiver, ThreadPoolExecutor(1) as pool:
        collateral = archiver.scalars(
            select(Collateral)
            .where(Collateral.id == ids["collateral"])
            .with_for_update()
        ).one()
        collateral.is_archived = True
        archiver.flush()

        future = pool.submit(compete)
        wait_until_blocked(engine)
        archiver.commit()

        with pytest.raises(LoanAllocationNotFoundError):
            future.result(timeout=10)


def test_collateral_cannot_be_archived_while_being_allocated(pg):
    engine, ids = pg
    with Session(engine, expire_on_commit=False) as db:
        user = User(
            organization_id=ids["org"],
            email=f"{uuid.uuid4().hex}@example.com",
            full_name="Admin",
            role="admin",
        )
        db.add(user)
        db.commit()

    def compete():
        with Session(engine) as db:
            return archive_collateral(
                collateral_id=ids["collateral"],
                org=db.get(Organization, ids["org"]),
                db=db,
                user=user,
            )

    with Session(engine) as allocator, ThreadPoolExecutor(1) as pool:
        allocator.scalars(
            select(Collateral)
            .where(Collateral.id == ids["collateral"])
            .with_for_update()
        ).one()
        allocator.add(
            LoanCollateral(
                organization_id=ids["org"],
                loan_id=ids["loan"],
                collateral_id=ids["collateral"],
                allocated_exposure_amount=Decimal("100"),
            )
        )
        allocator.flush()

        future = pool.submit(compete)
        wait_until_blocked(engine)
        allocator.commit()

        with pytest.raises(HTTPException) as error:
            future.result(timeout=10)
        assert error.value.status_code == 409


def test_balance_cut_waits_for_a_concurrent_allocation(pg):
    engine, ids = pg

    def compete():
        with Session(engine) as db:
            return update_loan(
                db,
                organization_id=ids["org"],
                loan_id=ids["loan"],
                changes={"outstanding_balance": Decimal("50")},
                actor_user_id=None,
                can_change_ended_loan=False,
            )

    with Session(engine) as allocator, ThreadPoolExecutor(1) as pool:
        allocator.scalars(
            select(Loan).where(Loan.id == ids["loan"]).with_for_update()
        ).one()
        allocator.add(
            LoanCollateral(
                organization_id=ids["org"],
                loan_id=ids["loan"],
                collateral_id=ids["collateral"],
                allocated_exposure_amount=Decimal("100"),
            )
        )
        allocator.flush()

        future = pool.submit(compete)
        wait_until_blocked(engine)
        allocator.commit()

        with pytest.raises(LoanConflictError):
            future.result(timeout=10)
