# Statement of Work (SOW)

**Project:** Smart Classroom Web Application (attendance, comments, polls, lecture summary, homework review)
**Version:** 2.3  |  **Date:** 2026-11-30
**Team:** _<names / IDs>_
**Course / Client:** _<course name, lecturer>_
**Requirements:** `SRS_Attendance.md` (v2.4). Requirement IDs below (FR-x, NFR-x) refer to it.

**Change note (version 2.3, 2026-11-30):** The scope, work packages, acceptance items, risks and assumptions now match SRS v2.4. New in scope: each student chooses In class or Online per lecture (Online status, a meeting link per course, the lecturer's Reset choice, counted lectures and the attendance rate); one Excel (.xlsx) file with the full attendance history replaces the per-course CSV report; students register with their email address, can be in several courses and have a home page plus one page per course; location answers wait for the best fix and show the distance; and homework was redesigned (questions PDF and deadline, up to 5 versions, an AI check against the questions and other students' work, a student opinion and a lecturer-only similarity note, grades, protected downloads, a 20 MB PDF limit, and no dataset opt-in). Also updated from the attendance code taken over from "smartclass v2": random check times over the whole session, missed checks still count, statuses at session close, overrides only after close, and Flagged from more than one device token. Out of scope now also lists grade export, per-course lecturer ownership and file types other than PDF and MP4.

**Change note (version 2.2, 2026-11-30):** Attendance is back to the geolocation design: hidden random spot checks answered by the phone's location or by a tap, with the statuses Present, Partial, Absent and Flagged. The short-lived sound-check design (in-class or online choice, late marking, sound recording and matching) was removed, and the work packages, acceptance items and risks below were updated to match. (Version 2.3 brings back an In class or Online choice and an Online status, in a different form.)

---

## 1. Background
Lecturers spend class time taking attendance, and a one-time check-in cannot tell whether a student stayed. They also lack quick ways to hear from students, poll the room, summarize a lecture, or check and grade homework. This project delivers a web application with five features:

1. Attendance (the most important feature). In each session every student chooses "In class" or "Online". For in-class students the server opens a few short spot checks at hidden random times (by default 4 checks of 60 seconds). Each student's course page answers a check with the phone's location when the lecture has a classroom point, or with a one-tap "I'm here" otherwise. A student who answers at least 3 checks is Present. Online students see the course's meeting link and get the status Online; their choice is trusted. The lecturer can reset a student's choice, override any status with a reason after the session, and download the full attendance history of a course as one Excel file.
2. Student comments and suggestions; the lecturer can pop a comment up for the class.
3. Quick polls and quizzes created by the lecturer on the spot.
4. A lecture summary produced by an outside AI service from an uploaded MP4. Students read the summaries and download the recordings.
5. Homework review. The lecturer publishes an assignment with a questions PDF and a deadline. A student may upload up to 5 versions. An outside AI service checks each version against the questions and, anonymously, against other students' work. The student gets an opinion that says only what is wrong, the lecturer also gets a similarity note, and the lecturer sends a grade.

## 2. Objectives

| # | Objective | SRS coverage |
|---|-----------|--------------|
| O1 | Sessions open and close automatically from the course timetable | FR-1.x, FR-3.x, NFR-1 |
| O2 | Each student chooses In class or Online; hidden random spot checks are answered by in-class students with the phone's location, with a tap as the fallback | FR-4.x, NFR-2, NFR-6, NFR-7 |
| O3 | Each student registers by email, is bound to one device and one active login, and has a home page and one page per course | FR-2.x, NFR-5 |
| O4 | Attendance status (Present, Partial, Absent, Flagged, Online) is computed when the session closes and can be overridden | FR-5.x |
| O5 | The lecturer sees live attendance, exports a session as CSV and the course history as Excel | FR-6.x |
| O6 | Students send comments; the lecturer sees them live or afterwards and can pop one up for the class | FR-7.x |
| O7 | The lecturer runs quick polls and quizzes with live results | FR-8.x |
| O8 | The lecturer uploads a lecture video; students read the AI summary and download the recording | FR-9.x, NFR-8, NFR-9 |
| O9 | Students upload homework versions and get an AI opinion; the lecturer reads each version with a similarity note and grades it | FR-10.x, NFR-11 |

