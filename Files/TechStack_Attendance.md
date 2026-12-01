# Technology Stack

**Project:** Smart Classroom Web Application
**Version:** 2.3  |  **Date:** 2026-11-30
**Related:** `SRS_Attendance.md` (v2.4), `SOW_Attendance.md` (v2.3, §4 Approach and Tools)

**Change note (version 2.3, 2026-11-30):** This version makes the stack match the software as built at the end of 2026-11-30. Attendance adds the In class or Online choice per lecture, an Online status and a meeting link per course. The per-course CSV report is replaced by an Excel (.xlsx) history file, written with the standard library only (`app/xlsxio.py`); student lists can also be imported from an Excel file the same way. Students can be in several courses and have a home page plus one page per course. The location answer now waits for the best fix the phone reports. Homework was redesigned: questions PDF and deadline, up to 5 versions, an AI check against the questions and other students' work, a student opinion and a lecturer-only similarity note, grades, and protected downloads. The AI service is the Gemini API, called with `httpx`; a homework check sends several PDFs inline in one request, within a 14 MB budget. The PDF upload limit is 20 MB and the MP4 limit 500 MB. No package was added or removed; the versions are now pinned in `smartclass/requirements.txt`.

**Change note (version 2.2, 2026-11-30):** Attendance uses hidden random spot checks again, answered by the browser's location or by a tap. The sound check (Web Audio recording, WAV files and the loudness comparison) was removed. The stack lines, database rules, scheduler, live events and tool tests below were updated. No package was added or removed.

Guiding rule: **keep it simple.** Use the Python standard library where it does the job, and add a package only when writing it ourselves would be harder. Versions are pinned in `smartclass/requirements.txt` (section 1).

Status: v1.1 was approved by the team on 2026-11-08. The additions in v2.0 (marked **new**) cover features 2 to 5 and are not yet approved; neither are the changes in v2.2 and v2.3. The assignment requires each tool to be tested in real life; the "Test before use" list in section 5 is the plan for the tools report, and `ToolsReport_Attendance.md` records the results.

---

## 1. The stack

| Layer              | Choice                                                       | Package                                         |
| ------------------ | ------------------------------------------------------------ | ----------------------------------------------- |
| Language           | Python 3.12+ (the team machine runs 3.14)                    | —                                               |
| Web server         | FastAPI on Uvicorn, one process                              | `fastapi`, `uvicorn` (`starlette` pinned with them) |
| Database           | SQLite through the standard library                          | — (`sqlite3`)                                   |
| Pages              | Server-rendered HTML templates + a little vanilla JavaScript | `jinja2`                                        |
| Live updates       | Server-Sent Events (SSE)                                     | `sse-starlette`                                 |
| File uploads **new** | Multipart form upload, files stored on local disk          | `python-multipart`                              |
| AI service client **new** | HTTPS calls to the Gemini API                         | `httpx` (also a runtime package)                |
| Excel files        | Excel history download and Excel student import, built from the `.xlsx` zip and XML by hand | — (`zipfile`, `xml.etree.ElementTree`, `xml.sax.saxutils`) |
| CSV files          | Student import and the session export                        | — (`csv`)                                       |
| Tests              | pytest + FastAPI's test client                               | `pytest`, `httpx`                               |
| HTTPS for the demo | Cloudflare quick tunnel                                      | `cloudflared` (a program, not a Python package) |
| Diagrams           | Mermaid inside Markdown                                      | —                                               |

**Spot-check answers need no package:** the browser's built-in `navigator.geolocation` gives the phone's position, and the server computes the distance to the classroom point with the standard-library `math` module (haversine formula, `LocationChecker` in `app/location.py`).

**Seven Python packages in total** (`fastapi`, `uvicorn`, `jinja2`, `sse-starlette`, `python-multipart`, `httpx`, `pytest`). `smartclass/requirements.txt` also pins `starlette`, which FastAPI and `sse-starlette` need, so that every member gets the same version. The pinned versions are `fastapi 0.162.2`, `starlette 1.10.0`, `uvicorn 0.54.0`, `jinja2 3.1.6`, `sse-starlette 3.7.0`, `python-multipart 0.0.33`, `httpx 0.28.1` and `pytest 9.2.0`. Everything is free except possibly the AI service (section 2, AI service).

---

## 2. How each part is done

