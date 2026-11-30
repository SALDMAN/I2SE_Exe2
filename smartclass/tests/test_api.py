"""End-to-end flows through the real HTTP API with a fake clock and fake AI."""
import io
import random
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.ai import FakeAiClient
from app.clock import FakeClock
from app.main import Settings, create_app

PDF = b"%PDF-1.4\n" + b"x" * 200
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 300
AUTH = ("lecturer", "demo")


@pytest.fixture
def env(tmp_path):
    clock = FakeClock(datetime(2026, 11, 10, 9, 0, 0))               # Tuesday
    ai = FakeAiClient()
    app = create_app(Settings(data_dir=tmp_path, admin_user="lecturer", admin_password="demo"),
                     clock=clock, ai=ai, rng=random.Random(7), run_scheduler=False)
    with TestClient(app, base_url="https://testserver") as c:
        yield type("E", (), dict(app=app, client=c, clock=clock, svc=app.state.svc, ai=ai))


def student_client(env):
    return TestClient(env.app, base_url="https://testserver")


def setup_course(env, lat=32.0, lng=35.0, radius=50):
    c = env.client
    cid = c.post("/api/lecturer/courses", json={"name": "OOP"}, auth=AUTH).json()["id"]
    r = c.post(f"/api/lecturer/courses/{cid}/lectures",
               json={"weekday": 1, "start_time": "09:00", "end_time": "10:00", "lat": lat, "lng": lng,
                     "radius_m": radius}, auth=AUTH)
    assert r.status_code == 200, r.text
    r = c.post(f"/api/lecturer/courses/{cid}/students", data={"csv_text": "1,Ann\n2,Bob\n"}, auth=AUTH)
    assert r.json()["imported"] == 2
    return cid


def register(env, number):
    sc = student_client(env)
    r = sc.post("/api/register", data={"student_number": number})
    assert r.status_code == 200, r.text
    return sc


def advance_to_first_check(env):
    env.svc.scheduler.tick(run_ai=False)
    sc = env.svc.db.one("SELECT * FROM spot_check ORDER BY opens_at")
    from app.clock import from_str
    env.clock.set(from_str(sc["opens_at"]))
    env.svc.scheduler.tick(run_ai=False)
    return sc["id"]


def test_lecturer_pages_need_login(env):
    assert env.client.get("/lecturer").status_code == 401
    assert env.client.get("/api/lecturer/courses").status_code == 401
    assert env.client.get("/api/lecturer/courses", auth=("lecturer", "wrong")).status_code == 401
    assert env.client.get("/lecturer", auth=AUTH).status_code == 200
    assert env.client.get("/").status_code == 200 and env.client.get("/student").status_code == 200


def test_student_needs_registration(env):
    setup_course(env)
    sc = student_client(env)
    assert sc.get("/api/state").status_code == 401
    assert sc.post("/api/register", data={"student_number": "99"}).status_code == 404
    r = sc.post("/api/register", data={"student_number": "1"})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie                   # FR-2.2, NFR-5
    assert sc.get("/api/state").json()["student"]["name"] == "Ann"
    assert student_client(env).post("/api/register", data={"student_number": "1"}).status_code == 409


def test_new_login_ends_old_one(env):
    setup_course(env)
    a = register(env, "1")
    b = TestClient(env.app, base_url="https://testserver")
    b.cookies.update(a.cookies)                                           # same device, second tab
    assert b.post("/api/register", data={"student_number": "1"}).status_code == 200
    assert a.get("/api/state").status_code == 401                         # the old login is out


