import io

from pathlib import Path

import pytest

from app.ai import AiError, FakeAiClient, GeminiClient, split_review
from app.attendance import AttendanceService
from app.courses import CourseService
from app.files import FileService
from app.homework import HomeworkService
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


def sub_and_run(w, who, aid):
    sid = w.homework.submit(w.st[who], aid, io.BytesIO(PDF))
    w.runner.run_pending()
    return sid


def test_ai_gets_questions_student_work_and_comparison(w):
    aid = make_hw(w)
    w.homework.add_dataset_document(aid, io.BytesIO(PDF), "sample")
    w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    w.homework.submit(w.st["12345678"], aid, io.BytesIO(PDF))
    w.runner.run_pending()
    first, second = w.ai.calls
    assert first[3] == str(w.homework.questions_path(aid)) and first[2] == ["doc-1"]
    assert second[2] == ["doc-1", "work-1"]


def test_first_student_is_compared_with_nothing_and_sees_only_wrong_things(w):
    aid = make_hw(w)
    sub_and_run(w, "2", aid)
    mine = w.homework.assignments_for_student(w.st["2"])[0]["submissions"][0]
    assert "Compared with" not in mine["review"]
    v = w.homework.student_work(aid, w.st["2"]["id"])["versions"][0]
    assert "Compared with 0 works" in v["similarity_text"]


def test_two_texts_saved_separately(w):
    aid = make_hw(w)
    sub_and_run(w, "2", aid)
    row = w.db.one("SELECT review_text, similarity_text FROM homework_submission")
    assert row["review_text"] and row["similarity_text"] and row["review_text"] != row["similarity_text"]
    assert "similar" not in str(w.homework.assignments_for_student(w.st["2"])).lower()
    assert row["similarity_text"] not in str(w.homework.assignments_for_student(w.st["2"]))


def test_own_older_versions_are_not_compared(w):
    aid = make_hw(w)
    sub_and_run(w, "2", aid)
    sub_and_run(w, "2", aid)
    assert not [i for i in w.ai.calls[1][2] if i.startswith("work-")]


def test_comparison_uses_latest_version_of_each_student(w):
    aid = make_hw(w)
    sub_and_run(w, "2", aid)
    v2 = sub_and_run(w, "2", aid)
    b = w.homework.submit(w.st["12345678"], aid, io.BytesIO(PDF))
    comp = w.homework.comparison_for(b)
    assert [c[0] for c in comp] == ["work-1"]
    path = w.db.one("SELECT pdf_path FROM homework_submission WHERE id=?", (v2,))["pdf_path"]
    assert comp[0][1] == w.files.path_of(path)


def test_pre_change_work_is_not_shared_without_opt_in(w):
    aid = make_hw(w)
    rel = w.files.save(io.BytesIO(PDF), "pdf")
    rel2 = w.files.save(io.BytesIO(PDF), "pdf")
    w.db.execute("INSERT INTO homework_submission(assignment_id, student_id, pdf_path, add_to_dataset, shared, "
                 "status, created_at) VALUES (?,?,?,0,0,'done','2026-11-01T10:00:00')",
                 (aid, w.st["2"]["id"], rel))
    w.db.execute("INSERT INTO homework_submission(assignment_id, student_id, pdf_path, add_to_dataset, shared, "
                 "status, created_at) VALUES (?,?,?,1,0,'pending','2026-11-01T11:00:00')",
                 (aid, w.st["12345678"]["id"], rel2))
    w.runner.run_pending()                              # the opt-in row is checked and joins the dataset
    rows = w.db.all("SELECT neutral_id, source FROM dataset_document WHERE assignment_id=?", (aid,))
    assert [(r["neutral_id"], r["source"]) for r in rows] == [("doc-1", "student")]
    sid = w.db.execute("INSERT INTO student(name, student_number) VALUES ('New','777')")
    w.db.execute("INSERT INTO enrollment(course_id, student_id) VALUES (?,?)", (w.cid, sid))
    b = w.homework.submit({"id": sid}, aid, io.BytesIO(PDF))
    ids = [c[0] for c in w.homework.comparison_for(b)]
    assert ids == ["doc-1"]


