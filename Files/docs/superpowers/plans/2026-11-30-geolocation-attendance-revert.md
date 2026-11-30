# Geolocation Attendance Revert Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the sound-check attendance (in class / online choice, late marking, sound match) with the original geolocation design: hidden random spot checks, N of M rule, location answer or tap, Flagged status.

**Architecture:** Same FastAPI and SQLite app. `AttendanceService` is rewritten around `spot_check` and `response` rows. A pure module `location.py` holds the haversine distance. The browser asks for its location itself and sends it with the answer; the server keeps only `method` and `distance_m`. The one-second scheduler opens and closes spot checks from the database.

**Tech Stack:** Python 3.12+, fastapi, sqlite3, pytest, vanilla JavaScript with `navigator.geolocation`. No new packages.

**Spec:** `docs/superpowers/plans/2026-11-10-smart-classroom-demo.md` (Global Constraints, Review Focus), `HANDOFF.md` ("Final agreed idea"). The old code is gone and the folder has no git history, so this plan is the only record of the old behaviour. Back up `data/smartclass.db` first.

**Repo note:** not a git repository, so there are no commit steps.

All commands run from `C:\OOP\Assignment2\smartclass`. Test command: `.\.venv\Scripts\python.exe -m pytest <path> -v`.

## Global Constraints

- Defaults: M = 4 spot checks, N = 3 needed, window = 60 s. Per course. No default radius: a lecture with no classroom point (or no radius) accepts taps only.
- Statuses are exactly: `Present` (answered at least N), `Partial` (1 to N-1), `Absent` (0), `Flagged` (device conflict, below). The lecturer may override any status with a reason.
- Spot-check open times are never sent to a student before the check opens.
- Raw coordinates are never stored: only `method` (`location` or `tap`) and `distance_m`.
- A response is recorded once per student per check (`UNIQUE(spot_check_id, student_id)`). A second answer says `already_answered`.
- Location answer: accepted when `distance_m <= radius_m`; outside the radius it is rejected with `outside_radius` and the student taps instead. NaN, infinite or out-of-range coordinates, or a lecture with no point, count as no location: the phone falls back to a tap, never a crash.
- A session shorter than M windows gets fewer, shorter checks, never overlapping, at least one.
- Flagged: a student whose registration was attempted from another device (`register_device` returns `needs_approval`) during the session. Stored in a new table `device_conflict`.
- Removed: `check_in`, `sound_check`, `sound_result` tables, `app/soundmatch.py`, `app/static/sound.js`, `MATCH_THRESHOLD`, course `late_after_minutes` and `online_url`, statuses `In class`, `In class (late)`, `Online`, `Online (late)`, `Missing`.
- Time comes from `Clock` only; the random source is injected into `AttendanceService`.

## Review Focus

1. Two taps, or a tap and a location answer, arriving together: one is recorded, the other says `already_answered`.
2. A phone that sleeps and wakes: `/api/state` shows the open check, so it is not lost.
3. A session shorter than M windows: fewer, shorter, non-overlapping checks, at least one.
4. Bad coordinates (NaN, 999, strings) or no classroom point: the location answer is refused with a reason the page turns into a tap; no crash.
5. A student answering after the window closed, after the session closed, or not enrolled: rejected with a clear reason.

---

## File structure (under `smartclass/`)

| File | Change |
|---|---|
| `app/location.py` | New. `haversine_m(lat1, lng1, lat2, lng2) -> float`, `valid_point(lat, lng) -> bool`. Pure. |
| `app/schema.sql`, `app/db.py` | Edit. New tables and columns; drop sound tables; add missing columns to an existing file. |
| `app/courses.py` | Edit. Course `m`, `n`, `window_seconds`; lecture point `lat`, `lng`, `radius_m`; record device conflicts. |
| `app/attendance.py` | Rewrite around spot checks. |
| `app/scheduler.py`, `app/main.py` | Edit. Replace `close_due_sound_checks` with `open_due_spot_checks` and `close_due_spot_checks`; drop `match_threshold`. |
| `app/routes_student.py`, `app/routes_lecturer.py` | Edit. New answer endpoint, remove sound endpoints, new setup fields. |
| `app/soundmatch.py`, `app/static/sound.js` | Delete. |
| `app/static/student.js`, `lecturer.js`, `templates/*.html` | Edit. |
| `tests/test_soundmatch.py` | Delete. |
| `tests/test_location.py` | New. |
| `tests/test_attendance.py`, `test_courses.py`, `test_foundation.py`, `test_api.py` | Rewrite or edit. |
| `tools/load_test.py`, `tools/browser_test.py`, `README.md`, `../*_Attendance.md` | Edit. |