def test_location_flow_through_api(env):
    cid = setup_course(env)
    ann, bob = register(env, "1"), register(env, "2")
    sid = advance_to_first_check(env)
    for who in (ann, bob):
        assert who.post("/api/sessions/1/mode", json={"mode": "in_class"}).json()["result"] == "recorded"
    st = ann.get("/api/state").json()
    assert st["checks"][0]["has_point"] is True and set(st["checks"][0]) == {
        "id", "course_id", "has_point", "seconds_left", "answered"}      # no future check times
    r = ann.post(f"/api/spot-checks/{sid}/respond", json={"lat": 32.0, "lng": 35.0001})
    assert r.json() == {"result": "recorded", "method": "location"}
    r = bob.post(f"/api/spot-checks/{sid}/respond", json={"lat": 32.5, "lng": 35.0})
    assert r.json()["result"] == "outside"
    assert bob.post(f"/api/spot-checks/{sid}/respond", json={}).json() == {"result": "recorded", "method": "tap"}
    assert ann.post(f"/api/spot-checks/{sid}/respond", json={}).json()["result"] == "already_answered"
    table = env.client.get(f"/api/lecturer/sessions/1/attendance", auth=AUTH).json()["rows"]
    assert {r["name"]: (r["by_location"], r["by_tap"]) for r in table} == {"Ann": (1, 0), "Bob": (0, 1)}
    assert cid


def test_full_class_close_and_export(env):
    setup_course(env)
    ann = register(env, "1")
    env.svc.scheduler.tick(run_ai=False)
    assert ann.post("/api/sessions/1/mode", json={"mode": "in_class"}).json()["result"] == "recorded"
    from app.clock import from_str
    for sc in env.svc.db.all("SELECT * FROM spot_check ORDER BY opens_at"):
        env.clock.set(from_str(sc["opens_at"]))
        env.svc.scheduler.tick(run_ai=False)
        assert ann.post(f"/api/spot-checks/{sc['id']}/respond", json={}).json()["result"] == "recorded"
    env.clock.set(datetime(2026, 11, 10, 10, 0, 0))
    env.svc.scheduler.tick(run_ai=False)
    rows = {r["name"]: r["status"] for r in env.client.get("/api/lecturer/sessions/1/attendance", auth=AUTH).json()["rows"]}
    assert rows == {"Ann": "Present", "Bob": "Absent"}
    r = env.client.post("/api/lecturer/sessions/1/override",
                        json={"student_id": 2, "status": "Present", "reason": "was sick, joined late"}, auth=AUTH)
    assert r.status_code == 200
    csv = env.client.get("/api/lecturer/sessions/1/export.csv", auth=AUTH)
    assert csv.headers["content-type"].startswith("text/csv") and b"was sick" in csv.content
    assert ann.get("/api/state").json()["history"][0]["status"] == "Present"
    assert ann.get("/api/state").json()["history"][0]["course_id"] == 1


def test_course_excel_download(env):
    cid = setup_course(env)
    url = f"/api/lecturer/courses/{cid}/export.xlsx"
    assert env.client.get(url).status_code == 401
    r = env.client.get(url, auth=AUTH)
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert f"attendance-course-{cid}.xlsx" in r.headers["content-disposition"]
    assert r.content[:2] == b"PK"
    assert env.client.get(f"/api/lecturer/courses/{cid}/export.csv", auth=AUTH).status_code == 404


def test_quiz_through_api_hides_answer(env):
    cid = setup_course(env)
    ann = register(env, "1")
    env.svc.scheduler.tick(run_ai=False)
    r = env.client.post(f"/api/lecturer/courses/{cid}/polls",
                        json={"question": "2+2?", "options": ["3", "4"], "correct_index": 1}, auth=AUTH)
    assert r.status_code == 200
    poll = ann.get("/api/state").json()["polls"]["open"][0]
    assert "correct" not in str(poll) and "is_correct" not in str(poll)
    assert ann.post(f"/api/polls/{poll['id']}/vote", json={"option_id": poll["options"][1]["id"]}).json()["result"] == "recorded"
    assert ann.post(f"/api/polls/{poll['id']}/vote", json={"option_id": poll["options"][0]["id"]}).json()["result"] == "already_voted"
    env.client.post(f"/api/lecturer/polls/{poll['id']}/close", auth=AUTH)
    closed = ann.get("/api/state").json()["polls"]["closed"][0]
    assert closed["i_was_right"] is True


