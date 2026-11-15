from .clock import to_str


class SummaryService:
    def __init__(self, db, clock, files, hub):
        self.db = db
        self.clock = clock
        self.files = files
        self.hub = hub

    def upload_video(self, session_id, fileobj):
        s = self.db.one("SELECT * FROM session WHERE id=? AND status!='cancelled'", (session_id,))
        if not s:
            raise ValueError("unknown or cancelled session")
        rel = self.files.save(fileobj, "video")
        old = self.db.one("SELECT * FROM lecture_summary WHERE session_id=?", (session_id,))
        if old:
            self.files.delete(old["video_path"])
            self.db.execute("DELETE FROM lecture_summary WHERE id=?", (old["id"],))
        sid = self.db.execute("INSERT INTO lecture_summary(session_id, video_path, created_at) VALUES (?,?,?)",
                              (session_id, rel, to_str(self.clock.now())))
        self.hub.publish(f"course:{s['course_id']}", "state", {})
        return sid

    def retry(self, summary_id):
        n = self.db.rowcount("UPDATE lecture_summary SET status='pending', error=NULL WHERE id=? AND status='failed'",
                             (summary_id,))
        if not n:
            raise ValueError("only a failed summary can be retried")

    def reset_running(self):
        self.db.execute("UPDATE lecture_summary SET status='pending' WHERE status='running'")

    def claim_next(self):
        with self.db.transaction():
            row = self.db.one("SELECT * FROM lecture_summary WHERE status='pending' ORDER BY id LIMIT 1")
            if row:
                self.db.execute("UPDATE lecture_summary SET status='running' WHERE id=?", (row["id"],))
        return row

    def _course_of(self, summary_id):
        return self.db.one("SELECT s.course_id FROM lecture_summary l JOIN session s ON s.id=l.session_id "
                           "WHERE l.id=?", (summary_id,))["course_id"]

    def mark_done(self, summary_id, text):
        self.db.execute("UPDATE lecture_summary SET status='done', summary_text=?, error=NULL WHERE id=?",
                        (text, summary_id))
        self.hub.publish(f"course:{self._course_of(summary_id)}", "state", {})
        self.hub.publish("lecturer", "ai_job", {})

    def mark_failed(self, summary_id, error):
        self.db.execute("UPDATE lecture_summary SET status='failed', error=? WHERE id=?", (str(error)[:300], summary_id))
        self.hub.publish("lecturer", "ai_job", {})

    def list_for_student(self, student, course_id):
        if not self.db.one("SELECT 1 FROM enrollment WHERE course_id=? AND student_id=?", (course_id, student["id"])):
            raise PermissionError("not enrolled in this course")
        return self._list(course_id, student_view=True)

    def list_for_lecturer(self, course_id):
        return self._list(course_id, student_view=False)

    def _list(self, course_id, student_view):
        out = []
        for r in self.db.all(
                "SELECT s.id AS session_id, s.start, l.id AS summary_id, l.status, l.summary_text, l.error "
                "FROM session s LEFT JOIN lecture_summary l ON l.session_id=s.id "
                "WHERE s.course_id=? AND s.status!='cancelled' ORDER BY s.id DESC", (course_id,)):
            if student_view and r["summary_id"] is None:
                continue                                  # no recording yet: nothing to show
            status = r["status"]
            if student_view and status == "running":
                status = "pending"
            out.append({"session_id": r["session_id"], "start": r["start"], "summary_id": r["summary_id"],
                        "status": status, "text": r["summary_text"] if status == "done" else None,
                        "error": None if student_view else r["error"]})
        return out

    def recording_path(self, summary_id, student=None):
        """Download access check (FR-9.8): lecturer (student=None) or an enrolled student."""
        r = self.db.one("SELECT l.video_path, s.course_id FROM lecture_summary l JOIN session s ON s.id=l.session_id "
                        "WHERE l.id=?", (summary_id,))
        if not r:
            raise LookupError("no such recording")
        if student is not None and not self.db.one(
                "SELECT 1 FROM enrollment WHERE course_id=? AND student_id=?", (r["course_id"], student["id"])):
            raise PermissionError("not enrolled in this course")
        return self.files.path_of(r["video_path"])
