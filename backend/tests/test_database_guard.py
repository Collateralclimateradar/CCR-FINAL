"""The tests delete everything in their database. Never in a real one."""

import pytest

from tests import support


@pytest.mark.parametrize("url", [
    "postgresql+psycopg://u:secret@db.example.com:5432/ccr_e2e",
    "postgresql+psycopg://u:secret@localhost:5432/ccr",
    "postgresql+psycopg://u:secret@localhost:5432/",
    "postgresql+psycopg://u:secret@localhost:5432/ccr_e2e?host=db.example.com",
])
def test_a_real_database_is_refused(url):
    with pytest.raises(RuntimeError) as caught:
        support.require_test_database(url)
    assert "secret" not in str(caught.value)


@pytest.mark.parametrize("url", [
    "sqlite://",
    "postgresql+psycopg://u:p@localhost:5432/ci_db",
    "postgresql+psycopg://u:p@127.0.0.1:5432/ccr_e2e",
])
def test_a_test_database_is_accepted(url):
    support.require_test_database(url)
