import io

import pytest

from tests.test_api import AUTH, PDF as API_PDF, env, make_assignment, register, setup_course  # noqa: F401
from tests.test_homework_ai import PDF, make_hw, w  # noqa: F401


def finish(w, *ids):
    for i in ids:
        w.db.execute("UPDATE homework_submission SET status='done' WHERE id=?", (i,))


def two_versions(w, aid, who="12345678"):
    a = w.homework.submit(w.st[who], aid, io.BytesIO(PDF))
    b = w.homework.submit(w.st[who], aid, io.BytesIO(PDF))
    finish(w, a, b)
    return a, b


def test_grade_validation(w):
    aid = make_hw(w)
    me = w.st["12345678"]
    with pytest.raises(ValueError):
        w.homework.set_grade(aid, me["id"], 50)          # nothing submitted yet
    finish(w, w.homework.submit(me, aid, io.BytesIO(PDF)))
    for bad in (float("nan"), float("inf"), 101, -1, "abc", True):
        with pytest.raises(ValueError):
            w.homework.set_grade(aid, me["id"], bad)
    with pytest.raises(ValueError):
        w.homework.set_grade(aid, me["id"], 50, "x" * 1001)
    w.homework.set_grade(aid, me["id"], 0)
    w.homework.set_grade(aid, me["id"], 100)
    w.homework.set_grade(aid, me["id"], 87.55)
    g = w.homework.assignments_for_student(me)[0]["grade"]["grade"]
    assert round(g, 1) == g and g in (87.5, 87.6)


def test_grade_is_seen_by_the_student_with_version_marker(w):
    aid = make_hw(w)
    me = w.st["12345678"]
    two_versions(w, aid)
    assert w.homework.assignments_for_student(me)[0]["grade"] is None
    w.homework.set_grade(aid, me["id"], 90, " good ")
    assert w.homework.assignments_for_student(me)[0]["grade"] == {
        "grade": 90.0, "comment": "good", "version": 2, "latest_version": 2}
    w.homework.submit(me, aid, io.BytesIO(PDF))      # a newer version, not finished
    g = w.homework.assignments_for_student(me)[0]["grade"]
    assert g["version"] == 2 and g["latest_version"] == 3
    row = w.homework.assignments_for_lecturer(w.cid)[0]["students"][0]
    assert row["grade"] == g
    assert w.homework.student_work(aid, me["id"])["grade"] == g


def test_grade_can_be_changed_and_pinned_to_a_version(w):
    aid = make_hw(w)
    me = w.st["12345678"]
    v1, v2 = two_versions(w, aid)
    other = w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    finish(w, other)
    w.homework.set_grade(aid, me["id"], 70)
    w.homework.set_grade(aid, me["id"], 80, "better", submission_id=v1)
    assert w.db.one("SELECT COUNT(*) c FROM homework_grade")["c"] == 1
    g = w.homework.assignments_for_student(me)[0]["grade"]
    assert g["grade"] == 80.0 and g["version"] == 1 and g["latest_version"] == 2
    with pytest.raises(ValueError):
        w.homework.set_grade(aid, me["id"], 80, submission_id=other)
    with pytest.raises(ValueError):
        w.homework.set_grade(aid, me["id"], 80, submission_id=9999)


def test_grade_changes_publish_a_course_event(w):
    aid = make_hw(w)
    me = w.st["12345678"]
    finish(w, w.homework.submit(me, aid, io.BytesIO(PDF)))
    before = len(w.hub.published)
    w.homework.set_grade(aid, me["id"], 55)
    ev = [e for e in w.hub.published[before:] if e[0] == f"course:{w.cid}" and e[1] == "state"]
    assert len(ev) == 1


