"""Two people who work at the same time as a loan import (PostgreSQL)."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ccr.api.v1.collaterals import archive_collateral
from ccr.models import Collateral, Loan, LoanCollateral, Organization, User
from ccr.services.loan_import import read_loan_file, save_loans
from ccr.services.loan_register import LoanConflictError
from tests.test_loan_integrity_postgres import pg  # noqa: F401

HEADER = (
    "loan reference,original amount,outstanding balance,currency,"
    "origination date,collateral reference\n"
)


@pytest.fixture
def actor(pg):  # noqa: F811
    engine, ids = pg
    with Session(engine, expire_on_commit=False) as db:
        user = User(
            organization_id=ids["org"], email=f"{ids['org']}@example.com",
            full_name="Race", role="admin", password_hash="x",
        )
        db.add(user)
        db.commit()
    return user


def save(engine, ids, actor, rows):
    file = read_loan_file("loans.csv", (HEADER + "\n".join(rows)).encode())
    with Session(engine) as db:
        try:
            return len(save_loans(
                db, organization_id=ids["org"], file=file, is_synthetic=True,
                actor_user_id=actor.id,
            ).loans)
        except LoanConflictError:
            return 0


@pytest.mark.parametrize("secured_by", ["", "C1"])
def test_the_same_file_twice_at_once_is_saved_once(pg, actor, secured_by):  # noqa: F811
    engine, ids = pg
    rows = [f"N-{n},100,50,AED,2024-01-01,{secured_by}" for n in range(300)]
    with ThreadPoolExecutor(4) as pool:
        counts = list(pool.map(
            lambda order: save(engine, ids, actor, rows[::order]), [1, -1, 1, -1]
        ))
    assert sorted(counts) == [0, 0, 0, 300]
    with Session(engine) as db:
        mine = Loan.organization_id == ids["org"]
        assert db.scalar(select(func.count()).where(mine)) == 301


def test_a_property_is_never_archived_while_it_gets_a_loan(pg, actor):  # noqa: F811
    engine, ids = pg
    for attempt in range(15):
        with Session(engine) as db:
            item = Collateral(
                organization_id=ids["org"], external_ref=f"R-{attempt}",
                property_type="villa", is_synthetic=True,
            )
            db.add(item)
            db.commit()
            item_id = item.id

        def archive():
            with Session(engine) as db:
                try:
                    archive_collateral(
                        item_id, org=db.get(Organization, ids["org"]), db=db,
                        user=db.get(User, actor.id),
                    )
                except HTTPException as exc:
                    assert exc.status_code == 409

        with ThreadPoolExecutor(2) as pool:
            jobs = [
                pool.submit(archive),
                pool.submit(save, engine, ids, actor, [
                    f"A-{attempt},100,50,AED,2024-01-01,R-{attempt}"
                ]),
            ]
            [job.result() for job in jobs]
        with Session(engine) as db:
            linked = db.scalar(select(func.count()).where(
                LoanCollateral.collateral_id == item_id
            ))
            archived = db.get(Collateral, item_id).is_archived
            assert bool(linked) != archived
