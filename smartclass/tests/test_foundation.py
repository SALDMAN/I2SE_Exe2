import sqlite3
from pathlib import Path

import pytest

from app.db import Database, IntegrityError
from app.location import LocationChecker

SCHEMA = (Path(__file__).parent.parent / "app" / "schema.sql").read_text(encoding="utf-8")
OLD_SOUND_SCHEMA = (Path(__file__).parent / "old_schema.sql").read_text(encoding="utf-8")   # sound-check design

# Our previous spot-check design: response without device_token/timestamp (answered_at instead),
# attendance_record without answered/total, and a device_conflict table.
OLD_SPOT_CHECK_SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE student (id INTEGER PRIMARY KEY, student_number TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
    device_token TEXT UNIQUE, login_id TEXT, registered_at TEXT);
CREATE TABLE course (id INTEGER PRIMARY KEY, name TEXT NOT NULL, m INTEGER NOT NULL DEFAULT 4,
    n INTEGER NOT NULL DEFAULT 3, window_seconds INTEGER NOT NULL DEFAULT 60);
CREATE TABLE timetable_slot (id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES course(id),
    weekday INTEGER NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL, lat REAL, lng REAL, radius_m REAL);
CREATE TABLE enrollment (course_id INTEGER NOT NULL REFERENCES course(id),
    student_id INTEGER NOT NULL REFERENCES student(id), PRIMARY KEY (course_id, student_id));