---

### Task 1: Location helper

**Files:** Create `app/location.py`, `tests/test_location.py`.

**Interfaces:**
- Produces: `haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float` (metres), `valid_point(lat, lng) -> bool` (finite numbers, lat -90..90, lng -180..180; `bool`, `None` and strings are invalid).

- [ ] **Step 1: Failing tests** in `tests/test_location.py`: `haversine_m(0,0,0,0) == 0`; `32.0853,34.7818` to `32.0953,34.7818` is within 5 m of 1112 m; `valid_point(float("nan"), 0)`, `(999, 0)`, `("a", 0)`, `(None, 0)`, `(True, 0)` are all False; `(32.08, 34.78)` is True.
- [ ] **Step 2: Run** and confirm it fails (module missing).
- [ ] **Step 3: Implement** both functions (earth radius 6371000 m).
- [ ] **Step 4: Run** and confirm it passes.

---

### Task 2: Schema, database upgrade and courses

**Files:** Edit `app/schema.sql`, `app/db.py`, `app/courses.py`; edit `tests/test_foundation.py`, `tests/test_courses.py`.

**Interfaces:**
- Consumes: `Database` helper in `app/db.py`.
- Produces: tables `spot_check(id, session_id, opens_at, closes_at, status)` with `status` in `scheduled | open | closed`, `response(spot_check_id, student_id, answered_at, method, distance_m, PRIMARY KEY(spot_check_id, student_id))`, `device_conflict(id, student_id, at)`. Columns `course.m` (default 4), `course.n` (default 3), `course.window_seconds` (default 60), `timetable_slot.lat`, `.lng`, `.radius_m` (all nullable), `session.lat`, `.lng`, `.radius_m` (copied from the slot when a session is created). `CourseService.create_course(name, m=4, n=3, window_seconds=60)`, `CourseService.add_lecture(course_id, weekday, start_time, end_time, lat=None, lng=None, radius_m=None)`. `register_device` writes a `device_conflict` row when it returns `needs_approval`.

- [ ] **Step 1: Failing tests.** Foundation: the schema has `UNIQUE` on `response(spot_check_id, student_id)`; opening an old database (made from the current schema) adds the missing columns and drops `sound_check`, `sound_result`, `check_in`. Courses: `n > m` or `m < 1` or `window_seconds < 10` raises `ValueError`; a lecture with a point needs `radius_m > 0` and a valid point; `needs_approval` writes one `device_conflict` row.
- [ ] **Step 2: Run** and confirm they fail.
- [ ] **Step 3: Edit the schema** as listed; remove the old tables and the `course.late_after_minutes` and `online_url` columns from `schema.sql`. In `Database` setup, after running the schema, add any missing columns with `ALTER TABLE ... ADD COLUMN` (check `PRAGMA table_info`) and run `DROP TABLE IF EXISTS` for the three removed tables. Existing `late_after_minutes` and `online_url` columns stay in an old file; the code ignores them.
- [ ] **Step 4: Update `CourseService`** to the signatures above, with validation messages that name the field. Remove `late_after_minutes` and `online_url`.
- [ ] **Step 5: Run** both test files and confirm they pass.

---

### Task 3: Attendance service

**Files:** Rewrite `app/attendance.py`; rewrite `tests/test_attendance.py`.

