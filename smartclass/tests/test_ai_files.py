import io

import pytest

from app.ai import FakeAiClient
from app.attendance import AttendanceService
from app.courses import CourseService
from app.files import FileService
from app.homework import HomeworkService
from app.jobs import AiJobRunner
from app.summaries import SummaryService

PDF = b"%PDF-1.4\n" + b"x" * 100
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 200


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


def test_file_type_checked_by_content(w):
    with pytest.raises(ValueError, match="PDF"):
        w.files.save(io.BytesIO(b"<html>not a pdf</html>"), "pdf")
    with pytest.raises(ValueError, match="MP4"):
        w.files.save(io.BytesIO(PDF), "video")
    with pytest.raises(ValueError):
        w.files.save(io.BytesIO(b""), "pdf")


def test_size_limit_leaves_no_partial_file(w):
    with pytest.raises(ValueError, match="larger"):
        w.files.save(io.BytesIO(b"%PDF" + b"x" * 2000), "pdf")
    assert not list(w.files.base.rglob("*.pdf"))


def test_stored_name_is_random_and_traversal_blocked(w):
    rel = w.files.save(io.BytesIO(PDF), "pdf")
    assert rel.startswith("pdf/") and rel.endswith(".pdf")
    assert w.files.path_of(rel).read_bytes() == PDF
    with pytest.raises(PermissionError):
        w.files.path_of("../../etc/passwd")


def open_session(w):
    return w.att.open_due_sessions(w.clock.now())[0]


def test_summary_lifecycle_and_student_view(w):
    sid = open_session(w)
    summary = w.summaries.upload_video(sid, io.BytesIO(MP4))
    row = w.summaries.list_for_student(w.st["2"], w.cid)[0]
    assert row["status"] == "pending" and row["text"] is None
    assert w.runner.run_pending() == 1
    row = w.summaries.list_for_student(w.st["2"], w.cid)[0]
    assert row["status"] == "done" and "Summary" in row["text"]
    assert w.ai.calls[0][0] == "summary" and summary


def test_failed_summary_can_be_retried(w):
    sid = open_session(w)
    summary = w.summaries.upload_video(sid, io.BytesIO(MP4))
    w.ai.fail = True
    w.runner.run_pending()
    assert w.summaries.list_for_lecturer(w.cid)[0]["status"] == "failed"
    assert w.summaries.list_for_student(w.st["2"], w.cid)[0]["error"] is None      # students see no internals
    w.ai.fail = False
    w.summaries.retry(summary)
    w.runner.run_pending()
    assert w.summaries.list_for_lecturer(w.cid)[0]["status"] == "done"


def test_running_job_recovers_after_restart(w):
    sid = open_session(w)
    w.summaries.upload_video(sid, io.BytesIO(MP4))
    w.summaries.claim_next()                                   # server dies here
    assert w.summaries.list_for_lecturer(w.cid)[0]["status"] == "running"
    w.runner.recover()
    assert w.runner.run_pending() == 1


def test_recording_download_access(w):
    sid = open_session(w)
    summary = w.summaries.upload_video(sid, io.BytesIO(MP4))
    assert w.summaries.recording_path(summary, w.st["2"]).read_bytes() == MP4
    assert w.summaries.recording_path(summary).exists()                           # lecturer
    with pytest.raises(PermissionError):
        w.summaries.recording_path(summary, w.st["9"])
    with pytest.raises(PermissionError):
        w.summaries.list_for_student(w.st["9"], w.cid)


def test_student_sees_nothing_before_upload(w):
    open_session(w)
    assert w.summaries.list_for_student(w.st["2"], w.cid) == []


def test_homework_review_with_neutral_ids_and_opt_in(w):
    aid = w.homework.create_assignment(w.cid, "HW1")
    assert w.homework.add_dataset_document(aid, io.BytesIO(PDF), "sample") == "doc-1"
    s1 = w.homework.submit(w.st["2"], aid, io.BytesIO(PDF), add_to_dataset=True)
    s2 = w.homework.submit(w.st["12345678"], aid, io.BytesIO(PDF), add_to_dataset=False)
    w.runner.run_pending()
    assert w.ai.calls[0][2] == ["doc-1"]                      # first review sees only the sample
    assert w.ai.calls[1][2] == ["doc-1", "doc-2"]             # the opted-in student joined after their review
    mine = w.homework.assignments_for_student(w.st["2"])[0]["submissions"][0]
    assert mine["status"] == "done" and "Anonymous comparison" in mine["review"] and mine["id"] == s1
    ds = w.homework.assignments_for_lecturer(w.cid)[0]["dataset"]
    assert [d["source"] for d in ds] == ["sample", "student"]   # s2 did not opt in
    assert s2


def test_dataset_never_exposed_to_students(w):
    aid = w.homework.create_assignment(w.cid, "HW1")
    w.homework.add_dataset_document(aid, io.BytesIO(PDF), "sample")
    view = w.homework.assignments_for_student(w.st["2"])[0]
    assert "dataset" not in view and "doc-1" not in str(view)


def test_homework_other_course_cannot_submit(w):
    aid = w.homework.create_assignment(w.cid, "HW1")
    with pytest.raises(PermissionError):
        w.homework.submit(w.st["9"], aid, io.BytesIO(PDF))


def test_review_text_is_redacted(w):
    aid = w.homework.create_assignment(w.cid, "HW1")
    w.homework.add_dataset_document(aid, io.BytesIO(PDF), "sample")
    w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    leaky = "Dana Levi (12345678) wrote doc-1.pdf and did well."
    w.ai.review_homework = lambda p, d: leaky
    w.runner.run_pending()
    text = w.homework.assignments_for_student(w.st["2"])[0]["submissions"][0]["review"]
    for bad in ("Dana", "Levi", "12345678", "doc-1"):
        assert bad not in text


def test_failed_review_shows_generic_message(w):
    aid = w.homework.create_assignment(w.cid, "HW1")
    w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    w.ai.fail = True
    w.runner.run_pending()
    sub = w.homework.assignments_for_student(w.st["2"])[0]["submissions"][0]
    assert sub["status"] == "failed" and "not available" not in sub["error"]


def test_review_without_dataset_says_no_comparison(w):
    aid = w.homework.create_assignment(w.cid, "HW1")
    w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    w.runner.run_pending()
    assert "no other solutions" in w.homework.assignments_for_student(w.st["2"])[0]["submissions"][0]["review"].lower()