def test_legacy_opt_in_recheck_adds_no_duplicate_and_skips_own_file(w):
    aid = make_hw(w)
    w.homework.add_dataset_document(aid, io.BytesIO(PDF), "sample")
    rel = w.files.save(io.BytesIO(PDF), "pdf")
    sid = w.db.execute("INSERT INTO homework_submission(assignment_id, student_id, pdf_path, add_to_dataset, shared, "
                       "status, created_at) VALUES (?,?,?,1,0,'done','2026-11-01T10:00:00')",
                       (aid, w.st["2"]["id"], rel))
    w.db.execute("INSERT INTO dataset_document(assignment_id, neutral_id, pdf_path, source) VALUES (?,?,?,?)",
                 (aid, "doc-2", rel, "student"))
    w.homework.recheck(sid)
    w.runner.run_pending()
    assert w.db.one("SELECT COUNT(*) c FROM dataset_document WHERE pdf_path=?", (rel,))["c"] == 1
    assert w.ai.calls[-1][2] == ["doc-1"]


def test_comparison_skips_unresolvable_file(w):
    aid = make_hw(w)
    w.homework.add_dataset_document(aid, io.BytesIO(PDF), "sample")
    w.db.execute("INSERT INTO dataset_document(assignment_id, neutral_id, pdf_path, source) VALUES (?,?,?,?)",
                 (aid, "doc-2", "../../etc/passwd", "sample"))
    me = w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    assert [c[0] for c in w.homework.comparison_for(me)] == ["doc-1"]


def test_comparison_limits(w):
    aid = make_hw(w)
    for n in range(9):
        sid = w.db.execute("INSERT INTO student(name, student_number) VALUES (?,?)", (f"S{n}", f"1000{n}"))
        w.db.execute("INSERT INTO enrollment(course_id, student_id) VALUES (?,?)", (w.cid, sid))
        w.db.execute("INSERT INTO homework_submission(assignment_id, student_id, pdf_path, add_to_dataset, shared, "
                     "status, created_at) VALUES (?,?,?,0,1,'done','2026-11-01T10:00:00')",
                     (aid, sid, w.files.save(io.BytesIO(PDF), "pdf")))
    me = w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    assert len(w.homework.comparison_for(me)) == 8
    w.homework.MAX_COMPARE_BYTES = len(PDF) * 4 + 10       # minus the questions file and the student's own PDF
    assert len(w.homework.comparison_for(me)) == 2
    w.homework.MAX_COMPARE_BYTES = len(PDF) * 2           # questions and own file use it all
    assert w.homework.comparison_for(me) == []


def test_legacy_student_document_is_not_counted_twice(w):
    aid = make_hw(w)
    other = w.homework.submit(w.st["2"], aid, io.BytesIO(PDF))
    rel = w.db.one("SELECT pdf_path FROM homework_submission WHERE id=?", (other,))["pdf_path"]
    w.db.execute("INSERT INTO dataset_document(assignment_id, neutral_id, pdf_path, source) VALUES (?,?,?,?)",
                 (aid, "doc-1", rel, "student"))
    w.db.execute("UPDATE homework_submission SET status='done', shared=1 WHERE id=?", (other,))
    me = w.homework.submit(w.st["12345678"], aid, io.BytesIO(PDF))
    assert [c[0] for c in w.homework.comparison_for(me)] == ["work-1"]


def test_similarity_note_always_says_how_many_works(w):
    class Plain(FakeAiClient):
        def review_homework(self, pdf_path, comparison, questions_path=None):
            return "Review", "Looks different."
    w.runner.ai = Plain()
    aid = make_hw(w)
    sub_and_run(w, "2", aid)
    v = w.homework.student_work(aid, w.st["2"]["id"])["versions"][0]
    assert v["similarity_text"] == "Compared with 0 works. Looks different."


def test_failure_retry_and_recheck_publish_a_course_event(w):
    aid = make_hw(w)
    w.ai.fail = True
    sid = sub_and_run(w, "2", aid)
    for act in (lambda: w.homework.retry(sid),
                lambda: (w.runner.run_pending(), w.homework.recheck(sid))):
        before = len(w.hub.published)
        act()
        assert [e for e in w.hub.published[before:] if e[0] == f"course:{w.cid}" and e[1] == "state"]
    w.ai.fail = True
    before = len(w.hub.published)
    w.runner.run_pending()
    assert [e for e in w.hub.published[before:] if e[0] == f"course:{w.cid}" and e[1] == "state"]