## 3. Scope

**In scope:** everything in SRS sections 3–6. This includes the In class or Online choice with the meeting link and Reset choice, the Excel attendance history, students in several courses with a page per course, and the homework redesign with versions, AI opinions, similarity notes and grades.

**Out of scope:** proving that a student who taps "I'm here" or chooses "Online" is really attending, stopping a phone from faking its location, integration with Moodle, Zoom, Google Meet or Classroom, building or training our own AI models, grades computed by the AI, exporting homework grades (they are not in the Excel or CSV files), lecturer accounts per course or ownership of a course by one lecturer (there is one lecturer login for all courses), file types other than PDF (homework) and MP4 (recordings), native mobile apps, push notifications, PWA installation, dedicated hardware, and production hosting beyond the course demo.

**Priority:** attendance (WP1–WP6) is the core and must be complete. Comments and polls (WP7–WP8) are small and are built fully. The two AI features (WP9–WP10) are built on top of one shared AI client; their quality depends on the outside service.

## 4. Approach and Tools

Full details and reasons: `TechStack_Attendance.md`.

- **Backend:** Python 3.12+, FastAPI on Uvicorn (one process), SQLite via the standard-library `sqlite3`, SSE (`sse-starlette`) for live updates.
- **Frontend:** server-rendered Jinja2 templates + small vanilla JS.
- **Spot-check answers:** the browser's built-in `navigator.geolocation` gives the phone's position while a check is open; the page keeps the best fix for a few seconds; the server computes the distance with the standard library (`math`) and keeps only the method and the distance; no extra package.
- **Excel and CSV:** the Excel history and the Excel student import use only the standard library (`zipfile` and XML); CSV uses `csv`. No new package.
- **Uploads:** `python-multipart`, files on local disk under random names; 20 MB per PDF, 500 MB per MP4.
- **AI features:** an `AiClient` class that calls the Gemini API through `httpx`; a fake client for tests and demo fallback. Jobs run in the background from a database table. A homework check sends the questions, the student's version and the comparison files in one request, at most 14 MB of PDF.
- **Testing:** pytest + FastAPI test client; an asyncio + httpx load test script for NFR-3.
- **Demo HTTPS:** Cloudflare quick tunnel.
- **Process:** Git repository, one branch per work package, code review before merge, `pytest` must pass before every merge.

---

## 5. Work Breakdown

Each work package (WP) ends with a deliverable that can be demonstrated and tested on its own. "Acceptance" lists what must pass for the WP to be accepted.

### WP1: Project foundation and data model
- **Delivers:** repository with README (problem and scope), app skeleton, database schema for the SRS §6 entities of attendance, admin setup of courses, timetables, enrollments, student import from pasted `email,name` lines, a CSV file or an Excel file, per-course spot-check settings (M, N and the window), a per-course meeting link, the direct link to each course's student page with a Copy button, and an optional classroom point per lecture (latitude, longitude and radius) with a "Use my location" button that shows its accuracy.
- **SRS:** FR-1.1–FR-1.6
- **Produces for later WPs:** the data model; later WPs add their own tables to `schema.sql`.
- **Acceptance:**
  - A course created with a timetable and a 3-student import (pasted lines, CSV or Excel) shows 3 enrollments; the email address is the login.
  - A course created without settings gets M = 4, N = 3 and a 60-second window.
  - A file with a malformed row is rejected with the row number reported; no partial import.
  - M outside 1 to 20, N outside 1 to M, a window outside 10 to 600 seconds, and a classroom point that is out of range are rejected. A point without a radius is rejected; a radius without a point is ignored.
  - A meeting link of more than 500 characters is rejected; an empty one is allowed.

