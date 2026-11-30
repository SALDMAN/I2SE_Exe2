# Attendance Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace hidden spot checks and location answers with a student choice (in class or online), a lecturer-started sound check for in-class students, late marking, overrides and a course report.

**Architecture:** Same FastAPI and SQLite app. `AttendanceService` is rewritten around three things: `check_in` rows, `sound_check` rows with uploaded WAV files, and a status computed from both. A new pure module `soundmatch.py` turns a WAV into a loudness envelope and scores two envelopes. Browsers record the microphone themselves and upload a mono WAV. The server deletes the audio when the check closes.

**Tech Stack:** Python 3.12+, fastapi, sqlite3, pytest, vanilla JavaScript with the Web Audio API. No new packages.

**Spec:** `docs/superpowers/specs/2026-11-29-attendance-redesign-design.md` (read it first). Old design for reference: `smartclass/app/attendance.py`.

**Repo note:** the folder is not a git repository, so there are no commit steps. Skip commits until the repo exists.

All commands run from `C:\OOP\Assignment2\smartclass`. Test command: `.\.venv\Scripts\python.exe -m pytest <path> -v`.

## Global Constraints

- No new packages. WAV is read with the standard library `wave` module.
- Statuses are exactly: `In class`, `In class (late)`, `Online`, `Online (late)`, `Missing`, `Absent`.
- Late limit: `course.late_after_minutes`, default 10, counted from `session.start`. A choice is late when `chosen_at > start + late_after_minutes`.
- Sound check: 10 seconds of recording, up to 5 more seconds for uploads (check closes at `started_at + 15 s`). Envelope: 20 values per second. Allowed time shift: 1.5 seconds.
- Audio upload: WAV (`RIFF` header), at most 300 KB, one per student per check, from in-class students only.
- Audio files are deleted when the check closes, whatever happens during comparison.
- Match threshold is `Settings.match_threshold`, default `0.5`, environment variable `MATCH_THRESHOLD`. The value is a guess and must be tuned (Task 8).
- Time comes from `Clock` only.
- Removed: `spot_check`, `response`, `LocationChecker` (`app/location.py`), course `m`, `n`, `window_seconds`, slot and session `lat`, `lng`, `radius_m`, status `Flagged`. Device registration stays.

## Review Focus

1. Lecturer audio missing or unreadable: the check is `void`, and nobody is marked Missing because of it.
2. A student uploads twice, uploads after the window, or is online or not enrolled: rejected, and only the first file is kept.
3. A phone that sleeps or refuses the microphone uploads nothing: counts as no match, and Missing only if no check matched.
4. A corrupt or empty WAV: scores 0, no crash, files still deleted.
5. Check-in on a closed or cancelled session, a second check-in, or a student not enrolled: rejected with a clear reason.

---

## File structure (under `smartclass/`)

| File | Change |
|---|---|
| `app/soundmatch.py` | New. `envelope`, `similarity`. Pure functions. |
| `app/schema.sql` | Edit. New tables, removed columns and tables. |
| `app/files.py` | Edit. Add kind `audio`. |
| `app/location.py` | Delete. |
| `app/courses.py` | Edit. New course fields, no location. |
| `app/attendance.py` | Rewrite. |
| `app/scheduler.py`, `app/main.py` | Edit. Wire sound checks and settings. |
| `app/routes_student.py`, `app/routes_lecturer.py` | Edit. New endpoints. |
| `app/static/sound.js` | New. `recordWav(seconds)`. |
| `app/static/student.js`, `lecturer.js`, `templates/*.html` | Edit. |
| `tests/test_soundmatch.py` | New. |
| `tests/test_attendance.py`, `test_courses.py`, `test_foundation.py`, `test_api.py` | Rewrite or edit. |
| `tools/load_test.py`, `tools/browser_test.py`, `README.md`, `../*_Attendance.md` | Edit. |

---

### Task 1: Sound matching

**Files:**
- Create: `app/soundmatch.py`
- Test: `tests/test_soundmatch.py`

