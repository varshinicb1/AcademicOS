"""A column that is already there must not stop the store coming up on Postgres.

CI's Postgres run failed with `column "profile_json" of relation "pending_enrollments" already exists`
because only SQLite's "duplicate column" wording was tolerated."""
import sqlite3

import pytest

from academicos.operations.store import OperationsStore


class _Conn:
    def __init__(self, message):
        self.message = message

    def executescript(self, _sql):
        return None

    def execute(self, sql, *a):
        if sql.startswith("ALTER TABLE"):
            raise sqlite3.OperationalError(self.message)


def _bring_up(message):
    store = OperationsStore.__new__(OperationsStore)
    import threading
    store._conn_lock = threading.RLock()
    store.conn = _Conn(message)
    store._bring_up_to_date()


@pytest.mark.parametrize("message", [
    "duplicate column name: profile_json",
    'column "profile_json" of relation "pending_enrollments" already exists',
])
def test_an_existing_column_is_left_alone(message):
    _bring_up(message)


def test_any_other_error_still_stops_the_store():
    with pytest.raises(sqlite3.OperationalError):
        _bring_up("disk I/O error")
