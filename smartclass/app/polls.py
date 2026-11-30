from .clock import to_str
from .db import IntegrityError


class PollService:
    def __init__(self, db, clock, hub):
        self.db = db
        self.clock = clock
        self.hub = hub

    def create_poll(self, course_id, question, options, correct_index=None):
        """A quiz is a poll with one correct option (FR-8.1)."""
        question = (question or "").strip()
        options = [(o or "").strip() for o in (options or [])]
        if not question:
            raise ValueError("a question is required")
        if not (2 <= len(options) <= 6) or not all(options):
            raise ValueError("a poll needs 2 to 6 non-empty options")
        if correct_index is not None and not (0 <= int(correct_index) < len(options)):
            raise ValueError("the correct option is not one of the options")
        session = self.db.one("SELECT * FROM session WHERE course_id=? AND status='open' ORDER BY id DESC LIMIT 1",
                              (course_id,))
        if not session:
            raise ValueError("no session is open for this course")
        if self.db.one("SELECT 1 FROM poll WHERE session_id=? AND status='open'", (session["id"],)):
            raise ValueError("close the open poll first")
        with self.db.transaction():
            pid = self.db.execute("INSERT INTO poll(session_id, question, created_at) VALUES (?,?,?)",
                                  (session["id"], question, to_str(self.clock.now())))
            for i, text in enumerate(options):
                self.db.execute("INSERT INTO poll_option(poll_id, text, is_correct) VALUES (?,?,?)",
                                (pid, text, 1 if correct_index is not None and int(correct_index) == i else 0))
        self.hub.publish(f"course:{course_id}", "poll_open", self._public(pid))
        return pid

    def _public(self, poll_id):
        """What a student may see while the poll is open: no is_correct (FR-8.7)."""
        p = self.db.one("SELECT * FROM poll WHERE id=?", (poll_id,))
        opts = self.db.all("SELECT id, text FROM poll_option WHERE poll_id=? ORDER BY id", (poll_id,))
        return {"id": p["id"], "question": p["question"], "options": [dict(o) for o in opts]}

    def vote(self, student, poll_id, option_id):
        p = self.db.one("SELECT p.*, s.course_id FROM poll p JOIN session s ON s.id=p.session_id WHERE p.id=?",
                        (poll_id,))
        if not p:
            return {"result": "rejected", "reason": "unknown_poll"}
        if not self.db.one("SELECT 1 FROM enrollment WHERE course_id=? AND student_id=?",
                           (p["course_id"], student["id"])):
            return {"result": "rejected", "reason": "not_enrolled"}
        if p["status"] != "open":
            return {"result": "rejected", "reason": "poll_closed"}
        if not self.db.one("SELECT 1 FROM poll_option WHERE id=? AND poll_id=?", (option_id, poll_id)):
            return {"result": "rejected", "reason": "bad_option"}
        try:
            self.db.execute("INSERT INTO poll_vote(poll_id, student_id, option_id) VALUES (?,?,?)",
                            (poll_id, student["id"], option_id))
        except IntegrityError:
            return {"result": "already_voted"}
        self.hub.publish("lecturer", "poll_counts", {"poll_id": poll_id})
        return {"result": "recorded"}

    def counts(self, poll_id):
        """For the lecturer: votes per option and which one is correct."""
        return [dict(r) for r in self.db.all(
            "SELECT o.id, o.text, o.is_correct, COUNT(v.student_id) AS votes FROM poll_option o "
            "LEFT JOIN poll_vote v ON v.option_id=o.id WHERE o.poll_id=? GROUP BY o.id ORDER BY o.id", (poll_id,))]

    def close_poll(self, poll_id):
        p = self.db.one("SELECT p.*, s.course_id FROM poll p JOIN session s ON s.id=p.session_id WHERE p.id=?",
                        (poll_id,))
        if not p:
            raise ValueError("unknown poll")
        if p["status"] == "closed":
            return
        self.db.execute("UPDATE poll SET status='closed' WHERE id=?", (poll_id,))
        self.hub.publish(f"course:{p['course_id']}", "poll_closed", self._closed_view(poll_id, None))
        self.hub.publish("lecturer", "poll_counts", {"poll_id": poll_id})

    def close_ended_polls(self, now):
        for p in self.db.all("SELECT p.id FROM poll p JOIN session s ON s.id=p.session_id "
                             "WHERE p.status='open' AND s.status!='open'"):
            self.close_poll(p["id"])

    def _closed_view(self, poll_id, student_id):
        p = self.db.one("SELECT * FROM poll WHERE id=?", (poll_id,))
        opts = self.counts(poll_id)
        has_correct = any(o["is_correct"] for o in opts)
        mine = None
        if student_id is not None:
            v = self.db.one("SELECT option_id FROM poll_vote WHERE poll_id=? AND student_id=?", (poll_id, student_id))
            mine = v["option_id"] if v else None
        view = {"id": poll_id, "question": p["question"], "closed": True, "my_vote": mine,
                "options": [{"id": o["id"], "text": o["text"], "votes": o["votes"],
                             "correct": bool(o["is_correct"]) if has_correct else None} for o in opts]}
        if has_correct and mine is not None:
            view["i_was_right"] = any(o["id"] == mine and o["is_correct"] for o in opts)
        return view

    def student_view(self, student):
        """Open poll (secrets removed) and the most recent closed poll with results, per enrolled course."""
        out = {"open": [], "closed": []}
        for c in self.db.all("SELECT course_id FROM enrollment WHERE student_id=?", (student["id"],)):
            p = self.db.one(
                "SELECT p.id FROM poll p JOIN session s ON s.id=p.session_id "
                "WHERE s.course_id=? AND p.status='open' AND s.status='open' ORDER BY p.id DESC LIMIT 1",
                (c["course_id"],))
            if p:
                v = self._public(p["id"])
                v["course_id"] = c["course_id"]
                vote = self.db.one("SELECT option_id FROM poll_vote WHERE poll_id=? AND student_id=?",
                                   (p["id"], student["id"]))
                v["my_vote"] = vote["option_id"] if vote else None
                out["open"].append(v)
            last = self.db.one(
                "SELECT p.id FROM poll p JOIN session s ON s.id=p.session_id "
                "WHERE s.course_id=? AND p.status='closed' ORDER BY p.id DESC LIMIT 1", (c["course_id"],))
            if last:
                v = self._closed_view(last["id"], student["id"])
                v["course_id"] = c["course_id"]
                out["closed"].append(v)
        return out

    def lecturer_view(self, course_id):
        rows = self.db.all(
            "SELECT p.* FROM poll p JOIN session s ON s.id=p.session_id WHERE s.course_id=? "
            "ORDER BY p.id DESC LIMIT 10", (course_id,))
        return [{"id": p["id"], "question": p["question"], "status": p["status"],
                 "options": self.counts(p["id"])} for p in rows]
