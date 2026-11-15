import re

from .clock import to_str


class HomeworkService:
    def __init__(self, db, clock, files, hub):
        self.db = db
        self.clock = clock
        self.files = files
        self.hub = hub

    def create_assignment(self, course_id, title):
        title = (title or "").strip()
        if not title:
            raise ValueError("a title is required")
        if not self.db.one("SELECT 1 FROM course WHERE id=?", (course_id,)):
            raise ValueError("unknown course")
        aid = self.db.execute("INSERT INTO homework_assignment(course_id, title) VALUES (?,?)", (course_id, title))
        self.hub.publish(f"course:{course_id}", "state", {})
        return aid

    def _next_neutral_id(self, assignment_id):
        rows = self.db.all("SELECT neutral_id FROM dataset_document WHERE assignment_id=?", (assignment_id,))
        nums = [int(r["neutral_id"].split("-")[1]) for r in rows]
        return f"doc-{max(nums, default=0) + 1}"

    def add_dataset_document(self, assignment_id, fileobj, source="sample"):
        if not self.db.one("SELECT 1 FROM homework_assignment WHERE id=?", (assignment_id,)):
            raise ValueError("unknown assignment")
        rel = self.files.save(fileobj, "pdf")
        return self._insert_dataset(assignment_id, rel, source)

    def _insert_dataset(self, assignment_id, rel, source):
        with self.db.transaction():
            nid = self._next_neutral_id(assignment_id)
            self.db.execute("INSERT INTO dataset_document(assignment_id, neutral_id, pdf_path, source) VALUES (?,?,?,?)",
                            (assignment_id, nid, rel, source))
        return nid

    def dataset_for(self, assignment_id):
        """[(neutral_id, absolute path)] — the only view of the dataset anyone gets (AI and lecturer side)."""
        return [(r["neutral_id"], self.files.path_of(r["pdf_path"])) for r in self.db.all(
            "SELECT neutral_id, pdf_path FROM dataset_document WHERE assignment_id=? ORDER BY id", (assignment_id,))]

    def submit(self, student, assignment_id, fileobj, add_to_dataset=False):
        a = self.db.one("SELECT * FROM homework_assignment WHERE id=?", (assignment_id,))
        if not a:
            raise ValueError("unknown assignment")
        if not self.db.one("SELECT 1 FROM enrollment WHERE course_id=? AND student_id=?", (a["course_id"], student["id"])):
            raise PermissionError("not enrolled in this course")
        rel = self.files.save(fileobj, "pdf")
        return self.db.execute(
            "INSERT INTO homework_submission(assignment_id, student_id, pdf_path, add_to_dataset, created_at) "
            "VALUES (?,?,?,?,?)", (assignment_id, student["id"], rel, 1 if add_to_dataset else 0,
                                   to_str(self.clock.now())))

    def reset_running(self):
        self.db.execute("UPDATE homework_submission SET status='pending' WHERE status='running'")

    def claim_next(self):
        with self.db.transaction():
            row = self.db.one("SELECT * FROM homework_submission WHERE status='pending' ORDER BY id LIMIT 1")
            if row:
                self.db.execute("UPDATE homework_submission SET status='running' WHERE id=?", (row["id"],))
        return row

    def mark_done(self, submission_id, text):
        sub = self.db.one("SELECT * FROM homework_submission WHERE id=?", (submission_id,))
        with self.db.transaction():
            self.db.execute("UPDATE homework_submission SET status='done', review_text=?, error=NULL WHERE id=?",
                            (text, submission_id))
        if sub["add_to_dataset"]:                         # only after the review, only with the opt-in
            self._insert_dataset(sub["assignment_id"], sub["pdf_path"], "student")
        c = self.db.one("SELECT course_id FROM homework_assignment WHERE id=?", (sub["assignment_id"],))
        self.hub.publish(f"course:{c['course_id']}", "state", {})
        self.hub.publish("lecturer", "ai_job", {})

    def mark_failed(self, submission_id, error):
        self.db.execute("UPDATE homework_submission SET status='failed', error=? WHERE id=?",
                        (str(error)[:300], submission_id))
        self.hub.publish("lecturer", "ai_job", {})

    def retry(self, submission_id):
        n = self.db.rowcount("UPDATE homework_submission SET status='pending', error=NULL "
                             "WHERE id=? AND status='failed'", (submission_id,))
        if not n:
            raise ValueError("only a failed review can be retried")

    def redact(self, text):
        """Second line of defence: remove names, long numbers and document ids that slipped into a review."""
        for r in self.db.all("SELECT name, student_number FROM student"):
            if len(r["name"]) >= 3:
                text = re.sub(re.escape(r["name"]), "another student", text, flags=re.I)
            if len(r["student_number"]) >= 5:
                text = text.replace(r["student_number"], "[removed]")
        text = re.sub(r"\bdoc-\d+(\.pdf)?\b", "another student's work", text, flags=re.I)
        return text

    # ---- reading ----------------------------------------------------------------------------------
    def assignments_for_student(self, student):
        out = []
        for a in self.db.all(
                "SELECT a.* FROM homework_assignment a JOIN enrollment e ON e.course_id=a.course_id "
                "WHERE e.student_id=? ORDER BY a.id DESC", (student["id"],)):
            subs = self.db.all("SELECT id, status, review_text, error, created_at, add_to_dataset "
                               "FROM homework_submission WHERE assignment_id=? AND student_id=? ORDER BY id DESC",
                               (a["id"], student["id"]))
            out.append({"id": a["id"], "title": a["title"], "course_id": a["course_id"],
                        "submissions": [{"id": s["id"], "status": "pending" if s["status"] == "running" else s["status"],
                                         "review": s["review_text"] if s["status"] == "done" else None,
                                         "error": "The review failed. Try uploading again." if s["status"] == "failed" else None,
                                         "created_at": s["created_at"], "in_dataset": bool(s["add_to_dataset"])}
                                        for s in subs]})
        return out

    def assignments_for_lecturer(self, course_id):
        out = []
        for a in self.db.all("SELECT * FROM homework_assignment WHERE course_id=? ORDER BY id DESC", (course_id,)):
            subs = self.db.all(
                "SELECT h.id, h.status, h.review_text, h.error, h.created_at, s.name FROM homework_submission h "
                "JOIN student s ON s.id=h.student_id WHERE h.assignment_id=? ORDER BY h.id DESC", (a["id"],))
            ds = self.db.all("SELECT neutral_id, source FROM dataset_document WHERE assignment_id=? ORDER BY id",
                             (a["id"],))
            out.append({"id": a["id"], "title": a["title"], "dataset": [dict(d) for d in ds],
                        "submissions": [dict(s) for s in subs]})
        return out