**Interfaces:**
- Produces: `envelope(wav_bytes: bytes) -> list[float]` (RMS per 50 ms, empty list for unreadable or empty input), `similarity(a: list[float], b: list[float], max_shift: int = 30) -> float` (best Pearson correlation over shifts from `-max_shift` to `+max_shift` frames, between `0.0` and `1.0`, never negative, `0.0` when either input is empty, shorter than 20 frames, or has no variation), `make_wav(samples: list[int], rate: int = 8000) -> bytes` (test helper, in the same module so tests and the load tool can build WAVs).

- [ ] **Step 1: Write the failing tests** in `tests/test_soundmatch.py`. Build signals with `random.Random(1)`: speech-like noise whose loudness changes slowly (for example amplitude = abs(sin) pattern times random noise), 10 seconds at 8000 Hz.
  - `test_same_recording_with_noise_scores_high`: signal A, and A plus 30% extra random noise → `similarity(envelope(A), envelope(A_noisy)) > 0.8`.
  - `test_shifted_recording_scores_high`: B is A delayed by 1 second → score above 0.8.
  - `test_different_recordings_score_low`: two independently generated signals → score below 0.3.
  - `test_silence_and_garbage_score_zero`: `envelope(b"not a wav") == []`, `similarity([], [1.0]*50) == 0.0`, `similarity([0.5]*100, [0.5]*100) == 0.0`.
- [ ] **Step 2: Run** `tests/test_soundmatch.py` and confirm it fails (module missing).
- [ ] **Step 3: Implement** both functions and `make_wav` in `app/soundmatch.py`. `envelope` reads with `wave`, handles 16-bit mono only (anything else returns `[]`), catches `wave.Error`, `EOFError` and `struct.error`. `similarity` slides one list over the other, correlates the overlapping part, and ignores shifts leaving fewer than 20 overlapping frames.
- [ ] **Step 4: Run** the tests and confirm they pass.

---

### Task 2: Schema, files and course service

**Files:**
- Modify: `app/schema.sql`, `app/files.py`, `app/courses.py`, `tests/test_courses.py`, `tests/test_foundation.py`
- Delete: `app/location.py`

**Interfaces:**
- Produces schema (table and column names are fixed, later tasks use them):
  - `course(id, name, late_after_minutes INTEGER NOT NULL DEFAULT 10, online_url TEXT NOT NULL DEFAULT '')`
  - `timetable_slot(id, course_id, weekday, start_time, end_time)`
  - `session(id, course_id, slot_id, day, start, "end", status)`
  - `check_in(session_id, student_id, mode TEXT NOT NULL, chosen_at TEXT NOT NULL, late INTEGER NOT NULL, PRIMARY KEY (session_id, student_id))` with `mode` being `in_class` or `online`
  - `sound_check(id, session_id, started_at, closes_at, status TEXT NOT NULL DEFAULT 'collecting', lecturer_audio TEXT)` with status `collecting`, `closed` or `void`
  - `sound_result(sound_check_id, student_id, audio_path TEXT, score REAL, matched INTEGER, PRIMARY KEY (sound_check_id, student_id))`
  - `attendance_record(session_id, student_id, status, override_status, override_note, PRIMARY KEY (session_id, student_id))`
- `CourseService.create_course(name: str, late_after_minutes: int = 10, online_url: str = "") -> int` (late limit 0 to 120, else `ValueError`), `CourseService.add_lecture(course_id, weekday, start_time, end_time) -> int`.
- `FileService` kind `audio`: extension `.wav`, check `head.startswith(b"RIFF")`, limit 300 KB, label `a WAV audio file`. Constructor gains `max_audio: int = 300 * 1024`.

