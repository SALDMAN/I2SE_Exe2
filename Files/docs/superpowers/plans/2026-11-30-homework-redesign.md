# Homework Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give every homework assignment a questions PDF and a deadline, let students upload up to 5 checked versions, have the AI check each version against the questions and against other students' work, and let the lecturer read the work, read the AI's critique and similarity note, and send a grade.

**Architecture:** `HomeworkService` (`app/homework.py`) keeps all the rules (deadline, version cap, comparison set, grades, file access). `ai.py` gets one call that returns two texts. `jobs.py` feeds the AI the questions file and the comparison set. New columns arrive through `ADDED_COLUMNS` in `app/db.py`, the new grade table through `schema.sql`. Routes stay thin. Pages are vanilla JS on the existing course page and lecturer Homework tab.

**Tech Stack:** Python 3, FastAPI, SQLite through the `Database` helper, Jinja2, vanilla JS, pytest. No new packages.

**Spec:** `docs/superpowers/specs/2026-11-30-homework-redesign-design.md` (read it first; where this plan and the spec disagree, the spec wins).

All paths below are relative to `C:\OOP\Assignment2\smartclass` unless they start with `docs/`. Run tests from that folder with `python -m pytest -q`.

## Global Constraints

- PDF only, 10 MB limit, content-checked, random stored names, no public link: always through `FileService` (`app/files.py`).
- Time comes only from the injected `Clock`. Deadlines are stored as local time strings in the format `FMT = "%Y-%m-%dT%H:%M:%S"` from `app/clock.py`.
- The live database upgrades in place: new columns go in `ADDED_COLUMNS` (`app/db.py`), the new table in `app/schema.sql` with `CREATE TABLE IF NOT EXISTS`. No existing row may be dropped or changed. `tests/prev_schema.sql` is the fixture for upgrade tests.
- Maximum 5 versions per student and assignment. A version whose check failed does not count. Legacy assignments (no deadline) have no cap and never close.
- A student can upload while `now <= deadline`. After that the assignment is closed.
- The student-facing data must never contain `similarity_text`, another student's name, or any text of another student's work. The similarity note reaches the lecturer only.
- Names, emails, student numbers and file names are never sent to the AI. `redact()` runs over both AI texts before saving.
- One AI request carries at most 8 comparison files and 14 MB of raw PDF in total, including the questions file and the student's work.
- Errors: `ValueError` becomes HTTP 400, `PermissionError` 403, `LookupError` 404 (handlers already exist in `app/main.py`).
- Plain full sentences in all documents and user-facing text. No new Python packages.

## Review Focus

Inputs and conditions the spec implies but the feature tests would not otherwise hit, most likely first. Each has a test in the task named in brackets.

1. Two uploads by the same student at the same moment when 4 versions exist: only one gets in, the other is rejected with `version_limit`. [Task 1]
2. An upload at exactly the deadline second is accepted, one second later is rejected, and a rejected upload leaves no file on disk. [Task 1]
3. A grade of `NaN`, `101`, `-1`, `"abc"` or `true` is rejected; `87.55` is stored as one decimal; a comment of 1001 characters is rejected. [Task 3]
4. Another student asking for someone else's work file, and a student reading `/api/state`, never get the similarity note or another student's file. [Task 2 and Task 3]
5. The AI answer has no separator between the two texts: the check fails instead of showing comparison text to the student. [Task 2]

---

### Task 1: Assignments with a questions file and a deadline, and versions

**Files:**
- Modify: `app/db.py` (ADDED_COLUMNS), `app/homework.py`, `app/routes_lecturer.py:252-275`, `app/routes_student.py:120-124`, `app/limits.py:9`, `tests/test_ai_files.py`, `tests/test_api.py:202-219`, `tests/test_foundation.py`
- Test: `tests/test_homework.py` (new)

