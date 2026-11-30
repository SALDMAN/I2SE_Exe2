# Online and In-Class Attendance, Excel History: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Students choose In class or Online per lecture; online students see the course meeting link and are counted separately; the lecturer can download one Excel file with the whole attendance history (one row per student, one column per lecture).

**Architecture:** Same FastAPI and SQLite app. One new table (`session_mode`) and one new course column (`online_url`). `AttendanceService` gets `choose_mode`, `reset_choice`, a new status order in `compute_statuses`, one shared rule for which lectures count, and an Excel export. A small stdlib-only writer (`app/xlsxio.py`) produces the `.xlsx`. The student and lecturer pages get the choice cards, link, "Where" column, reset button and the download button.

**Tech Stack:** Python 3.12+, fastapi, sqlite3, pytest, vanilla JavaScript. No new packages (the Excel file is built with `zipfile` and XML, like the Excel import in `app/csvio.py`).

**Spec:** `docs/superpowers/specs/2026-11-30-online-attendance-design.md` (read it first; its "My call" items are binding for this plan).

All commands run from `C:\OOP\Assignment2\smartclass`. Test command: `.\.venv\Scripts\python.exe -m pytest <path> -v`. The repo root is `C:\OOP\Assignment2` (git). Never touch `smartclass/data`.

## Global Constraints

- Statuses are exactly: `Present`, `Partial`, `Absent`, `Flagged`, `Online`. Mode values are exactly `in_class` and `online`.
- Status order in `compute_statuses` (first that fits wins): lecturer override (kept in `override_status`, applied when reading); chose `online` -> `Online` with `answered = 0` (their answers are ignored); Flagged rule (unchanged); no answers -> `Absent`; answers >= needed -> `Present`; otherwise `Partial`. A student with no choice row and no answers is `Absent`.
- A student's choice is final for the student. Only the lecturer can reset it, only while the session is open. Resetting deletes the choice row and keeps spot-check answers.
- Spot checks are not shown to a student, and answers are rejected, until the student has chosen `in_class` for that session; answers from a student who chose `online` are rejected. Rejection reasons: `choose_first`, `online_student`.
- A closed, not cancelled lecture counts (Excel column, every attendance rate) if at least one of its spot checks has status `open` or `closed`, or at least one `session_mode` row exists for it. The attendance rate is `round(100 * (Present + Online) / counted lectures)`, using the effective status (override if any). `course_percentages` and the Excel total use the same function.
- Raw coordinates are never stored; spot-check times are never sent before the check opens. Time comes from `Clock`. Students log in with their email stored in `student.student_number`; the Excel file shows it.
- The meeting link/code is `course.online_url` (text, default empty). Empty means the student sees "Your lecturer has not added a meeting link yet."
- Live databases upgrade in place: new columns through `ADDED_COLUMNS` in `app/db.py`, new tables through `schema.sql`. Existing students, courses, sessions and old attendance records must survive.
- No new packages. Hebrew text must survive in the Excel file (UTF-8, XML-escaped).

## Review Focus

1. A student taps In class and Online (or taps twice) at the same moment: one choice is stored, the other answer says `already_chosen`.
2. A student who chose Online mistakenly, then the lecturer resets: the student sees the two buttons again, earlier answers are untouched, and the status is recomputed.
3. A lecture where only online students exist and no spot check ever opened: it still counts and appears as an Excel column.
4. A course with no closed lectures, or no students: the Excel file still downloads and opens (header row only).
5. A session that was already open when the server is upgraded (no choice rows): students see the two buttons; nothing crashes; old closed sessions still show their old statuses in the Excel file.

---

## File structure (under `smartclass/`)

| File | Change |
|---|---|
| `app/schema.sql`, `app/db.py` | Edit. `session_mode` table; `course.online_url` through `ADDED_COLUMNS`. |
| `app/courses.py` | Edit. `online_url` on create and a setter. |
| `app/attendance.py` | Edit. Choice, reset, statuses, counted lectures, rate, student view, Excel export method. |
| `app/xlsxio.py` | New. `write_xlsx(sheets) -> bytes`. |
| `app/routes_student.py`, `app/routes_lecturer.py` | Edit. New endpoints. |
| `app/static/student.js`, `lecturer.js`, `templates/student.html`, `lecturer.html` | Edit. |
| `tests/test_attendance.py`, `test_courses.py`, `test_foundation.py`, `test_api.py` | Edit. |
| `tests/test_xlsxio.py` | New. |
| `README.md`, `../HANDOFF.md` | Edit. |