- [ ] **Step 1: Update tests first.** In `test_courses.py`: replace the defaults test with `test_create_course_defaults_and_validation` asserting defaults `late_after_minutes == 10`, `online_url == ""`, and that `late_after_minutes=121` raises `ValueError`; delete `test_lecture_needs_radius_with_point`. In `test_foundation.py` delete the haversine and location tests and the `UNIQUE (spot_check_id, student_id)` test; add `test_check_in_is_unique_per_session_and_student` (second insert raises `IntegrityError`). Add to the files tests a `save(..., "audio")` accept case (`b"RIFF..."`), a reject case (`b"hello"`) and a size-limit case (301 KB).
- [ ] **Step 2: Run** `tests/test_courses.py tests/test_foundation.py` and confirm failures.
- [ ] **Step 3: Rewrite** the affected tables in `schema.sql`, drop `spot_check` and `response`, add the new tables. Edit `files.py` and `courses.py` as in Interfaces. Delete `app/location.py` and its imports.
- [ ] **Step 4: Move the old database aside** so the new schema applies: rename `data/smartclass.db` to `data/smartclass.db.old` (old attendance data is test data, see the spec).
- [ ] **Step 5: Run** the two test files and confirm they pass.

---

### Task 3: Check-in, statuses, override and reports

**Files:**
- Rewrite: `app/attendance.py` (keep `open_due_sessions`, `start_now`, `_create_session`, `open_session`, `cancel_session`, `close_due_sessions`, `end_session_now` from the old file, minus spot-check and location code)
- Rewrite: `tests/test_attendance.py`

**Interfaces:**
- Constructor: `AttendanceService(db, clock, hub, files, match_threshold: float = 0.5)`.
- Constants: `STATUSES = ("In class", "In class (late)", "Online", "Online (late)", "Missing", "Absent")`.
- `check_in(student, session_id: int, mode: str) -> dict`: returns `{"result": "recorded", "status": <str>, "online_url": <str or None>}` or `{"result": "rejected", "reason": "unknown_session" | "session_closed" | "not_enrolled" | "already_chosen" | "bad_mode"}`. Publishes `table_changed` on `lecturer`.
- `compute_statuses(session_id: int) -> None`: for every enrolled student, upserts `attendance_record.status` (keeps override columns). Rules: no check-in → `Absent`; online → `Online` or `Online (late)`; in class → `In class` or `In class (late)`, except `Missing` when at least one non-void closed sound check exists and the student matched none of them.
- `override_status(session_id: int, student_id: int, status: str, reason: str) -> None`: `ValueError` for a status outside `STATUSES`, an empty reason, or an unknown session.
- `session_table(session_id: int) -> dict` with `{"session": dict, "rows": [{"student_id", "student_number", "name", "mode", "late", "sound_checks": int, "sound_matched": int, "computed_status", "status", "override_note", "overridden": bool}]}`; `status` is the override if set, else the computed one.
- `course_report(course_id: int) -> list[dict]` one dict per student: `student_number`, `name`, `sessions`, and one count per status key `in_class`, `in_class_late`, `online`, `online_late`, `missing`, `absent`, plus `attendance_rate` and `overrides` (number of overridden sessions) (percent of closed sessions with an in-class or online status of any kind, rounded, `None` when no closed sessions). Uses effective statuses (overrides count).
- `export_session(session_id) -> bytes` and `export_course(course_id) -> bytes`: CSV through `csvio.to_csv_bytes`. Session columns: `student_number, name, status, overridden (yes/no), override_note`. Course columns: `student_number, name, sessions, in_class, in_class_late, online, online_late, missing, absent, attendance_rate, overrides`.
- `student_sessions(student) -> list[dict]`: open sessions of the student's courses, each `{"session_id", "course_id", "course", "mode", "late", "online_url" (only if mode is online), "sound": None | {"id", "status", "matched"}}`. `student_history(student)` keeps its old shape without `answered` and `total`.

