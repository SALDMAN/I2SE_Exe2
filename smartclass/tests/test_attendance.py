import random
from datetime import datetime

import pytest

from app.attendance import AttendanceService
from app.courses import CourseService

# Tuesday 2026-11-10 is weekday 1. Classroom point 32.0, 35.0, radius 50 m.
POINT = (32.0, 35.0, 50)


@pytest.fixture
def world(db, clock, hub, rng):
    courses = CourseService(db, clock)
    att = AttendanceService(db, clock, hub, rng)
    cid = courses.create_course("OOP", m=4, n=3, window_seconds=60)
    courses.add_lecture(cid, 1, "09:00", "10:00", *POINT)
    courses.import_students(cid, "1,Ann\n2,Bob\n3,Cy\n")
    students = {}
    for num in ("1", "2", "3"):
        _, tok, login = courses.register_device(num)
        students[num] = db.one("SELECT * FROM student WHERE student_number=?", (num,))
    return type("W", (), dict(db=db, clock=clock, att=att, courses=courses, cid=cid, st=students, hub=hub))


def open_session(w):
    sids = w.att.open_due_sessions(w.clock.now())
    assert len(sids) == 1
    return sids[0]


def run_checks(w, sid, who_answers):
    """Step the clock through every spot check; who_answers(check_index) -> list of student numbers that tap."""
    checks = w.db.all("SELECT * FROM spot_check WHERE session_id=? ORDER BY opens_at", (sid,))
    from app.clock import from_str
    for i, sc in enumerate(checks):
        w.clock.set(from_str(sc["opens_at"]))
        w.att.update_spot_checks(w.clock.now())
        for num in who_answers(i):
            assert w.att.answer_by_tap(w.st[num], sc["id"])["result"] == "recorded"
    from app.clock import from_str as fs
    w.clock.set(fs(w.db.one('SELECT "end" e FROM session WHERE id=?', (sid,))["e"]))
    w.att.update_spot_checks(w.clock.now())
    w.att.close_due_sessions(w.clock.now())


def test_session_opens_once_from_timetable(world):
    assert world.att.open_due_sessions(world.clock.now()) != []
    assert world.att.open_due_sessions(world.clock.now()) == []        # no second session the same day


def test_session_does_not_open_outside_slot(world, clock):
    clock.set(datetime(2026, 11, 10, 10, 0, 0))                        # end is exclusive
    assert world.att.open_due_sessions(clock.now()) == []
    clock.set(datetime(2026, 11, 11, 9, 30, 0))                        # wrong weekday
    assert world.att.open_due_sessions(clock.now()) == []


def test_four_hidden_checks_do_not_overlap_and_fit(world):
    sid = open_session(world)
    rows = world.db.all("SELECT * FROM spot_check WHERE session_id=? ORDER BY opens_at", (sid,))
    assert len(rows) == 4
    for a, b in zip(rows, rows[1:]):
        assert a["closes_at"] <= b["opens_at"]
    assert rows[0]["opens_at"] >= "2026-11-10T09:00:00" and rows[-1]["closes_at"] <= "2026-11-10T10:00:00"


def test_random_draw_is_different_between_seeds(db, clock, hub):
    a = AttendanceService(db, clock, hub, random.Random(1))
    b = AttendanceService(db, clock, hub, random.Random(2))
    c = {"m": 4, "window_seconds": 60}
    from datetime import timedelta
    s, e = clock.now(), clock.now() + timedelta(hours=1)
    assert a._draw_checks(c, s, e) != b._draw_checks(c, s, e)


def test_short_session_gets_fewer_shorter_checks_never_zero(world):
    sid = world.att.start_now(world.cid, minutes=2)                   # 120 s cannot hold 4 x 60 s
    rows = world.db.all("SELECT * FROM spot_check WHERE session_id=?", (sid,))
    assert 1 <= len(rows) < 4


def test_check_times_not_visible_before_open(world):
    sid = open_session(world)
    assert world.att.student_checks(world.st["1"]) == []               # nothing open yet
    assert not [e for e in world.hub.published if e[1] == "spot_check_open"]