---

### Task 1: Schema, course link and migration

**Files:** Edit `app/schema.sql`, `app/db.py`, `app/courses.py`, `app/routes_lecturer.py`, `app/static/lecturer.js`, `app/templates/lecturer.html`; edit `tests/test_foundation.py`, `tests/test_courses.py`, `tests/test_api.py`.

**Interfaces:**
- Produces: table `session_mode(session_id INTEGER NOT NULL REFERENCES session(id), student_id INTEGER NOT NULL REFERENCES student(id), mode TEXT NOT NULL, chosen_at TEXT NOT NULL, PRIMARY KEY (session_id, student_id))`; column `course.online_url TEXT NOT NULL DEFAULT ''` (also added to `ADDED_COLUMNS`, so old files get it); `CourseService.create_course(name, m=4, n=3, window_seconds=60, online_url="")`; `CourseService.set_online_url(course_id, online_url) -> None` (strips, max 500 characters, `ValueError("unknown course")`); `list_courses()` rows include `online_url`; lecturer `POST /api/lecturer/courses` body gains optional `online_url`; new `POST /api/lecturer/courses/{id}/online-link` with `{"online_url": str}`.

- [ ] **Step 1: Failing tests.** Foundation: a database built from the previous `schema.sql` (take it from `git show HEAD:smartclass/app/schema.sql`, store as `tests/prev_schema.sql`) opens through `Database`, gains `course.online_url` and the `session_mode` table, and keeps its rows; opening twice works. Courses: `create_course("X", online_url=" https://zoom.us/j/1 code 42 ")` stores it stripped; `set_online_url` changes it and rejects an unknown course and text over 500 characters. API: the two lecturer endpoints round-trip the value and `GET /api/lecturer/courses` returns it.
- [ ] **Step 2: Run** and confirm they fail.
- [ ] **Step 3: Implement** schema, `ADDED_COLUMNS` entry, service methods and routes as listed; on the lecturer page add an "Online meeting link or code" text field to the course form and an editable field with a Save button for the selected course on the Setup tab.
- [ ] **Step 4: Run** the three test files plus `tests/test_attendance.py` and confirm they pass.

---

### Task 2: Attendance service

**Files:** Edit `app/attendance.py`; edit `tests/test_attendance.py`.

**Interfaces:**
- Consumes: Task 1 table and column.
- Produces on `AttendanceService`:
  - `STATUSES = ("Present", "Partial", "Absent", "Flagged", "Online")` (used by `override_status`).
  - `choose_mode(student, session_id, mode) -> dict`: `{"result": "recorded", "mode": mode, "online_url": str | None}` (the link only for `online`, `""` meaning not set) or `{"result": "rejected", "reason": ...}` with reasons `bad_mode`, `unknown_session`, `session_closed`, `not_enrolled`, `already_chosen`. Writes one `session_mode` row; recomputes that student's status; publishes `table_changed` to `lecturer`.
  - `reset_choice(session_id, student_id) -> None`: only while the session is open (`ValueError("the session is not open")`), enrolled student (`ValueError`), deletes the row, recomputes status, publishes `table_changed`.
  - `student_sessions(student) -> list[dict]`: one entry per open session of the student's courses: `{"session_id", "course_id", "course", "mode": "in_class" | "online" | None, "online_url": str | None}` (`online_url` only when `mode == "online"`, the empty text becomes `""`).
  - `student_checks` returns checks only for sessions where the student chose `in_class`. `answer_by_tap` / `answer_by_location` return `{"result": "rejected", "reason": "choose_first"}` (no choice row) or `"online_student"` (mode online) before any other check except `unknown_check`.
  - `compute_statuses(session_id)` and the single-student recompute follow the Global Constraints order. Online students get `answered = 0`.
  - `counted_sessions(course_id) -> list[int]` (session ids, oldest first) per the Global Constraints rule; `attendance_rate(present_or_online: int, counted: int) -> int | None` helper or inline; `course_percentages(course_id)` rewritten to use both.
  - `session_table` rows gain `"where": "in_class" | "online" | None`.