### WP2: Student registration and device binding
- **Delivers:** one-time registration by email address (letter case ignored), device token issue and storage, one active login per student, lecturer approval for device replacement.
- **SRS:** FR-2.1–FR-2.4, FR-2.6, NFR-5
- **Consumes:** WP1 data model.
- **Acceptance:**
  - Registration returns a token of at least 128 random bits; two registrations never return the same token.
  - Registering an email address that is not on any course list is rejected; the same address in other letter case is accepted.
  - Logging in on a second browser ends the first login.
  - A second device for the same student is refused, with a message to ask the lecturer, until the lecturer approves it. The attempt is not recorded.

### WP3: Automatic sessions and spot-check scheduling
- **Delivers:** scheduler that opens and closes sessions from the timetable, plans each session's hidden spot checks, and opens and closes each check on time; lecturer cancel of a single session.
- **SRS:** FR-3.1, FR-3.2, FR-4.1–FR-4.3, FR-4.10, NFR-1, NFR-6
- **Consumes:** WP1 data model.
- **Acceptance:**
  - With a frozen clock, a session opens at the timetabled start and closes at the end with no manual action.
  - A session gets M checks at random times over the rest of the session, never overlapping; when M windows do not fit, it gets fewer checks (at least one) and, if needed, a shorter window. A session that opens late is planned from the current time.
  - A check opens at its planned time and closes at the end of its window, using the server clock only. Its planned time is never sent to a student before it opens.
  - A cancelled session never opens.
  - After a server restart mid-session, the open session and its checks still run; a check whose window passed while the server was down is closed and still counts. Checks that never opened because the session ended early also count.

### WP4: Student pages, In class or Online choice, and spot-check answers
- **Delivers:** mobile-first student home page (`/student`) with "My courses" and "open now", one page per course (`/course/{id}`); the In class / Online card with the meeting link for online students; live alert for an open spot check over SSE while the page is open, and the open check in the student's state so a page that wakes up still finds it; the location answer through the browser (best fix, distance message, "Use my location" retry), with the "I'm here" tap as the fallback; the count of answered checks; validation and duplicate rejection on the server.
- **SRS:** FR-2.2, FR-2.7, FR-2.8, FR-4.4–FR-4.9, FR-4.11–FR-4.13, NFR-2, NFR-4, NFR-7
- **Consumes:** WP2 device token, WP3 sessions and spot checks.
- **Acceptance:**
  - The home page lists each of the student's courses, marked "open now" while a session is open; a course page shows only that course; a student not on the course sees "You are not enrolled in this course."
  - While a session is open, the student chooses In class or Online with one tap; a second choice gets `already_chosen`, and a choice for a closed session gets `session_closed`.
  - An Online student sees the meeting link or code (or "Your lecturer has not added a meeting link yet.") and gets no spot checks.
  - An open spot check appears on a connected in-class student's course page within 2 seconds.
  - With a classroom point, a phone inside the radius answers by location with no tap. A phone outside the radius gets `outside` with the distance and the radius and is told about how far it seems to be. With unusable coordinates, the location refused, no HTTPS, or a lecture with no point, the student is offered "I'm here", and the tap is recorded.
  - An answer is rejected with its reason when the check or session is closed, the check is unknown, the student has not chosen or chose Online, the token is unknown, or the student is not enrolled; a second answer gets `already_answered`, and two answers arriving together record one.
  - The database stores only the method (location or tap), the distance, the device token and the time, never the coordinates.
  - Answering takes no tap (location) or one tap after registration, on current Chrome and Safari (Android, iOS, desktop).