### Database
- Standard-library `sqlite3`, with plain SQL kept in a few service classes (for example `AttendanceService` and `HomeworkService`).
- Each SRS §6 entity is a table in `app/schema.sql`.
- Database rules that do real work:
  - `UNIQUE(spot_check_id, student_id)` on `response` blocks a second answer to the same spot check (FR-4.8), even when two requests arrive at once.
  - `UNIQUE(device_token)` keeps every device token distinct.
  - `PRIMARY KEY(session_id, student_id)` on `session_mode` keeps one In class or Online choice per student per session (FR-4.12).
  - **new:** `UNIQUE(poll_id, student_id)` blocks a second vote (FR-8.3).
  - `UNIQUE(assignment_id, student_id)` on `homework_grade` keeps one grade per student per assignment (FR-10.15).
- The version count and the deadline check for a homework upload run in one database transaction (FR-10.2).
- The schema is a single `schema.sql` file, run at startup. An older database file is upgraded in place: missing columns are added and removed tables are dropped.

### Scheduler (sessions, spot checks, AI jobs)
- One background loop inside the server checks once a second what is due:
  - open or close a session (opening one also plans its hidden spot checks at random times),
  - open a spot check whose time has come, and close one whose window has ended,
  - compute statuses when a session closes (only then; during the session the table shows answers),
  - **new:** close open polls when their session closes,
  - **new:** pick up AI jobs that are `pending` and run them.
- One step that fails is logged, and the other steps still run.
- It keeps nothing in memory and reads everything from the database, so a server restart mid-lecture just continues. A check whose window passed while the server was down is closed and still counts.
- It gets the time from a small `Clock` class. Tests swap in a fake clock to "freeze" time.

### Students and device binding
- Students register with their email address (letter case ignored). A student can be enrolled in several courses.
- **Device token:** `secrets.token_urlsafe(32)`, stored in a browser cookie (`HttpOnly`, `SameSite=Lax`, and `Secure` when the page is on HTTPS).
  - The browser sends it automatically with every request (FR-2.2).
  - Page scripts can't read it.
- **One active login (FR-2.4):** each student row stores the current login id. A new login overwrites it, and requests carrying the old id are rejected.
- A registration from a second device is refused and not recorded (FR-2.6).

### Student pages
- `/student` is the home page with "My courses" (FR-2.7); each course has its own page at `/course/{id}` (FR-2.8). Both are Jinja2 templates with the same small vanilla JavaScript file.

### Lecturer and admin login
- FastAPI's built-in HTTP Basic login, with a username and password set in environment variables (`ADMIN_USER`, `ADMIN_PASSWORD`).
- No user accounts table and no extra package. There is one lecturer login for all courses.

### Live updates
- The student page and the dashboard open an `EventSource` connection, which is built into every browser.
- The server pushes "spot check open", "state", "table changed", and **new:** "poll open", "poll counts", "poll closed", "comment", "popup", "popup dismiss" and "AI job" events through it. Homework results and grades reach the student page through a "state" event.
- Students choose In class or Online, answer a spot check, vote, comment and upload with a normal `POST` request.
- The planned open time of a spot check is never sent to students before it opens (NFR-6).

### Comments, polls and quizzes (new)
- All are plain tables plus `POST` endpoints and SSE events. No new package.
- A quiz is a poll whose options include one flagged correct. While the poll is open, the option list sent to students leaves out the flag (FR-8.7); it is sent only in the "poll closed" event.
- "Pop up" is a flag on a comment plus an SSE event; the student page shows a banner with the text only, no author (FR-7.6).
- "Offline" comments (FR-7.3) are comments sent while no session is open. They are stored and listed for the lecturer. Queuing on the device while it has no connection is not built.

### In class or Online choice
- A plain table (`session_mode`) and one endpoint (`POST /api/sessions/{id}/mode`). No new package.
- Spot checks are shown only after the student chose In class. An Online student sees the course's meeting link or code and gets no spot checks (FR-4.12, FR-4.13).
- The lecturer's "Reset choice" deletes the row while the session is open (FR-4.14).

### Spot checks and location
- **Planning:** when a session opens, the server plans M checks (default 4, 1 to 20) at hidden random times over the rest of the session, never overlapping, each open for the window (default 60 seconds, 10 to 600). If M windows do not fit, it plans fewer checks (at least one) and, if needed, a shorter window. A student is Present after N answers (default 3). The random source is passed into the attendance service, so tests can fix it.
- **Browser:** when a check is open and the lecture has a classroom point, the course page calls `navigator.geolocation.watchPosition` with high accuracy and keeps the most accurate position for up to about 12 seconds, stopping early at 25 m accuracy or better, then posts it with the answer. A "Use my location" button tries again. If there is no point, the location is refused or unavailable, the page is not on HTTPS, or the server refuses the position, the page shows an "I'm here" button that posts a tap, with a short reason.
- **Server:** the position is checked (numbers, finite, in range), the haversine distance to the classroom point is computed with `math`, and the answer is accepted only inside the radius. Outside it, the reply carries the rounded distance and the radius, and the page tells the student how far they seem to be.
- **Privacy:** only the method (location or tap), the distance, the device token and the time are stored; the coordinates are never stored (SRS NFR-7).
- Requires HTTPS: browsers refuse the location on plain `http`. The Cloudflare tunnel already provides it. During local development, `localhost` counts as secure. Without it, students answer by tap.
- Indoor location accuracy varies, so the radius is checked on real phones in the real room (section 5). The setup page suggests 30 to 50 m as a start.

