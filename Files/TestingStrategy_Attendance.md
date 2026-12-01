# Testing Strategy

**Project:** Smart Classroom Web Application
**Version:** 1.3  |  **Date:** 2026-11-30
**Related:** `Design_Attendance.md` (classes and sequences), `SRS_Attendance.md` (v2.4), `UseCases_Attendance.md` (v1.3), `SOW_Attendance.md` (§5 acceptance and §9 process), `TechStack_Attendance.md`

**Revision history**
- 1.3 (2026-11-30): matches SRS 2.4 and the code. Added the In class or Online choice, the Online status, counted lectures and the attendance rate, the Excel history, students in several courses, best-fix location and the distance message, and the homework redesign (questions PDF, deadline, 5 versions, comparison with other students' work, similarity note, grades, protected downloads, 20 MB PDF limit, 14 MB AI request budget). Removed tests of behaviour that no longer exists (equal-part planning, dropped checks, `haversine_m` and `valid_point`, `course_report`, device-conflict rows, the dataset opt-in at upload). Section 3 and the new section 4.0 describe the real test suite (175 tests).
- 1.2 (2026-11-30): geolocation spot checks.

Guiding rule, as for the rest of the project: **keep it simple.** Test the rules that can go wrong, not every line. Every class in `Design_Attendance.md` has a row in section 4.

---

## 1. Goals
1. Each SOW acceptance item passes as an automated test where possible.
2. The rules that protect attendance (spot-check planning, the window, duplicates, the radius, bad coordinates, the In class or Online choice, the N of M status rule, Flagged) are tested with boundary values.
3. Secrets never leave early or reach the wrong person: the planned times of spot checks, a quiz's correct option, sample documents and other students' work, and the lecturer-only similarity note. Coordinates are never stored.
4. A slow or failing AI service breaks nothing but its own job.
5. The demo works on real phones, in the real room, over HTTPS.

## 2. Test levels

| Level | What it tests | Tools | Speed |
|-------|---------------|-------|-------|
| L1 Unit | One class or function with no database: `LocationChecker` (`valid`, `distance_m`, `is_inside`), the Excel writer `app/xlsxio.py`, CSV and Excel import parsing, `split_review` | pytest | milliseconds |
| L2 Service | A service with a real temporary SQLite database, fake clock, fake AI client, temporary upload folder | pytest | tens of ms |
| L3 API | Routes, login, cookies, status codes, SSE, page and script content, through FastAPI's test client | pytest + `httpx` / `TestClient` | tens of ms |
| L4 Load | 200 simulated students choosing In class, reading their state and answering one spot check by tap at the same moment | `asyncio` + `httpx` script (`tools/load_test.py`) against a real server process | about 10 seconds |
| L5 Manual | Real phones, real browsers, real room, real AI service | checklist, recorded in the test report | minutes |

Most tests sit in L2 and L3. L4 and L5 are few and aimed at the non-functional requirements. A browser script (`tools/browser_test.py`) exists between L3 and L5, but it has never been run (section 9).

## 3. Tools and test doubles

| Item | Use |
|------|-----|
| `pytest` | runner; fixtures; parametrized cases |
| `httpx` + FastAPI `TestClient` | L3 and L4 |
| **Temporary SQLite database** | a fresh file per test (`db` fixture in `tests/conftest.py`, built from `schema.sql`), so the real SQL and the `UNIQUE` rules are tested. No mocked database |
| **`FakeClock`** (`app/clock.py`) | freezes and advances time (`set`, `advance`); every window, session start, deadline and timeout test uses it. The `clock` fixture starts on Tuesday 2026-11-10 09:00 |
| **`FakeAiClient`** (`app/ai.py`) | returns canned text, or raises an error on demand; used in all automated tests |
| **`GeminiClient` with a stubbed `_generate`** | one test checks the order and content of the request the real client would build, without any network call |
| **Temporary upload folder** | per test, under pytest's `tmp_path`; deleted afterwards |
| **Seeded random source** | the `rng` fixture is `random.Random(42)`, so the hidden spot-check times are the same in every run |
| **Fixed coordinates** | tests send points at known distances from the classroom point, plus bad values, instead of a real phone location |
| **Old schema files** | `tests/old_schema.sql` and `tests/prev_schema.sql` are earlier database shapes, used to test the upgrade at startup |
| **`node --check`** | `tests/test_pages.py` checks the syntax of every file in `app/static/*.js` with Node.js; the test is skipped when `node` is not installed |

Real services are never called in automated tests. The real AI service and the real location of real phones are tested only in L5.

Folder layout (flat, one file per area):

```
tests/
  conftest.py               fixtures: db, clock, hub, rng
  old_schema.sql, prev_schema.sql   earlier database shapes
  test_*.py                 L1 to L3 tests (section 4.0)
tools/
  load_test.py              L4 script
  browser_test.py           browser script (Playwright), not run
```

The L5 checklist is section 7 of this document. The `env` fixture (app, fake clock, fake AI, test client) and helpers such as `register` and `setup_course` live in `tests/test_api.py` and are reused by other files.

## 4. Test plan per class

### 4.0 The automated suite as it exists

Counts are from `pytest --collect-only` on 2026-11-30. One full run on that date gave **175 passed** (19 seconds, one deprecation warning from `starlette.testclient`).

| File | Tests | What it covers |
|------|-------|----------------|
| `tests/test_foundation.py` | 18 | Database and `LocationChecker`: the `UNIQUE` rules on answers and device tokens, rollback, known distance, invalid coordinates never inside, a point without a radius never matches, the radius boundary, course defaults, and the upgrade of older database files (v2 shape kept, older spot-check and sound-check shapes rebuilt, `online_url` and `session_mode` added, homework columns added) |
| `tests/test_courses.py` | 9 | `CourseService`: defaults and validation of M, N and window, a radius required with a point, CSV import all or nothing (Hebrew and BOM), registration, re-login and new device, unknown student refused, login ignores case and spaces, a new-device attempt leaves no row, the meeting link stored and changed |
| `tests/test_xlsx_import.py` | 9 | Excel student import: participant layout with the email as login, inline strings and blank rows, number and name columns, bad sheets rejected with the row, a file that is not Excel |
| `tests/test_xlsxio.py` | 4 | The stdlib Excel writer: round trip with Hebrew, numbers and empty cells, column widths capped at 60, an empty sheet and many columns, characters illegal in XML dropped |
| `tests/test_attendance.py` | 33 | `AttendanceService`: sessions from the timetable, M hidden checks that do not overlap, different draws per seed, short sessions, check times hidden, status boundaries (N-1, N, N+1, zero), duplicate answers, window boundaries, not enrolled and no token, location inside, outside and missing, no coordinates stored, both Flagged rules, override with reason, cancelled sessions, restart, the choice (once, rejections, link only for Online, checks hidden until In class, answers refused without a choice or when Online), the Online status and rule order, reset choice and recompute, counted lectures and rate, legacy sessions without choices, the session CSV, and the Excel history layout, including a course with no lectures |
| `tests/test_polls_comments.py` | 11 | Polls and quizzes (open session needed, 2 to 6 options, quiz secret, one vote, results after close, one open poll, closed at session end) and comments (rules, stored without a session, pop-up without author, dismiss) |
| `tests/test_ai_files.py` | 11 | `FileService` (type checked by content, size limit with no partial file, random stored names, path traversal blocked), the summary lifecycle, retry and recovery after restart, recording download access, sample documents never exposed to students, redaction, the generic failure message |
| `tests/test_homework.py` | 16 | `HomeworkService` assignments and versions: questions and deadline required, questions download only when enrolled, versions numbered and capped at 5, failed versions not counted, deadline boundary, moving the deadline reopens, legacy assignments without cap or deadline, replacing the questions file, concurrent uploads cannot pass the cap, the student view has no similarity or sample documents, lecturer views, another course's student refused, a deadline with a time zone refused |
| `tests/test_homework_ai.py` | 19 | The AI check: the request holds the questions, the work and the comparison set; the first student is compared with nothing; two texts saved apart; own versions never compared; latest version of each other student; legacy work without opt-in not shared; legacy opt-in rows not duplicated; the 8-file and 14 MB limits; "Compared with N works."; retry and "Check again" with course events; redaction of both texts; `split_review`; the fake opinion has no examples; the Gemini request built in order (stubbed, no network); files over 14 MB fail with a clear message |
| `tests/test_homework_grades.py` | 9 | Grades: validation (0 to 100, strict JSON number, huge integer), the student sees the grade and the version note, change and pin to a version, grade events, unfinished versions cannot be graded, protected file access through the service and the API |
| `tests/test_api.py` | 31 | End-to-end HTTP flows: lecturer and student login, single login, the location flow, close and export, the Excel download, quiz secrecy, comments and pop-up, summary and recording download, another course's student refused, homework flow and privacy, assignment routes, new-device approval, Start now and the SSE endpoint, removed endpoints gone, case-insensitive login, upload size caps (413 even when the header lies, 401 before the body), Excel import, the meeting link, the choice and Where column, reset choice, the course page, two courses in `/api/state`, an empty file part, no similarity in `/api/state`, the recheck route, decoding errors logged and not shown |
| `tests/test_pages.py` | 5 | Pages served (`/course/{id}`, `/lecturer` with and without login); `student.js` and `lecturer.js` use the new homework endpoints, `student.js` has no `similarity` and no `add_to_dataset`; `node --check` on each of the 2 static scripts |
| **Total** | **175** | |

The rows in 4.1 to 4.7 below say which classes these tests cover. Class names are those of `Design_Attendance.md` and the code.

### 4.1 Database and schema (C16, C17)
| Class | Level | Key cases |
|-------|-------|-----------|
| Entities and the database | L2 | `UNIQUE(spot_check_id, student_id)` on `response` rejects a second answer; `UNIQUE(device_token)` rejects a repeat; a failed transaction rolls back; a new file and a file opened twice work; an older database file is upgraded in place (spot-check and sound-check shapes rebuilt, `online_url`, `session_mode` and the homework columns added) |

### 4.2 Time and scheduling (C11, C12)
| Class | Level | Key cases |
|-------|-------|-----------|
| `Clock` / `FakeClock` | L1 | `FakeClock.advance` and `set` move `now()`; used by every time-based test |
| `Scheduler` and session opening | L2 | A timetabled session opens once at its start and not outside its slot. After a restart the open session and its checks still run. A check whose window passed while the server was down is closed and still counts (FR-4.10) |

### 4.3 Attendance (C4, C5)
| Class | Level | Key cases |
|-------|-------|-----------|
| `LocationChecker` (`valid`, `distance_m`, `is_inside`) | L1 | A known distance is right; invalid coordinates are never inside; a point without a radius never matches; the radius boundary |
| `AttendanceService` planning | L2 | M checks at random times over the rest of the session, never overlapping; a different seed gives a different draw; a short session gets fewer, shorter checks, never zero. Check times are never sent before a check opens, also not in the SSE event |
| `AttendanceService` choice | L2 | `choose_mode` records once; a second choice gets `already_chosen` and a closed session `session_closed`. Only an Online student gets `online_url`. Checks are hidden until the student chose In class. `reset_choice` lets the student choose again and recomputes an existing record |
| `AttendanceService` answers | L2 | A second answer gets `already_answered`. Window boundaries give `window_closed`. Not enrolled and no device token are refused. Answers without a choice get `choose_first`, from an Online student `online_student`. A location inside the radius is recorded; outside gets `outside` with `not_inside_radius`, the distance and the radius; bad coordinates or no point get `no_location`. The `response` row has no coordinates |
| `AttendanceService` status | L2 | Boundaries of the N of M rule (N-1, N, N+1, zero). Flagged when one token answers for two students and when one student uses two tokens. Online wins over the answer rules. Override keeps the computed status and requires a reason. A cancelled session creates no records. A legacy session without choice rows treats students with answers as in class |
| `AttendanceService` reading and export | L2 | `session_table` gives an Online student zero answers and a Where value. `counted_sessions` and the attendance rate follow FR-5.3 and FR-6.2. `export_session` has the FR-6.4 columns. `export_course_xlsx` has the "Attendance" and "Overrides" sheets in the FR-6.4 layout; a course with no counted lectures gives the header row only |
| Secrecy | L2 + L3 | No student payload contains a scheduled check or its `opens_at`; no table has a latitude or longitude column for answers |

### 4.4 Course, import and export files, device binding (C3, C15)
| Class | Level | Key cases |
|-------|-------|-----------|
| `CourseService` | L2 | Defaults M = 4, N = 3, window 60 seconds and their limits. A lecture point needs a radius. Unknown address refused; login ignores case and spaces. Second device refused until approved, and the attempt leaves no row. The meeting link is stripped and can be changed |
| CSV and Excel import (`app/csvio.py`) | L1 / L2 | A malformed file is rejected as a whole with the row; Hebrew and a BOM are read; the Excel participants layout uses the email as login; blank rows and inline strings; a file that is not Excel is rejected |
| Excel writer (`app/xlsxio.py`) | L1 | Round trip with Hebrew, numbers and empty cells; column widths; XML-illegal characters dropped |

### 4.5 Polls and comments (C6, C7, C2)
| Class | Level | Key cases |
|-------|-------|-----------|
| `PollService` | L2 | A poll needs an open session; 2 to 6 options; one open poll at a time; one vote per student; vote after close rejected; not enrolled and bad option rejected; the poll closes with its session. A quiz never exposes the correct option before close; an opinion poll has no right or wrong |
| `CommentService` | L2 | Length rules; stored with no session when none is open; pop-up hides the author; dismiss clears it |
| `EventHub` | L2 + L3 | Course events on grades, retry and "Check again"; the SSE endpoint refuses an unregistered caller. Delivery within 2 seconds under load is only checked by the L4 script |

### 4.6 Files and AI (C8, C9, C10, C13, C14)
| Class | Level | Key cases |
|-------|-------|-----------|
| `FileService` | L2 | File type checked by content; a file over the limit leaves no partial file; stored names are random; path traversal is blocked. Upload caps per route through the API |
| `AiClient` contract | L2 | `FakeAiClient` returns canned text and can fail. `GeminiClient` builds one request with the prompt, the questions, the work and the comparison files in order (network call stubbed) |
| `AiJobRunner` | L2 | A failed summary or check can be retried; a running job recovers after a restart; questions and work over 14 MB fail with a clear message |
| `SummaryService` | L2 | Lifecycle pending to done; students see a summary only when enrolled; recording download only for enrolled students and the lecturer |
| `HomeworkService` | L2 | Assignment needs questions and deadline; up to 5 counted versions until the deadline, failed versions not counted, checked in one transaction (concurrent test); legacy assignments without cap; comparison set (own work excluded, latest of each other student, 8 files, 14 MB, legacy opt-in once); two texts stored apart, both redacted; similarity note starts "Compared with N works."; retry and "Check again"; grades only on finished versions |
| Homework access (routes) | L3 | No student response contains `similarity`; no student route lists or opens sample documents or other students' work; questions and version PDFs only through authenticated endpoints |

### 4.7 Routes and login (C1)
| Class | Level | Key cases |
|-------|-------|-----------|
| Routes and login | L3 | Lecturer routes without HTTP Basic return 401, and an upload without login is refused before the body is read. Student routes need registration. A new login ends the old one. Removed endpoints (sound check, the old `/answer`) are gone. The course page is served to anyone. `/api/state` lists every course of a student with an open session. Decoding errors are logged and not shown raw |

## 5. Traceability to the SRS and SOW

| WP | Main automated tests | Level |
|----|----------------------|-------|
| WP1 | Course defaults and limits, classroom point needs a radius, CSV and Excel import, database upgrade | L1, L2 |
| WP2 | Registration by email, case ignored, new device refused and not recorded, approval, single login | L2, L3 |
| WP3 | Session opens from the timetable, random non-overlapping checks, short sessions, cancel, restart | L2 |
| WP4 | The choice, tap and location answers, radius and distance reply, bad coordinates, refusal reasons, duplicate | L1, L2, L3 |
| WP5 | Status rule (N of M, Online, Flagged), override with reason, reset choice | L2 |
| WP6 | Session table with Where, session CSV, Excel history layout, counted lectures and rate | L1, L2, L3 |
| WP7 | Comment limits, linking, pop-up | L2, L3 |
| WP8 | Poll limits, one vote, quiz secrecy, close | L2 |
| WP9 | Upload, job states, failure and retry, restart, access to the recording | L2, L3 |
| WP10 | Assignments, versions and deadline, comparison set and limits, two texts, redaction, grades, protected downloads | L2, L3 |
| WP11 | Load test, HTTPS, no coordinates stored, no key in the repository | L4, L5 |

Traceability to SRS 2.4 IDs (test names are in the files listed in 4.0):

| SRS ID | Tests |
|--------|-------|
| FR-1.2 | `test_csv_import_all_or_nothing`, `test_csv_import_handles_hebrew_and_bom`, `tests/test_xlsx_import.py`, `test_import_students_from_excel_file` |
| FR-1.3 | `test_create_course_defaults_and_validation`, `test_course_defaults_and_no_old_columns` |
| FR-1.4 | `test_lecture_needs_radius_with_point`, `test_point_without_radius_never_matches` |
| FR-1.5 | `test_online_url_stored_stripped_and_settable`, `test_course_online_link_round_trip` |
| FR-1.6 | Not tested automatically (page content only, L5) |
| FR-2.1, FR-2.4 | `test_register_relogin_and_new_device`, `test_unknown_student_cannot_register`, `test_login_ignores_case_and_spaces`, `test_student_login_ignores_case`, `test_new_login_ends_old_one`, `test_register_page_asks_for_an_email_not_a_number` |
| FR-2.3, FR-2.6 | `test_new_device_needs_approval_through_api`, `test_new_device_attempt_leaves_no_trace_in_the_database` |
| FR-2.7, FR-2.8 | `test_state_lists_both_courses_with_session_open`, `test_course_page_is_served_to_anyone`, `test_pages_are_served` |
| FR-3.1, FR-3.2 | `test_session_opens_once_from_timetable`, `test_session_does_not_open_outside_slot`, `test_cancelled_session_creates_no_records`, `test_start_now_and_sse_endpoint_requires_registration` |
| FR-4.1, FR-4.2 | `test_four_hidden_checks_do_not_overlap_and_fit`, `test_random_draw_is_different_between_seeds`, `test_short_session_gets_fewer_shorter_checks_never_zero` |
| FR-4.3, NFR-6 | `test_check_times_not_visible_before_open`, `test_spot_check_event_carries_no_future_times` |
| FR-4.4, FR-4.12 | `test_choose_mode_records_once`, `test_choose_mode_rejections`, `test_spot_checks_hidden_until_in_class`, `test_mode_choice_flow_and_where_column` |
| FR-4.5, FR-4.6 | Not tested automatically: browser behaviour (best fix, "I'm here" with a reason) is only in the unrun browser script and L5 |
| FR-4.7 | `test_location_inside_outside_and_missing`, `test_radius_boundary`, `test_invalid_coordinates_never_inside`, `test_location_flow_through_api` |
| FR-4.8 | `test_second_answer_same_check_rejected`, `test_window_boundaries`, `test_not_enrolled_and_no_token_rejected`, `test_answers_rejected_without_choice_or_when_online`, `test_response_unique_per_check_and_student` |
| FR-4.9, NFR-7 | `test_no_raw_coordinates_stored` |
| FR-4.10 | `test_restart_continues` |
| FR-4.13 | `test_online_choice_returns_link_only_for_online` |
| FR-4.14 | `test_reset_choice`, `test_reset_recomputes_existing_record`, `test_reset_choice_and_auth` |
| FR-5.1, FR-5.2, 3.5.1 | `test_status_boundaries_n_minus_1_n_n_plus_1`, `test_absent_when_zero`, `test_status_online_and_order`, `test_flagged_when_one_token_answers_for_two_students`, `test_flagged_when_one_student_uses_two_tokens`, `test_override_keeps_computed_and_requires_reason`, `test_legacy_session_without_choices` |
| FR-5.3, FR-6.2 | `test_counted_sessions_and_rate`, `test_csv_export_and_percentages`, `test_students_list_has_attendance_pct` |
| FR-6.1 | `test_session_table_zero_counts_for_online_student`, `test_mode_choice_flow_and_where_column` |
| FR-6.3, FR-6.4 | `test_csv_export_and_percentages`, `test_full_class_close_and_export`, `test_export_course_xlsx_layout`, `test_export_with_no_lectures`, `test_course_excel_download`, `tests/test_xlsxio.py` |
| FR-7.x | `test_comment_rules`, `test_comment_stored_without_session`, `test_popup_hides_author_and_dismisses`, `test_comment_and_popup_through_api` |
| FR-8.x | `tests/test_polls_comments.py` poll tests, `test_quiz_through_api_hides_answer` |
| FR-9.x | `test_summary_lifecycle_and_student_view`, `test_failed_summary_can_be_retried`, `test_running_job_recovers_after_restart`, `test_recording_download_access`, `test_summary_and_recording_download` |
| FR-10.1 | `test_create_requires_questions_and_deadline`, `test_update_replaces_questions_file`, `test_legacy_assignment_gains_file_and_deadline`, `test_moving_deadline_forward_reopens`, `test_assignment_routes` |
| FR-10.2 | `test_versions_are_numbered_and_limited_to_five`, `test_failed_check_does_not_count`, `test_deadline_boundary`, `test_legacy_assignment_has_no_deadline_and_no_cap`, `test_concurrent_submissions_cannot_pass_the_cap`, `test_other_course_student_cannot_submit`, `test_deadline_with_time_zone_is_rejected` |
| FR-10.4, FR-10.11 | `test_ai_gets_questions_student_work_and_comparison`, `test_own_older_versions_are_not_compared`, `test_comparison_uses_latest_version_of_each_student`, `test_comparison_limits`, `test_comparison_skips_unresolvable_file`, `test_gemini_builds_one_request_in_order` |
| FR-10.5, FR-10.8 | `test_student_view_has_no_similarity_or_dataset`, `test_lecturer_views`, `test_two_texts_saved_separately` |
| FR-10.6, FR-10.14 | `test_failed_check_can_be_retried_and_rechecked`, `test_failure_retry_and_recheck_publish_a_course_event`, `test_failed_review_shows_generic_message`, `test_recheck_route` |
| FR-10.7 | `test_pre_change_work_is_not_shared_without_opt_in`, `test_legacy_opt_in_recheck_adds_no_duplicate_and_skips_own_file`, `test_legacy_student_document_is_not_counted_twice` |
| FR-10.9, NFR-11 | `test_dataset_never_exposed_to_students`, `test_homework_flow_and_dataset_privacy`, `test_state_endpoint_never_leaks_similarity`, `test_student_script_uses_the_new_homework_api` |
| FR-10.12 | `test_first_student_is_compared_with_nothing_and_sees_only_wrong_things`, `test_fake_opinion_leaks_no_examples` (these check the fake client and the prompt, not what a real AI writes) |
| FR-10.13 | `test_similarity_note_always_says_how_many_works`, `test_split_review` |
| FR-10.15 | `tests/test_homework_grades.py` grade tests |
| FR-10.16, NFR-10 | `test_file_access`, `test_api_grade_and_files`, `test_student_downloads_questions_only_when_enrolled`, `test_stored_name_is_random_and_traversal_blocked` |
| FR-10.17 | `test_review_text_is_redacted`, `test_review_and_similarity_are_redacted` |
| FR-10.18 | `test_files_too_large_for_one_ai_request_fail_with_a_clear_message` |
| NFR-9 | `test_file_type_checked_by_content`, `test_size_limit_leaves_no_partial_file`, `test_upload_caps_per_route`, `test_counted_body_over_cap_is_413_even_if_header_lies`, `test_lecturer_upload_without_auth_is_401_before_body` |

## 6. Non-functional tests

| Requirement | Test |
|-------------|------|
| NFR-1, NFR-2 (no lecturer action, one tap) | Covered by the flows in `tests/test_api.py` at API level; the real number of taps on a phone only in L5 |
| NFR-3 (200 students, 2 seconds) | L4: `tools/load_test.py` starts a real server on a temporary database with the fake AI, creates 200 students, opens a one-minute session, waits for the spot check over SSE, lets every student choose In class and then answer by tap at the same moment, and reports the response times. The last recorded pass (HANDOFF) was before the smartclass v2 attendance code and the In class choice; the script was updated for the choice but there is no recorded run since. Run it again before the demo and put the results in the report |
| NFR-4 (browsers) | L5: current Chrome and Safari on Android, iOS, and desktop: register, choose In class, answer a spot check by location and by tap (location needs HTTPS) |
| NFR-5 (token, HTTPS) | L2 token uniqueness; L5 the demo address is `https://` |
| NFR-6 (no early secrets) | L2 and L3 payload checks (sections 4.3, 4.5, 4.6) |
| NFR-7 (stored data, no coordinates) | L2: `test_no_raw_coordinates_stored`; L5: read the schema |
| NFR-8 (AI cannot break the rest) | L2: failing fake AI jobs are retried and recovered without affecting other services. A very slow real AI service is not simulated |
| NFR-9, NFR-10 (limits, access) | L2 and L3 `FileService`, upload cap and download access cases |
| NFR-11 (homework privacy) | L2 and L3 cases in 4.6 |

## 7. Manual tests (L5)

Recorded in the test report with date, device, browser, and result. **None of these has a recorded result yet.**

1. **Location in the real room.** Two or three phones on Android Chrome and iPhone Safari, through the tunnel. Set the classroom point with "Use my location" from the front desk and a radius of 30 to 50 metres. Run a short session, choose In class on each phone and note whether the location answer was accepted. Try one phone outside the building: it must be refused with a distance message and offered "I'm here". Adjust the radius if phones in the room are refused.
2. **Location refused.** Refuse the permission on one phone: the page shows "I'm here" with a reason, the tap is recorded, and nothing breaks.
3. **Cross-device run.** One full short session with at least three real devices: one chooses Online and sees the meeting link, the others choose In class; automatic open, spot checks answered by location and by tap, a phone that sleeps and wakes while a check is open, dashboard live with the Where column, a Reset choice, an override with a reason after the session closes, and the Excel history opens in Excel with Hebrew names.
4. **Several courses.** A student enrolled in two courses sees both on `/student` and each course on its own page.
5. **Real AI service.** One short MP4, and one homework version with a questions PDF and a sample document, against the real provider: the opinion and the similarity note are readable and the opinion gives no answers; a revoked key gives a failed job with a clear message.
6. **Downloads.** The recording, the questions PDF and a version PDF, as an enrolled student on a phone, then as a non-enrolled user.
7. **Tunnel.** The public address works on a phone with no certificate warning.

## 8. Process
- Every work package ends with its automated acceptance tests passing.
- `pytest` must pass locally before every merge (SOW §9). A second team member reviews the code and the tests.
- A bug found by hand gets a failing test first, then the fix.
- The suite is split in fast tests (L1 to L3, run every time) and the load script (run before the demo).
- Test data is made up: test students and prepared sample PDFs. No real student data.

## 9. What is not tested
On purpose:
- The quality of AI output. Only that a job completes, fails clearly, stays isolated, and that the prompt asks for no answers. Whether a real AI obeys that rule is not tested (SRS §7 item 6).
- Location accuracy of every phone model. Only the phones in the room test (section 7, item 1) are measured.
- Defeating a faked phone location, a tap from outside the room, or a false Online choice (accepted limit).
- Other browsers than current Chrome and Safari.
- Anything the tech stack dropped: push notifications, passkeys, offline queuing.
- Line coverage as a number: no coverage tool (tech stack §3). The class table in section 4 is the coverage check.

Not yet done (gaps, stated honestly):
- **No real browser run.** `tools/browser_test.py` exists and drives the pages with Playwright and fake phone locations, but Playwright is not installed in the project environment and the script has never been run. The browser-side behaviour of FR-4.5 and FR-4.6 (best fix, accuracy stop, distance message, "I'm here" with a reason), FR-1.6 (Copy button) and the live refresh of the pages is therefore untested.
- **Pages checked only by content.** The pages and scripts are checked only by what the server returns (`tests/test_pages.py`: page served, expected endpoints present, no `similarity` in `student.js`) and by `node --check` for syntax. No test runs the JavaScript.
- **The real Gemini service is never called in tests.** `GeminiClient` is tested only with its network call stubbed.
- **L4 and L5** have no recorded run on the current code (sections 6 and 7).

## 10. Exit criteria for the demo
1. All L1 to L3 tests pass (175 passed on 2026-11-30).
2. The load test meets NFR-3 on the current code.
3. Every L5 item has a recorded result, and failures are either fixed or listed in the report as known limits.
4. The fake AI client is ready as a fallback, and the demo can switch to it with one setting.