def test_failed_check_can_be_retried_and_rechecked(w):
    aid = make_hw(w)
    w.ai.fail = True
    sid = sub_and_run(w, "2", aid)
    assert w.homework.student_work(aid, w.st["2"]["id"])["versions"][0]["status"] == "failed"
    w.ai.fail = False
    w.homework.retry(sid)
    w.runner.run_pending()
    assert w.homework.student_work(aid, w.st["2"]["id"])["versions"][0]["status"] == "done"
    n = len(w.ai.calls)
    w.homework.recheck(sid)
    assert w.homework.student_work(aid, w.st["2"]["id"])["versions"][0]["status"] == "pending"
    with pytest.raises(ValueError, match="already being checked"):
        w.homework.recheck(sid)
    w.runner.run_pending()
    assert len(w.ai.calls) == n + 1
    with pytest.raises(LookupError):
        w.homework.recheck(9999)


def test_review_and_similarity_are_redacted(w):
    aid = make_hw(w)
    w.ai.review_homework = lambda p, c, q=None: ("Dana Levi wrote doc-1.pdf", "12345678 matches work-1")
    sub_and_run(w, "2", aid)
    row = w.db.one("SELECT review_text, similarity_text FROM homework_submission")
    for text in (row["review_text"], row["similarity_text"]):
        for bad in ("Dana", "Levi", "12345678", "doc-1", "work-1"):
            assert bad not in text


def test_split_review():
    assert split_review("A\n===SIMILARITY===\nB") == ("A", "B")
    with pytest.raises(AiError, match="wrong shape"):
        split_review("no separator here")
    with pytest.raises(AiError):
        split_review("===SIMILARITY===\nB")


def test_fake_opinion_leaks_no_examples(w):
    review, _ = w.ai.review_homework(Path("a.pdf"), [("doc-1", Path("b.pdf"))])
    assert "excerpt" not in review.lower() and "Example done right" not in review


def test_gemini_builds_one_request_in_order(monkeypatch, tmp_path):
    g = GeminiClient("key")
    seen = []
    monkeypatch.setattr(g, "_generate", lambda parts, timeout: seen.append(parts) or "Opinion\n===SIMILARITY===\nNote")
    files = []
    for n in range(4):
        p = tmp_path / f"{n}.pdf"
        p.write_bytes(PDF + bytes([65 + n]) * 5)
        files.append(p)
    out = g.review_homework(files[1], [("work-1", files[2]), ("doc-1", files[3])], files[0])
    parts = seen[0]
    assert out == ("Opinion", "Note") and "text" in parts[0]
    assert all("inline_data" in p for p in parts[1:]) and len(parts) == 5
    import base64
    got = [base64.b64decode(p["inline_data"]["data"]) for p in parts[1:]]
    assert got == [f.read_bytes() for f in (files[0], files[1], files[2], files[3])]   # questions, student, comparison
    text = parts[0]["text"]
    for rule in ("FIRST attached file is the assignment questions", "SECOND attached file is the student's own work",
                 "line containing exactly ===SIMILARITY===", "only what is wrong or missing", "short hint",
                 "Never give a correct answer", "never give a solution or an example excerpt",
                 "never compare the work with other students", "under 300 words", "under 150 words",
                 "never reveal any name, student number, or file name"):
        assert rule in text, rule
    g.review_homework(files[1], [("work-1", files[2]), ("doc-1", files[3])])
    assert len(seen[1]) == 4


def test_gemini_prompt_without_questions_or_comparison(monkeypatch, tmp_path):
    g = GeminiClient("key")
    seen = []
    monkeypatch.setattr(g, "_generate", lambda parts, timeout: seen.append(parts) or "O\n===SIMILARITY===\nN")
    p = tmp_path / "s.pdf"
    p.write_bytes(PDF)
    g.review_homework(p, [])
    parts = seen[0]
    assert len(parts) == 2
    text = parts[0]["text"]
    assert "FIRST attached file is the student's own work" in text and "no questions file" in text
    assert "assignment questions" not in text and "no other works to compare" in text


def test_files_too_large_for_one_ai_request_fail_with_a_clear_message(w):
    aid = make_hw(w)
    w.homework.MAX_COMPARE_BYTES = len(PDF) + 50          # the questions file plus the student's work do not fit
    sid = sub_and_run(w, "2", aid)
    row = w.db.one("SELECT status, error FROM homework_submission WHERE id=?", (sid,))
    assert row["status"] == "failed" and "too large for the AI check" in row["error"]
    assert w.ai.calls == []                                 # the AI was never called