### File uploads and downloads (new)
- Downloads of recordings, homework questions and a student's own versions go through an endpoint that checks who is asking, then returns `FileResponse`. There is no public file link (FR-9.8, FR-10.16).
- Sample documents and other students' work have no download endpoint for students at all (FR-10.9).
- `python-multipart` lets FastAPI accept a form upload (MP4 or PDF).
- A small ASGI middleware (`app/limits.py`) checks the lecturer login and the size before the request body is read, so an oversize or anonymous upload is refused early.
- The server checks the file type by its first bytes (`%PDF` for a PDF, `ftyp` for an MP4) and the size (NFR-9: 20 MB per PDF, 500 MB per MP4), streams it to a folder `data/uploads/` outside the served folder under a random name, and stores the path in the database (NFR-10).
- No video or PDF processing library: the file goes to the AI service as it is. `ffmpeg` was not needed, because Gemini takes an MP4 directly.

### AI service client (new)
- `app/ai.py` has one interface, `AiClient`, with two methods: `summarize_video(path)` and `review_homework(pdf_path, comparison, questions_path=None)`. Two implementations: `GeminiClient` for real calls through `httpx`, and `FakeAiClient` that returns canned text. The fake is used in tests and as the demo fallback.
- Provider: the Gemini API, chosen by the tools test. The model is a setting (`GEMINI_MODEL`, default `gemini-3.5-flash-lite`), because model names change often. The key is read from `GEMINI_API_KEY` and never committed. `AI_MODE` forces the fake or the real client; with no key the fake is used.
- **Video summary:** the MP4 is sent through Gemini's Files API (resumable upload, wait until it is ready, then `generateContent`), and the uploaded file is deleted afterwards. Timeout 10 minutes (NFR-8).
- **Homework check:** one `generateContent` request carries the prompt and several PDFs inline as base64: the questions PDF (when there is one), the student's version, and the comparison set (sample documents first, then the latest finished work of other students). One request carries at most 8 comparison files and 14 MB of raw PDF in total, including the questions and the student's work; files that do not fit are left out. 14 MB keeps the base64 request under Gemini's limit of about 20 MB per request. If the questions and the student's work alone are over 14 MB, the check fails with a clear message (FR-10.18). Timeout 2 minutes (NFR-8).
- The answer is split at a separator line into the student opinion and the lecturer-only similarity note. Files carry neutral ids, never names, email addresses or file names; names, student numbers and document ids are removed from both texts before they are stored (FR-10.17).
- A job is a row with status `pending`, `done`, or `failed`, plus result text or error message. The scheduler loop runs pending jobs, so an upload request returns at once and a slow service never blocks other features.
- Cost: the free tier of the key was enough for the tools test. If it is not enough for the demo, the fake client is used. **[assumed]**

### CSV and Excel
- **CSV:** standard-library `csv`. The session export is written as `utf-8-sig` so Excel shows Hebrew names correctly; its columns are `student_number, name, answered, total, status, override_note` (FR-6.4).
- **Excel history (FR-6.3, FR-6.4):** `app/xlsxio.py` writes the `.xlsx` file with `zipfile` and hand-built XML (inline strings, a bold header row, a frozen first row and name columns). Characters that XML cannot hold are dropped. No Excel package is used (SRS §2.3).
- **Import (FR-1.2):** pasted `email,name` lines, a CSV file, or an Excel file read with `zipfile` and `xml.etree.ElementTree`. Every row is checked first, then all are saved in one transaction. A bad row rejects the whole file and reports the row number.

### HTTPS for the demo
- Run the server on a laptop, then run `cloudflared tunnel --url http://localhost:8000`.
- That prints a public `https://` address, which works on phones without certificate warnings.

### Load test and browser test (WP11)
- `tools/load_test.py` is one Python script built on `asyncio` + `httpx` (already installed for tests).
- It simulates 200 students who each choose In class, read their state and answer one spot check by tap at the same moment, and verifies that every request succeeded, every answer was recorded once, and the final table has 200 Present rows.
- `tools/browser_test.py` drives the real pages in Chrome with fake phone locations. It needs Playwright, which is installed in a separate environment only, not in `requirements.txt`.

