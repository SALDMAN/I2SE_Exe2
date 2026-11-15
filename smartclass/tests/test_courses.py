import pytest

from app.courses import CourseService


@pytest.fixture
def svc(db, clock):
    return CourseService(db, clock)


def test_create_course_defaults_and_validation(svc, db):
    cid = svc.create_course("OOP")
    c = db.one("SELECT * FROM course WHERE id=?", (cid,))
    assert (c["m"], c["n"], c["window_seconds"]) == (4, 3, 60)
    with pytest.raises(ValueError):
        svc.create_course("X", m=2, n=3)
    with pytest.raises(ValueError):
        svc.create_course("  ")


def test_lecture_needs_radius_with_point(svc):
    cid = svc.create_course("OOP")
    with pytest.raises(ValueError):
        svc.add_lecture(cid, 1, "09:00", "10:00", lat=32.0, lng=35.0)
    with pytest.raises(ValueError):
        svc.add_lecture(cid, 1, "09:00", "10:00", lat=95, lng=35.0, radius_m=50)
    with pytest.raises(ValueError):
        svc.add_lecture(cid, 1, "10:00", "09:00")
    assert svc.add_lecture(cid, 1, "09:00", "10:00", 32.0, 35.0, 50)
    assert svc.add_lecture(cid, 2, "09:00", "10:00")        # no location: everyone taps


def test_csv_import_all_or_nothing(svc, db):
    cid = svc.create_course("OOP")
    assert svc.import_students(cid, "student_number,name\n1,Ann\n2,Bob\n") == 2
    with pytest.raises(ValueError, match="row 3"):
        svc.import_students(cid, "3,Cy\n4,Di\n5\n")
    assert db.one("SELECT COUNT(*) c FROM student")["c"] == 2
    with pytest.raises(ValueError, match="twice"):
        svc.import_students(cid, "7,A\n7,B\n")


def test_csv_import_handles_hebrew_and_bom(svc):
    cid = svc.create_course("OOP")
    assert svc.import_students(cid, "﻿1,דנה לוי\n") == 1
    assert svc.list_students(cid)[0]["name"] == "דנה לוי"


def test_register_relogin_and_new_device(svc):
    cid = svc.create_course("OOP")
    svc.import_students(cid, "1,Ann")
    r, tok, login1 = svc.register_device("1")
    assert r == "registered" and tok
    assert svc.student_from_cookies(tok, login1)["student_number"] == "1"
    # same device logs in again: old login stops working (FR-2.4)
    r, tok2, login2 = svc.register_device("1", cookie_token=tok)
    assert r == "relogin" and tok2 == tok
    assert svc.student_from_cookies(tok, login1) is None
    assert svc.student_from_cookies(tok, login2) is not None
    # another device is blocked until approval (FR-2.3)
    assert svc.register_device("1")[0] == "needs_approval"
    sid = svc.list_students(cid)[0]["id"]
    svc.approve_new_device(sid)
    assert svc.student_from_cookies(tok, login2) is None
    assert svc.register_device("1")[0] == "registered"


def test_unknown_student_cannot_register(svc):
    assert svc.register_device("999")[0] == "unknown"
    assert svc.student_from_cookies(None, None) is None