def test_status_boundaries_n_minus_1_n_n_plus_1(world):
    sid = open_session(world)
    # Ann answers 2 (N-1), Bob 3 (N), Cy 4 (N+1)
    answers = {0: ["1", "2", "3"], 1: ["1", "2", "3"], 2: ["2", "3"], 3: ["3"]}
    run_checks(world, sid, lambda i: answers[i])
    t = {r["student_number"]: r for r in world.att.session_table(sid)["rows"]}
    assert t["1"]["status"] == "Partial" and t["1"]["answered"] == 2
    assert t["2"]["status"] == "Present" and t["2"]["answered"] == 3
    assert t["3"]["status"] == "Present" and t["3"]["answered"] == 4


def test_absent_when_zero(world):
    sid = open_session(world)
    run_checks(world, sid, lambda i: ["1"])
    t = {r["student_number"]: r["status"] for r in world.att.session_table(sid)["rows"]}
    assert t == {"1": "Present", "2": "Absent", "3": "Absent"}


def test_second_answer_same_check_rejected(world):
    open_session(world)
    sid = 1
    sc = world.db.one("SELECT * FROM spot_check WHERE session_id=1 ORDER BY opens_at")
    from app.clock import from_str
    world.clock.set(from_str(sc["opens_at"]))
    assert world.att.answer_by_tap(world.st["1"], sc["id"])["result"] == "recorded"
    assert world.att.answer_by_tap(world.st["1"], sc["id"])["result"] == "already_answered"
    # a location answer after a tap is also a duplicate
    assert world.att.answer_by_location(world.st["1"], sc["id"], *POINT[:2])["result"] == "already_answered"


def test_window_boundaries(world):
    sid = open_session(world)
    sc = world.db.one("SELECT * FROM spot_check WHERE session_id=? ORDER BY opens_at", (sid,))
    from datetime import timedelta
    from app.clock import from_str
    opens, closes = from_str(sc["opens_at"]), from_str(sc["closes_at"])
    world.clock.set(opens - timedelta(seconds=1))
    assert world.att.answer_by_tap(world.st["1"], sc["id"])["reason"] == "window_closed"
    world.clock.set(closes)                                              # closes_at is exclusive
    assert world.att.answer_by_tap(world.st["1"], sc["id"])["reason"] == "window_closed"
    world.clock.set(closes - timedelta(seconds=1))
    assert world.att.answer_by_tap(world.st["1"], sc["id"])["result"] == "recorded"


def test_not_enrolled_and_no_token_rejected(world, db):
    open_session(world)
    sc = db.one("SELECT * FROM spot_check ORDER BY opens_at")
    from app.clock import from_str
    world.clock.set(from_str(sc["opens_at"]))
    db.execute("INSERT INTO student(student_number, name, device_token) VALUES ('9','Eve','tokE')")
    eve = db.one("SELECT * FROM student WHERE student_number='9'")
    assert world.att.answer_by_tap(eve, sc["id"])["reason"] == "not_enrolled"
    world.courses.import_students(world.cid, "10,Zed")
    zed = db.one("SELECT * FROM student WHERE student_number='10'")
    assert world.att.answer_by_tap(zed, sc["id"])["reason"] == "no_device_token"


def test_location_inside_outside_and_missing(world):
    sid = open_session(world)
    sc = world.db.one("SELECT * FROM spot_check WHERE session_id=? ORDER BY opens_at", (sid,))
    from app.clock import from_str
    world.clock.set(from_str(sc["opens_at"]))
    far = world.att.answer_by_location(world.st["1"], sc["id"], 32.01, 35.0)
    assert far == {"result": "outside", "reason": "not_inside_radius"}
    bad = world.att.answer_by_location(world.st["1"], sc["id"], float("nan"), 35.0)
    assert bad["result"] == "outside" and bad["reason"] == "no_location"
    near = world.att.answer_by_location(world.st["1"], sc["id"], 32.0001, 35.0)
    assert near == {"result": "recorded", "method": "location"}
    r = world.db.one("SELECT * FROM response WHERE student_id=?", (world.st["1"]["id"],))
    assert r["method"] == "location" and 0 < r["distance_m"] < 50
    # after an outside answer the tap button still works (FR-4.8)
    assert world.att.answer_by_tap(world.st["2"], sc["id"])["result"] == "recorded"


def test_no_raw_coordinates_stored(db):
    cols = [r["name"] for r in db.all("PRAGMA table_info(response)")]
    assert "lat" not in cols and "lng" not in cols and "distance_m" in cols


