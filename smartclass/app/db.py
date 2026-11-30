"""One SQLite connection behind a lock. All services use plain SQL through this class."""
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

SCHEMA = Path(__file__).with_name("schema.sql")
# Tables of earlier designs that no longer exist. Children first: foreign keys are on, and dropping a
# parent that still has child rows fails.
REMOVED_TABLES = ("sound_result", "sound_check", "check_in", "device_conflict")
# Attendance tables that are rebuilt when they have an older shape. Children first again:
# response points to spot_check. attendance_record only points to session and student.
REBUILT_TABLES = ("response", "attendance_record", "spot_check")
# Columns the current attendance tables must have; a table missing any of them has an older shape.
REQUIRED_COLUMNS = {
    "response": ("device_token", "timestamp"),
    "attendance_record": ("answered", "total"),
}
# Columns added after the first release: (table, column, definition). Old files get them via ALTER TABLE.
ADDED_COLUMNS = (
    ("course", "m", "INTEGER NOT NULL DEFAULT 4"),
    ("course", "n", "INTEGER NOT NULL DEFAULT 3"),
    ("course", "window_seconds", "INTEGER NOT NULL DEFAULT 60"),
    ("course", "online_url", "TEXT NOT NULL DEFAULT ''"),
    ("timetable_slot", "lat", "REAL"),
    ("timetable_slot", "lng", "REAL"),
    ("timetable_slot", "radius_m", "REAL"),
    ("session", "lat", "REAL"),
    ("session", "lng", "REAL"),
    ("session", "radius_m", "REAL"),
    ("homework_assignment", "questions_path", "TEXT"),
    ("homework_assignment", "deadline", "TEXT"),
    ("homework_submission", "similarity_text", "TEXT"),
    ("homework_submission", "shared", "INTEGER NOT NULL DEFAULT 0"),
)


class Database:
    def __init__(self, path):
        self._conn = sqlite3.connect(str(path), check_same_thread=False, timeout=10, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._lock = threading.RLock()
        try:
            self._drop_old_tables()
        except BaseException:
            self._conn.close()
            raise
        self._conn.executescript(SCHEMA.read_text(encoding="utf-8"))
        self._upgrade()

    def _columns(self, table):
        return {r["name"] for r in self._conn.execute(f"PRAGMA table_info({table})")}

    def _drop_old_tables(self):
        """Runs before schema.sql. Drops the tables of earlier designs, and the attendance tables when
        they have an older shape, so that schema.sql creates them again in the current shape.

        Data loss here is deliberate and limited: the dropped tables only hold attendance results
        (sound checks, check-ins, device conflicts, spot checks and their answers and statuses) of the
        test sessions run with earlier designs. Students, courses, enrollments, timetable slots,
        sessions, comments, polls, summaries, homework and dataset documents are never dropped."""
        rebuild = any(
            (have := self._columns(table)) and not set(needed) <= have
            for table, needed in REQUIRED_COLUMNS.items())
        drops = list(REMOVED_TABLES) + (list(REBUILT_TABLES) if rebuild else [])
        self._conn.execute("BEGIN")
        try:
            for table in drops:
                self._conn.execute(f"DROP TABLE IF EXISTS {table}")
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise
        self._conn.execute("COMMIT")

    def _upgrade(self):
        """Bring an older database file up to date. Old extra columns are left in place.
        Runs after schema.sql, so any future CREATE INDEX on a new column must come after this."""
        for table, column, definition in ADDED_COLUMNS:
            if column not in self._columns(table):
                self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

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
