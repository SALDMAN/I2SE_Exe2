# Smart Classroom (demo)

A web app for a lecture room: automatic attendance with hidden spot checks (answered by location or by a tap), comments, polls and quizzes, AI lecture summaries from an MP4, and AI homework review.

Specs live one folder up: `SRS_Attendance.md`, `SOW_Attendance.md`, `TechStack_Attendance.md`, `UseCases_Attendance.md`, `Components_Attendance.md`, `Design_Attendance.md`, `TestingStrategy_Attendance.md`, `ToolsReport_Attendance.md`. The build plan is `../docs/superpowers/plans/2026-11-10-smart-classroom-demo.md`. The attendance system was replaced on 2026-11-30 by the one from the earlier "smartclass v2" snapshot; `../HANDOFF.md` lists what changed and where the root documents no longer match the code.

## How attendance works

- Each course has three settings on the lecturer's Setup tab: **M** (spot checks per class, 1 to 20, default 4), **N** (checks needed for Present, 1 to M, default 3) and the **window** (how long each check stays open, 10 to 600 seconds, default 60).
- When a session opens (at the timetable hour, or with *Start now*), the server draws M hidden random times for the checks over the rest of the session; the checks never overlap. If M windows do not fit in the session, it uses fewer checks (at least one) and, if needed, a shorter window. The student page only ever sees a check while it is open, with the seconds left.
- A lecture can have a classroom point (latitude, longitude and a radius in metres). When a check opens, a phone with location answers it by itself (`POST /api/spot-checks/{id}/respond` with `lat`/`lng`). Inside the radius the answer is recorded with the method and the distance; the coordinates are never stored. Outside the radius the server answers `outside` and records nothing, so the student can still press **I'm here** (a tap, the same endpoint without a location). Without a point, or with location off, every student taps. One answer per student per check; a second one gets `already_answered`.
- When the session closes, every enrolled student gets one status: **Flagged** (in this session the student answered from more than one device, or the same device answered for more than one student), else **Absent** (no answer), **Present** (answered at least N checks, or all of them when fewer than N were planned) or **Partial** (some, but fewer). The count of checks is every check planned for the session, also the ones that never opened because the session ended early.
- **In class or Online.** When a session is open, each student first sees two buttons: *I'm in class* and *I'm online* (`POST /api/sessions/{id}/mode` with `in_class` or `online`). The choice is final for the student; a second try gets `already_chosen`. Spot checks are not shown, and answers are rejected (`choose_first`), until the student has chosen In class. A student who chose Online cannot answer (`online_student`). The lecturer can press *Reset choice* next to a student in the attendance table while the session is open: that deletes the choice, the student sees the two buttons again, and earlier answers are kept.
- **Meeting link.** Each course has a meeting link or code (set when the course is created, or in the course settings on the Setup tab through `POST /api/lecturer/courses/{id}/online-link`). A student who chose Online sees it. If it is empty, the student sees "Your lecturer has not added a meeting link yet." The attendance table has a **Where** column (In class, Online, or "not chosen" when the student has not chosen).
- **Statuses.** There are now five: **Present**, **Partial**, **Absent**, **Flagged** and **Online**. The lecturer's override comes first; then a student who chose Online gets Online (their answers are ignored); then the Flagged rule; then Absent, Present or Partial as before. A lecture counts (in the Excel file and in every attendance percentage) if it is closed, not cancelled, and at least one of its spot checks opened or closed, or at least one student made a choice. The attendance percentage is the share of counted lectures where the effective status was Present or Online.
- **Excel history.** The Session card has a **Download Excel** button (`GET /api/lecturer/courses/{id}/export.xlsx`). The file has one row per student (email, name) and one column per counted lecture with the status, then the totals for each status and the attendance rate. A second sheet, *Overrides*, lists every lecturer override with its reason. A course with no counted lectures still gives a file with the header row only.
- **Student pages.** `/student` is the home page: after registering, a student sees *My courses*, one link per course, marked "open now" while a session is open. Each course has its own page at `/course/{id}` with only that course (attendance, poll, comment, recordings, homework, history) and a "My courses" link back. A student who is not on the course sees "You are not enrolled in this course." The Setup tab shows the full link for the selected course with a Copy button; the lecturer can send it to the class. Spot checks are answered by location only on the page of their own course.
- After the session has closed the lecturer can override a status with a reason. The Setup tab shows each student's attendance percentage: the share of counted lectures in which the effective status was Present or Online. The per-session CSV export is still available; the per-course CSV export was replaced by the Excel download.

## Run it

```powershell
\path to smart class\
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```

Open <http://127.0.0.1:8000>. Students use `/student`, the lecturer uses `/lecturer`.