def test_comment_and_popup_through_api(env):
    cid = setup_course(env)
    ann, bob = register(env, "1"), register(env, "2")
    assert ann.post("/api/comments", json={"course_id": cid, "text": "Slide 3 again?"}).status_code == 200
    comment = env.client.get(f"/api/lecturer/courses/{cid}/comments", auth=AUTH).json()[0]
    assert comment["author"] == "Ann"
    env.client.post(f"/api/lecturer/comments/{comment['id']}/popup", auth=AUTH)
    popups = bob.get("/api/state").json()["popups"]
    assert popups == [{"id": comment["id"], "text": "Slide 3 again?"}]       # no author
    assert ann.post("/api/comments", json={"course_id": cid, "text": "  "}).status_code == 400


def test_summary_and_recording_download(env):
    cid = setup_course(env)
    ann = register(env, "1")
    env.svc.scheduler.tick(run_ai=False)
    r = env.client.post("/api/lecturer/sessions/1/video", files={"file": ("lec.mp4", io.BytesIO(MP4), "video/mp4")}, auth=AUTH)
    assert r.status_code == 202
    assert ann.get("/api/state").json()["lectures"][0]["items"][0]["status"] == "pending"
    env.svc.runner.run_pending()
    item = ann.get("/api/state").json()["lectures"][0]["items"][0]
    assert item["status"] == "done" and "Summary" in item["text"]
    dl = ann.get(f"/api/recordings/{item['summary_id']}")
    assert dl.status_code == 200 and dl.content == MP4
    assert "attachment" in dl.headers["content-disposition"]
    assert student_client(env).get(f"/api/recordings/{item['summary_id']}").status_code == 401
    bad = env.client.post("/api/lecturer/sessions/1/video", files={"file": ("x.mp4", io.BytesIO(b"not video"), "video/mp4")}, auth=AUTH)
    assert bad.status_code == 400 and cid


def test_other_course_student_cannot_download_or_comment(env):
    cid = setup_course(env)
    c2 = env.client.post("/api/lecturer/courses", json={"name": "Other"}, auth=AUTH).json()["id"]
    env.client.post(f"/api/lecturer/courses/{c2}/students", data={"csv_text": "9,Eve"}, auth=AUTH)
    eve = register(env, "9")
    env.svc.scheduler.tick(run_ai=False)
    env.client.post("/api/lecturer/sessions/1/video", files={"file": ("l.mp4", io.BytesIO(MP4), "video/mp4")}, auth=AUTH)
    assert eve.get("/api/recordings/1").status_code == 403
    assert eve.post("/api/comments", json={"course_id": cid, "text": "hi"}).status_code == 403


def make_assignment(env, cid, deadline="2026-12-20T23:59"):
    r = env.client.post(f"/api/lecturer/courses/{cid}/assignments", data={"title": "HW1", "deadline": deadline},
                        files={"file": ("q.pdf", io.BytesIO(PDF), "application/pdf")}, auth=AUTH)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_homework_flow_and_dataset_privacy(env):
    cid = setup_course(env)
    ann = register(env, "1")
    aid = make_assignment(env, cid)
    r = env.client.post(f"/api/lecturer/assignments/{aid}/dataset", files={"file": ("sample.pdf", io.BytesIO(PDF), "application/pdf")}, auth=AUTH)
    assert r.status_code == 201 and r.json()["neutral_id"] == "doc-1"
    r = ann.post(f"/api/assignments/{aid}/submit", files={"file": ("hw.pdf", io.BytesIO(PDF), "application/pdf")})
    assert r.status_code == 202
    env.svc.runner.run_pending()
    hw = ann.get("/api/state").json()["homework"][0]
    assert hw["submissions"][0]["status"] == "done"
    assert "doc-" not in str(hw)
    lect = env.client.get(f"/api/lecturer/courses/{cid}/homework", auth=AUTH).json()[0]
    assert [d["source"] for d in lect["dataset"]] == ["sample"]
    assert ann.get("/api/lecturer/courses", ).status_code == 401           # students cannot reach lecturer routes
    bad = ann.post(f"/api/assignments/{aid}/submit", files={"file": ("hw.pdf", io.BytesIO(b"nope"), "application/pdf")})
    assert bad.status_code == 400