### WP5: Attendance status and override
- **Delivers:** status computation at session close (Present, Partial, Absent, Flagged, Online), the counted-lecture rule, and lecturer override with reason after the session closes.
- **SRS:** FR-5.1–FR-5.4
- **Consumes:** WP3 session close events, WP4 choices and answers.
- **Acceptance:**
  - Statuses are computed when the session closes; during the session there are answers but no statuses.
  - A student who chose Online gets Online, and any answers are ignored.
  - Answers from more than one device token for one student, or one token answering for several students, in the same session → Flagged.
  - At least min(N, checks planned) answers → Present, counting checks that never opened; some but fewer → Partial; none, or no choice → Absent.
  - After the session closes, an override to any of the five statuses changes the status and stores the lecturer's reason; the computed status stays visible. An override before the close is refused.
  - A closed, not cancelled session counts only if a check opened or closed or a student made a choice; a cancelled session keeps no status.

### WP6: Lecturer dashboard and attendance export
- **Delivers:** course and session lists, live attendance table with Where and Reset choice, per-student attendance percentage, CSV export per session and the Excel history per course. This page is the base for the lecturer parts of WP7–WP10.
- **SRS:** FR-4.14, FR-6.1–FR-6.4
- **Consumes:** WP4 choices, WP5 attendance records.
- **Acceptance:**
  - The table updates within 2 seconds of a student's choice or answer, or a check closing.
  - The table shows per student the Where (In class, Online or "not chosen"), the checks answered out of the checks planned, and, after the close, the computed and effective status.
  - "Reset choice" while the session is open lets the student choose again; earlier answers are kept.
  - The percentage is the share of counted lectures in which the effective status was Present or Online.
  - The session CSV columns are: `student_number` (the email), `name`, `answered`, `total`, `status`, `override_note`.
  - The Excel file has an "Attendance" sheet (Email, Name, one column per counted lecture, then the count for each of the five statuses and the attendance rate, with `*` on overridden cells) and an "Overrides" sheet. An open lecture is left out; a course with no counted lectures gives the header row only.
  - Names containing commas, quotes, or Hebrew characters export correctly and open in Excel.

### WP7: Comments and suggestions
- **Delivers:** comment box on the course page, comment endpoint, live comment list on the lecturer dashboard, stored list for comments sent outside a session, pop-up of one chosen comment on all student pages of the course.
- **SRS:** FR-7.1–FR-7.4, FR-7.6, FR-7.7 (FR-7.5 optional)
- **Consumes:** WP2 identity, WP4 student pages, WP6 dashboard.
- **Acceptance:**
  - A comment sent during an open session appears on the dashboard within 2 seconds, linked to that session.
  - A comment sent when no session is open is stored and appears in the course comment list.
  - A comment over 500 characters, an empty comment, or one from a student not enrolled in the course is rejected.
  - When the lecturer pops a comment up, it appears on connected student pages within 2 seconds without the author's name, and disappears on dismiss or when the session closes.

### WP8: Quick polls and quizzes
- **Delivers:** one-step poll creation by the lecturer with an optional correct option (quiz), poll shown on course pages over SSE, one vote per student, live counts for the lecturer, close by lecturer or by session end, result and right/wrong feedback to students.
- **SRS:** FR-8.1–FR-8.8
- **Consumes:** WP3 sessions, WP4 student pages, WP6 dashboard.
- **Acceptance:**
  - A poll with a question and 2–6 options opens at once and appears on connected student pages within 2 seconds.
  - A second vote by the same student is rejected and not counted; two simultaneous votes count once.
  - The lecturer's counts update live and show no voter names.
  - After the poll closes, or its session closes, new votes are rejected.
  - A poll with fewer than 2 or more than 6 options is rejected.
  - In a quiz, no response sent to a student before the quiz closes contains the correct option.
  - After a quiz closes, each student sees the correct answer and whether their own answer was right; nothing is saved as a grade.