**Interfaces:**
- Consumes: `haversine_m`, `valid_point` (Task 1); tables and columns (Task 2).
- Produces on `AttendanceService(db, clock, hub, files, rng=None)` (keep the `files` parameter; `rng` defaults to `random.Random()`):
  - kept unchanged: `open_due_sessions`, `start_now`, `open_session`, `cancel_session`, `close_due_sessions`, `end_session_now`, `override_status`, `sessions_of_course`, `export_session`.
  - `_create_session` also copies `lat`, `lng`, `radius_m` from the slot and calls `_plan_checks(session_id)`, which inserts `spot_check` rows `scheduled` with random, non-overlapping `opens_at`/`closes_at` (see constraints; the window shrinks to fit a short session; at least one check).
  - `open_due_spot_checks(now) -> list[int]` sets `scheduled -> open` when `opens_at <= now`, and publishes `spot_check_open` to `course:{id}`.
  - `close_due_spot_checks(now) -> list[int]` sets `open -> closed` when `closes_at <= now`, then recomputes statuses.
  - `answer(student, spot_check_id, method, lat=None, lng=None) -> dict`: `{"result": "recorded", "method", "distance_m"}` or `{"result": "rejected", "reason": ...}` with reasons `unknown_check`, `not_open`, `not_enrolled`, `already_answered`, `bad_method`, `no_location_point`, `bad_location`, `outside_radius`.
  - `compute_statuses(session_id)`: `Present` / `Partial` / `Absent` from answers, and `Flagged` when a `device_conflict.at` falls inside the session.
  - `student_sessions(student)`: per open session, the one open check as `{id, closes_at, has_point}` or `None`, plus the student's answer count and `answered_open` flag. Never lists `scheduled` checks.
  - `session_table(session_id)`: per student `answered`, `total`, `computed_status`, `status`, `override_note`, `overridden`.
  - `course_report` / `export_course`: counts of `present`, `partial`, `absent`, `flagged`, `attendance_rate` = `100 * Present / closed sessions`.
  - `student_history(student)` as before with the new statuses.
- Removed: everything about sound checks and `check_in`.

- [ ] **Step 1: Failing tests** (FakeClock, `random.Random(1)`, a temp database) with these names and assertions:
  - `test_checks_planned_non_overlapping`: a 60-minute session has M checks, each `window_seconds` long, sorted and not overlapping, all inside the session.
  - `test_short_session_has_fewer_shorter_checks`: a 2-minute session with M=4 and window 60 s has at least one check, none overlapping, none outside the session.
  - `test_scheduled_checks_hidden`: `student_sessions` shows no check before `opens_at`.
  - `test_tap_recorded_once`: first `answer(..., "tap")` is `recorded`; the second is `already_answered`.
  - `test_location_inside_and_outside_radius`: a point 50 m away with radius 100 is `recorded` with `distance_m` about 50 and `method` `location`; 500 m away is `outside_radius`.
  - `test_bad_coordinates_refused`: NaN, 999 and a string give `bad_location`; a lecture with no point gives `no_location_point`; neither raises.
  - `test_coordinates_not_stored`: after a location answer, the `response` row has no latitude or longitude column and `distance_m` is a number.
  - `test_answer_rejections`: before opening and after closing give `not_open`; a not enrolled student gives `not_enrolled`.
  - `test_status_boundaries`: with N=3, M=4: 2 answers is `Partial`, 3 is `Present`, 4 is `Present`, 0 is `Absent`.
  - `test_flagged_on_device_conflict`: a `device_conflict` inside the session gives `Flagged` even with 4 answers; one outside the session does not.
  - `test_override_with_reason_and_report`: override needs a reason; the course report counts effective statuses.
- [ ] **Step 2: Run** and confirm they fail.
- [ ] **Step 3: Rewrite `app/attendance.py`** to the interface above. Planning algorithm: split the session into M equal slots; if a slot is shorter than the window plus a 5 s gap, reduce the number of checks until it fits (minimum 1) and shrink the window to the slot length minus 5 s (minimum 10 s); place each check at a random offset inside its slot with `rng`. Answers write the `response` row inside a single `INSERT` guarded by `WHERE EXISTS (check open and now < closes_at)`; an `IntegrityError` means `already_answered`.
- [ ] **Step 4: Run** and confirm all pass.

---

### Task 4: Scheduler, wiring and routes

**Files:** Edit `app/scheduler.py`, `app/main.py`, `app/routes_student.py`, `app/routes_lecturer.py`; delete `app/soundmatch.py`, `tests/test_soundmatch.py`; edit `tests/test_api.py`, `tests/conftest.py`.