def test_assignment_routes(env):
    cid = setup_course(env)
    c2 = env.client.post("/api/lecturer/courses", json={"name": "Other"}, auth=AUTH).json()["id"]
    env.client.post(f"/api/lecturer/courses/{c2}/students", data={"csv_text": "9,Eve"}, auth=AUTH)
    eve = register(env, "9")
    ann = register(env, "1")
    aid = make_assignment(env, cid)
    r = ann.get(f"/api/assignments/{aid}/questions")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content == PDF
    assert eve.get(f"/api/assignments/{aid}/questions").status_code == 403
    assert env.client.get(f"/api/lecturer/assignments/{aid}/questions", auth=AUTH).content == PDF
    r = env.client.post(f"/api/lecturer/assignments/{aid}", data={"deadline": "2027-02-01T10:00"}, auth=AUTH)
    assert r.json() == {"result": "updated"}
    assert ann.get("/api/state").json()["homework"][0]["deadline"] == "2027-02-01T10:00:00"
    assert env.client.post(f"/api/lecturer/courses/{cid}/assignments", data={"title": "x", "deadline": "2027-02-01T10:00"},
                           auth=AUTH).status_code == 400
    ann.post(f"/api/assignments/{aid}/submit", files={"file": ("hw.pdf", io.BytesIO(PDF), "application/pdf")})
    r = env.client.get(f"/api/lecturer/assignments/{aid}/students/1", auth=AUTH)
    assert r.status_code == 200 and r.json()["versions"][0]["version"] == 1
    from app.limits import cap_for
    assert cap_for("/api/lecturer/assignments/3", env.svc.settings) == 21 * 1024 * 1024
    assert cap_for("/api/lecturer/courses/3/assignments", env.svc.settings) == 21 * 1024 * 1024


def test_new_device_needs_approval_through_api(env):
    setup_course(env)
    register(env, "1")
    other = student_client(env)
    assert other.post("/api/register", data={"student_number": "1"}).status_code == 409
    env.client.post("/api/lecturer/students/1/approve-device", auth=AUTH)
    assert other.post("/api/register", data={"student_number": "1"}).status_code == 200


def test_start_now_and_sse_endpoint_requires_registration(env):
    cid = setup_course(env)
    r = env.client.post(f"/api/lecturer/courses/{cid}/start-now", json={"minutes": 10}, auth=AUTH)
    assert r.status_code == 200
    assert env.client.post(f"/api/lecturer/courses/{cid}/start-now", json={"minutes": 10}, auth=AUTH).status_code == 400
    assert student_client(env).get("/api/events").status_code == 401


# ---- our extras --------------------------------------------------------------------------------
def test_sound_check_in_and_old_answer_endpoints_are_gone(env):
    setup_course(env)
    ann = register(env, "1")
    wav = {"file": ("a.wav", b"RIFF" + b"x" * 100, "audio/wav")}
    assert ann.post("/api/sound-checks/1/audio", files=wav).status_code == 404
    assert student_client(env).post("/api/sound-checks/1/audio", files=wav).status_code == 404
    assert env.client.post("/api/lecturer/sound-checks/1/audio", files=wav, auth=AUTH).status_code == 404
    assert env.client.post("/api/lecturer/sessions/1/sound-check", auth=AUTH).status_code == 404
    assert ann.post("/api/sessions/1/check-in", json={"mode": "in_class"}).status_code == 404
    sid = advance_to_first_check(env)
    assert ann.post(f"/api/spot-checks/{sid}/answer", json={"method": "tap"}).status_code == 404


