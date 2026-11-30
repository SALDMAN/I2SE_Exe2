import re
import secrets

from . import csvio
from .clock import to_str
from .location import LocationChecker

TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class CourseService:
    def __init__(self, db, clock):
        self.db = db
        self.clock = clock

    # ---- courses and lectures -------------------------------------------------
    def create_course(self, name, m=4, n=3, window_seconds=60, online_url=""):
        name = (name or "").strip()
        if not name:
            raise ValueError("course name is required")
        if not (1 <= m <= 20):
            raise ValueError("M must be 1 to 20")
        if not (1 <= n <= m):
            raise ValueError("N must be 1 to M")
        if not (10 <= window_seconds <= 600):
            raise ValueError("window must be 10 to 600 seconds")
        online_url = self._clean_online_url(online_url)
        return self.db.execute("INSERT INTO course(name, m, n, window_seconds, online_url) VALUES (?,?,?,?,?)",
                               (name, m, n, window_seconds, online_url))

    @staticmethod
    def _clean_online_url(text):
        text = (text or "").strip()
        if len(text) > 500:
            raise ValueError("the meeting link or code is too long (500 characters at most)")
        return text

    def set_online_url(self, course_id, online_url):
        online_url = self._clean_online_url(online_url)
        if not self.db.one("SELECT 1 FROM course WHERE id=?", (course_id,)):
            raise ValueError("unknown course")
        self.db.execute("UPDATE course SET online_url=? WHERE id=?", (online_url, course_id))

    def add_lecture(self, course_id, weekday, start_time, end_time, lat=None, lng=None, radius_m=None):
        if not self.db.one("SELECT 1 FROM course WHERE id=?", (course_id,)):
            raise ValueError("unknown course")
        if not (0 <= int(weekday) <= 6):
            raise ValueError("weekday must be 0 (Monday) to 6 (Sunday)")
        if not (TIME_RE.match(start_time or "") and TIME_RE.match(end_time or "")):
            raise ValueError("times must look like 09:30")
        if end_time <= start_time:
            raise ValueError("end time must be after start time")
        has_point = lat is not None or lng is not None
        if has_point:
            if not LocationChecker.valid(lat, lng):
                raise ValueError("latitude/longitude are not valid")
            if radius_m is None or float(radius_m) <= 0:
                raise ValueError("a radius in metres is required with a location")
            lat, lng, radius_m = float(lat), float(lng), float(radius_m)
        else:
            lat = lng = radius_m = None
        return self.db.execute(
            "INSERT INTO timetable_slot(course_id, weekday, start_time, end_time, lat, lng, radius_m) "
            "VALUES (?,?,?,?,?,?,?)", (course_id, int(weekday), start_time, end_time, lat, lng, radius_m))

    def list_courses(self):
        out = []
        for c in self.db.all("SELECT * FROM course ORDER BY id"):
            d = dict(c)
            d["slots"] = [dict(s) for s in self.db.all(
                "SELECT * FROM timetable_slot WHERE course_id=? ORDER BY weekday, start_time", (c["id"],))]
            d["students"] = self.db.one("SELECT COUNT(*) n FROM enrollment WHERE course_id=?", (c["id"],))["n"]
            out.append(d)
        return out

    # ---- students -----------------------------------------------------------------
    def import_students(self, course_id, text):
        return self.import_rows(course_id, csvio.parse_students(text))

    def import_rows(self, course_id, rows):
        """Enrol [(student_number, name)] in the course, all or nothing (the rows are already validated)."""
        if not self.db.one("SELECT 1 FROM course WHERE id=?", (course_id,)):
            raise ValueError("unknown course")
        with self.db.transaction():
            for number, name in rows:
                self.db.execute(
                    "INSERT INTO student(student_number, name) VALUES (?,?) "
                    "ON CONFLICT(student_number) DO UPDATE SET name=excluded.name", (number, name))
                sid = self.db.one("SELECT id FROM student WHERE student_number=?", (number,))["id"]
                self.db.execute("INSERT OR IGNORE INTO enrollment(course_id, student_id) VALUES (?,?)",
                                (course_id, sid))
        return len(rows)

    def list_students(self, course_id):
        return [dict(r) for r in self.db.all(
            "SELECT s.id, s.student_number, s.name, (s.device_token IS NOT NULL) AS registered "
            "FROM student s JOIN enrollment e ON e.student_id=s.id WHERE e.course_id=? "
            "ORDER BY s.student_number", (course_id,))]

    def courses_of(self, student_id):
        return [dict(r) for r in self.db.all(
            "SELECT c.* FROM course c JOIN enrollment e ON e.course_id=c.id WHERE e.student_id=? ORDER BY c.id",
            (student_id,))]

    def is_enrolled(self, student_id, course_id):
        return self.db.one("SELECT 1 FROM enrollment WHERE student_id=? AND course_id=?",
                           (student_id, course_id)) is not None

    # ---- devices ----------------------------------------------------------------------
    def register_device(self, student_number, cookie_token=None):
        """Returns (result, device_token, login_id). result: registered | relogin | needs_approval | unknown.
        A new login always replaces the previous login id (FR-2.4)."""
        s = self.db.one("SELECT * FROM student WHERE lower(student_number)=?",
                        ((student_number or "").strip().lower(),))
        if not s:
            return "unknown", None, None
        login_id = secrets.token_urlsafe(16)
        if s["device_token"] is None:
            token = secrets.token_urlsafe(32)
            self.db.execute("UPDATE student SET device_token=?, login_id=?, registered_at=? WHERE id=?",
                            (token, login_id, to_str(self.clock.now()), s["id"]))
            return "registered", token, login_id
        if cookie_token and secrets.compare_digest(cookie_token, s["device_token"]):
            self.db.execute("UPDATE student SET login_id=? WHERE id=?", (login_id, s["id"]))
            return "relogin", s["device_token"], login_id
        return "needs_approval", None, None

    def approve_new_device(self, student_id):
        """The lecturer lets the student register again from a new device."""
        self.db.execute("UPDATE student SET device_token=NULL, login_id=NULL WHERE id=?", (student_id,))

    def student_from_cookies(self, token, login_id):
        if not token or not login_id:
            return None
        s = self.db.one("SELECT * FROM student WHERE device_token=?", (token,))
        if not s or s["login_id"] is None or not secrets.compare_digest(s["login_id"], login_id):
            return None
        return s