- [ ] **Step 1: Failing tests** with these names and assertions (use the file's existing `world` fixtures, `FakeClock`, injected random source):
  - `test_choose_mode_records_once`: first `choose_mode(..., "in_class")` is `recorded`; the second (either mode) is `already_chosen`; one `session_mode` row.
  - `test_choose_mode_rejections`: `bad_mode`, `unknown_session`, closed session, not enrolled.
  - `test_online_choice_returns_link_only_for_online`: course with `online_url="https://x/1 code 7"`; online result carries it, in-class result carries `None`; empty URL gives `""`.
  - `test_spot_checks_hidden_until_in_class`: `student_checks` is empty before choosing, empty for online, filled after in-class.
  - `test_answers_rejected_without_choice_or_when_online`: reasons `choose_first` and `online_student`.
  - `test_status_online_and_order`: online student -> `Online`, `answered == 0` even if a response row exists; in-class with 0/needed/all answers -> `Absent`/`Partial`/`Present`; Flagged still wins for an in-class student; an override wins when reading `session_table`.
  - `test_reset_choice`: only while open; student can choose again; their old answers remain; status recomputed (online -> in-class path).
  - `test_counted_sessions_and_rate`: a closed lecture with only online choices and no opened check counts; a closed lecture with no checks and no choices does not; a cancelled one does not; rate = `round(100 * (Present + Online) / counted)` using overrides; `course_percentages` matches.
  - `test_legacy_session_without_choices`: a closed session with `response` rows and no `session_mode` row still yields the old Present/Partial/Absent statuses when recomputed.
- [ ] **Step 2: Run** and confirm they fail.
- [ ] **Step 3: Implement** to the interface above. A choice insert is a single `INSERT` with `IntegrityError` meaning `already_chosen`.
- [ ] **Step 4: Run** `tests/test_attendance.py` and confirm it passes. (Routes still reference the old signatures until Task 3; run only this file.)

---

### Task 3: Routes and pages

**Files:** Edit `app/routes_student.py`, `app/routes_lecturer.py`, `app/static/student.js`, `app/static/lecturer.js`, `app/templates/student.html`, `app/templates/lecturer.html`; edit `tests/test_api.py`.

**Interfaces:**
- Consumes: Task 2 service methods.
- Produces: `POST /api/sessions/{id}/mode` body `{"mode": "in_class" | "online"}` returning the `choose_mode` dict (HTTP 200 also for rejections, like the answer endpoint); `/api/state` gains `"sessions": student_sessions(student)`; `POST /api/lecturer/sessions/{id}/students/{student_id}/reset-choice` returning `{"result": "ok"}`, `ValueError` -> HTTP 400 through the existing handler; lecturer attendance table rows carry `where`; the override status list includes `Online`.

- [ ] **Step 1: Failing API tests** (through `TestClient`, fake clock): a student with no choice sees `sessions[0].mode is None` and `checks == []`; chooses `online` and gets the link; a second choice is `already_chosen`; an online student's tap is rejected `online_student`; another student chooses `in_class`, sees the check after it opens and taps successfully; the lecturer table shows `where` for both and `null` for a third student; reset-choice during the open session returns ok and the student can choose again; reset after the session closes is 400; a student without cookies gets 401 on the mode endpoint.
- [ ] **Step 2: Run** and confirm they fail.
- [ ] **Step 3: Implement the routes**, then the pages. Student page, in the Attendance section, per open session: if `mode` is null show the course name with two big buttons "I'm in class" and "I'm online" (the buttons call the endpoint, then refresh); if `online` show a note "You joined online" with the link (clickable only when it starts with `http://` or `https://`, otherwise plain text; empty -> the "has not added a meeting link yet" message) and no spot-check UI; if `in_class` the existing spot-check UI. Escape all text. Lecturer page: add the "Where" column ("In class" / "Online" / "not chosen") to the live table, a "Reset choice" button for students with a choice while the session is open, and `Online` in the override options.
- [ ] **Step 4: Run** `node --check` on both JS files and the whole suite (`.\.venv\Scripts\python.exe -m pytest -q`); everything passes.

---

### Task 4: Excel history export

**Files:** Create `app/xlsxio.py`, `tests/test_xlsxio.py`; edit `app/attendance.py`, `app/routes_lecturer.py`, `app/static/lecturer.js`, `app/templates/lecturer.html`; edit `tests/test_attendance.py`, `tests/test_api.py`.

**Interfaces:**
- Produces: `write_xlsx(sheets: list[tuple[str, list[list]]], freeze: str = "C2") -> bytes` in `app/xlsxio.py` (each sheet is `(title, rows)`, rows are lists of `str`, `int`, `float` or `None`; first row is the bold header; columns are wide enough for their longest text, at most 60; the freeze cell applies to the first sheet; XML-escaped UTF-8; the result opens in Excel and is readable by `csvio.parse_students_xlsx`-style reading in tests); `AttendanceService.export_course_xlsx(course_id) -> bytes`; lecturer `GET /api/lecturer/courses/{id}/export.xlsx` (media type `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`, file name `attendance-course-{id}.xlsx`). The old course CSV route is removed; the per-session CSV stays.
- Layout of sheet 1 ("Attendance"): `Email`, `Name`, one column per counted lecture oldest first headed `YYYY-MM-DD HH:MM` (the session start), then `Present`, `Partial`, `Absent`, `Flagged`, `Online`, `Attendance rate` (an integer percent, empty when there are no counted lectures). Cell text is the effective status; an overridden cell gets a trailing `*`; a student with no record shows `Absent`. Sheet 2 ("Overrides"): `Lecture`, `Email`, `Name`, `Status`, `Reason`, one row per override.

- [ ] **Step 1: Failing tests.** `tests/test_xlsxio.py`: build a workbook with Hebrew text, numbers and an empty cell, read it back with `zipfile` and the XML parts (first sheet name, shared or inline strings, header cells, the frozen pane, XML characters like `&` and `<` escaped). `tests/test_attendance.py`: `test_export_course_xlsx_layout` (two lectures, one in-class Present, one online, one Absent student; header columns exactly as above; totals and rate equal `course_percentages`; an overridden cell has `*` and appears on the Overrides sheet), `test_export_with_no_lectures` (header row only, rate empty). `tests/test_api.py`: the endpoint returns 200 with the right media type, needs lecturer auth (401 without), the old CSV route is 404.
- [ ] **Step 2: Run** and confirm they fail.
- [ ] **Step 3: Implement** the writer (`zipfile` + hand-built XML parts: `[Content_Types].xml`, `_rels/.rels`, `xl/workbook.xml`, `xl/_rels/workbook.xml.rels`, `xl/styles.xml` with one bold font, one sheet part per sheet using inline strings), the service method and the route; replace the course CSV button with "Download Excel" on the lecturer page (Students tab).
- [ ] **Step 4: Run** the whole suite; everything passes. Open the generated file once with `.\.venv\Scripts\python.exe` reading it back and print the first rows as evidence in the report.

---

### Task 5: Documents and end-to-end check

**Files:** Edit `README.md`, `../HANDOFF.md`.

- [ ] **Step 1: README**: describe the choice, the link setting, the Excel download and the statuses; keep the rest. HANDOFF: dated 2026-11-30 note with the spec and plan paths and the calls made.
- [ ] **Step 2: Real end-to-end run.** Copy `data/smartclass.db` to a temp folder outside the repo, start the app against the copy (`SMARTCLASS_DATA`, `PORT=8797`, `AI_MODE=fake`, default lecturer login), and with a script drive: create a course with an online link, import two students from an `.xlsx` built in the script, start now with a lecture point, student A chooses in class and answers by tap, student B chooses online and sees the link, a third student has not chosen, lecturer resets B and B chooses in class, end the session, download `export.xlsx` and read it back (print the grid). Report what happened.
- [ ] **Step 3: Run** `.\.venv\Scripts\python.exe -m pytest -q` and `.\.venv\Scripts\python.exe tools\load_test.py 200`; both pass. If the load test breaks because students must now choose a mode, update `tools/load_test.py` and `tools/browser_test.py` so students choose `in_class` first.

---

## Self-review

- **Spec coverage:** choosing and final choice (Tasks 2-3), link per course (Task 1, shown in Task 3), statuses and order (Task 2), counted lectures and the shared rate (Tasks 2 and 4), lecturer reset (Tasks 2-3), Where column and override option (Task 3), Excel file with totals, asterisk and Overrides sheet (Task 4), legacy sessions (Task 2 test, Review Focus 5), in-place upgrade (Task 1), docs (Task 5).
- **Type consistency:** `mode` strings, status strings, `online_url` text, `choose_mode` result keys, and `counted_sessions` are named the same in Tasks 2 to 4.
- **Proportion:** the plan states signatures, rules and test names; bodies are left to the builder.