def test_flagged_when_one_token_answers_for_two_students(world, db):
    sid = open_session(world)
    sc = db.one("SELECT * FROM spot_check WHERE session_id=? ORDER BY opens_at", (sid,))
    from app.clock import from_str
    world.clock.set(from_str(sc["opens_at"]))
    # the same token on two answers, for two students
    db.execute("INSERT INTO response(spot_check_id, student_id, device_token, timestamp, method) VALUES (?,?,?,?,?)",
               (sc["id"], world.st["1"]["id"], "SHARED", "t", "tap"))
    db.execute("INSERT INTO response(spot_check_id, student_id, device_token, timestamp, method) VALUES (?,?,?,?,?)",
               (sc["id"], world.st["2"]["id"], "SHARED", "t", "tap"))
    world.att.compute_statuses(sid)
    t = {r["student_number"]: r["computed_status"] for r in world.att.session_table(sid)["rows"]}
    assert t["1"] == t["2"] == "Flagged" and t["3"] == "Absent"


def test_flagged_when_one_student_uses_two_tokens(world, db):
    sid = open_session(world)
    scs = db.all("SELECT * FROM spot_check WHERE session_id=? ORDER BY opens_at", (sid,))
    for sc, tok in zip(scs[:2], ("A", "B")):
        db.execute("INSERT INTO response(spot_check_id, student_id, device_token, timestamp, method) VALUES (?,?,?,?,?)",
                   (sc["id"], world.st["1"]["id"], tok, "t", "tap"))
    world.att.compute_statuses(sid)
    assert world.att.session_table(sid)["rows"][0]["computed_status"] == "Flagged"


def test_override_keeps_computed_and_requires_reason(world):
    sid = open_session(world)
    run_checks(world, sid, lambda i: [])
    with pytest.raises(ValueError):
        world.att.override_status(sid, world.st["1"]["id"], "Present", "  ")
    with pytest.raises(ValueError):
        world.att.override_status(sid, world.st["1"]["id"], "Maybe", "x")
    world.att.override_status(sid, world.st["1"]["id"], "Present", "phone battery died")
    row = world.att.session_table(sid)["rows"][0]
    assert row["status"] == "Present" and row["computed_status"] == "Absent"
    assert row["override_note"] == "phone battery died"


def test_cancelled_session_creates_no_records(world):
    sid = open_session(world)
    world.att.cancel_session(sid)
    world.att.close_due_sessions(world.clock.now())
    assert world.db.one("SELECT COUNT(*) c FROM attendance_record")["c"] == 0
    with pytest.raises(ValueError):
        world.att.cancel_session(sid)


def test_restart_continues(world, db, clock, hub, rng):
    """A new AttendanceService on the same database picks up mid-lecture (NFR: restart safe)."""
    sid = open_session(world)
    again = AttendanceService(db, clock, hub, rng)
    assert again.open_due_sessions(clock.now()) == []                  # does not open a second one
    sc = db.one("SELECT * FROM spot_check WHERE session_id=? ORDER BY opens_at", (sid,))
    from app.clock import from_str
    clock.set(from_str(sc["opens_at"]))
    again.update_spot_checks(clock.now())
    assert again.student_checks(world.st["1"])[0]["id"] == sc["id"]


def test_spot_check_event_carries_no_future_times(world):
    sid = open_session(world)
    sc = world.db.one("SELECT * FROM spot_check WHERE session_id=? ORDER BY opens_at", (sid,))
    from app.clock import from_str
    world.clock.set(from_str(sc["opens_at"]))
    world.att.update_spot_checks(world.clock.now())
    ev = [e for e in world.hub.published if e[1] == "spot_check_open"][-1]
    assert set(ev[2]) == {"id", "seconds_left"}


def test_csv_export_and_percentages(world):
    sid = open_session(world)
    run_checks(world, sid, lambda i: ["1", "2", "3"])
    assert world.att.course_percentages(world.cid)[world.st["1"]["id"]] == 100
    data = world.att.export_session(sid)
    assert data.startswith(b"\xef\xbb\xbf")                            # utf-8-sig for Excel
    assert b"student_number" in data
    assert b"Ann" in world.att.export_course(world.cid)
