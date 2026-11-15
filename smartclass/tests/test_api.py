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


def test_homework_flow_and_dataset_privacy(env):
    cid = setup_course(env)
    ann = register(env, "1")
    aid = env.client.post(f"/api/lecturer/courses/{cid}/assignments", json={"title": "HW1"}, auth=AUTH).json()["id"]
    r = env.client.post(f"/api/lecturer/assignments/{aid}/dataset", files={"file": ("sample.pdf", io.BytesIO(PDF), "application/pdf")}, auth=AUTH)
    assert r.status_code == 201 and r.json()["neutral_id"] == "doc-1"
    r = ann.post(f"/api/assignments/{aid}/submit", files={"file": ("hw.pdf", io.BytesIO(PDF), "application/pdf")},
                 data={"add_to_dataset": "true"})
    assert r.status_code == 202
    env.svc.runner.run_pending()
    hw = ann.get("/api/state").json()["homework"][0]
    assert hw["submissions"][0]["status"] == "done" and "Anonymous comparison" in hw["submissions"][0]["review"]
    assert "doc-" not in str(hw)
    lect = env.client.get(f"/api/lecturer/courses/{cid}/homework", auth=AUTH).json()[0]
    assert [d["source"] for d in lect["dataset"]] == ["sample", "student"]
    assert ann.get("/api/lecturer/courses", ).status_code == 401           # students cannot reach lecturer routes
    bad = ann.post(f"/api/assignments/{aid}/submit", files={"file": ("hw.pdf", io.BytesIO(b"nope"), "application/pdf")})
    assert bad.status_code == 400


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
