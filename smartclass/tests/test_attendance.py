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
            w.att.choose_mode(w.st[num], sid, "in_class")          # no-op after the first time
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
    world.att.choose_mode(world.st["1"], sid, "in_class")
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
    world.att.choose_mode(world.st["1"], sid, "in_class")
    world.clock.set(opens - timedelta(seconds=1))
    assert world.att.answer_by_tap(world.st["1"], sc["id"])["reason"] == "window_closed"
    world.clock.set(closes)                                              # closes_at is exclusive
    assert world.att.answer_by_tap(world.st["1"], sc["id"])["reason"] == "window_closed"
    world.clock.set(closes - timedelta(seconds=1))
    assert world.att.answer_by_tap(world.st["1"], sc["id"])["result"] == "recorded"


def test_not_enrolled_and_no_token_rejected(world, db):
    sid = open_session(world)
    sc = db.one("SELECT * FROM spot_check ORDER BY opens_at")
    from app.clock import from_str
    world.clock.set(from_str(sc["opens_at"]))
    db.execute("INSERT INTO student(student_number, name, device_token) VALUES ('9','Eve','tokE')")
    eve = db.one("SELECT * FROM student WHERE student_number='9'")
    db.execute("INSERT INTO session_mode(session_id, student_id, mode, chosen_at) VALUES (?,?,?,?)",
               (sid, eve["id"], "in_class", "t"))
    assert world.att.answer_by_tap(eve, sc["id"])["reason"] == "not_enrolled"
    world.courses.import_students(world.cid, "10,Zed")
    zed = db.one("SELECT * FROM student WHERE student_number='10'")
    db.execute("INSERT INTO session_mode(session_id, student_id, mode, chosen_at) VALUES (?,?,?,?)",
               (sid, zed["id"], "in_class", "t"))
    assert world.att.answer_by_tap(zed, sc["id"])["reason"] == "no_device_token"


def test_location_inside_outside_and_missing(world):
    sid = open_session(world)
    sc = world.db.one("SELECT * FROM spot_check WHERE session_id=? ORDER BY opens_at", (sid,))
    from app.clock import from_str
    world.clock.set(from_str(sc["opens_at"]))
    world.att.choose_mode(world.st["1"], sid, "in_class")
    world.att.choose_mode(world.st["2"], sid, "in_class")
    far = world.att.answer_by_location(world.st["1"], sc["id"], 32.01, 35.0)
    assert far["result"] == "outside" and far["reason"] == "not_inside_radius"
    assert far["radius_m"] > 0 and far["distance_m"] > far["radius_m"] and isinstance(far["distance_m"], int)
    bad = world.att.answer_by_location(world.st["1"], sc["id"], float("nan"), 35.0)
    assert bad == {"result": "outside", "reason": "no_location"}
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
    again.choose_mode(world.st["1"], sid, "in_class")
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


# ---- online / in class ---------------------------------------------------------------------------
INS_RESP = "INSERT INTO response(spot_check_id, student_id, device_token, timestamp, method) VALUES (?,?,?,?,?)"


def mode_rows(w):
    return w.db.all("SELECT * FROM session_mode")


def open_check(w, sid, i=0):
    from app.clock import from_str
    sc = w.db.all("SELECT * FROM spot_check WHERE session_id=? ORDER BY opens_at", (sid,))[i]
    w.clock.set(from_str(sc["opens_at"]))
    w.att.update_spot_checks(w.clock.now())
    return sc


def test_choose_mode_records_once(world):
    sid = open_session(world)
    r = world.att.choose_mode(world.st["1"], sid, "in_class")
    assert r["result"] == "recorded" and r["mode"] == "in_class"
    for m in ("in_class", "online"):
        assert world.att.choose_mode(world.st["1"], sid, m) == {"result": "rejected", "reason": "already_chosen"}
    assert len(mode_rows(world)) == 1