### WP9: AI client and lecture summary
- **Delivers:** the shared `AiClient` (real and fake), the background job runner, MP4 upload by the lecturer, job state display, summary display and retry, student list of previous lectures with summaries, and the MP4 download link.
- **SRS:** FR-9.1–FR-9.5, FR-9.7, FR-9.8 (FR-9.6 optional), NFR-8, NFR-9, NFR-10
- **Consumes:** WP3 sessions, WP6 dashboard.
- **Acceptance:**
  - With the fake client, an uploaded MP4 ends with a stored summary, shown to the lecturer and the course's students.
  - The upload request returns immediately; the job state goes pending → done.
  - When the client raises an error or times out, the job shows failed with a clear message, and retry works.
  - While a job is running or failed, attendance, comments, and polls keep working.
  - A non-MP4 file or a file over the size limit (500 MB) is rejected with a clear message.
  - An enrolled student sees the list of previous lectures with summaries and can download the MP4 from the summary page; a student of another course, or a visitor with the direct file path, gets refused.
  - A pending job survives a server restart and still runs.
  - The same flow works once against the real AI service on a short sample MP4 (manual check, recorded).

### WP10: Homework review and grades
- **Delivers:** assignments with a title, a questions PDF and a deadline (editable later), sample documents, student version upload (up to 5 until the deadline) with the questions download, the AI check against the questions and the comparison set via the shared AI client, the student's view of their versions, opinions and grade, the lecturer's student table and per-student versions view with the similarity note, retry and "Check again", grades, and protected homework downloads.
- **SRS:** FR-10.1, FR-10.2, FR-10.4–FR-10.9, FR-10.11–FR-10.18 (FR-10.3 and FR-10.10 are replaced), NFR-8, NFR-9, NFR-10, NFR-11
- **Consumes:** WP1 courses, WP2 identity, WP4 student pages, WP9 `AiClient` and job runner.
- **Acceptance:**
  - An assignment needs a title, a questions PDF and a deadline; each can be changed later, and moving the deadline forward reopens uploads.
  - A student who never uploads anything is unaffected and not blocked.
  - An enrolled student downloads the questions; a sixth counted version, or a version after the deadline, is refused with its reason (`version_limit`, `deadline_passed`) and the form shows the reason. A failed version does not count.
  - Each version produces a job; with the fake client the AI opinion appears for that student only, and the page shows "N of 5 versions used".
  - The AI request contains the questions PDF, the student's version and the comparison set: sample documents first, then the latest finished version of each other student, at most 8 files and 14 MB of PDF in total, never the student's own files.
  - When the questions and the version together are over 14 MB, the check fails with a clear message to the lecturer.
  - The similarity note begins with "Compared with N works." and appears only in lecturer responses, never in a student response.
  - A student cannot open another student's PDF, opinion or grade, and no student page or endpoint lists, opens, or downloads a sample document.
  - The files sent to the AI service carry neutral identifiers; names, student numbers and document ids are removed from both AI texts before they are stored.
  - The lecturer sees the student table (name, versions, latest status, grade) and, per student, every version with its PDF, opinion, similarity note and error.
  - A failed check shows a clear message, and retry works; "Check again" reruns a finished or failed version against the current comparison set.
  - A grade from 0 to 100 with an optional comment (up to 1000 characters) is saved on the latest finished version, or on a finished version the lecturer names; a pending or failed version cannot be graded. The student sees "Graded: N/100" and, when a newer version exists, which version was graded.
  - A non-PDF or a file over 20 MB is rejected.
  - The same flow works once against the real AI service on a questions PDF, one version and a small comparison set (manual check, recorded).

### WP11: Performance, security, privacy verification and final documents
- **Delivers:** load test, security and privacy checklist, final bug fixes, user guide, testing report, conclusion.
- **SRS:** NFR-3, NFR-5, NFR-7, NFR-8, NFR-10, NFR-11
- **Consumes:** WP1–WP10.
- **Acceptance:**
  - 200 simulated students choose In class and answer one spot check at the same moment; every request succeeds, every answer is recorded once, and none are lost.
  - All traffic is HTTPS in the deployed demo.
  - The database stores no IP address and no coordinates; a location answer keeps only the method, the distance, the device token and the time.
  - The location is requested only while a check is open and only with the student's permission.
  - No AI key is in the repository; uploaded files are stored under random names and are not reachable by direct URL.
  - No student name, email address or file name is sent to the AI service.