def test_grade_skips_unfinished_versions(w):
    aid = make_hw(w)
    me = w.st["12345678"]
    v1 = w.homework.submit(me, aid, io.BytesIO(PDF))
    v2 = w.homework.submit(me, aid, io.BytesIO(PDF))
    with pytest.raises(ValueError, match="no finished version"):
        w.homework.set_grade(aid, me["id"], 50)
    finish(w, v1)
    w.db.execute("UPDATE homework_submission SET status='failed' WHERE id=?", (v2,))
    w.homework.set_grade(aid, me["id"], 50)                    # latest failed: version 1 is graded
    assert w.homework.assignments_for_student(me)[0]["grade"]["version"] == 1
    with pytest.raises(ValueError):
        w.homework.set_grade(aid, me["id"], 60, submission_id=v2)
    w.db.execute("UPDATE homework_submission SET status='pending' WHERE id=?", (v2,))
    with pytest.raises(ValueError):
        w.homework.set_grade(aid, me["id"], 60, submission_id=v2)


def test_file_access(w):
    aid = make_hw(w)
    sid = w.homework.submit(w.st["12345678"], aid, io.BytesIO(PDF))
    w.homework.submit(w.st["12345678"], aid, io.BytesIO(PDF))
    path, version = w.homework.submission_file(sid, w.st["12345678"])
    assert path.read_bytes().startswith(b"%PDF") and version == 1
    with pytest.raises(PermissionError):
        w.homework.submission_file(sid, w.st["2"])
    assert w.homework.submission_file(sid)[1] == 1
    with pytest.raises(LookupError):
        w.homework.submission_file(9999)


def test_api_grade_and_files(env):  # noqa: F811
    cid = setup_course(env)
    ann, bob = register(env, "1"), register(env, "2")
    aid = make_assignment(env, cid)
    r = ann.post(f"/api/assignments/{aid}/submit", files={"file": ("hw.pdf", io.BytesIO(API_PDF), "application/pdf")})
    sid = r.json()["submission_id"]
    env.svc.runner.run_pending()
    url = f"/api/lecturer/assignments/{aid}/students/1/grade"
    body = {"grade": 88, "comment": "nice"}
    assert env.client.put(url, json=body).status_code == 401
    r = env.client.put(url, json=body, auth=AUTH)
    assert r.status_code == 200 and r.json() == {"result": "saved"}
    g = ann.get("/api/state").json()["homework"][0]["grade"]
    assert g == {"grade": 88.0, "comment": "nice", "version": 1, "latest_version": 1}
    assert env.client.put(url, json={"grade": 101}, auth=AUTH).status_code == 400
    r = ann.get(f"/api/submissions/{sid}/file")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content == API_PDF
    assert "homework-v1.pdf" in r.headers["content-disposition"]
    assert bob.get(f"/api/submissions/{sid}/file").status_code == 403
    assert env.client.get(f"/api/lecturer/submissions/{sid}/file").status_code == 401
    r = env.client.get(f"/api/lecturer/submissions/{sid}/file", auth=AUTH)
    assert r.status_code == 200 and r.content == API_PDF


def test_grade_huge_int_is_a_value_error(w):
    aid = make_hw(w)
    me = w.st["12345678"]
    w.homework.submit(me, aid, io.BytesIO(PDF))
    with pytest.raises(ValueError):
        w.homework.set_grade(aid, me["id"], 10 ** 400)


def test_api_grade_is_strict(env):  # noqa: F811
    cid = setup_course(env)
    ann = register(env, "1")
    aid = make_assignment(env, cid)
    ann.post(f"/api/assignments/{aid}/submit", files={"file": ("hw.pdf", io.BytesIO(API_PDF), "application/pdf")})
    env.svc.runner.run_pending()
    url = f"/api/lecturer/assignments/{aid}/students/1/grade"
    for bad in ("88", True):
        assert env.client.put(url, json={"grade": bad}, auth=AUTH).status_code == 422
    for good in (87.5, 90):
        assert env.client.put(url, json={"grade": good}, auth=AUTH).status_code == 200
    assert env.client.put(url, json={"grade": 10 ** 400}, auth=AUTH).status_code in (400, 422)