def test_student_login_ignores_case(env):
    cid = env.client.post("/api/lecturer/courses", json={"name": "Mail"}, auth=AUTH).json()["id"]
    env.client.post(f"/api/lecturer/courses/{cid}/students", data={"csv_text": "Dana.Levi@Example.com,Dana\n"}, auth=AUTH)
    sc = student_client(env)
    assert sc.post("/api/register", data={"student_number": "dana.levi@EXAMPLE.com"}).status_code == 200
    assert sc.get("/api/state").json()["student"]["name"] == "Dana"


def test_students_list_has_attendance_pct(env):
    cid = setup_course(env)
    rows = env.client.get(f"/api/lecturer/courses/{cid}/students", auth=AUTH).json()
    assert [r["name"] for r in rows] == ["Ann", "Bob"]
    assert rows[0]["attendance_pct"] is None                              # no closed session yet


# ---- upload limits are enforced before the body is read ------------------------------------------
def test_counted_body_over_cap_is_413_even_if_header_lies(env):
    setup_course(env)
    ann = register(env, "1")
    r = ann.post("/api/assignments/1/submit", content=b"--b\r\n" + b"x" * (22 * 1024 * 1024),
                 headers={"content-type": "multipart/form-data; boundary=b", "transfer-encoding": "chunked"})
    assert r.status_code == 413


def test_lecturer_upload_without_auth_is_401_before_body(env):
    setup_course(env)
    big = {"file": ("l.mp4", b"x" * 500_000, "video/mp4")}
    assert env.client.post("/api/lecturer/sessions/1/video", files=big).status_code == 401


def test_upload_caps_per_route(env):
    setup_course(env)
    from app.limits import cap_for
    assert cap_for("/api/lecturer/sessions/3/video", env.svc.settings) == 501 * 1024 * 1024
    assert cap_for("/api/assignments/3/submit", env.svc.settings) == 21 * 1024 * 1024
    assert cap_for("/api/lecturer/assignments/3/dataset", env.svc.settings) == 21 * 1024 * 1024
    assert cap_for("/api/lecturer/courses/1/students", env.svc.settings) is None
    big = {"file": ("h.pdf", b"%PDF" + b"x" * (22 * 1024 * 1024), "application/pdf")}
    assert register(env, "1").post("/api/assignments/1/submit", files=big).status_code == 413


def test_import_students_from_excel_file(env):
    from tests.test_xlsx_import import make_xlsx
    cid = env.client.post("/api/lecturer/courses", json={"name": "Excel"}, auth=AUTH).json()["id"]
    book = make_xlsx([("First", "Last", "Mail", "Group"), ("Dana", "Levi", "Dana.Levi@Example.com", 3.0),
                      ("Omer", "Katz", "omer@example.com", 3.0)])
    xlsx = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    r = env.client.post(f"/api/lecturer/courses/{cid}/students", auth=AUTH,
                        files={"csv_file": ("participants.xlsx", book, xlsx)})
    assert r.status_code == 200 and r.json() == {"imported": 2}
    rows = env.client.get(f"/api/lecturer/courses/{cid}/students", auth=AUTH).json()
    assert [(x["student_number"], x["name"]) for x in rows] == [("dana.levi@example.com", "Dana Levi"),
                                                               ("omer@example.com", "Omer Katz")]
    assert student_client(env).post("/api/register", data={"student_number": "Dana.Levi@Example.com"}).status_code == 200
    bad = env.client.post(f"/api/lecturer/courses/{cid}/students", auth=AUTH,
                          files={"csv_file": ("broken.xlsx", b"PK not really", xlsx)})
    assert bad.status_code == 400 and "Excel" in bad.json()["detail"]


def test_register_page_asks_for_an_email_not_a_number(env):
    html = env.client.get("/student").text
    field = html[html.index('name="student_number"') - 120: html.index('name="student_number"') + 220]
    assert 'type="email"' in field and 'inputmode="email"' in field and 'inputmode="numeric"' not in field
    assert "Email" in html and "student number" not in html.lower()
    sc = student_client(env)
    assert "email" in sc.post("/api/register", data={"student_number": "nobody@example.com"}).json()["detail"].lower()


