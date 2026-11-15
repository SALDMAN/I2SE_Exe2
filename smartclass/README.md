# Smart Classroom (demo)

A web app for a lecture room: automatic attendance with hidden spot checks, comments, polls and quizzes, AI lecture summaries from an MP4, and AI homework review.

Specs live one folder up: `SRS_Attendance.md`, `SOW_Attendance.md`, `TechStack_Attendance.md`, `UseCases_Attendance.md`, `Components_Attendance.md`, `Design_Attendance.md`, `TestingStrategy_Attendance.md`, `ToolsReport_Attendance.md`. The build plan is `../docs/superpowers/plans/2026-11-10-smart-classroom-demo.md`.

## Run it

```powershell
\path to smart class\
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe run.py
```

Open <http://127.0.0.1:8000>. Students use `/student`, the lecturer uses `/lecturer`.

| Setting (environment variable) | Default | Meaning |
|---|---|---|
| `ADMIN_USER`, `ADMIN_PASSWORD` | `lecturer`, `demo` | Lecturer login. **Change the password before a public demo.** |
| `GEMINI_API_KEY` | empty | When set, the real Gemini AI is used. Empty means the built-in demo AI (canned text). |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Model name. Names change often; this is the one the tools test used. |
| `AI_MODE` | `auto` | `fake` forces the demo AI, `gemini` forces Gemini. |
| `SMARTCLASS_DATA` | `data` | Folder for the database and uploaded files. |
| `HOST`, `PORT` | `127.0.0.1`, `8000` | Where to listen. |

## Phones and HTTPS

Browsers only share location over HTTPS (or `localhost`). For the class demo:

```powershell
.\.venv\Scripts\python.exe run.py
& "C:\Program Files (x86)\cloudflared\cloudflared.exe" tunnel --url http://127.0.0.1:8000
or your ip addres
```

Open the printed `https://...trycloudflare.com` address on the phones. The address is public while the tunnel runs, so set a real `ADMIN_PASSWORD` first and stop the tunnel afterwards.

## Demo script (about 5 minutes)

1. **Lecturer, Setup tab.** Create a course. Add a lecture: press *Use my current location*, type a radius (for example 50 m), save. Paste a few students as `number,name` lines and import.
2. **Students.** Open `/student` on phones, enter the student number, allow location.
3. **Start a session.** Press *Start now* (10 minutes). Spot checks open at hidden random times. In-class phones answer by location on their own; a phone with location off or outside the radius shows the *I'm here* button.
4. **Live class tab.** Watch the attendance table fill in (location versus tap). Create a quiz with a correct answer, let students vote, close it. Send a comment from a phone, then press *Show to the class*.
5. **End the session**, then in the **Lectures** tab upload an MP4. Students see the summary and can download the recording.
6. **Homework tab.** Create an assignment, add a sample solution PDF (students never see it). A student uploads a PDF and gets a review with an anonymous comparison.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest                     # 73 unit, service and API tests
.\.venv\Scripts\python.exe tools\load_test.py 200        # 200 students against a real server
```

`tools/browser_test.py` drives the real pages in Chrome (needs `pip install playwright` in a separate environment).

## Layout

```
app/        schema.sql, db.py, one file per service (attendance, polls, comments, courses, summaries, homework),
            ai.py (fake and Gemini), jobs.py, scheduler.py, routes_*.py, templates/, static/
tests/      service tests with a fake clock and fake AI, plus API flow tests
tools/      load test and browser test
```

## Known limits

- Location accuracy indoors was about 10 to 20 m in the tools test; it can also be faked. This is a classroom aid, not proof.
- Only one lecturer login. No password reset. Files stay on the laptop's disk.
- A phone that sleeps misses live events; the page re-reads everything when it wakes up.
- The demo AI is basic. The real AI can take minutes for a long video.
