import io
import threading
from datetime import datetime

import pytest

from app.ai import FakeAiClient
from app.attendance import AttendanceService
from app.courses import CourseService
from app.files import FileService
from app.homework import HomeworkRejected, HomeworkService
from app.jobs import AiJobRunner
from app.summaries import SummaryService

PDF = b"%PDF-1.4\n" + b"x" * 100


@pytest.fixture
def w(db, clock, hub, rng, tmp_path):
    files = FileService(tmp_path / "up", max_pdf=1000, max_video=5000)
    courses = CourseService(db, clock)
    att = AttendanceService(db, clock, hub, rng)
    cid = courses.create_course("OOP")
    courses.add_lecture(cid, 1, "09:00", "10:00")
    courses.import_students(cid, "12345678,Dana Levi\n2,Bob\n")
    courses.create_course("Other")
    courses.import_students(2, "9,Outsider")
    for n in ("12345678", "2", "9"):
        courses.register_device(n)
    st = {n: db.one("SELECT * FROM student WHERE student_number=?", (n,)) for n in ("12345678", "2", "9")}
    ai = FakeAiClient()
    summaries = SummaryService(db, clock, files, hub)
    homework = HomeworkService(db, clock, files, hub)
    return type("W", (), dict(db=db, files=files, cid=cid, st=st, ai=ai, att=att, clock=clock, hub=hub,
                              summaries=summaries, homework=homework,
                              runner=AiJobRunner(ai, summaries, homework)))


def make_hw(w, deadline="2026-12-20T23:59"):
    return w.homework.create_assignment(w.cid, "HW1", io.BytesIO(PDF), deadline)


def legacy_hw(w):
    return w.db.execute("INSERT INTO homework_assignment(course_id,title) VALUES (?,?)", (w.cid, "Old"))


def view(w, who="2"):
    return w.homework.assignments_for_student(w.st[who])[0]


def test_create_requires_questions_and_deadline(w):
    with pytest.raises(ValueError):
        w.homework.create_assignment(w.cid, "HW1", None, "2026-12-20T23:59")
    with pytest.raises(ValueError):
        w.homework.create_assignment(w.cid, "HW1", io.BytesIO(PDF), "")
    with pytest.raises(ValueError):
        w.homework.create_assignment(w.cid, "HW1", io.BytesIO(PDF), "not a date")
    aid = make_hw(w)
    assert w.db.one("SELECT deadline FROM homework_assignment WHERE id=?", (aid,))["deadline"] == "2026-12-20T23:59:00"


def test_student_downloads_questions_only_when_enrolled(w):
    aid = make_hw(w)
    p = w.homework.questions_path(aid, w.st["2"])
    assert p.exists() and p.read_bytes().startswith(b"%PDF")
    with pytest.raises(PermissionError):
        w.homework.questions_path(aid, w.st["9"])
    with pytest.raises(LookupError):
        w.homework.questions_path(legacy_hw(w), w.st["2"])


def test_versions_are_numbered_and_limited_to_five(w):
    aid = make_hw(w)
    for _ in range(5):
        w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    v = view(w)
    assert [s["version"] for s in v["submissions"]] == [5, 4, 3, 2, 1]
    assert v["versions_used"] == 5 and v["can_upload"] is False and v["block"] == "version_limit"
    with pytest.raises(HomeworkRejected) as e:
        w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    assert e.value.code == "version_limit"


def test_failed_check_does_not_count(w):
    aid = make_hw(w)
    ids = [w.homework.submit(w.st["2"], aid, io.BytesIO(PDF)) for _ in range(5)]
    w.db.execute("UPDATE homework_submission SET status='failed' WHERE id=?", (ids[2],))
    assert view(w)["versions_used"] == 4
    sixth = w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    assert w.homework.version_of(sixth) == 6


def test_deadline_boundary(w):
    aid = make_hw(w)
    w.clock.set(datetime(2026, 12, 20, 23, 59, 0))
    w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    w.clock.advance(1)
    before = len(list((w.files.base / "pdf").glob("*")))
    with pytest.raises(HomeworkRejected) as e:
        w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    assert e.value.code == "deadline_passed"
    assert len(list((w.files.base / "pdf").glob("*"))) == before
    assert view(w)["closed"] is True and view(w)["block"] == "deadline_passed"


def test_moving_deadline_forward_reopens(w):
    aid = make_hw(w)
    w.clock.set(datetime(2026, 12, 21, 9, 0, 0))
    with pytest.raises(HomeworkRejected):
        w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    w.homework.update_assignment(aid, deadline="2027-01-10T12:00")
    assert w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))


def test_legacy_assignment_has_no_deadline_and_no_cap(w):
    aid = legacy_hw(w)
    for _ in range(6):
        w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    v = view(w)
    assert v["deadline"] is None and v["max_versions"] is None and v["closed"] is False and v["can_upload"] is True


def test_update_replaces_questions_file(w):
    aid = make_hw(w)
    old = w.homework.questions_path(aid)
    w.homework.update_assignment(aid, questions_file=io.BytesIO(PDF + b"2"))
    new = w.homework.questions_path(aid)
    assert not old.exists() and new.exists() and new != old


def test_legacy_assignment_gains_file_and_deadline(w):
    aid = legacy_hw(w)
    w.homework.update_assignment(aid, questions_file=io.BytesIO(PDF), deadline="2026-12-20T23:59:30")
    assert w.homework.questions_path(aid).exists()
    assert view(w)["deadline"] == "2026-12-20T23:59:30"


def test_concurrent_submissions_cannot_pass_the_cap(w):
    aid = make_hw(w)
    for _ in range(4):
        w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    results = []

    def go():
        try:
            results.append(w.homework.submit(w.st["2"], aid, io.BytesIO(PDF)))
        except HomeworkRejected as e:
            results.append(e.code)

    ts = [threading.Thread(target=go) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sum(isinstance(r, int) for r in results) == 1
    assert results.count("version_limit") == 1


def test_student_view_has_no_similarity_or_dataset(w):
    aid = make_hw(w)
    w.homework.add_dataset_document(aid, io.BytesIO(PDF), "sample")
    w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    text = str(view(w))
    assert "similarity" not in text and "doc-1" not in text and "dataset" not in text


def test_lecturer_views(w):
    aid = make_hw(w)
    s = w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    row = w.homework.assignments_for_lecturer(w.cid)[0]
    assert row["has_questions"] and "submissions" not in row
    assert row["students"] == [{"student_id": w.st["2"]["id"], "name": "Bob", "versions": 2,
                                "latest_status": "pending", "grade": None}]
    work = w.homework.student_work(aid, w.st["2"]["id"])
    assert [v["version"] for v in work["versions"]] == [1, 2] and work["versions"][0]["id"] == s
    assert work["versions"][0]["similarity_text"] is None and work["grade"] is None


def test_other_course_student_cannot_submit(w):
    aid = make_hw(w)
    with pytest.raises(PermissionError):
        w.homework.submit(w.st["9"], aid, io.BytesIO(PDF))


@pytest.mark.parametrize("value", ["2026-12-20T23:59+02:00", "2026-12-20T23:59Z", "2026-12-20T23:59:00-05:00"])
def test_deadline_with_time_zone_is_rejected(w, value):
    with pytest.raises(ValueError, match="without a time zone"):
        w.homework.create_assignment(w.cid, "HW1", io.BytesIO(PDF), value)
    aid = make_hw(w)
    with pytest.raises(ValueError, match="without a time zone"):
        w.homework.update_assignment(aid, deadline=value)
