from unittest.mock import Mock

import pytest
from sqlalchemy.exc import OperationalError

from twin_api import init_db


def database_error(code: str) -> OperationalError:
    original = Mock(sqlstate=code)
    return OperationalError(None, None, original)


def test_migration_retries_lock_contention(monkeypatch):
    run = Mock(side_effect=[database_error("55P03"), None])
    pause = Mock()
    monkeypatch.setattr(init_db, "sleep", pause)

    init_db.retry_on_lock(run)

    assert run.call_count == 2
    pause.assert_called_once()


def test_migration_stops_after_bounded_lock_retries(monkeypatch):
    run = Mock(side_effect=database_error("55P03"))
    monkeypatch.setattr(init_db, "sleep", Mock())

    with pytest.raises(OperationalError):
        init_db.retry_on_lock(run)

    assert run.call_count == 6


def test_migration_does_not_retry_other_database_errors(monkeypatch):
    run = Mock(side_effect=database_error("42P01"))
    pause = Mock()
    monkeypatch.setattr(init_db, "sleep", pause)

    with pytest.raises(OperationalError):
        init_db.retry_on_lock(run)

    run.assert_called_once()
    pause.assert_not_called()