CREATE TABLE session (id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES course(id),
    slot_id INTEGER REFERENCES timetable_slot(id), day TEXT NOT NULL, start TEXT NOT NULL, "end" TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open', lat REAL, lng REAL, radius_m REAL);
CREATE TABLE spot_check (id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL REFERENCES session(id),
    opens_at TEXT NOT NULL, closes_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'scheduled');
CREATE TABLE response (spot_check_id INTEGER NOT NULL REFERENCES spot_check(id),
    student_id INTEGER NOT NULL REFERENCES student(id), answered_at TEXT NOT NULL, method TEXT NOT NULL,
    distance_m REAL, PRIMARY KEY (spot_check_id, student_id));
CREATE TABLE device_conflict (id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES student(id),
    at TEXT NOT NULL);
CREATE TABLE attendance_record (session_id INTEGER NOT NULL REFERENCES session(id),
    student_id INTEGER NOT NULL REFERENCES student(id), status TEXT NOT NULL, override_status TEXT,
    override_note TEXT, PRIMARY KEY (session_id, student_id));
CREATE TABLE comment (id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL REFERENCES course(id),
    session_id INTEGER REFERENCES session(id), student_id INTEGER NOT NULL REFERENCES student(id),
    text TEXT NOT NULL, created_at TEXT NOT NULL, popped_up INTEGER NOT NULL DEFAULT 0);
"""


# ---- v2 tests ------------------------------------------------------------------------------------
def test_response_unique_per_check_and_student(db):
    db.execute("INSERT INTO student(id, student_number, name) VALUES (1,'s1','A')")
    db.execute("INSERT INTO course(id, name) VALUES (1,'C')")
    db.execute("INSERT INTO session(id, course_id, day, start, \"end\") VALUES (1,1,'d','a','b')")
    db.execute("INSERT INTO spot_check(id, session_id, opens_at, closes_at) VALUES (1,1,'a','b')")
    db.execute("INSERT INTO response(spot_check_id, student_id, device_token, timestamp, method) VALUES (1,1,'t','x','tap')")
    with pytest.raises(IntegrityError):
        db.execute("INSERT INTO response(spot_check_id, student_id, device_token, timestamp, method) VALUES (1,1,'t','y','tap')")


def test_device_token_unique(db):
    db.execute("INSERT INTO student(student_number, name, device_token) VALUES ('s1','A','tok')")
    with pytest.raises(IntegrityError):
        db.execute("INSERT INTO student(student_number, name, device_token) VALUES ('s2','B','tok')")


def test_transaction_rolls_back(db):
    with pytest.raises(RuntimeError):
        with db.transaction():
            db.execute("INSERT INTO course(name) VALUES ('X')")
            raise RuntimeError
    assert db.one("SELECT COUNT(*) c FROM course")["c"] == 0


def test_haversine_known_distance():
    d = LocationChecker.distance_m(32.0, 35.0, 32.0, 35.001)
    assert 93 < d < 95          # 0.001 degree of longitude at 32N is about 94.3 m


@pytest.mark.parametrize("lat,lng", [(None, 1), ("x", 1), (float("nan"), 1), (91, 0), (0, 181)])
def test_invalid_coordinates_never_inside(lat, lng):
    point = {"lat": 32.0, "lng": 35.0, "radius_m": 50}
    assert LocationChecker().is_inside(lat, lng, point) == (False, None)


def test_point_without_radius_never_matches():
    assert LocationChecker().is_inside(32.0, 35.0, {"lat": 32.0, "lng": 35.0, "radius_m": None})[0] is False


def test_radius_boundary():
    c = LocationChecker()
    point = {"lat": 32.0, "lng": 35.0, "radius_m": 94.5}
    assert c.is_inside(32.0, 35.001, point)[0] is True
    assert c.is_inside(32.0, 35.0011, point)[0] is False


# ---- our extras: defaults and database migration ------------------------------------------------
def test_course_defaults_and_no_old_columns(db):
    db.execute("INSERT INTO course(name) VALUES ('C')")
    c = db.one("SELECT * FROM course")
    assert (c["m"], c["n"], c["window_seconds"]) == (4, 3, 60)
    cols = {r["name"] for r in db.all("PRAGMA table_info(course)")}
    assert "late_after_minutes" not in cols
    assert c["online_url"] == ""


def _make_file(tmp_path, ddl, seed):
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.executescript(ddl)
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(seed)
    con.commit()
    con.close()
    return path


def _tables(d):
    return {r["name"] for r in d.all("SELECT name FROM sqlite_master WHERE type='table'")}


def _cols(d, table):
    return {r["name"] for r in d.all(f"PRAGMA table_info({table})")}


def _assert_current_shape(d):
    names = _tables(d)
    assert not names & {"check_in", "sound_check", "sound_result", "device_conflict"}
    assert {"spot_check", "response", "attendance_record"} <= names
    assert {"id", "device_token", "timestamp", "method", "distance_m"} <= _cols(d, "response")
    assert "answered_at" not in _cols(d, "response")
    assert {"answered", "total", "status", "override_status", "override_note"} <= _cols(d, "attendance_record")
    assert {"m", "n", "window_seconds"} <= _cols(d, "course")
    for t in ("timetable_slot", "session"):
        assert {"lat", "lng", "radius_m"} <= _cols(d, t)
    assert d.one("PRAGMA foreign_key_check") is None


def _assert_kept(d):
    """Students, courses, enrollments, slots, sessions and comments survive every migration."""
    assert d.one("SELECT name FROM course WHERE id=1")["name"] == "Old"
    assert [r["student_number"] for r in d.all("SELECT student_number FROM student ORDER BY id")] == ["s1", "s2"]
    assert d.one("SELECT COUNT(*) c FROM enrollment")["c"] == 2
    assert d.one("SELECT COUNT(*) c FROM timetable_slot")["c"] == 1
    assert d.one("SELECT COUNT(*) c FROM session")["c"] == 1
    assert d.one("SELECT text FROM comment WHERE id=1")["text"] == "hello"


def _works_after_migration(d):
    """The rebuilt tables take v2 rows, and the foreign keys still point at the kept rows."""
    d.execute("INSERT INTO spot_check(id, session_id, opens_at, closes_at) VALUES (50,1,'a','b')")
    d.execute("INSERT INTO response(spot_check_id, student_id, device_token, timestamp, method) "
              "VALUES (50,1,'tok','t','tap')")
    d.execute("INSERT INTO attendance_record(session_id, student_id, answered, total, status) VALUES (1,2,0,1,'Absent')")
    with pytest.raises(IntegrityError):
        d.execute("INSERT INTO response(spot_check_id, student_id, device_token, timestamp, method) "
                  "VALUES (999,1,'tok','t','tap')")


COMMON_SEED = """
INSERT INTO student(id, student_number, name) VALUES (1,'s1','A'), (2,'s2','B');
INSERT INTO enrollment VALUES (1,1), (1,2);
INSERT INTO comment(id, course_id, session_id, student_id, text, created_at) VALUES (1,1,1,1,'hello','t');
"""


def test_brand_new_file_and_reopen_twice(tmp_path):
    path = tmp_path / "new.db"
    for _ in range(3):
        d = Database(path)
        _assert_current_shape(d)
        d.close()


def test_v2_shape_file_is_kept_as_is(tmp_path):
    seed = """
    INSERT INTO course(id, name) VALUES (1,'Old');
    INSERT INTO timetable_slot(id, course_id, weekday, start_time, end_time) VALUES (1,1,1,'09:00','10:00');
    INSERT INTO session(id, course_id, slot_id, day, start, "end") VALUES (1,1,1,'d','a','b');
    INSERT INTO spot_check(id, session_id, opens_at, closes_at) VALUES (1,1,'a','b');
    """ + COMMON_SEED + """
    INSERT INTO response(spot_check_id, student_id, device_token, timestamp, method) VALUES (1,1,'tok','t','tap');
    INSERT INTO attendance_record(session_id, student_id, answered, total, status) VALUES (1,1,1,1,'Present');
    """
    path = _make_file(tmp_path, SCHEMA, seed)
    for _ in range(3):
        d = Database(path)
        _assert_current_shape(d)
        _assert_kept(d)
        assert d.one("SELECT COUNT(*) c FROM response")["c"] == 1               # v2 data are not touched
        assert d.one("SELECT status FROM attendance_record")["status"] == "Present"
        d.close()


def test_previous_spot_check_shape_is_rebuilt(tmp_path):
    seed = """
    INSERT INTO course(id, name) VALUES (1,'Old');
    INSERT INTO timetable_slot(id, course_id, weekday, start_time, end_time, lat, lng, radius_m)
        VALUES (1,1,1,'09:00','10:00',32.0,35.0,50);
    INSERT INTO session(id, course_id, slot_id, day, start, "end", status) VALUES (1,1,1,'d','a','b','closed');
    INSERT INTO spot_check(id, session_id, opens_at, closes_at, status) VALUES (1,1,'a','b','closed'), (2,1,'a','b','closed');
    """ + COMMON_SEED + """
    INSERT INTO response(spot_check_id, student_id, answered_at, method, distance_m) VALUES (1,1,'t','tap',NULL), (2,2,'t','location',4.5);
    INSERT INTO device_conflict(student_id, at) VALUES (1,'t');
    INSERT INTO attendance_record(session_id, student_id, status) VALUES (1,1,'Present'), (1,2,'Partial');
    """
    path = _make_file(tmp_path, OLD_SPOT_CHECK_SCHEMA, seed)
    d = Database(path)
    _assert_current_shape(d)
    _assert_kept(d)
    # the old attendance results of the test sessions are dropped and rebuilt empty
    for t in ("spot_check", "response", "attendance_record"):
        assert d.one(f"SELECT COUNT(*) c FROM {t}")["c"] == 0
    assert d.one("SELECT lat FROM timetable_slot")["lat"] == 32.0
    _works_after_migration(d)
    d.close()
    for _ in range(2):                                   # reopening the migrated file changes nothing
        d = Database(path)
        _assert_current_shape(d)
        assert d.one("SELECT COUNT(*) c FROM response")["c"] == 1
        assert d.one("SELECT COUNT(*) c FROM attendance_record")["c"] == 1
        d.close()


def test_old_sound_check_shape_is_migrated(tmp_path):
    seed = """
    INSERT INTO course(id, name) VALUES (1,'Old');
    INSERT INTO timetable_slot(id, course_id, weekday, start_time, end_time) VALUES (1,1,1,'09:00','10:00');
    INSERT INTO session(id, course_id, slot_id, day, start, "end") VALUES (1,1,1,'d','a','b');
    """ + COMMON_SEED + """
    INSERT INTO check_in VALUES (1,1,'in_class','x',0);
    INSERT INTO sound_check(id, session_id, started_at, closes_at) VALUES (1,1,'a','b');
    INSERT INTO sound_result(sound_check_id, student_id, score, matched) VALUES (1,1,0.5,1);
    INSERT INTO attendance_record(session_id, student_id, status) VALUES (1,1,'In class');
    INSERT INTO poll(id, session_id, question, created_at) VALUES (1,1,'Q','t');
    INSERT INTO poll_option(id, poll_id, text) VALUES (1,1,'a');
    INSERT INTO poll_vote VALUES (1,1,1);
    INSERT INTO lecture_summary(id, session_id, video_path, created_at) VALUES (1,1,'v.mp4','t');
    INSERT INTO homework_assignment(id, course_id, title) VALUES (1,1,'HW');
    INSERT INTO homework_submission(id, assignment_id, student_id, pdf_path, created_at) VALUES (1,1,1,'h.pdf','t');
    INSERT INTO dataset_document(assignment_id, neutral_id, pdf_path, source) VALUES (1,'doc-1','d.pdf','sample');
    """
    path = _make_file(tmp_path, OLD_SOUND_SCHEMA, seed)
    d = Database(path)
    _assert_current_shape(d)
    _assert_kept(d)
    c = d.one("SELECT * FROM course WHERE id=1")
    assert (c["m"], c["n"], c["window_seconds"]) == (4, 3, 60)
    assert {"late_after_minutes", "online_url"} <= _cols(d, "course")      # old columns stay in the file
    assert d.one("SELECT COUNT(*) c FROM attendance_record")["c"] == 0      # old statuses (In class...) dropped
    for t in ("poll", "poll_option", "poll_vote", "lecture_summary", "homework_assignment",
              "homework_submission", "dataset_document"):
        assert d.one(f"SELECT COUNT(*) c FROM {t}")["c"] == 1, t
    d.execute("INSERT INTO course(name, m, n, window_seconds) VALUES ('New',4,3,60)")
    _works_after_migration(d)
    d.close()
    for _ in range(2):
        d = Database(path)
        _assert_current_shape(d)
        _assert_kept(d)
        assert d.one("SELECT COUNT(*) c FROM attendance_record")["c"] == 1
        d.close()


PREV_SCHEMA = (Path(__file__).parent / "prev_schema.sql").read_text(encoding="utf-8")   # before session_mode


def test_previous_schema_file_gains_online_url_and_session_mode(tmp_path):
    seed = """
    INSERT INTO course(id, name) VALUES (1,'Old');
    INSERT INTO student(id, student_number, name) VALUES (1,'s1','A'), (2,'s2','B');
    INSERT INTO enrollment VALUES (1,1), (1,2);
    INSERT INTO session(id, course_id, day, start, "end", status) VALUES (1,1,'d','a','b','closed');
    INSERT INTO spot_check(id, session_id, opens_at, closes_at, status) VALUES (1,1,'a','b','closed');
    INSERT INTO response(spot_check_id, student_id, device_token, timestamp, method) VALUES (1,1,'tok','t','tap');
    INSERT INTO attendance_record(session_id, student_id, answered, total, status) VALUES (1,1,1,1,'Present');
    """
    path = _make_file(tmp_path, PREV_SCHEMA, seed)
    raw = sqlite3.connect(path)
    assert "online_url" not in {r[1] for r in raw.execute("PRAGMA table_info(course)")}
    raw.close()
    for _ in range(2):                                       # opening twice works
        d = Database(path)
        assert "online_url" in _cols(d, "course")
        assert {"session_id", "student_id", "mode", "chosen_at"} == _cols(d, "session_mode")
        assert d.one("SELECT online_url FROM course WHERE id=1")["online_url"] == ""
        assert d.one("SELECT COUNT(*) c FROM student")["c"] == 2
        assert d.one("SELECT COUNT(*) c FROM enrollment")["c"] == 2
        assert d.one("SELECT COUNT(*) c FROM session")["c"] == 1
        assert d.one("SELECT COUNT(*) c FROM spot_check")["c"] == 1
        assert d.one("SELECT COUNT(*) c FROM response")["c"] == 1
        assert d.one("SELECT status FROM attendance_record")["status"] == "Present"
        d.close()
    d = Database(path)
    d.execute("INSERT INTO session_mode VALUES (1,1,'online','t')")
    with pytest.raises(IntegrityError):
        d.execute("INSERT INTO session_mode VALUES (1,1,'in_class','t')")
    with pytest.raises(IntegrityError):
        d.execute("INSERT INTO session_mode VALUES (9,1,'online','t')")
    d.close()


def test_homework_columns_added_to_old_database(tmp_path):
    seed = """
    INSERT INTO course(id, name) VALUES (1,'Old');
    INSERT INTO student(id, student_number, name) VALUES (1,'s1','A');
    INSERT INTO homework_assignment(id, course_id, title) VALUES (1,1,'HW');
    INSERT INTO homework_submission(id, assignment_id, student_id, pdf_path, add_to_dataset, created_at)
        VALUES (1,1,1,'h.pdf',1,'t');
    INSERT INTO dataset_document(assignment_id, neutral_id, pdf_path, source) VALUES (1,'doc-1','d.pdf','sample');
    """
    path = _make_file(tmp_path, PREV_SCHEMA, seed)
    d = Database(path)
    assert {"questions_path", "deadline"} <= _cols(d, "homework_assignment")
    assert {"similarity_text", "shared"} <= _cols(d, "homework_submission")
    a = d.one("SELECT * FROM homework_assignment WHERE id=1")
    assert a["title"] == "HW" and a["deadline"] is None and a["questions_path"] is None
    s = d.one("SELECT * FROM homework_submission WHERE id=1")
    assert s["pdf_path"] == "h.pdf" and s["add_to_dataset"] == 1 and s["shared"] == 0 and s["similarity_text"] is None
    assert d.one("SELECT COUNT(*) c FROM dataset_document")["c"] == 1
    assert "homework_grade" in _tables(d)
    assert d.one("SELECT COUNT(*) c FROM homework_grade")["c"] == 0
    d.close()