| Setting (environment variable) | Default                 | Meaning                                                                                                                                                         |
| ------------------------------ | ----------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ADMIN_USER`, `ADMIN_PASSWORD` | `lecturer`, `demo`      | Lecturer login. **Change the password before a public demo.**                                                                                                   |
| `GEMINI_API_KEY`               | empty                   | When set, the real Gemini AI is used. Empty means the built-in demo AI (canned text).                                                                           |
| `GEMINI_MODEL`                 | `gemini-3.5-flash-lite` | Model name. Names change often; this is the one the tools test used.                                                                                            |
| `AI_MODE`                      | `auto`                  | `fake` forces the demo AI, `gemini` forces Gemini.                                                                                                              |
| `SMARTCLASS_DATA`              | `data`                  | Folder for the database and uploaded files.                                                                                                                     |
| `HOST`, `PORT`                 | `127.0.0.1`, `8000`     | Where to listen.                                                                                                                                                |

The spot-check settings (M, N, window) are set per course, and the classroom point per lecture, on the lecturer's Setup tab, not by environment variable.

## Phones and HTTPS

Browsers only share location over HTTPS (or `localhost`). Over plain HTTP the student page still works: students simply press *I'm here*. For the class demo:

```powershell
.\.venv\Scripts\python.exe run.py
& "C:\Program Files (x86)\cloudflared\cloudflared.exe" tunnel --url http://127.0.0.1:8000
or your ip addres
```

Open the printed `https://...trycloudflare.com` address on the phones. The address is public while the tunnel runs, so set a real `ADMIN_PASSWORD` first and stop the tunnel afterwards.

## Demo script (about 5 minutes)

1. **Lecturer, Setup tab.** Create a course (for a short demo use M = 2, N = 1 and a 30-second window). Add a lecture: press *Use my current location*, type a radius (for example 50 m), save. Import the students: paste `email,name` lines or choose an Excel (.xlsx) or CSV file (in Excel the email column is the login, and the columns before it are the name).
2. **Students.** Open `/student` on phones, enter your email address, allow location.
3. **Start a session.** Each student taps *I'm in class* or *I'm online* (an online student sees the course meeting link and cannot answer checks). Choose the lecture under *Start a session right now* (for its classroom location), set 5 minutes and press *Start now*. Spot checks open at hidden random times. In-class phones answer by location on their own; a phone with location off or outside the radius shows the *I'm here* button.
4. **Live class tab.** Watch the attendance table fill in (checks answered, location versus tap). Create a quiz with a correct answer, let students vote, close it. Send a comment from a phone, then press *Show to the class*.
5. **End the session.** Change one status with *Override* (a reason is required) and press *Download Excel* (the whole course history) or *Export CSV (session)*. Then in the **Lectures** tab upload an MP4. Students see the summary and can download the recording.
6. **Homework tab.** Create an assignment: a title, the questions as a PDF, and a deadline. Open a student row to see every version, the AI opinion, the similarity note, and to set a grade. See the Homework section below.

## Homework

- The lecturer creates an assignment with a title, a questions PDF and a deadline, and can change any of the three later. Students download the questions from their course page.
- A student can upload up to 5 versions before the deadline. A version whose AI check failed does not count toward the 5. After the deadline, or after the fifth version, the upload form is replaced by a short reason.
- The AI opinion is shown to the student for each version. It states only what is wrong in the work and never gives the answers. This is enforced by the instructions given to the AI, so it is not guaranteed.
- The AI compares each version with the sample solutions and with the latest finished work of other students. One request carries at most 8 comparison files and 14 MB of raw PDF in total, including the questions file and the student's work. The similarity note always begins with how many works were compared. Students are told: "An AI compares your work with your classmates' work. Names are never shown or sent." Names, student numbers and document ids are removed from the text before it is stored.
- PDF uploads (questions, solutions, sample files) may be up to 20 MB each. If the questions file and one student's work together are over 14 MB, the AI check cannot run and shows a clear message to the lecturer. The lecturer can still download and read the work, but a grade can only be sent for a version whose check finished, so such a version cannot be graded until the student uploads a smaller file.
- The similarity note is for the lecturer only. Students never receive it in any response.
- The lecturer sees a table of students (name, number of versions, latest status, grade). A click on a row shows every version with its PDF, the AI opinion and the similarity note. The lecturer can retry a failed check, or press *Check again* on a finished one.
- Grades are a number from 0 to 100 with an optional comment. A grade belongs to one finished version, normally the latest finished one. The student sees "Graded: N/100" and, if a newer version exists, a note such as "for version 2 (your latest is version 4)". The lecturer can change a grade at any time.
- Grades are not part of the Excel and CSV exports.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest                     # unit, service, API and page tests
.\.venv\Scripts\python.exe tools\load_test.py 200        # 200 students answer one spot check against a real server (about 10 seconds)
```

`tools/browser_test.py` (the students tap *I'm in class* first) drives the real pages in Chrome with fake phone locations (needs `pip install playwright` in a separate environment).

## Layout

```
app/        schema.sql, db.py, one file per service (attendance, polls, comments, courses, summaries, homework),
            ai.py (fake and Gemini), jobs.py, scheduler.py, routes_*.py, templates/, static/
tests/      service tests with a fake clock and fake AI, plus API flow tests
tools/      load test and browser test
```

## Known limits

- An older database file is upgraded in place at startup: missing columns are added, the old sound-check and device-conflict tables are dropped, and spot-check tables of an older shape are dropped and created again empty. Only attendance results of test sessions are lost; students, courses, enrollments, lectures, sessions and all other data stay.
- The tap fallback is trusted: a student outside the room can still press *I'm here*. Spot checks are a classroom aid, not proof.
- Location accuracy indoors was about 10 to 20 m in the tools test; it can also be faked. Choose a generous radius.
- Location needs HTTPS (the tunnel above) or `localhost`; otherwise every student taps.
- A student whose phone is asleep while a check is open misses it, unless the page wakes up before the window closes.
- Only one lecturer login. No password reset. Files stay on the laptop's disk.
- The demo AI is basic. The real AI can take minutes for a long video.