- [ ] **Step 1: Write the failing tests** (use `FakeClock`, tmp database, `FileService` on `tmp_path`; a helper builds a course, a student list and a session through `start_now`):
  - `test_check_in_on_time_and_late`: choose at +9:59 → `In class`; another student at +10:01 → `In class (late)`; online likewise gives `Online` and `Online (late)`.
  - `test_online_check_in_returns_url_in_class_does_not`.
  - `test_second_check_in_rejected_already_chosen` and `test_not_enrolled_and_closed_session_rejected`.
  - `test_no_choice_is_absent_after_close`.
  - `test_in_class_without_any_sound_check_is_in_class`.
  - `test_override_changes_status_and_requires_reason`, `test_override_any_of_six_statuses`, `test_override_survives_recompute`.
  - `test_course_report_counts_and_rate`: two closed sessions, mixed statuses, assert each count and the rate.
  - `test_exports_have_bom_and_override_note` (bytes start with the UTF-8 BOM).
- [ ] **Step 2: Run** `tests/test_attendance.py` and confirm failures.
- [ ] **Step 3: Implement** the interfaces above in `app/attendance.py`. `close_due_sessions` calls `compute_statuses`. Delete every spot-check, tap and location method.
- [ ] **Step 4: Run** the file and confirm it passes.

---

### Task 4: Sound checks

**Files:**
- Modify: `app/attendance.py`, `tests/test_attendance.py`

**Interfaces:**
- Consumes: Task 1 `envelope`, `similarity`, `make_wav`; Task 2 `FileService.save(fileobj, "audio")` and `delete`.
- `start_sound_check(session_id: int) -> int`: `ValueError` if the session is not open. Sets `closes_at = now + 15 s`. Publishes `sound_check_start` on `course:<id>` with `{"id": <check id>, "seconds": 10}`.
- `submit_lecturer_audio(sound_check_id: int, fileobj) -> dict`: stores `sound_check.lecturer_audio`; `{"result": "received"}` or `{"result": "rejected", "reason": "window_closed" | "unknown_check" | "already_uploaded"}`.
- `submit_student_audio(student, sound_check_id: int, fileobj) -> dict`: same shape, extra reasons `not_in_class` (no in-class check-in for the session) and `not_enrolled`. First upload wins. Inserts `sound_result(audio_path=<rel path>)`.
- `close_due_sound_checks(now: datetime) -> list[int]`: for each `collecting` check with `closes_at <= now`: if the lecturer audio is missing or its envelope has under 20 frames, status becomes `void`. Otherwise score every uploaded file and set `score` and `matched` (`score >= match_threshold`). In-class students who uploaded nothing get a `sound_result` with `matched = 0`, `score = 0`. In a `finally`, delete every audio file of the check (the lecturer's and the students'), set `audio_path` and `lecturer_audio` to NULL, and set the status (`closed` or `void`). Then `compute_statuses` for the session, and publish `sound_result` on `course:<id>` and `table_changed` on `lecturer`.
- Student view: `student_sessions` (Task 3) reports `sound` from the latest check of the session.

- [ ] **Step 1: Write the failing tests** (use `make_wav` with the same seeded noise signal as Task 1; one helper creates a session with three in-class students and one online student):
  - `test_matching_upload_is_matched_and_audio_deleted`: after `clock.advance(15)` and `close_due_sound_checks`, the student's `matched == 1` and `files.path_of` shows no file left in `uploads/audio`.
  - `test_non_matching_and_silent_students_are_missing`: one uploads different noise, one uploads nothing → both `Missing`; the matching one is `In class`.
  - `test_one_matching_check_out_of_two_is_enough`.
  - `test_void_check_when_lecturer_audio_missing`: nobody becomes `Missing`, status `void`.
  - `test_double_upload_late_upload_and_online_student_rejected`: assert each reason string; only one file exists for the student.
  - `test_corrupt_wav_scores_zero_and_files_deleted`: upload `b"RIFF" + b"x" * 100`.
  - `test_check_does_not_close_before_window`: at +14 s the check is still `collecting`.
  - `test_sound_check_event_published`: `hub.published` contains `("course:<id>", "sound_check_start", ...)`.