---

## 6. Deliverables

These map to the course assignment list.

| # | Deliverable | Course item | Due |
|---|-------------|-------------|-----|
| D1 | Git repository with README: problem and scope (WP1) | 1 | _<date>_ |
| D2 | Technical tools report: each tool tested in real life: `ToolsReport_Attendance.md` (in progress; plan in `TechStack_Attendance.md` §5) | 2 | _<date>_ |
| D3 | This SOW | 3 | _<date>_ |
| D4 | SRS (`SRS_Attendance.md`) | 4 | _<date>_ |
| D5 | Main use cases (client stories): `UseCases_Attendance.md`, 16 use cases (13 agreed 2026-11-09; UC14–UC16 added 2026-11-30, not yet agreed) (draft written) | 5 | _<date>_ |
| D6 | Main software components: `Components_Attendance.md` (draft written) | 6 | _<date>_ |
| D7 | Low-level class and sequence diagrams: `Design_Attendance.md` (draft written) | 7 | _<date>_ |
| D8 | Testing strategy covering the classes of D7: `TestingStrategy_Attendance.md` (draft written) | 8 | _<date>_ |
| D9 | Demo web application (KISS), WP1–WP10, with source code and automated tests | 9 | _<date>_ |
| D10 | Test report including load test results (WP11) | 8 | _<date>_ |
| D11 | Live demo in class, and user guide | 10 | _<date>_ |
| D12 | Conclusion with a short description of the results | 11 | _<date>_ |

## 7. Milestones

| Milestone | Contents | Target |
|-----------|----------|--------|
| M1 | WP1 + WP2 accepted: courses (with meeting links) and registered students exist; D1–D4 written | _<week>_ |
| M2 | WP3 + WP4 accepted: students choose In class or Online, and spot checks open and are answered end-to-end in a live session on the course pages; D5–D7 written | _<week>_ |
| M3 | WP5 + WP6 accepted: statuses, dashboard, CSV and Excel export; D8 written | _<week>_ |
| M4 | WP7 + WP8 accepted: comments and polls | _<week>_ |
| M5 | WP9 + WP10 accepted: AI features, including homework versions and grades | _<week>_ |
| M6 | WP11 accepted, D9–D12 done, final demo | _<week>_ |

Dependencies: WP2 and WP3 depend only on WP1 and can run in parallel. WP4 needs WP2 and WP3; WP5 needs WP4; WP6 needs WP5. WP7 and WP8 need WP4 and WP6. WP9 needs WP6; WP10 needs WP9 for the shared AI client and WP4 for the course pages. The AI work (testing the outside service, `AiClient`) can start early, in parallel with WP1–WP6, because it does not depend on attendance.

## 8. Roles

| Role | Responsibility | Member |
|------|----------------|--------|
| Project lead | Schedule, coordination, client contact, README, conclusion | _<name>_ |
| Backend | WP1, WP3, WP5, WP8 | _<name>_ |
| Frontend | WP4 student pages, WP6 dashboard, WP7 | _<name>_ |
| Auth / security | WP2, WP11 | _<name>_ |
| AI integration | WP9, WP10, AI service test (tools report) | _<name>_ |
| QA | Acceptance tests for every WP, testing strategy (D8) | _<name>_ |

If the team is smaller, roles are combined; the work packages stay the same.

## 9. Acceptance Process
A work package is accepted when all its acceptance items pass as automated tests (or a recorded manual check where automation is impossible, e.g. Safari on iOS, opening the Excel file in Excel, or a call to the real AI service), and a second team member has reviewed the code. The project is accepted when all WPs are accepted and the live demo runs a full session: automatic open → In class and Online choices → spot checks answered by location and by tap → statuses → CSV and Excel export, plus a comment, a poll, a lecture summary, and a homework version with its AI opinion and a grade.

