import math
import re
from datetime import datetime
from pathlib import Path

from .clock import from_str, to_str

MAX_VERSIONS = 5


class HomeworkRejected(ValueError):
    """An upload refused by a rule, not for a bad file. `code` is "deadline_passed" or "version_limit"."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _norm_deadline(value):
    try:
        parsed = datetime.fromisoformat(str(value).strip())
    except ValueError:
        raise ValueError("the deadline is not a valid date and time") from None
    if parsed.tzinfo is not None:
        raise ValueError("the deadline must be a local date and time without a time zone")
    return to_str(parsed.replace(microsecond=0))


class HomeworkService:
    MAX_COMPARE_FILES = 8
    MAX_COMPARE_BYTES = 14 * 1024 * 1024        # raw PDF in one request: questions, student work and comparison

    def __init__(self, db, clock, files, hub):
        self.db = db
        self.clock = clock
        self.files = files
        self.hub = hub

    def create_assignment(self, course_id, title, questions_file, deadline):
        title = (title or "").strip()
        if not title:
            raise ValueError("a title is required")
        if questions_file is None:
            raise ValueError("a questions file is required")
        if not (deadline or "").strip():
            raise ValueError("a deadline is required")
        deadline = _norm_deadline(deadline)
        if not self.db.one("SELECT 1 FROM course WHERE id=?", (course_id,)):
            raise ValueError("unknown course")
        rel = self.files.save(questions_file, "pdf")
        try:
            aid = self.db.execute("INSERT INTO homework_assignment(course_id, title, questions_path, deadline) "
                                  "VALUES (?,?,?,?)", (course_id, title, rel, deadline))
        except BaseException:
            self.files.delete(rel)
            raise
        self.hub.publish(f"course:{course_id}", "state", {})
        return aid

    def update_assignment(self, assignment_id, title=None, questions_file=None, deadline=None):
        a = self.db.one("SELECT * FROM homework_assignment WHERE id=?", (assignment_id,))
        if not a:
            raise ValueError("unknown assignment")
        if title is not None:
            title = title.strip()
            if not title:
                raise ValueError("a title is required")
        if deadline is not None:
            deadline = _norm_deadline(deadline)
        new_rel = self.files.save(questions_file, "pdf") if questions_file is not None else None
        try:
            with self.db.transaction():
                if title is not None:
                    self.db.execute("UPDATE homework_assignment SET title=? WHERE id=?", (title, assignment_id))
                if deadline is not None:
                    self.db.execute("UPDATE homework_assignment SET deadline=? WHERE id=?", (deadline, assignment_id))
                if new_rel is not None:
                    self.db.execute("UPDATE homework_assignment SET questions_path=? WHERE id=?",
                                    (new_rel, assignment_id))
        except BaseException:
            if new_rel:
                self.files.delete(new_rel)
            raise
        if new_rel and a["questions_path"]:
            self.files.delete(a["questions_path"])
        self.hub.publish(f"course:{a['course_id']}", "state", {})

    def questions_path(self, assignment_id, student=None) -> Path:
        a = self.db.one("SELECT * FROM homework_assignment WHERE id=?", (assignment_id,))
        if not a:
            raise LookupError("unknown assignment")
        if student is not None and not self.db.one(
                "SELECT 1 FROM enrollment WHERE course_id=? AND student_id=?", (a["course_id"], student["id"])):
            raise PermissionError("not enrolled in this course")
        if not a["questions_path"]:
            raise LookupError("this assignment has no questions file")
        return self.files.path_of(a["questions_path"])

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

    def submit(self, student, assignment_id, fileobj):
        a = self.db.one("SELECT * FROM homework_assignment WHERE id=?", (assignment_id,))
        if not a:
            raise ValueError("unknown assignment")
        if not self.db.one("SELECT 1 FROM enrollment WHERE course_id=? AND student_id=?", (a["course_id"], student["id"])):
            raise PermissionError("not enrolled in this course")
        rel = self.files.save(fileobj, "pdf")
        try:
            with self.db.transaction():                   # deadline check, count and insert are one step
                a = self.db.one("SELECT * FROM homework_assignment WHERE id=?", (assignment_id,))
                now = self.clock.now()
                if a["deadline"]:                         # legacy assignments have neither a deadline nor a cap
                    if now > from_str(a["deadline"]):
                        raise HomeworkRejected("deadline_passed", "The deadline for this assignment has passed.")
                    used = self.db.one("SELECT COUNT(*) c FROM homework_submission WHERE assignment_id=? "
                                       "AND student_id=? AND status != 'failed'", (assignment_id, student["id"]))["c"]
                    if used >= MAX_VERSIONS:
                        raise HomeworkRejected("version_limit",
                                               f"You have used all {MAX_VERSIONS} uploads for this assignment.")
                return self.db.execute(
                    "INSERT INTO homework_submission(assignment_id, student_id, pdf_path, add_to_dataset, shared, "
                    "created_at) VALUES (?,?,?,0,1,?)", (assignment_id, student["id"], rel, to_str(now)))
        except BaseException:
            self.files.delete(rel)
            raise

    def version_of(self, submission_id) -> int:
        row = self.db.one("SELECT assignment_id, student_id FROM homework_submission WHERE id=?", (submission_id,))
        if not row:
            raise LookupError("unknown submission")
        return self.db.one("SELECT COUNT(*) c FROM homework_submission WHERE assignment_id=? AND student_id=? "
                           "AND id<=?", (row["assignment_id"], row["student_id"], submission_id))["c"]

    def set_grade(self, assignment_id, student_id, grade, comment="", submission_id=None):
        if isinstance(grade, bool) or not isinstance(grade, (int, float)):
            raise ValueError("the grade must be a number")
        try:
            ok = math.isfinite(grade) and 0 <= grade <= 100
        except OverflowError:                              # an int too large for a float
            ok = False
        if not ok:
            raise ValueError("the grade must be from 0 to 100")
        grade = round(float(grade), 1)
        comment = (comment or "").strip()
        if len(comment) > 1000:
            raise ValueError("the comment is too long (1000 characters at most)")
        a = self.db.one("SELECT course_id FROM homework_assignment WHERE id=?", (assignment_id,))
        if not a:
            raise ValueError("unknown assignment")
        if submission_id is None:
            row = self.db.one("SELECT MAX(id) id FROM homework_submission WHERE assignment_id=? AND student_id=? "
                              "AND status='done'", (assignment_id, student_id))
            submission_id = row["id"]
            if submission_id is None:
                raise ValueError("there is no finished version to grade yet")
        elif not self.db.one("SELECT 1 FROM homework_submission WHERE id=? AND assignment_id=? AND student_id=? "
                             "AND status='done'", (submission_id, assignment_id, student_id)):
            raise ValueError("that version is not a finished version of this student and assignment")
        self.db.execute(
            "INSERT INTO homework_grade(assignment_id, student_id, grade, comment, submission_id, graded_at) "
            "VALUES (?,?,?,?,?,?) ON CONFLICT(assignment_id, student_id) DO UPDATE SET grade=excluded.grade, "
            "comment=excluded.comment, submission_id=excluded.submission_id, graded_at=excluded.graded_at",
            (assignment_id, student_id, grade, comment, submission_id, to_str(self.clock.now())))
        self.hub.publish(f"course:{a['course_id']}", "state", {})

    def _grade_view(self, assignment_id, student_id):
        g = self.db.one("SELECT grade, comment, submission_id FROM homework_grade WHERE assignment_id=? "
                        "AND student_id=?", (assignment_id, student_id))
        if not g:
            return None
        latest = self.db.one("SELECT COUNT(*) c FROM homework_submission WHERE assignment_id=? AND student_id=?",
                             (assignment_id, student_id))["c"]
        return {"grade": g["grade"], "comment": g["comment"], "version": self.version_of(g["submission_id"]),
                "latest_version": latest}

    def submission_file(self, submission_id, student=None):
        row = self.db.one("SELECT student_id, pdf_path FROM homework_submission WHERE id=?", (submission_id,))
        if not row:
            raise LookupError("unknown submission")
        if student is not None and row["student_id"] != student["id"]:
            raise PermissionError("this is not your submission")
        return self.files.path_of(row["pdf_path"]), self.version_of(submission_id)

    def reset_running(self):
        self.db.execute("UPDATE homework_submission SET status='pending' WHERE status='running'")

    def claim_next(self):
        with self.db.transaction():
            row = self.db.one("SELECT * FROM homework_submission WHERE status='pending' ORDER BY id LIMIT 1")
            if row:
                self.db.execute("UPDATE homework_submission SET status='running' WHERE id=?", (row["id"],))
        return row

    def comparison_for(self, submission_id):
        """[(neutral_id, path)] the AI compares one version with: sample and legacy opt-in documents, then the
        latest finished shared version of every other student. Capped by file count and total size."""
        sub = self.db.one("SELECT assignment_id, student_id, pdf_path FROM homework_submission WHERE id=?",
                          (submission_id,))
        if not sub:
            raise LookupError("unknown submission")
        aid = sub["assignment_id"]
        budget = self.MAX_COMPARE_BYTES            # the questions file and the student's own PDF use part of it
        try:
            budget -= self.files.path_of(sub["pdf_path"]).stat().st_size
        except (OSError, ValueError):
            pass
        qrow = self.db.one("SELECT questions_path FROM homework_assignment WHERE id=?", (aid,))
        if qrow and qrow["questions_path"]:
            try:
                budget -= self.files.path_of(qrow["questions_path"]).stat().st_size
            except (OSError, ValueError):
                pass
        budget = max(budget, 0)
        own = {r["pdf_path"] for r in self.db.all(           # never compare a student with their own files
            "SELECT pdf_path FROM homework_submission WHERE assignment_id=? AND student_id=?",
            (aid, sub["student_id"]))}
        candidates = [("doc", r["neutral_id"], r["pdf_path"]) for r in self.db.all(
            "SELECT d.neutral_id, d.pdf_path FROM dataset_document d WHERE d.assignment_id=? "
            "AND NOT (d.source='student' AND EXISTS (SELECT 1 FROM homework_submission o WHERE o.pdf_path=d.pdf_path "
            "AND EXISTS (SELECT 1 FROM homework_submission x WHERE x.assignment_id=d.assignment_id "
            "AND x.student_id=o.student_id AND x.status='done' AND x.shared=1))) ORDER BY d.id DESC", (aid,))
            if r["pdf_path"] not in own]
        candidates += [("work", None, r["pdf_path"]) for r in self.db.all(
            "SELECT s.pdf_path FROM homework_submission s WHERE s.assignment_id=? AND s.student_id != ? "
            "AND s.status='done' AND s.shared=1 AND s.id = (SELECT MAX(x.id) FROM homework_submission x "
            "WHERE x.assignment_id=s.assignment_id AND x.student_id=s.student_id AND x.status='done' "
            "AND x.shared=1) ORDER BY s.id DESC", (aid, sub["student_id"]))]
        out, total, works = [], 0, 0
        for kind, nid, rel in candidates:
            if len(out) >= self.MAX_COMPARE_FILES:
                break
            try:
                path = self.files.path_of(rel)
                size = path.stat().st_size
            except (OSError, ValueError):
                continue
            if total + size > budget:
                continue
            if kind == "work":
                works += 1
                nid = f"work-{works}"
            out.append((nid, path))
            total += size
        return out

    def mark_done(self, submission_id, review_text, similarity_text=""):
        sub = self.db.one("SELECT * FROM homework_submission WHERE id=?", (submission_id,))
        with self.db.transaction():
            self.db.execute("UPDATE homework_submission SET status='done', review_text=?, similarity_text=?, "
                            "error=NULL WHERE id=?", (review_text, similarity_text, submission_id))
        if sub["add_to_dataset"] and not self.db.one(     # legacy rows only; never twice for the same file
                "SELECT 1 FROM dataset_document WHERE assignment_id=? AND pdf_path=?",
                (sub["assignment_id"], sub["pdf_path"])):
            self._insert_dataset(sub["assignment_id"], sub["pdf_path"], "student")
        c = self.db.one("SELECT course_id FROM homework_assignment WHERE id=?", (sub["assignment_id"],))
        self.hub.publish(f"course:{c['course_id']}", "state", {})
        self.hub.publish("lecturer", "ai_job", {})

    def _publish_state(self, submission_id):
        c = self.db.one("SELECT a.course_id FROM homework_submission s JOIN homework_assignment a "
                        "ON a.id=s.assignment_id WHERE s.id=?", (submission_id,))
        if c:
            self.hub.publish(f"course:{c['course_id']}", "state", {})

    def mark_failed(self, submission_id, error):
        self.db.execute("UPDATE homework_submission SET status='failed', error=? WHERE id=?",
                        (str(error)[:300], submission_id))
        self._publish_state(submission_id)
        self.hub.publish("lecturer", "ai_job", {})

    def retry(self, submission_id):
        n = self.db.rowcount("UPDATE homework_submission SET status='pending', error=NULL "
                             "WHERE id=? AND status='failed'", (submission_id,))
        if not n:
            raise ValueError("only a failed review can be retried")
        self._publish_state(submission_id)

    def recheck(self, submission_id):
        if not self.db.one("SELECT 1 FROM homework_submission WHERE id=?", (submission_id,)):
            raise LookupError("unknown submission")
        n = self.db.rowcount("UPDATE homework_submission SET status='pending', error=NULL "
                             "WHERE id=? AND status IN ('done','failed')", (submission_id,))
        if not n:
            raise ValueError("this version is already being checked")
        self._publish_state(submission_id)

    def redact(self, text):
        """Second line of defence: remove names, long numbers and document ids that slipped into a review."""
        for r in self.db.all("SELECT name, student_number FROM student"):
            if len(r["name"]) >= 3:
                text = re.sub(re.escape(r["name"]), "another student", text, flags=re.I)
            if len(r["student_number"]) >= 5:
                text = text.replace(r["student_number"], "[removed]")
        text = re.sub(r"\b(doc|work)-\d+(\.pdf)?\b", "another student's work", text, flags=re.I)
        return text

    # ---- reading ----------------------------------------------------------------------------------
    def assignments_for_student(self, student):
        out = []
        now = self.clock.now()
        for a in self.db.all(
                "SELECT a.* FROM homework_assignment a JOIN enrollment e ON e.course_id=a.course_id "
                "WHERE e.student_id=? ORDER BY a.id DESC", (student["id"],)):
            rows = self.db.all("SELECT id, status, review_text, created_at FROM homework_submission "
                               "WHERE assignment_id=? AND student_id=? ORDER BY id", (a["id"], student["id"]))
            used = sum(1 for s in rows if s["status"] != "failed")
            legacy = not a["deadline"]
            closed = (not legacy) and now > from_str(a["deadline"])
            full = (not legacy) and used >= MAX_VERSIONS
            block = "deadline_passed" if closed else "version_limit" if full else None
            subs = [{"id": s["id"], "version": i,
                     "status": "pending" if s["status"] == "running" else s["status"],
                     "review": s["review_text"] if s["status"] == "done" else None,
                     "error": "The review failed. Try uploading again." if s["status"] == "failed" else None,
                     "created_at": s["created_at"]} for i, s in enumerate(rows, 1)]
            out.append({"id": a["id"], "title": a["title"], "course_id": a["course_id"],
                        "deadline": a["deadline"], "closed": closed, "has_questions": bool(a["questions_path"]),
                        "versions_used": used, "max_versions": None if legacy else MAX_VERSIONS,
                        "can_upload": block is None, "block": block,
                        "submissions": subs[::-1], "grade": self._grade_view(a["id"], student["id"])})
        return out

    def assignments_for_lecturer(self, course_id):
        out = []
        for a in self.db.all("SELECT * FROM homework_assignment WHERE course_id=? ORDER BY id DESC", (course_id,)):
            ds = self.db.all("SELECT neutral_id, source FROM dataset_document WHERE assignment_id=? ORDER BY id",
                             (a["id"],))
            students = []
            for r in self.db.all(
                    "SELECT s.id, s.name FROM student s WHERE s.id IN (SELECT student_id FROM homework_submission "
                    "WHERE assignment_id=?) ORDER BY s.name", (a["id"],)):
                subs = self.db.all("SELECT status FROM homework_submission WHERE assignment_id=? AND student_id=? "
                                   "ORDER BY id", (a["id"], r["id"]))
                last = subs[-1]["status"]
                students.append({"student_id": r["id"], "name": r["name"], "versions": len(subs),
                                 "latest_status": "pending" if last == "running" else last,
                                 "grade": self._grade_view(a["id"], r["id"])})
            out.append({"id": a["id"], "title": a["title"], "deadline": a["deadline"],
                        "has_questions": bool(a["questions_path"]), "dataset": [dict(d) for d in ds],
                        "students": students})
        return out

    def student_work(self, assignment_id, student_id):
        st = self.db.one("SELECT id, name FROM student WHERE id=?", (student_id,))
        if not st or not self.db.one("SELECT 1 FROM homework_assignment WHERE id=?", (assignment_id,)):
            raise LookupError("unknown assignment or student")
        rows = self.db.all("SELECT id, status, review_text, similarity_text, error, created_at "
                           "FROM homework_submission WHERE assignment_id=? AND student_id=? ORDER BY id",
                           (assignment_id, student_id))
        return {"student_id": st["id"], "name": st["name"], "grade": self._grade_view(assignment_id, student_id),
                "versions": [{"id": r["id"], "version": i, "status": r["status"], "review_text": r["review_text"],
                              "similarity_text": r["similarity_text"], "error": r["error"],
                              "created_at": r["created_at"]} for i, r in enumerate(rows, 1)]}