**Interfaces:**
- Consumes: Task 3 service.
- Produces: `POST /api/spot-checks/{id}/answer` with body `{"method": "tap" | "location", "lat": float | null, "lng": float | null}` returning the `answer` dict; the student `/api/state` `sessions` list from `student_sessions`; lecturer `POST /api/lecturer/courses` takes `name`, `m`, `n`, `window_seconds`; lecturer lecture endpoint takes optional `lat`, `lng`, `radius_m`. Removed: both sound endpoints, `Settings.match_threshold`, `MATCH_THRESHOLD`. The scheduler steps are `open_due_sessions`, `open_due_spot_checks`, `close_due_spot_checks`, `close_due_sessions`, `close_ended_polls`.

- [ ] **Step 1: Failing API tests** through `TestClient`: a full flow (register, start now, wait with the fake clock until a check opens, tap, close, status `Present` or `Partial`); a bad-coordinate location answer returns `bad_location` with HTTP 200; the sound endpoints return 404.
- [ ] **Step 2: Run** and confirm they fail.
- [ ] **Step 3: Edit scheduler, settings, routes** as listed; delete `soundmatch.py`; drop the unused `files.audio` kind only if nothing else uses it (leave it otherwise).
- [ ] **Step 4: Run** the whole suite and confirm it passes (the old sound-check tests are removed in Tasks 3 and 4).

---

### Task 5: Pages, tools and documents

**Files:** Edit `app/static/student.js`, `app/static/lecturer.js`, `app/templates/student.html`, `app/templates/lecturer.html`, `tools/load_test.py`, `tools/browser_test.py`, `README.md`, `HANDOFF.md`, `SRS_Attendance.md`, `UseCases_Attendance.md`, `Components_Attendance.md`, `Design_Attendance.md`, `TestingStrategy_Attendance.md`; delete `app/static/sound.js`.

**Interfaces:**
- Consumes: Task 4 endpoints. The student page, when `state.sessions[i].check` is set, tries `navigator.geolocation.getCurrentPosition` (timeout 8 s) and posts `{"method": "location", lat, lng}`; on any error, refusal or `outside_radius`, `bad_location` or `no_location_point` it shows an "I'm here" button that posts `{"method": "tap"}`. The lecturer Setup tab has `M`, `N`, `window` fields on the course and optional latitude, longitude and radius fields on a lecture, with a "Use my location" button that fills the point from the lecturer's browser.

- [ ] **Step 1: Edit the pages** as above; remove every sound, in-class, online and late control and string.
- [ ] **Step 2: Rewrite `tools/load_test.py`** to 200 students answering one spot check; update `tools/browser_test.py` to the tap flow.
- [ ] **Step 3: Update the documents**: SRS to version 2.3 with a change note (the geolocation design is back; the sound check is removed), and the other files wherever they describe the sound check; HANDOFF gets a dated update.
- [ ] **Step 4: Run** `.\.venv\Scripts\python.exe -m pytest -q` and `.\.venv\Scripts\python.exe tools\load_test.py 200`; both pass.
- [ ] **Step 5: Start the app** (`.\.venv\Scripts\python.exe run.py`), open `/lecturer` and `/student`, and confirm the page loads without console errors.

---

## Self-review

- **Spec coverage:** every constraint above maps to Task 1 (point validation, distance), Task 2 (columns, defaults, conflict table), Task 3 (checks, answers, statuses, override, report, hidden times), Task 4 (endpoints, scheduler), Task 5 (fallback to tap, setup fields, docs). Review Focus items 1 to 5 map to Task 3 tests (`test_tap_recorded_once`, `test_short_session_has_fewer_shorter_checks`, `test_bad_coordinates_refused`, `test_answer_rejections`) and the Task 4 flow test; item 2 is covered by `student_sessions` listing the open check from the database.
- **Known assumptions** (the old text no longer exists): outside the radius a location answer is refused rather than recorded as a tap; Flagged is based on the `device_conflict` rows only; the old stored sessions and sound data are dropped. Say so if any of these is wrong.
