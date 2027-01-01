"""Reports over a whole portfolio wait for their turn."""

import threading
from contextlib import contextmanager
from decimal import Decimal

import pytest
from sqlalchemy import event
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from ccr.api.v1.collateral_climate_exposure import report_as_json
from ccr.core.security import ServerBusyError
from ccr.db.session import get_db
from ccr.main import app
from ccr.schemas.collateral_climate_exposure import (
    CollateralClimateExposureReportRead,
)
from ccr.services import report_queue
from ccr.services.collateral_climate_exposure import (
    get_collateral_climate_exposure_report,
)


class Connection:
    """Counts how often the connection is given back."""

    commits = 0

    def commit(self):
        self.commits += 1


@contextmanager
def places(monkeypatch, count):
    monkeypatch.setattr(report_queue, "_places", threading.BoundedSemaphore(count))
    yield


def test_only_one_report_is_made_at_a_time():
    running, most, lock = 0, 0, threading.Lock()
    done = []

    def work():
        nonlocal running, most
        db = Connection()
        with report_queue.report_turn(db):
            with lock:
                running += 1
                most = max(most, running)
            threading.Event().wait(0.01)
            with lock:
                running -= 1
        done.append(db.commits)

    threads = [threading.Thread(target=work) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert most == 1
    # Everybody gave the connection back before waiting.
    assert done == [1] * 12


def test_a_failed_report_frees_its_turn():
    for _ in range(30):
        with pytest.raises(ValueError):
            with report_queue.report_turn(Connection()):
                raise ValueError
    with report_queue.report_turn(Connection()):
        pass


def test_waiting_ends_with_a_clear_answer(api_env, monkeypatch):
    bank = api_env.bank()
    headers = api_env.headers(bank)
    base = f"/api/v1/organizations/{bank}"
    monkeypatch.setattr(report_queue, "MAX_WAIT_SECONDS", 0.01)

    with report_queue.report_turn(Connection()):
        for path in (
            "/collateral-climate-exposure", "/daily-brief",
            "/collateral-climate-exposure/concentration",
            "/collateral-climate-exposure/export?format=csv",
        ):
            answer = api_env.client.get(base + path, headers=headers)
            assert answer.status_code == 503, path
            assert answer.headers["Retry-After"] == "5"
        # Small pages do not wait.
        assert api_env.client.get(f"{base}/loans", headers=headers).status_code == 200

    assert api_env.client.get(
        f"{base}/collateral-climate-exposure", headers=headers
    ).status_code == 200


def test_too_many_waiting_reports_are_refused_at_once(monkeypatch):
    with places(monkeypatch, 1):
        with report_queue.report_turn(Connection()):
            with pytest.raises(ServerBusyError):
                with report_queue.report_turn(Connection()):
                    pass


def test_no_free_database_connection_is_reported_as_busy(api_env):
    bank = api_env.bank()
    headers = api_env.headers(bank)

    def no_connection():
        raise PoolTimeoutError("QueuePool limit reached")
        yield

    app.dependency_overrides[get_db] = no_connection
    answer = api_env.client.get(
        f"/api/v1/organizations/{bank}/loans", headers=headers
    )
    assert answer.status_code == 503
    assert answer.headers["Retry-After"] == "5"
    assert "QueuePool" not in answer.text


def test_the_report_has_the_same_text_as_when_it_is_checked_at_once(api_env):
    bank = api_env.bank()
    for name in ("A", 'B "items":[] ضمان', "C"):
        item = api_env.collateral(
            bank, external_ref=name, latitude=Decimal("25.2"),
            longitude=Decimal("55.27"),
        )
        loan = api_env.loan(bank)
        api_env.allocation(bank, loan, item, Decimal("10.50"))

    with next(app.dependency_overrides[get_db]()) as db:
        report = get_collateral_climate_exposure_report(db, organization_id=bank)
    assert len(report.items) == 3
    assert report_as_json(report).decode() == (
        CollateralClimateExposureReportRead.model_validate(report).model_dump_json()
    )


def test_one_collateral_does_not_read_the_whole_portfolio(api_env):
    bank = api_env.bank()
    for _ in range(5):
        api_env.allocation(
            bank, api_env.loan(bank), api_env.collateral(bank), Decimal("1")
        )
    wanted = api_env.collateral(bank)
    rows = []

    def count(connection, cursor, statement, parameters, context, many):
        rows.append(str(parameters).count(str(wanted).replace("-", "")))

    event.listen(api_env.engine, "before_cursor_execute", count)
    with next(app.dependency_overrides[get_db]()) as db:
        report = get_collateral_climate_exposure_report(
            db, organization_id=bank, collateral_id=wanted
        )
    event.remove(api_env.engine, "before_cursor_execute", count)
    assert [item.collateral_id for item in report.items] == [wanted]
    # Collateral, screenings, valuations and allocations name it.
    assert rows.count(1) == 4
