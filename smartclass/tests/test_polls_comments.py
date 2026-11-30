import json

import pytest

from app.attendance import AttendanceService
from app.comments import CommentService
from app.courses import CourseService
from app.polls import PollService


@pytest.fixture
def w(db, clock, hub, rng):
    courses = CourseService(db, clock)
    att = AttendanceService(db, clock, hub, rng)
    cid = courses.create_course("OOP")
    courses.add_lecture(cid, 1, "09:00", "10:00")
    courses.import_students(cid, "1,Ann\n2,Bob\n")
    courses.create_course("Other")
    for n in ("1", "2"):
        courses.register_device(n)
    st = {n: db.one("SELECT * FROM student WHERE student_number=?", (n,)) for n in ("1", "2")}
    courses.import_students(2, "3,Outsider")
    courses.register_device("3")
    st["3"] = db.one("SELECT * FROM student WHERE student_number='3'")
    return type("W", (), dict(db=db, clock=clock, hub=hub, att=att, cid=cid, st=st,
                              polls=PollService(db, clock, hub), comments=CommentService(db, clock, hub)))


def test_poll_needs_open_session(w):
    with pytest.raises(ValueError, match="no session"):
        w.polls.create_poll(w.cid, "Q?", ["a", "b"])


def test_poll_validation(w):
    w.att.open_due_sessions(w.clock.now())
    for bad in (dict(question="", options=["a", "b"]), dict(question="Q", options=["a"]),
                dict(question="Q", options=["a", ""]), dict(question="Q", options=list("abcdefg")),
                dict(question="Q", options=["a", "b"], correct_index=5)):
        with pytest.raises(ValueError):
            w.polls.create_poll(w.cid, **bad)


def test_quiz_secret_not_sent_while_open(w):
    w.att.open_due_sessions(w.clock.now())
    pid = w.polls.create_poll(w.cid, "2+2?", ["3", "4"], correct_index=1)
    ev = [e for e in w.hub.published if e[1] == "poll_open"][-1][2]
    assert "is_correct" not in json.dumps(ev) and "correct" not in json.dumps(ev)
    view = w.polls.student_view(w.st["1"])
    assert "correct" not in json.dumps(view) and view["open"][0]["id"] == pid


def test_vote_once_and_results_after_close(w):
    w.att.open_due_sessions(w.clock.now())
    pid = w.polls.create_poll(w.cid, "2+2?", ["3", "4"], correct_index=1)
    opts = w.polls.counts(pid)
    wrong, right = opts[0]["id"], opts[1]["id"]
    assert w.polls.vote(w.st["1"], pid, right)["result"] == "recorded"
    assert w.polls.vote(w.st["1"], pid, wrong)["result"] == "already_voted"
    assert w.polls.vote(w.st["2"], pid, wrong)["result"] == "recorded"
    w.polls.close_poll(pid)
    assert w.polls.vote(w.st["2"], pid, right)["reason"] == "poll_closed"
    v1 = w.polls.student_view(w.st["1"])["closed"][0]
    v2 = w.polls.student_view(w.st["2"])["closed"][0]
    assert v1["i_was_right"] is True and v2["i_was_right"] is False
    assert [o["votes"] for o in v1["options"]] == [1, 1]


def test_opinion_poll_has_no_right_or_wrong(w):
    w.att.open_due_sessions(w.clock.now())
    pid = w.polls.create_poll(w.cid, "Pace?", ["Fast", "Slow"])
    w.polls.vote(w.st["1"], pid, w.polls.counts(pid)[0]["id"])
    w.polls.close_poll(pid)
    v = w.polls.student_view(w.st["1"])["closed"][0]
    assert "i_was_right" not in v and all(o["correct"] is None for o in v["options"])


def test_non_enrolled_and_bad_option_rejected(w):
    w.att.open_due_sessions(w.clock.now())
    pid = w.polls.create_poll(w.cid, "Q?", ["a", "b"])
    oid = w.polls.counts(pid)[0]["id"]
    assert w.polls.vote(w.st["3"], pid, oid)["reason"] == "not_enrolled"
    assert w.polls.vote(w.st["1"], pid, 9999)["reason"] == "bad_option"


def test_one_open_poll_at_a_time_and_closed_when_session_ends(w):
    w.att.open_due_sessions(w.clock.now())
    pid = w.polls.create_poll(w.cid, "Q?", ["a", "b"])
    with pytest.raises(ValueError, match="close the open poll"):
        w.polls.create_poll(w.cid, "Q2?", ["a", "b"])
    from datetime import datetime
    w.clock.set(datetime(2026, 11, 10, 10, 0, 0))
    w.att.close_due_sessions(w.clock.now())
    w.polls.close_ended_polls(w.clock.now())
    assert w.db.one("SELECT status FROM poll WHERE id=?", (pid,))["status"] == "closed"


def test_comment_stored_without_session(w):
    cid = w.comments.send(w.st["1"], w.cid, "  please repeat slide 3  ")
    row = w.comments.list(w.cid)[0]
    assert row["id"] == cid and row["text"] == "please repeat slide 3"
    assert row["session_id"] is None and row["author"] == "Ann"


def test_comment_rules(w):
    with pytest.raises(ValueError):
        w.comments.send(w.st["1"], w.cid, "   ")
    with pytest.raises(ValueError):
        w.comments.send(w.st["1"], w.cid, "x" * 501)
    with pytest.raises(PermissionError):
        w.comments.send(w.st["3"], w.cid, "hi")


def test_popup_hides_author_and_dismisses(w):
    a = w.comments.send(w.st["1"], w.cid, "What is a mutex?")
    b = w.comments.send(w.st["2"], w.cid, "Second question")
    w.comments.pop_up(a)
    w.comments.pop_up(b)                                  # replaces the first
    ev = [e for e in w.hub.published if e[1] == "popup"][-1]
    assert ev[2] == {"id": b, "text": "Second question"}
    shown = w.comments.active_popups(w.st["1"])
    assert shown == [{"id": b, "text": "Second question"}]
    w.comments.dismiss(b)
    assert w.comments.active_popups(w.st["1"]) == []
    assert w.comments.active_popups(w.st["3"]) == []      # other course sees nothing


def test_student_poll_views_carry_course_id(w):
    w.att.open_due_sessions(w.clock.now())
    pid = w.polls.create_poll(w.cid, "Q?", ["a", "b"])
    assert w.polls.student_view(w.st["1"])["open"][0]["course_id"] == w.cid
    w.polls.close_poll(pid)
    assert w.polls.student_view(w.st["1"])["closed"][0]["course_id"] == w.cid