- [ ] **Step 2: Run** and confirm failures.
- [ ] **Step 3: Implement** the four methods. Scoring is `similarity(envelope(lecturer_bytes), envelope(student_bytes))`.
- [ ] **Step 4: Run** `tests/test_attendance.py` and confirm everything passes.

---

### Task 5: Wiring, settings and routes

**Files:**
- Modify: `app/main.py`, `app/scheduler.py`, `app/routes_student.py`, `app/routes_lecturer.py`
- Test: `tests/test_api.py`

**Interfaces:**
- `Settings.match_threshold: float` from `MATCH_THRESHOLD` (default `0.5`); `build_services` passes `s.files` and the threshold to `AttendanceService`.
- `Scheduler.tick`: calls `open_due_sessions`, `close_due_sound_checks`, `close_due_sessions` (in that order); no `update_spot_checks`.
- Student routes: `POST /api/sessions/{session_id}/check-in` body `{"mode": "in_class" | "online"}` returns the `check_in` dict; `POST /api/sound-checks/{id}/audio` multipart `file` returns the dict. `/api/state` drops `checks` and gains `sessions` (from `student_sessions`).
- Lecturer routes: `POST /api/lecturer/sessions/{id}/sound-check` returns `{"id": ...}`; `POST /api/lecturer/sound-checks/{id}/audio` multipart `file`; `GET /api/lecturer/courses/{id}/export.csv` returns the course report; the `CourseIn` body becomes `name, late_after_minutes = 10, online_url = ""`; `LectureIn` loses `lat, lng, radius_m`; `GET .../students` returns the `course_report` fields in place of `attendance_pct`. Remove `/api/spot-checks/{id}/respond`.

- [ ] **Step 1: Rewrite the API flow tests** in `tests/test_api.py` with `TestClient` (same fixtures as today): register two students; session starts; student A checks in `in_class`, B `online` and receives the URL; lecturer starts a sound check; A uploads a WAV matching the lecturer's, B's upload is rejected; clock advances 15 s and the scheduler ticks; the table shows A `In class`; wrong lecturer password gives 401; a student route without cookies gives 401. Add `test_course_export_csv_has_all_students`.
- [ ] **Step 2: Run** `tests/test_api.py` and confirm failures.
- [ ] **Step 3: Implement** the changes above.
- [ ] **Step 4: Run** the full suite `.\.venv\Scripts\python.exe -m pytest tests -v` and confirm everything passes.

---

### Task 6: Pages (student and lecturer)

**Files:**
- Create: `app/static/sound.js`
- Modify: `app/static/student.js`, `app/static/lecturer.js`, `app/templates/student.html`, `app/templates/lecturer.html`, `app/static/app.css` (only if needed)

