"""One SQLite connection behind a lock. All services use plain SQL through this class."""
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

SCHEMA = Path(__file__).with_name("schema.sql")


class Database:
    def __init__(self, path):
        self._conn = sqlite3.connect(str(path), check_same_thread=False, timeout=10, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._lock = threading.RLock()
        self._conn.executescript(SCHEMA.read_text(encoding="utf-8"))

    def execute(self, sql, params=()):
        with self._lock:
            cur = self._conn.execute(sql, params)
            return cur.lastrowid

    def rowcount(self, sql, params=()):
        with self._lock:
            return self._conn.execute(sql, params).rowcount

    def all(self, sql, params=()):
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def one(self, sql, params=()):
        with self._lock:
            return self._conn.execute(sql, params).fetchone()

    @contextmanager
    def transaction(self):
        """All-or-nothing block. Other threads wait on the lock."""
        with self._lock:
            self._conn.execute("BEGIN")
            try:
                yield self
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    def close(self):
        with self._lock:
            self._conn.close()


IntegrityError = sqlite3.IntegrityError