def test_choose_mode_rejections(world, db):
    sid = open_session(world)
    st = world.st["1"]
    assert world.att.choose_mode(st, sid, "x")["reason"] == "bad_mode"
    assert world.att.choose_mode(st, 999, "online")["reason"] == "unknown_session"
    db.execute("INSERT INTO student(student_number, name, device_token) VALUES ('9','Eve','tokE')")
    eve = db.one("SELECT * FROM student WHERE student_number='9'")
    assert world.att.choose_mode(eve, sid, "online")["reason"] == "not_enrolled"
    world.att.end_session_now(sid)
    assert world.att.choose_mode(st, sid, "online")["reason"] == "session_closed"
    assert mode_rows(world) == []


def test_online_choice_returns_link_only_for_online(world, db):
    db.execute("UPDATE course SET online_url=? WHERE id=?", ("https://x/1 code 7", world.cid))
    sid = open_session(world)
    assert world.att.choose_mode(world.st["1"], sid, "online")["online_url"] == "https://x/1 code 7"
    assert world.att.choose_mode(world.st["2"], sid, "in_class")["online_url"] is None
    db.execute("UPDATE course SET online_url='' WHERE id=?", (world.cid,))
    assert world.att.choose_mode(world.st["3"], sid, "online")["online_url"] == ""
    s3 = world.att.student_sessions(world.st["3"])[0]
    assert s3["mode"] == "online" and s3["online_url"] == "" and s3["course"] == "OOP"
    assert world.att.student_sessions(world.st["2"])[0]["online_url"] is None
    assert world.att.student_sessions(world.st["2"])[0]["answered"] == 0
    world.att.end_session_now(sid)
    assert world.att.student_sessions(world.st["1"]) == []


def test_spot_checks_hidden_until_in_class(world):
    sid = open_session(world)
    open_check(world, sid)
    assert world.att.student_checks(world.st["1"]) == []
    world.att.choose_mode(world.st["2"], sid, "online")
    assert world.att.student_checks(world.st["2"]) == []
    world.att.choose_mode(world.st["1"], sid, "in_class")
    assert len(world.att.student_checks(world.st["1"])) == 1


def test_answers_rejected_without_choice_or_when_online(world):
    sid = open_session(world)
    sc = open_check(world, sid)
    want = {"result": "rejected", "reason": "choose_first"}
    assert world.att.answer_by_tap(world.st["1"], sc["id"]) == want
    assert world.att.answer_by_location(world.st["1"], sc["id"], *POINT[:2]) == want
    world.att.choose_mode(world.st["1"], sid, "online")
    want = {"result": "rejected", "reason": "online_student"}
    assert world.att.answer_by_tap(world.st["1"], sc["id"]) == want
    assert world.att.answer_by_location(world.st["1"], sc["id"], *POINT[:2]) == want
    assert world.att.answer_by_tap(world.st["1"], 9999)["reason"] == "unknown_check"
    assert world.db.one("SELECT COUNT(*) c FROM response")["c"] == 0


def test_status_online_and_order(world, db):
    sid = open_session(world)
    scs = db.all("SELECT * FROM spot_check WHERE session_id=? ORDER BY opens_at", (sid,))
    world.att.choose_mode(world.st["1"], sid, "online")
    world.att.choose_mode(world.st["2"], sid, "in_class")
    world.att.choose_mode(world.st["3"], sid, "in_class")
    db.execute(INS_RESP, (scs[0]["id"], world.st["1"]["id"], "T3", "t", "tap"))   # stray row, same token as Cy
    for sc in scs[:2]:
        db.execute(INS_RESP, (sc["id"], world.st["2"]["id"], "T2", "t", "tap"))
    world.att.end_session_now(sid)
    t = {r["student_number"]: r for r in world.att.session_table(sid)["rows"]}
    rec = db.one("SELECT answered FROM attendance_record WHERE student_id=?", (world.st["1"]["id"],))
    assert t["1"]["status"] == "Online" and rec["answered"] == 0
    assert t["1"]["where"] == "online" and t["2"]["where"] == "in_class"
    assert t["2"]["status"] == "Partial" and t["3"]["status"] == "Absent"
    # Bob answers 3 (Present), Cy answers all 4 (Present)
    db.execute(INS_RESP, (scs[2]["id"], world.st["2"]["id"], "T2", "t", "tap"))
    for sc in scs:
        db.execute(INS_RESP, (sc["id"], world.st["3"]["id"], "T3", "t", "tap"))
    world.att.compute_statuses(sid)
    t = {r["student_number"]: r for r in world.att.session_table(sid)["rows"]}
    assert t["2"]["status"] == "Present" and t["3"]["status"] == "Present"
    # Flagged beats Present for an in-class student; the online student's shared token is ignored
    db.execute(INS_RESP, (scs[3]["id"], world.st["2"]["id"], "T2b", "t", "tap"))
    world.att.compute_statuses(sid)
    t = {r["student_number"]: r for r in world.att.session_table(sid)["rows"]}
    assert t["2"]["status"] == "Flagged" and t["3"]["status"] == "Present" and t["1"]["status"] == "Online"
    world.att.override_status(sid, world.st["1"]["id"], "Absent", "left")
    row = {r["student_number"]: r for r in world.att.session_table(sid)["rows"]}["1"]
    assert row["status"] == "Absent" and row["computed_status"] == "Online"


