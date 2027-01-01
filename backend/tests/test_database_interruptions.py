"""A database that is away for a moment is reported as busy, not as an error."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from ccr.db.session import get_db
from ccr.main import app


def answer_with(api_env, override):
    bank = api_env.bank()
    headers = api_env.headers(bank)
    app.dependency_overrides[get_db] = override
    return api_env.client.get(
        f"/api/v1/organizations/{bank}/loans", headers=headers
    )


class ServerError(Exception):
    def __init__(self, sqlstate):
        super().__init__("secret-detail-123")
        self.sqlstate = sqlstate


def failing(sqlstate, *, invalidated=False):
    def override():
        raise OperationalError(
            "SELECT 1", {}, ServerError(sqlstate), connection_invalidated=invalidated
        )
        yield
    return override


def test_a_database_that_cannot_be_reached_is_reported_as_busy(api_env):
    # Nothing listens on port 1.
    engine = create_engine("postgresql+psycopg://u:p@127.0.0.1:1/none")

    def override():
        with Session(engine) as session:
            yield session

    answer = answer_with(api_env, override)
    assert answer.status_code == 503
    assert answer.headers["Retry-After"] == "5"
    assert answer.json()["detail"] == "The server is busy. Try again in a few seconds."


@pytest.mark.parametrize("sqlstate,invalidated", [
    ("57P01", False),  # stopped by an administrator
    ("57P03", False),  # still starting
    ("53300", False),  # too many connections
    ("08006", False),  # the connection broke
    (None, True),
])
def test_a_lost_connection_is_reported_as_busy(api_env, sqlstate, invalidated):
    answer = answer_with(api_env, failing(sqlstate, invalidated=invalidated))
    assert answer.status_code == 503
    assert "secret-detail" not in answer.text


def test_other_database_errors_stay_errors(api_env):
    answer = answer_with(api_env, failing("53100"))  # the disk is full
    assert answer.status_code == 500
    assert "secret-detail" not in answer.text
