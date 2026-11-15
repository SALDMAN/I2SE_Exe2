from .clock import to_str


class CommentService:
    MAX_LEN = 500

    def __init__(self, db, clock, hub):
        self.db = db
        self.clock = clock
        self.hub = hub

    def send(self, student, course_id, text):
        """Private to the lecturer. Stored even when no session is open (FR-7.3)."""
        text = (text or "").strip()
        if not text:
            raise ValueError("write something first")
        if len(text) > self.MAX_LEN:
            raise ValueError(f"comments are limited to {self.MAX_LEN} characters")
        if not self.db.one("SELECT 1 FROM enrollment WHERE course_id=? AND student_id=?", (course_id, student["id"])):
            raise PermissionError("not enrolled in this course")
        s = self.db.one("SELECT id FROM session WHERE course_id=? AND status='open' ORDER BY id DESC LIMIT 1",
                        (course_id,))
        cid = self.db.execute(
            "INSERT INTO comment(course_id, session_id, student_id, text, created_at) VALUES (?,?,?,?,?)",
            (course_id, s["id"] if s else None, student["id"], text, to_str(self.clock.now())))
        self.hub.publish("lecturer", "comment", {"id": cid})
        return cid

    def list(self, course_id):
        """For the lecturer: with author names."""
        return [dict(r) for r in self.db.all(
            "SELECT c.id, c.text, c.created_at, c.popped_up, c.session_id, s.name AS author "
            "FROM comment c JOIN student s ON s.id=c.student_id WHERE c.course_id=? ORDER BY c.id DESC LIMIT 200",
            (course_id,))]

    def pop_up(self, comment_id):
        c = self.db.one("SELECT * FROM comment WHERE id=?", (comment_id,))
        if not c:
            raise ValueError("unknown comment")
        # only one pop-up at a time in a course
        self.db.execute("UPDATE comment SET popped_up=2 WHERE course_id=? AND popped_up=1", (c["course_id"],))
        self.db.execute("UPDATE comment SET popped_up=1 WHERE id=?", (comment_id,))
        self.hub.publish(f"course:{c['course_id']}", "popup", {"id": comment_id, "text": c["text"]})   # no author

    def dismiss(self, comment_id):
        c = self.db.one("SELECT * FROM comment WHERE id=?", (comment_id,))
        if not c:
            raise ValueError("unknown comment")
        self.db.execute("UPDATE comment SET popped_up=2 WHERE id=?", (comment_id,))
        self.hub.publish(f"course:{c['course_id']}", "popup_dismiss", {"id": comment_id})

    def active_popups(self, student):
        """Text only, never the author (FR-7.6)."""
        return [dict(r) for r in self.db.all(
            "SELECT c.id, c.text FROM comment c JOIN enrollment e ON e.course_id=c.course_id "
            "WHERE e.student_id=? AND c.popped_up=1", (student["id"],))]