**Interfaces:**
- `sound.js` exposes `recordWav(seconds)` returning a `Promise<Blob>` of a mono 16-bit 8 kHz WAV, using `getUserMedia`, an `AudioContext`, and downsampling in JavaScript. Errors (permission refused, no microphone) reject with a readable message.
- Student page, per open session: two buttons **I'm in class** and **I'm online** until a choice is made, then the chosen status text; for online, the lecture URL or code. On the SSE event `sound_check_start`, an in-class student records 10 seconds, uploads to `/api/sound-checks/{id}/audio`, and shows "Recording..." then the result. After the check closes the page shows "Matched" or "Not matched. If you are in class, tell your lecturer." A refused microphone shows "Microphone blocked. Tell your lecturer." The page re-reads `/api/state` on wake-up, as today.
- Lecturer page, Setup tab: course form has late limit and lecture URL or code fields; no location fields in lecture form. Live class tab: a **Sound check** button (runs `recordWav(10)` on the lecturer's device and uploads to `/api/lecturer/sound-checks/{id}/audio`), the attendance table with columns student, mode, late, sound checks matched, status, and the existing override control with the six statuses. Students tab: report columns from Task 3 and a **Download report** button (`/api/lecturer/courses/{id}/export.csv`).

- [ ] **Step 1: Implement** `sound.js` and load it before `student.js` and `lecturer.js` in both templates.
- [ ] **Step 2: Edit** the student page as above; delete all spot-check, tap and geolocation code.
- [ ] **Step 3: Edit** the lecturer page as above; delete all location and N of M code.
- [ ] **Step 4: Check by hand.** Run `.\.venv\Scripts\python.exe run.py`, open `/lecturer` and two `/student` windows on `localhost`, check in both ways, press Sound check, and confirm the table updates. Expected: no console errors; the in-class student shows a result message.

---

### Task 7: Tools, documents and cleanup

**Files:**
- Modify: `tools/load_test.py`, `tools/browser_test.py`, `README.md`, `../SRS_Attendance.md`, `../UseCases_Attendance.md`, `../Components_Attendance.md`, `../Design_Attendance.md`, `../TestingStrategy_Attendance.md`, `../HANDOFF.md`

- [ ] **Step 1: Load test.** Change `load_test.py` to: 200 students check in (mixed modes), the lecturer starts a sound check, in-class students upload `make_wav` signals, and the test asserts every request succeeds and the final table has 200 rows. Command: `.\.venv\Scripts\python.exe tools\load_test.py 200`. Expected: prints success and a time.
- [ ] **Step 2: Browser test.** Update `browser_test.py` for the new buttons. Launch Chrome with `--use-fake-device-for-media-stream --use-file-for-fake-audio-capture=<a wav file>` and `--use-fake-ui-for-media-stream` so the microphone works without a prompt.
- [ ] **Step 3: Documents.** In the SRS, replace spot-check and location requirements with the spec's goals (new requirement ids, keep the numbering style); update use cases, the component list, the class and sequence diagrams (new classes `check_in`, `sound_check`, `SoundMatcher`), the testing strategy table (a row per new class), the README demo script and settings table (`MATCH_THRESHOLD`; remove `window_seconds` and location text), and add a dated section at the end of `HANDOFF.md` recording this redesign.
- [ ] **Step 4: Search for leftovers.** Grep `app`, `tests`, `tools` and `README.md` for `spot_check`, `LocationChecker`, `radius_m`, `Flagged`, `Partial`, `window_seconds`. Expected: no matches except in this plan and the spec.
- [ ] **Step 5: Run** the full suite `.\.venv\Scripts\python.exe -m pytest tests -v`. Expected: all pass.

---

### Task 8: Tune the threshold with real phones

**Files:**
- Modify: `app/main.py` (default only), `README.md` (known limits)

- [ ] **Step 1: Run a real check.** With the tunnel running and 2 or 3 real phones in a room (lecturer's laptop on the front desk, one lecturer speaking), run 3 sound checks. Before closing, log each score (temporarily, at INFO level in `close_due_sound_checks`, then keep it as one log line per student: id, score, matched).
- [ ] **Step 2: Decide.** Matching phones should score clearly above non-matching ones (for example a phone placed in another room or a phone playing different speech). Set `match_threshold`'s default between the two groups and write the observed ranges in the README under "Known limits".
- [ ] **Step 3: Run** the full suite once more. Expected: all pass.

---

## Self-review

- **Spec coverage:** choice and URL (Tasks 3, 5, 6); late (Task 3); sound check with raw audio and deletion (Tasks 1, 4, 5, 6); statuses and Missing rule (Tasks 3, 4); override (Task 3); report and CSV (Tasks 3, 5, 6); removals (Tasks 2, 3, 5, 6, 7); threshold tuning (Task 8). The spec's "Left to the builder" items appear in Tasks 1, 2 and 6.
- **Type consistency:** `check_in`, `start_sound_check`, `submit_student_audio`, `submit_lecturer_audio`, `close_due_sound_checks`, `compute_statuses`, `student_sessions` are named the same in every task that uses them.
- **Review Focus coverage:** items 1, 3 and 4 are tests in Task 4, item 2 is in Task 4, item 5 is in Task 3.
- **Open risk:** the match threshold is untested until Task 8. Tasks 1 to 7 use a synthetic signal.