**Interfaces:**
- Produces, in `HomeworkService`:
  - `MAX_VERSIONS = 5`
  - `class HomeworkRejected(ValueError)` with attribute `code` (one of `"deadline_passed"`, `"version_limit"`); its message is a clear sentence.
  - `create_assignment(course_id, title, questions_file, deadline) -> int`. `questions_file` is a binary file object (saved as PDF). `deadline` is `YYYY-MM-DDTHH:MM` or `YYYY-MM-DDTHH:MM:SS`, normalised to `FMT`. Missing title, file or deadline, unknown course or an unparsable deadline raise `ValueError`.
  - `update_assignment(assignment_id, title=None, questions_file=None, deadline=None) -> None`. Each given field replaces the old one; the old questions file is deleted from disk. Works for legacy assignments too (this is how they gain a file and deadline). Publishes `course:{id}` `state`.
  - `questions_path(assignment_id, student=None) -> Path`. With a student: `PermissionError` if not enrolled. `LookupError("this assignment has no questions file")` if none.
  - `submit(student, assignment_id, fileobj) -> int` (the old `add_to_dataset` parameter is removed). Raises `HomeworkRejected` as described above, `PermissionError` when not enrolled, `ValueError` for a bad file. The deadline check, the count and the insert run in one `db.transaction()`. A rejected upload deletes the file it saved.
  - `version_of(submission_id) -> int` (1-based position among that student's submissions of that assignment, by id, failed ones included).
  - `assignments_for_student(student) -> list[dict]`, each item: `id, title, course_id, deadline (str|None), closed (bool), has_questions (bool), versions_used (int, failed excluded), max_versions (int|None; None for legacy), can_upload (bool), block (None|"deadline_passed"|"version_limit"), submissions: [{id, version, status ("pending"|"done"|"failed"; running reported as pending), review (str|None, only when done), error (str|None, generic text when failed), created_at}]` newest first, and `grade: None`. No key named `similarity_text` or `dataset`, and no `in_dataset`.
  - `assignments_for_lecturer(course_id) -> list[dict]`, each item: `id, title, deadline, has_questions, dataset: [{neutral_id, source}], students: [{student_id, name, versions, latest_status, grade: None}]` (one row per student who submitted), plus `submissions` is gone.
  - `student_work(assignment_id, student_id) -> dict` (lecturer detail): `{student_id, name, versions: [{id, version, status, review_text, similarity_text, error, created_at}], grade: None}`, oldest first. (`similarity_text` stays `None` until Task 2.)
- New columns: `homework_assignment.questions_path TEXT`, `homework_assignment.deadline TEXT`, `homework_submission.similarity_text TEXT`, `homework_submission.shared INTEGER NOT NULL DEFAULT 0`. New submissions are inserted with `shared=1`; rows from before the upgrade keep `0`.
- Routes:
  - `POST /api/lecturer/courses/{course_id}/assignments`: now multipart form with fields `title`, `deadline` and file `file` (the questions PDF). Returns `{"id": ...}`.
  - `POST /api/lecturer/assignments/{assignment_id}`: multipart, all of `title`, `deadline`, `file` optional. Returns `{"result": "updated"}`.
  - `GET /api/assignments/{assignment_id}/questions` (enrolled student) and `GET /api/lecturer/assignments/{assignment_id}/questions`: `FileResponse`, media type `application/pdf`, filename `questions-{assignment_id}.pdf`.
  - `POST /api/assignments/{assignment_id}/submit`: unchanged URL, 202 with `{"submission_id", "status": "pending"}`; no `add_to_dataset` form field.
  - `GET /api/lecturer/assignments/{assignment_id}/students/{student_id}` returns `student_work(...)`.
  - `app/limits.py`: the PDF-cap regex also covers `lecturer/courses/[^/]+/assignments` and `lecturer/assignments/[^/]+` (POST update), so those uploads get the 11 MB cap like the others.

- [ ] **Step 1: Write the failing service tests in `tests/test_homework.py`**

Use the same `w` fixture shape as `tests/test_ai_files.py` (copy its fixture; clock is 2026-11-10 09:00). Add a helper `make_hw(w, deadline="2026-12-20T23:59")` that calls `create_assignment(w.cid, "HW1", io.BytesIO(PDF), deadline)`. Tests, with these assertions:
  - `test_create_requires_questions_and_deadline`: no file, empty deadline, `"not a date"` each raise `ValueError`; a valid call returns an id and the stored deadline reads `2026-12-20T23:59:00`.
  - `test_student_downloads_questions_only_when_enrolled`: `questions_path(aid, w.st["2"])` exists on disk and starts with `%PDF`; `st["9"]` raises `PermissionError`; a legacy assignment (insert a row with plain SQL, no file) raises `LookupError`.
  - `test_versions_are_numbered_and_limited_to_five`: five submits give versions 1..5 in `assignments_for_student(...)[0]["submissions"]` (newest first), `versions_used == 5`, `can_upload is False`, `block == "version_limit"`; the sixth `submit` raises `HomeworkRejected` with `.code == "version_limit"`.
  - `test_failed_check_does_not_count`: submit 5, set one row's `status` to `failed` through SQL, `versions_used == 4`, a sixth upload is accepted and is numbered 6.
  - `test_deadline_boundary`: clock set to `2026-12-20T23:59:00` exactly, submit succeeds; `clock.advance(1)`, submit raises `HomeworkRejected` with `.code == "deadline_passed"`, and the number of files under `w.files.base / "pdf"` is unchanged by the rejected call.
  - `test_moving_deadline_forward_reopens`: after the deadline passed, `update_assignment(aid, deadline="2027-01-10T12:00")` makes the next submit succeed.
  - `test_legacy_assignment_has_no_deadline_and_no_cap`: insert a legacy row with SQL (`INSERT INTO homework_assignment(course_id,title) VALUES (?,?)`); six submits all succeed; the student view has `deadline None`, `max_versions None`, `closed False`, `can_upload True`.
  - `test_update_replaces_questions_file`: after `update_assignment(aid, questions_file=io.BytesIO(PDF + b"2"))` the old file is gone from disk and the new path exists.
  - `test_concurrent_submissions_cannot_pass_the_cap`: with 4 versions present, start two threads that each call `submit`; exactly one returns an id and the other raises `HomeworkRejected` (`version_limit`).
  - `test_student_view_has_no_similarity_or_dataset`: `str(view)` contains neither `"similarity"` nor `"doc-1"`.
  - `test_other_course_student_cannot_submit` (move the existing one over).

- [ ] **Step 2: Add an upgrade test to `tests/test_foundation.py`**

`test_homework_columns_added_to_old_database`: create a database file from `tests/prev_schema.sql` (follow how the existing upgrade tests in that file do it), with one old assignment row, one old submission row (`add_to_dataset=1`) and one dataset row. Open it with `Database(path)`. Assert the four new columns exist, the old rows are unchanged, the old submission has `shared == 0`, the old assignment has `deadline IS NULL` and `questions_path IS NULL`, and `homework_grade` does not exist yet is fine (Task 3 adds it; do not assert on it).

- [ ] **Step 3: Run the new tests**

Run: `python -m pytest tests/test_homework.py tests/test_foundation.py -q`
Expected: FAIL (missing columns and methods).

- [ ] **Step 4: Add the four columns to `ADDED_COLUMNS` in `app/db.py`**

Definitions: `("homework_assignment","questions_path","TEXT")`, `("homework_assignment","deadline","TEXT")`, `("homework_submission","similarity_text","TEXT")`, `("homework_submission","shared","INTEGER NOT NULL DEFAULT 0")`. Also add the same four columns to the `CREATE TABLE` statements in `app/schema.sql` so fresh files match upgraded ones.

- [ ] **Step 5: Implement the service changes in `app/homework.py`**

Follow the interfaces block. Guidance only where the signature leaves a choice: save the uploaded file first with `self.files.save(fileobj, "pdf")`, then run the checks and the insert inside `with self.db.transaction():`, and delete the saved file when a check rejects. Count with `SELECT COUNT(*) ... WHERE assignment_id=? AND student_id=? AND status != 'failed'`. Normalise deadlines with `datetime.fromisoformat` then `to_str`. `reset_running`, `claim_next`, `retry`, `redact` stay as they are. `mark_done` keeps its legacy branch (insert a `dataset_document` only when the row's `add_to_dataset` is 1; new rows always have 0). Remove the `add_to_dataset` use from `submit`.

- [ ] **Step 6: Update routes and limits**

Routes as listed in the interfaces block. Lecturer create and update read `Form`/`File` parameters. The submit route drops the `add_to_dataset` form field. Questions downloads return `FileResponse` and raise `LookupError` when the file is missing on disk.

- [ ] **Step 7: Update the old tests that call the old API**

In `tests/test_ai_files.py`, add the same `make_hw` helper and replace every `create_assignment(w.cid, "HW1")` with `make_hw(w)`; drop the `add_to_dataset` arguments. Tests that assert the old review text with "Anonymous comparison" or the opt-in dataset (`test_homework_review_with_neutral_ids_and_opt_in`, `test_review_without_dataset_says_no_comparison`) will be rewritten in Task 2: mark them `@pytest.mark.skip(reason="rewritten in Task 2")` now, and Task 2 removes the marks. In `tests/test_api.py` update `test_homework_flow_and_dataset_privacy` to create the assignment with multipart (`data={"title": "HW1", "deadline": "2026-12-20T23:59"}`, `files={"file": ("q.pdf", io.BytesIO(PDF), "application/pdf")}`), drop `add_to_dataset` and the assertions about the opt-in dataset; keep the privacy and 400 assertions. Add `test_assignment_routes`: questions download works for the enrolled student and gives 403 for a student of another course, update changes the deadline, and `cap_for("/api/lecturer/assignments/3", env.svc.settings) == 11 * 1024 * 1024`.

- [ ] **Step 8: Run the whole suite**

Run: `python -m pytest -q`
Expected: all pass (skipped tests are the two marked above).

- [ ] **Step 9: Commit**

```bash
git add smartclass
git commit -m "feat: homework assignments with questions file, deadline and versions"
```

---

### Task 2: AI check with the questions and the comparison set

**Files:**
- Modify: `app/ai.py`, `app/jobs.py`, `app/homework.py`, `app/routes_lecturer.py`, `tests/test_ai_files.py`, `tests/test_api.py`
- Test: `tests/test_homework_ai.py` (new)

**Interfaces:**
- Consumes (Task 1): `HomeworkService.questions_path`, `files.path_of`, the `shared` and `similarity_text` columns, `student_work`.
- Produces:
  - `ai.SEPARATOR = "===SIMILARITY==="` and `ai.split_review(text) -> tuple[str, str]`: splits at the separator line; raises `AiError("the AI answer had the wrong shape")` when the separator is missing or the first part is empty. Both parts are stripped.
  - `AiClient.review_homework(pdf_path, comparison, questions_path=None) -> tuple[str, str]`: `(student_opinion, similarity_note)`. `comparison` is `[(neutral_id, Path)]`.
  - `FakeAiClient.review_homework` records `("review", str(pdf_path), [ids], str(questions_path) or None)` in `self.calls` and returns two fixed texts: an opinion that mentions only what is missing (must not contain the word "excerpt" or "Example done right") and a similarity note `f"Compared with {n} works: ..."`. With `fail=True` it raises `AiError`.
  - `GeminiClient.review_homework`: one `_generate` call. Parts order: prompt text, questions PDF (when given), the student PDF, then the comparison PDFs. The prompt states which file is which, says the AI must output the student opinion, then a line containing exactly `===SIMILARITY===`, then the similarity note; the opinion says only what is wrong or missing, question by question, with a short hint, never a correct answer, never a solution or an example excerpt, never a comparison with others, under 300 words; the note judges similarity to the other works in anonymous terms and is under 150 words; strict privacy rules as today. The returned text goes through `split_review`.
  - `HomeworkService.MAX_COMPARE_FILES = 8`, `MAX_COMPARE_BYTES = 14 * 1024 * 1024` (the comparison budget is this minus the size of the questions file and of the student's own PDF, at least 0).
  - `HomeworkService.comparison_for(submission_id) -> list[tuple[str, Path]]` (details below).
  - `HomeworkService.mark_done(submission_id, review_text, similarity_text="")` stores both texts, sets `status='done'`, `error=NULL`; keeps the legacy dataset insert.
  - `HomeworkService.recheck(submission_id)`: sets `status='pending'`, `error=NULL` for a row whose status is `done` or `failed`; otherwise `ValueError("this version is already being checked")`. Unknown id raises `LookupError`.
  - `redact()` also replaces `work-N` ids with `another student's work`.
  - Runner (`jobs.py`): `review, similarity = ai.review_homework(path_of(pdf), homework.comparison_for(job["id"]), questions)`, where `questions` is `homework.questions_path(job["assignment_id"])` or `None` when the assignment has none; then `mark_done(id, redact(review), redact(similarity))`.
  - `student_work(...)` now returns real `similarity_text` values.
  - Route `POST /api/lecturer/submissions/{submission_id}/recheck` returns `{"result": "pending"}`. The existing retry route stays.

`comparison_for` rules (the spec's comparison set): the lecturer's sample documents and any legacy student-opt-in documents from `dataset_document` (newest first, keeping their `doc-N` ids), then the latest `done` version of every other student on the same assignment with `shared = 1` (newest first, named `work-1`, `work-2`, ... by position in the returned list). Stop adding files when 8 are in the list; skip a file that would push the total size past that budget and continue with smaller ones. The submitting student's own versions are never included.

- [ ] **Step 1: Write the failing tests in `tests/test_homework_ai.py`**

Use the `w` fixture from `tests/test_homework.py` (copy it; keep fixtures local to each file as the repo does). Tests:
  - `test_ai_gets_questions_student_work_and_comparison`: assignment with a sample doc; student `"2"` and student `"12345678"` each submit; `run_pending()`. The first call's record has `questions_path` equal to `str(w.homework.questions_path(aid))` and ids `["doc-1"]`; the second call has ids `["doc-1", "work-1"]` (the other student's finished version).
  - `test_first_student_is_compared_with_nothing_and_sees_only_wrong_things`: single submit; the student review contains no `"Compared with"` text and `similarity_text` (read through `student_work`) says `"Compared with 0 works"`.
  - `test_two_texts_saved_separately`: after the run, the row has distinct `review_text` and `similarity_text`; `assignments_for_student` returns the review and no similarity text anywhere in `str(view)`.
  - `test_own_older_versions_are_not_compared`: the same student uploads two versions; the second call's ids contain no `work-` entries.
  - `test_comparison_uses_latest_version_of_each_student`: student A uploads v1 and v2 (both run), student B submits; B's call has exactly one `work-1` and its file is A's v2 (compare `path` through `comparison_for`).
  - `test_pre_change_work_is_not_shared_without_opt_in`: insert a legacy submission with SQL (`shared=0`, `add_to_dataset=0`, `status='done'`) for student A; B's comparison contains no `work-` entry. A legacy opt-in row exists as a `dataset_document` with `source='student'` and appears as `doc-N`, once.
  - `test_comparison_limits`: with 9 other students' finished shared versions, `comparison_for` returns 8 entries; with `MAX_COMPARE_BYTES` patched down on the instance to just over two files of the test PDF size, it returns 2.
  - `test_failed_check_can_be_retried_and_rechecked`: `ai.fail = True` then `run_pending()` gives `failed`; `retry` then `ai.fail = False` and `run_pending()` gives `done`. `recheck` on a done version puts it back to `pending` and the next run adds one more AI call; `recheck` on a pending one raises `ValueError`.
  - `test_review_and_similarity_are_redacted`: override `w.ai.review_homework = lambda p, c, q=None: ("Dana Levi wrote doc-1.pdf", "12345678 matches work-1")`; neither saved text contains `Dana`, `Levi`, `12345678`, `doc-1`, `work-1`.
  - `test_split_review`: `split_review("A\n===SIMILARITY===\nB") == ("A", "B")`; text with no separator raises `AiError`; text starting with the separator (empty opinion) raises `AiError`.
  - `test_gemini_builds_one_request_in_order`: construct `GeminiClient("key")`, monkeypatch `_generate` to capture `parts` and return `"Opinion\n===SIMILARITY===\nNote"`; with a questions file, a student file and two comparison files, assert `parts[1]` and the next three entries are `inline_data` parts, there are 4 PDF parts in total, and the result is `("Opinion", "Note")`. Without a questions file there are 3 PDF parts.
  - `test_state_endpoint_never_leaks_similarity` (in `tests/test_api.py`): after a run, `GET /api/state` JSON text for the student contains neither `"similarity"` nor `"Compared with"`; the lecturer detail route returns `similarity_text` for that student's version.
  - Remove the Task 1 skip marks and rewrite the two skipped tests in `tests/test_ai_files.py` as the cases above (delete them if fully covered here). Update `test_review_text_is_redacted` and `test_failed_review_shows_generic_message` for the new signature `lambda p, c, q=None: (...)`.

- [ ] **Step 2: Run the new tests**

Run: `python -m pytest tests/test_homework_ai.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement `app/ai.py` changes**

`split_review`, `SEPARATOR`, the new `review_homework` signature on the base class, the fake and the Gemini client, as in the interfaces block.

- [ ] **Step 4: Implement `comparison_for`, `recheck`, `mark_done`, `redact` and the runner change**

In `app/homework.py` and `app/jobs.py`, per the interfaces block. `mark_done` must publish the same events as today (`course:{id}` `state`, and `lecturer` `ai_job`).

- [ ] **Step 5: Add the recheck route and run the whole suite**

Run: `python -m pytest -q`
Expected: all pass, no skipped homework tests.

- [ ] **Step 6: Commit**

```bash
git add smartclass
git commit -m "feat: AI checks homework against the questions and other students' work"
```

---

### Task 3: Grades and file downloads

**Files:**
- Modify: `app/schema.sql`, `app/homework.py`, `app/routes_student.py`, `app/routes_lecturer.py`
- Test: `tests/test_homework_grades.py` (new), `tests/test_foundation.py`

**Interfaces:**
- Consumes (Tasks 1 and 2): `version_of`, `assignments_for_student`, `assignments_for_lecturer`, `student_work`, `files.path_of`.
- Produces:
  - Table `homework_grade(id INTEGER PRIMARY KEY, assignment_id INTEGER NOT NULL REFERENCES homework_assignment(id), student_id INTEGER NOT NULL REFERENCES student(id), grade REAL NOT NULL, comment TEXT NOT NULL DEFAULT '', submission_id INTEGER NOT NULL REFERENCES homework_submission(id), graded_at TEXT NOT NULL, UNIQUE (assignment_id, student_id))` in `app/schema.sql`.
  - `HomeworkService.set_grade(assignment_id, student_id, grade, comment="", submission_id=None) -> None`. `grade` must be an `int` or `float` (not `bool`, not a string), finite, from 0 to 100; it is rounded to one decimal. `comment` is stripped, at most 1000 characters. The student must have at least one submission on the assignment, else `ValueError`. `submission_id` defaults to the student's latest submission; when given it must belong to that student and assignment, else `ValueError`. Upserts, sets `graded_at` from the clock, and publishes `course:{course_id}` `state`.
  - The `grade` key in `assignments_for_student` items becomes `{grade, comment, version, latest_version}` or `None`; the same dict appears as `grade` in `assignments_for_lecturer` student rows and in `student_work`.
  - `HomeworkService.submission_file(submission_id, student=None) -> tuple[Path, int]` returning the path and the version number. With a student: `PermissionError` unless the submission is theirs. Unknown id raises `LookupError`.
  - Routes: `PUT /api/lecturer/assignments/{assignment_id}/students/{student_id}/grade` with JSON body `{grade: float, comment: str = "", submission_id: int | None = None}` returns `{"result": "saved"}`; `GET /api/submissions/{submission_id}/file` (student) and `GET /api/lecturer/submissions/{submission_id}/file` return `FileResponse`, `application/pdf`, filename `homework-v{version}.pdf`.

- [ ] **Step 1: Write the failing tests in `tests/test_homework_grades.py`**

Use the same fixture and `make_hw` helper. Tests:
  - `test_grade_validation`: `set_grade` rejects (each raises `ValueError`) `float("nan")`, `101`, `-1`, `"abc"`, `True`, and a 1001-character comment; accepts `0`, `100`; `87.55` is stored and read back as `87.5` or `87.6` (assert `round(g, 1) == g`); a student with no submission raises `ValueError`.
  - `test_grade_is_seen_by_the_student_with_version_marker`: student submits v1 and v2; lecturer grades; the student view has `grade == {"grade": 90.0, "comment": "good", "version": 2, "latest_version": 2}`. The student uploads v3: `grade["version"] == 2` and `grade["latest_version"] == 3`.
  - `test_grade_can_be_changed_and_pinned_to_a_version`: second `set_grade` replaces the first (one row in `homework_grade`); with `submission_id` of v1 the stored version is 1; a submission id of another student raises `ValueError`.
  - `test_grade_changes_publish_a_course_event`: subscribe to `w.hub` for `course:{cid}` (look at `tests/test_polls_comments.py` or `app/events.py` for the subscribe call) and assert one `state` event after `set_grade`.
  - `test_file_access`: owner gets a path that starts with `%PDF`; another enrolled student raises `PermissionError`; lecturer call (`student=None`) works for any; unknown id raises `LookupError`.
  - `test_api_grade_and_files` (in the same file, using the `env`/`register` helpers from `tests/test_api.py`; import them or copy the minimal setup): the lecturer PUT with auth saves the grade and the student's `/api/state` shows it; a PUT without auth gives 401; student `GET /api/submissions/{id}/file` is 200 for the owner and 403 for another student; the lecturer route is 401 without auth and 200 with it; grade `101` over HTTP gives 400.
  - In `tests/test_foundation.py` extend the upgrade test from Task 1: after opening the old file the table `homework_grade` exists and the old rows are intact.

- [ ] **Step 2: Run the new tests**

Run: `python -m pytest tests/test_homework_grades.py tests/test_foundation.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement the table, `set_grade`, `submission_file`, the view changes and the routes**

Per the interfaces block. Validate the grade type before converting so booleans and strings are rejected; `math.isfinite` for NaN and infinity.

- [ ] **Step 4: Run the whole suite**

Run: `python -m pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add smartclass
git commit -m "feat: homework grades and protected file downloads"
```

---

### Task 4: Pages and documents

**Files:**
- Modify: `app/templates/student.html` (only if the Homework card needs new markup), `app/static/student.js:313-354`, `app/templates/lecturer.html:121-124`, `app/static/lecturer.js:315-346`, `README.md`, the HANDOFF note (find it with Glob `**/HANDOFF*`), `tools/load_test.py` and `tools/browser_test.py` (only if they call the old homework API: search for `assignments` and `add_to_dataset`)
- Test: `tests/test_pages.py` (new)

**Interfaces:**
- Consumes: all routes and view shapes from Tasks 1 to 3 (read them in `app/routes_*.py` and `app/homework.py`).
- Produces: the two pages described below and updated docs.

**Student page, Homework card** (per assignment, in `renderHomework()` and `submitHw()`): title; the deadline as `Deadline: YYYY-MM-DD HH:MM` and the word "Closed" after it; a "Download the questions (PDF)" link to `/api/assignments/{id}/questions` when `has_questions`; the line `"{versions_used} of {max_versions} versions used"` (omit for legacy); the notice "An AI compares your work with your classmates' work. Names are never shown or sent."; an upload form that is replaced by the reason ("The deadline has passed." or "You used all 5 versions.") when `can_upload` is false; no "add to dataset" checkbox; the list of own versions newest first, each with its number, time, a link `/api/submissions/{id}/file` to download the PDF, and its status: "being checked...", the AI opinion in a `pre.text` block, or "The check failed. Try uploading again."; below, when `grade` is set, `Graded: {grade}/100` plus the comment, and `(your latest is version N)` when `grade.version != grade.latest_version`, shown as "Graded: version 2 (your latest is version 4)" style text. Keep the existing "do not wipe a form the student is filling in" guard and `renderHomework.last`. Escape every dynamic value with the existing `esc()`.

**Lecturer page, Homework tab** (per assignment, in `renderHomework()`): the create form gets a file input (questions PDF, required) and a `datetime-local` deadline (required) and posts `FormData` to `/api/lecturer/courses/{id}/assignments`; each assignment shows title, deadline, a "Download the questions" link, an edit form (title, optional new questions file, deadline) posting `FormData` to `/api/lecturer/assignments/{id}`, the sample-solutions form that exists today, and a table of students (name, versions, latest status, grade). Clicking a student row loads `GET /api/lecturer/assignments/{id}/students/{student_id}` and shows every version: number, time, status, a file link `/api/lecturer/submissions/{id}/file`, the AI opinion, the similarity note (labelled "Similarity note (only you see this)"), a "Retry" button for failed versions (existing `retrySubmission`), a "Check again" button for done or failed versions (`POST /api/lecturer/submissions/{id}/recheck`), and the grade form (number 0 to 100, comment textarea, Save) that PUTs to the grade route; after saving say "Grade saved." and refresh. Keep the existing guard that skips re-rendering while a form is focused. Escape every dynamic value.

- [ ] **Step 1: Write `tests/test_pages.py`**

No browser is available, so test what can be tested with `TestClient`, using the `env`/`register` helpers from `tests/test_api.py`: `GET /course/{id}` and `/lecturer` (with auth) return 200; the served `student.js` text contains `"/api/assignments/"` and `"/questions"` and does not contain `add_to_dataset`; the served `lecturer.js` contains `"/recheck"` and `"/grade"`; every static JS file served passes a syntax check if `node` is on the path (`subprocess.run(["node", "--check", path])`; skip the test with `pytest.skip` when `node` is missing).

- [ ] **Step 2: Run it**

Run: `python -m pytest tests/test_pages.py -q`
Expected: FAIL on the content assertions.

- [ ] **Step 3: Implement the student page changes, then the lecturer page changes**

As described above. Keep the existing code style (template strings, `esc`, `api`, `post`, `say`, `fail`, `setHtml`, `lastHtml`, `leaveForm` helpers already in the two files).

- [ ] **Step 4: Update the documents and tools**

README: rewrite the Homework item in the lecturer walk-through (line starting `6. **Homework tab.**`) and add a short "Homework" section covering: questions file and deadline, up to 5 versions, the AI opinion (only what is wrong, no answers; instruction-based, not guaranteed), the similarity note (lecturer only), grades, that students are told the AI compares work and names are never shown or sent, and that grades export is not included. HANDOFF note: add the same facts plus the data shape (new columns, `homework_grade`, the `shared` flag for work uploaded after the change). Fix `tools/` scripts if they use the old API.

- [ ] **Step 5: Run the whole suite and start the app in-process once**

Run: `python -m pytest -q`
Expected: all pass. Then, with an in-process `TestClient` (never start a server on port 8000, the user's own server may be running there): create a course, an assignment with a questions PDF, register a student, submit, run the AI jobs, grade, and read `/api/state` as the student. Confirm the student JSON contains the review and the grade and no `similarity`.

- [ ] **Step 6: Commit**

```bash
git add smartclass README.md
git commit -m "feat: homework pages for students and lecturer, docs"
```

---

## Self-Review Notes

- Spec coverage: assignment with questions and deadline (Task 1), downloads (Tasks 1 and 3), versions, cap, deadline, failed not counting, legacy, transaction (Task 1), AI inputs, comparison set, size limit, two texts, redaction, check again, retry (Task 2), grade with version marker and any-time changes (Task 3), file authorization (Task 3), pages and disclosure text (Task 4), upgrade of an old database (Tasks 1 and 3), README and HANDOFF (Task 4). The one lecturer role needs no code.
- Types match across tasks: `review_homework(pdf_path, comparison, questions_path=None) -> (str, str)`, `mark_done(id, review, similarity="")`, `grade` dict shape `{grade, comment, version, latest_version}` is introduced as `None` in Task 1 and filled in Task 3.
- Known limit, stated in the README: "no answers" is enforced by the AI instructions only.