def test_course_online_link_round_trip(env):
    c = env.client
    cid = c.post("/api/lecturer/courses", json={"name": "A", "online_url": " https://zoom.us/j/1 "}, auth=AUTH).json()["id"]
    rows = c.get("/api/lecturer/courses", auth=AUTH).json()
    assert rows[0]["online_url"] == "https://zoom.us/j/1"
    r = c.post(f"/api/lecturer/courses/{cid}/online-link", json={"online_url": "code 7"}, auth=AUTH)
    assert r.status_code == 200, r.text
    assert c.get("/api/lecturer/courses", auth=AUTH).json()[0]["online_url"] == "code 7"
    assert c.post(f"/api/lecturer/courses/{cid}/online-link", json={"online_url": "x" * 501}, auth=AUTH).status_code == 400
    assert c.post("/api/lecturer/courses/999/online-link", json={"online_url": "x"}, auth=AUTH).status_code == 400
    cid2 = c.post("/api/lecturer/courses", json={"name": "B"}, auth=AUTH).json()["id"]
    assert [r["online_url"] for r in c.get("/api/lecturer/courses", auth=AUTH).json() if r["id"] == cid2] == [""]


# ---- choose in class or online ---------------------------------------------------------------------
def test_mode_choice_flow_and_where_column(env):
    cid = setup_course(env)
    env.client.post("/api/lecturer/courses/%d/students" % cid, data={"csv_text": "3,Cy"}, auth=AUTH)
    env.client.post(f"/api/lecturer/courses/{cid}/online-link", json={"online_url": "https://zoom.us/j/9"}, auth=AUTH)
    ann, bob, cy = register(env, "1"), register(env, "2"), register(env, "3")
    sid = advance_to_first_check(env)
    st = ann.get("/api/state").json()
    assert st["sessions"][0]["mode"] is None and st["checks"] == []
    assert ann.post(f"/api/spot-checks/{sid}/respond", json={}).json()["reason"] == "choose_first"
    r = ann.post("/api/sessions/1/mode", json={"mode": "online"}).json()
    assert r["result"] == "recorded" and r["online_url"] == "https://zoom.us/j/9"
    assert ann.post("/api/sessions/1/mode", json={"mode": "in_class"}).json()["reason"] == "already_chosen"
    assert ann.get("/api/state").json()["sessions"][0]["online_url"] == "https://zoom.us/j/9"
    assert ann.post(f"/api/spot-checks/{sid}/respond", json={}).json()["reason"] == "online_student"
    assert bob.post("/api/sessions/1/mode", json={"mode": "in_class"}).json()["result"] == "recorded"
    assert bob.get("/api/state").json()["checks"][0]["id"] == sid
    assert bob.get("/api/state").json()["sessions"][0]["answered"] == 0
    assert bob.post(f"/api/spot-checks/{sid}/respond", json={}).json()["result"] == "recorded"
    assert bob.get("/api/state").json()["sessions"][0]["answered"] == 1
    rows = {r["name"]: r["where"] for r in env.client.get("/api/lecturer/sessions/1/attendance", auth=AUTH).json()["rows"]}
    assert rows == {"Ann": "online", "Bob": "in_class", "Cy": None}
    assert cy.get("/api/state").json()["sessions"][0]["mode"] is None


def test_reset_choice_and_auth(env):
    setup_course(env)
    ann = register(env, "1")
    advance_to_first_check(env)
    assert student_client(env).post("/api/sessions/1/mode", json={"mode": "online"}).status_code == 401
    ann.post("/api/sessions/1/mode", json={"mode": "online"})
    url = "/api/lecturer/sessions/1/students/1/reset-choice"
    assert ann.post(url).status_code == 401
    assert env.client.post(url, auth=AUTH).json() == {"result": "ok"}
    assert ann.get("/api/state").json()["sessions"][0]["mode"] is None
    assert ann.post("/api/sessions/1/mode", json={"mode": "in_class"}).json()["result"] == "recorded"
    env.clock.set(datetime(2026, 11, 10, 10, 0, 0))
    env.svc.scheduler.tick(run_ai=False)
    assert env.client.post(url, auth=AUTH).status_code == 400