---

## 3. Dropped to keep it simple

| Dropped | What we lose | Effect on the SRS |
|---------|--------------|-------------------|
| Push notifications and PWA install (service worker, `pywebpush`) | Alerts when the student page is closed | FR-4.4 alerts over SSE only. |
| Passkeys (WebAuthn) | Fingerprint/face check per spot-check answer | FR-2.5 is a Could. Defer it. |
| ORM (SQLAlchemy) | Automatic mapping | Plain SQL is easier to read for this size. |
| Password hashing, user accounts | Several lecturer accounts, per-course lecturer ownership | One admin login from environment variables is enough for the demo. |
| Linter, coverage tool, CI pipeline | Automatic checks on GitHub | Run `pytest` locally before each merge (SOW §9 still holds). |
| Config library | — | Read settings with `os.environ`. |
| WebSocket, SPA frameworks, Redis/Celery, PostgreSQL, cloud hosting | — | Not needed at this size. |
| Excel package (`openpyxl` or similar) | Rich formatting, formulas | The Excel history is plain values; `zipfile` and XML are enough. |
| **new:** Job queue (Celery, RQ) | Distributed workers | The existing 1-second loop runs AI jobs from a database table. |
| **new:** Cloud file storage (S3), video/PDF libraries | Scalable storage, local processing | Local folder; files go to the AI service unchanged. |
| **new:** Own ML or vector search for the homework comparison | Our own similarity engine | The AI service compares the work with the comparison set in the same request. |
| **new:** Device-side offline queue for comments | Typing a comment with no connection | "Offline" means the lecturer need not be present. |
| **new:** Continuous or background location tracking | Noticing a student who leaves between spot checks | The location is read only while a check is open, with the page open. Leaving is noticed by the next check. |
| **new:** Built-in video player and streaming | Watching the recording inside the app | A download link only (FR-9.8). |

---

## 4. Process

- Git + GitHub, one branch per work package, a second member reviews before merging (SOW §4, §9).
- Every merge requires `pytest` to pass locally.
- `py -3.14 -m venv .venv` (on Windows `python` alone is the Store shortcut) + `pip install -r requirements.txt`.
- `.gitignore` includes `.venv`, `data/`, `.agents`, and any file with keys.
- The test client prints a deprecation warning ("install `httpx2` instead"). Tests still pass; the switch is not made.

---

## 5. Test before use (input to the tools report)

Each tool is run once in a small real test before the team relies on it. Results are in `ToolsReport_Attendance.md`.

| Tool | What to test | Pass means |
|------|--------------|------------|
| Python 3.12+ | Install on the team machines | `python --version` works (done with 3.14.5) |
| FastAPI + Uvicorn | Hello-world endpoint and a Jinja2 page | Page loads on a phone on the same network |
| SQLite | Create the schema, insert, hit a `UNIQUE` rule | Duplicate insert is rejected |
| SSE | A page receives a pushed event from the server | Event arrives within 2 seconds on Chrome and Safari |
| File upload | Upload a PDF near the 20 MB limit and a short MP4 | Files appear in `data/uploads/` with the right size (tested with 10 MB, when the limit was 10 MB; 20 MB not yet tested) |
| Cloudflare tunnel | Open the public address on a phone | HTTPS page, no certificate warning |
| AI service (video) | Send a short MP4, read the summary | Readable summary within the timeout |
| AI service (PDF) | Send one questions PDF, one student version and several comparison PDFs in one request | Opinion lists only what is wrong, with no answers; similarity note mentions the comparison (tested 2026-11-10 with an earlier prompt and 4 PDFs; the current request not yet tested on the real service) |
| Fake AI client | Run the full flow without network | Same screens, canned text |
| Geolocation | Answer a spot check by location on an Android Chrome phone and an iPhone Safari, inside the real classroom, through the tunnel, with the point set by "Use my location" | Phones in the room are inside the radius; a phone outside the building is refused, shown its distance, and offered "I'm here"; the radius is chosen from the results (not yet done) |
| Excel history | Download the `.xlsx` of a course with a few closed lectures and open it in Excel | The file opens without a repair message; Hebrew names, statuses and the Overrides sheet show correctly (read back by code; not yet opened in Excel by the team) |
| Recording and homework downloads (new) | Download a stored MP4 and a questions PDF as an enrolled student, then try as a non-enrolled user; try another student's version | First works, the others are refused |
| No names to the AI (new) | Send neutral-ID PDFs with names written inside them and read both AI texts | No name, student number or file name in the stored texts |