def test_reset_choice(world):
    sid = open_session(world)
    sc = open_check(world, sid)
    st = world.st["1"]
    world.att.choose_mode(st, sid, "in_class")
    assert world.att.answer_by_tap(st, sc["id"])["result"] == "recorded"
    world.att.reset_choice(sid, st["id"])
    assert world.att.student_sessions(st)[0]["mode"] is None
    assert world.db.one("SELECT COUNT(*) c FROM response")["c"] == 1       # old answer stays
    assert world.att.choose_mode(st, sid, "online")["result"] == "recorded"
    world.att.reset_choice(sid, st["id"])
    assert world.att.choose_mode(st, sid, "in_class")["result"] == "recorded"
    with pytest.raises(ValueError):
        world.att.reset_choice(sid, 999)
    world.att.end_session_now(sid)
    t = {r["student_number"]: r for r in world.att.session_table(sid)["rows"]}
    assert t["1"]["answered"] == 1
    with pytest.raises(ValueError, match="not open"):
        world.att.reset_choice(sid, st["id"])


def test_reset_recomputes_existing_record(world):
    sid = open_session(world)
    st = world.st["1"]
    world.att.choose_mode(st, sid, "online")
    world.att.compute_statuses(sid)                                        # a record row exists now
    assert world.db.one("SELECT status FROM attendance_record WHERE student_id=?", (st["id"],))["status"] == "Online"
    world.att.reset_choice(sid, st["id"])
    assert world.db.one("SELECT status FROM attendance_record WHERE student_id=?", (st["id"],))["status"] == "Absent"


def test_counted_sessions_and_rate(world):
    ann, bob, cy = (world.st[n]["id"] for n in "123")
    # lecture A: only choices, no check opened (ended at once)
    a = world.att.start_now(world.cid, 60)
    world.att.choose_mode(world.st["1"], a, "online")
    world.att.choose_mode(world.st["2"], a, "in_class")
    world.att.end_session_now(a)
    # lecture B: no choices, no check opened
    b = world.att.start_now(world.cid, 60)
    world.att.end_session_now(b)
    # lecture C: cancelled, with a choice
    c = world.att.start_now(world.cid, 60)
    world.att.choose_mode(world.st["1"], c, "online")
    world.att.cancel_session(c)
    assert world.att.counted_sessions(world.cid) == [a]
    # lecture D: a check really opens; Bob answers it, Ann goes online
    d = world.att.start_now(world.cid, 60)
    sc = open_check(world, d)
    world.att.choose_mode(world.st["1"], d, "online")
    world.att.choose_mode(world.st["2"], d, "in_class")
    world.att.answer_by_tap(world.st["2"], sc["id"])
    world.att.end_session_now(d)
    assert world.att.counted_sessions(world.cid) == [a, d]
    # A: Ann Online, Bob Absent, Cy Absent. D: Ann Online, Bob Partial (1 of 3), Cy Absent
    assert world.att.course_percentages(world.cid) == {ann: 100, bob: 0, cy: 0}
    world.att.override_status(d, bob, "Present", "was there")
    world.att.override_status(a, cy, "Online", "joined late")
    assert world.att.course_percentages(world.cid) == {ann: 100, bob: 50, cy: 50}
    assert AttendanceService.attendance_rate(1, 3) == 33
    assert AttendanceService.attendance_rate(0, 0) is None