## 10. Review Focus (risks not covered by any single requirement)

1. **Student's page is closed or the phone is locked during a spot check or poll:** it is simply missed; a page that wakes up while the check is still open finds it in its state and answers. (WP4, WP8)
2. **Clock differences between server and devices:** all window and deadline decisions use the server clock only. (WP3, WP4, WP10)
3. **Server restart mid-session:** open sessions, planned spot checks, and pending AI jobs survive; checks missed while the server was down still count. (WP3, WP9)
4. **Student changes or loses their phone before a lecture:** the replacement flow must not block attendance permanently. (WP2)
5. **Timetable edits after the semester starts:** past sessions and their records stay unchanged. (WP1, WP3)
6. **Outside AI service is slow, wrong, unavailable, or out of free quota:** the failure stays inside the job; the fake client keeps the demo running. This is the largest schedule risk, so the AI service is tested first. (WP9, WP10)
7. **Student privacy for homework:** every version is compared with other students' work by design, so students are told on the page; the AI gets no names, the similarity note reaches only the lecturer, a student sees only their own work, and no AI key is in the repository. (WP10, WP11)
8. **Large video upload on demo Wi-Fi:** the demo uses a short MP4 and the size limit is enforced. (WP9)
9. **Location accuracy indoors:** phone positions inside a building can be off by tens of metres, so a student in the room may be outside the radius. The page waits for the best fix and shows the distance, the radius is chosen generously and checked with real phones, a refused location falls back to the tap, and the lecturer can override a wrong status in one step after the session. (WP4, WP5)
10. **The tap and the Online choice are trusted, a location can be faked, and some browsers ask permission often:** an answer shows that the student's page was open, not proof of presence; location permission behavior on Safari iOS is checked on a real phone. (WP4, WP11)
11. **Recording and homework files are large and private:** download goes through an access check, never a public file link. (WP9, WP10)
12. **The AI opinion may give away answers:** the "only what is wrong" rule is enforced only by the instructions to the AI, so the lecturer reads opinions with that in mind. (WP10)
13. **Homework files too large for one AI request:** a PDF may be 20 MB, but one request carries at most 14 MB; such a version fails the check with a clear message and cannot be graded until the student uploads a smaller file (SRS §8, question 4). (WP10)

## 11. Assumptions and Constraints
- As listed in SRS §2.3 and §2.4.
- The team has no budget; only free tools and a free or university-provided host are used. The AI service must be usable on a free tier, or the fake client is used. **[assumed]**
- No new Python packages: the Excel file is written with the standard library.
- Students in the demo are test identities; the homework sample documents and student versions in the demo are prepared sample PDFs.
- Students who choose Online are telling the truth; nothing verifies it.
- One lecturer login serves all courses in the demo.
- The AI features in the demo are basic: simple prompts on short samples, no tuning. The fake client is the fallback.

## 12. Open Items
The open questions listed in SRS §8 also apply to this SOW: the AI provider (the tools test and the code use Gemini, but the team has not confirmed it), team size and dates, and whether a version too large for the AI check may still be graded. Decided: the demo AI is basic; the admin sets M, N, the window and the meeting link for each course and an optional classroom point for each lecture; each student chooses In class or Online per lecture, and Online is trusted; a location from outside the radius is refused and the student taps instead; the attendance rate counts Present and Online, and the Excel history replaces the course CSV; the lecturer sees the same AI opinion as the student plus a lecturer-only similarity note, and sends the grade; homework is compared with other students' work by design, with no opt-in; students see summaries and download recordings; the tap answer is trusted; sample documents and other students' work are hidden from students.

## 13. Sign-off

| Name | Role | Signature | Date |
|------|------|-----------|------|
| | Lecturer / client | | |
| | Project lead | | |
