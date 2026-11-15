import pytest

from app.db import IntegrityError
from app.location import LocationChecker


def test_response_unique_per_check_and_student(db):
    db.execute("INSERT INTO student(id, student_number, name) VALUES (1,'s1','A')")
    db.execute("INSERT INTO course(id, name) VALUES (1,'C')")
    db.execute("INSERT INTO session(id, course_id, day, start, \"end\") VALUES (1,1,'d','a','b')")
    db.execute("INSERT INTO spot_check(id, session_id, opens_at, closes_at) VALUES (1,1,'a','b')")
    db.execute("INSERT INTO response(spot_check_id, student_id, device_token, timestamp, method) VALUES (1,1,'t','x','tap')")
    with pytest.raises(IntegrityError):
        db.execute("INSERT INTO response(spot_check_id, student_id, device_token, timestamp, method) VALUES (1,1,'t','y','tap')")


def test_device_token_unique(db):
    db.execute("INSERT INTO student(student_number, name, device_token) VALUES ('s1','A','tok')")
    with pytest.raises(IntegrityError):
        db.execute("INSERT INTO student(student_number, name, device_token) VALUES ('s2','B','tok')")


def test_transaction_rolls_back(db):
    with pytest.raises(RuntimeError):
        with db.transaction():
            db.execute("INSERT INTO course(name) VALUES ('X')")
            raise RuntimeError
    assert db.one("SELECT COUNT(*) c FROM course")["c"] == 0


def test_haversine_known_distance():
    d = LocationChecker.distance_m(32.0, 35.0, 32.0, 35.001)
    assert 93 < d < 95          # 0.001 degree of longitude at 32N is about 94.3 m


@pytest.mark.parametrize("lat,lng", [(None, 1), ("x", 1), (float("nan"), 1), (91, 0), (0, 181)])
def test_invalid_coordinates_never_inside(lat, lng):
    point = {"lat": 32.0, "lng": 35.0, "radius_m": 50}
    assert LocationChecker().is_inside(lat, lng, point) == (False, None)


def test_point_without_radius_never_matches():
    assert LocationChecker().is_inside(32.0, 35.0, {"lat": 32.0, "lng": 35.0, "radius_m": None})[0] is False


def test_radius_boundary():
    c = LocationChecker()
    point = {"lat": 32.0, "lng": 35.0, "radius_m": 94.5}
    assert c.is_inside(32.0, 35.001, point)[0] is True
    assert c.is_inside(32.0, 35.0011, point)[0] is False