def test_legacy_session_without_choices(world, db):
    sid = open_session(world)
    scs = db.all("SELECT * FROM spot_check WHERE session_id=? ORDER BY opens_at", (sid,))
    for sc in scs[:3]:
        db.execute(INS_RESP, (sc["id"], world.st["1"]["id"], "T1", "t", "tap"))
    db.execute(INS_RESP, (scs[0]["id"], world.st["2"]["id"], "T2", "t", "tap"))
    world.att.end_session_now(sid)
    rows = world.att.session_table(sid)["rows"]
    assert {r["student_number"]: r["status"] for r in rows} == {"1": "Present", "2": "Partial", "3": "Absent"}
    assert all(r["where"] is None for r in rows)


def test_session_table_zero_counts_for_online_student(world, db):
    sid = open_session(world)
    sc = db.one("SELECT * FROM spot_check WHERE session_id=? ORDER BY opens_at", (sid,))
    world.att.choose_mode(world.st["1"], sid, "online")
    db.execute(INS_RESP, (sc["id"], world.st["1"]["id"], "T1", "t", "tap"))
    row = world.att.session_table(sid)["rows"][0]
    assert row["where"] == "online"
    assert row["answered"] == 0 and row["by_tap"] == 0 and row["by_location"] == 0


# ---- Excel course export ---------------------------------------------------------------------------
def _xlsx_sheets(data):
    import io
    import xml.etree.ElementTree as ET
    import zipfile
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    z = zipfile.ZipFile(io.BytesIO(data))
    out = []
    for i in (1, 2):
        rows = []
        for r in ET.fromstring(z.read(f"xl/worksheets/sheet{i}.xml")).iter(ns + "row"):
            rows.append(["".join(t.text or "" for t in c.iter(ns + "t")) or (c.find(ns + "v").text if c.find(ns + "v") is not None else "")
                         for c in r.findall(ns + "c")])
        out.append(rows)
    return out


def test_export_course_xlsx_layout(world):
    s1 = open_session(world)
    world.att.choose_mode(world.st["2"], s1, "online")
    run_checks(world, s1, lambda i: ["1"])
    world.att.override_status(s1, world.st["3"]["id"], "Present", "was there, phone died")
    s2 = world.att.start_now(world.cid, 60)
    world.att.choose_mode(world.st["2"], s2, "online")
    world.att.end_session_now(s2)
    att, over = _xlsx_sheets(world.att.export_course_xlsx(world.cid))
    starts = [world.db.one("SELECT start FROM session WHERE id=?", (s,))["start"] for s in (s1, s2)]
    fmt = [f"{x[:10]} {x[11:16]}" for x in starts]
    assert att[0] == ["Email", "Name"] + fmt + ["Present", "Partial", "Absent", "Flagged", "Online", "Attendance rate"]
    by = {r[0]: r for r in att[1:]}
    assert by["1"][2:4] == ["Present", "Absent"] and by["1"][4:] == ["1", "0", "1", "0", "0", "50"]
    assert by["2"][2:4] == ["Online", "Online"] and by["2"][4:] == ["0", "0", "0", "0", "2", "100"]
    assert by["3"][2:4] == ["Present*", "Absent"] and by["3"][4:] == ["1", "0", "1", "0", "0", "50"]
    pct = world.att.course_percentages(world.cid)
    for num in ("1", "2", "3"):
        assert int(by[num][-1]) == pct[world.st[num]["id"]]
    assert over[0] == ["Lecture", "Email", "Name", "Status", "Reason"]
    assert over[1:] == [[fmt[0], "3", "Cy", "Present", "was there, phone died"]]


def test_export_with_no_lectures(world):
    att, over = _xlsx_sheets(world.att.export_course_xlsx(world.cid))
    assert att[0] == ["Email", "Name", "Present", "Partial", "Absent", "Flagged", "Online", "Attendance rate"]
    assert len(att) == 4 and all(r[2:] == ["0"] * 5 for r in att[1:])     # rate cell is left empty (row ends early)
    assert over == [["Lecture", "Email", "Name", "Status", "Reason"]]