def test_course_page_is_served_to_anyone(env):
    r = env.client.get("/course/1")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert 'id="register"' in r.text and "student.js" in r.text
    assert env.client.get("/course/abc").status_code in (404, 422)


def test_state_lists_both_courses_with_session_open(env):
    cid = setup_course(env)
    c2 = env.client.post("/api/lecturer/courses", json={"name": "Other"}, auth=AUTH).json()["id"]
    env.client.post(f"/api/lecturer/courses/{c2}/students", data={"csv_text": "1,Ann"}, auth=AUTH)
    ann = register(env, "1")
    env.svc.scheduler.tick(run_ai=False)                   # opens the OOP session (Tuesday 09:00)
    st = ann.get("/api/state").json()
    assert {c["id"]: c["session_open"] for c in st["courses"]} == {cid: True, c2: False}
    assert [s["course_id"] for s in st["sessions"]] == [cid]
    assert all("course_id" in h for h in st["history"])


def test_empty_file_part_counts_as_no_file(env):
    cid = setup_course(env)
    aid = make_assignment(env, cid)
    empty = {"file": ("", io.BytesIO(b""), "application/octet-stream")}
    r = env.client.post(f"/api/lecturer/assignments/{aid}", data={"deadline": "2027-02-01T10:00"}, files=empty,
                        auth=AUTH)
    assert r.status_code == 200, r.text
    assert env.client.get(f"/api/lecturer/assignments/{aid}/questions", auth=AUTH).content == PDF
    r = env.client.post(f"/api/lecturer/courses/{cid}/assignments",
                        data={"title": "x", "deadline": "2027-02-01T10:00"}, files=empty, auth=AUTH)
    assert r.status_code == 400 and "a questions file is required" in r.text


def test_state_endpoint_never_leaks_similarity(env):
    cid = setup_course(env)
    ann = register(env, "1")
    aid = make_assignment(env, cid)
    ann.post(f"/api/assignments/{aid}/submit", files={"file": ("hw.pdf", io.BytesIO(PDF), "application/pdf")})
    env.svc.runner.run_pending()
    text = ann.get("/api/state").text
    assert "similarity" not in text.lower() and "Compared with" not in text
    v = env.client.get(f"/api/lecturer/assignments/{aid}/students/1", auth=AUTH).json()["versions"][0]
    assert "Compared with" in v["similarity_text"]


def test_recheck_route(env):
    cid = setup_course(env)
    ann = register(env, "1")
    aid = make_assignment(env, cid)
    ann.post(f"/api/assignments/{aid}/submit", files={"file": ("hw.pdf", io.BytesIO(PDF), "application/pdf")})
    sid = env.svc.db.one("SELECT id FROM homework_submission")["id"]
    assert env.client.post(f"/api/lecturer/submissions/{sid}/recheck", auth=AUTH).status_code == 400
    env.svc.runner.run_pending()
    r = env.client.post(f"/api/lecturer/submissions/{sid}/recheck", auth=AUTH)
    assert r.status_code == 200 and r.json() == {"result": "pending"}


def test_text_decoding_error_is_logged_and_not_shown_raw(env, caplog):
    cid = setup_course(env)

    def boom(*a, **k):
        raise UnicodeDecodeError("utf-8", b"\xb5", 0, 1, "invalid start byte")
    env.svc.homework.create_assignment = boom
    with caplog.at_level("ERROR", logger="uvicorn.error"):
        r = env.client.post(f"/api/lecturer/courses/{cid}/assignments", data={"title": "HW", "deadline": "2026-12-20T23:59"},
                            files={"file": ("q.pdf", io.BytesIO(PDF), "application/pdf")}, auth=AUTH)
    assert r.status_code == 400 and "codec" not in r.json()["detail"]
    assert any("text decoding error" in rec.getMessage() and rec.exc_info for rec in caplog.records)
