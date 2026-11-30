# Online and In-Class Attendance, and the Excel History: Design

Date: 2026-11-30. App: `smartclass/` (FastAPI, SQLite, vanilla JavaScript). Status: draft for approval.

## Intent

Today every student is treated the same: a student in the room and a student at home both end up Present if they answer enough hidden spot checks. The lecturer wants to tell them apart. Each student says whether they are in the classroom or online. Online students get the link or code for the online meeting, and they are counted separately. Their attendance is kept as a statistic only. At any time the lecturer can download one Excel file with the whole attendance history.

## What the user decided

- When a student opens the app during a lecture, they choose **In class** or **Online**.
- **In class** works exactly as it does today: hidden random spot checks, answered by location or a tap, and the statuses Present, Partial, Absent and Flagged.
- **Online** students see the online meeting **link and/or code** for the course.
- Online students are **counted differently** in attendance: separate status, separate counts.
- Online attendance is **saved as a statistic**. It is trusted, nothing verifies it.
- A barcode or QR code per online student was considered and **dropped**.
- At any time the lecturer can download **an Excel file with all the attendance history**: **one row per student, one column per lecture**. Each lecture cell shows the status in plain words: "Present", "Partial", "Absent" or "Flagged" for in-class students, and "Online" for online students. A student who never chose shows "Absent". Totals come at the end of the row.

## Goals

1. A student chooses In class or Online once per lecture, and the choice is saved with the time.
2. Online students see the course's meeting link and/or code.
3. The lecturer sees, per lecture, who is in class, who is online and who has not chosen, live in the existing attendance table.
4. The course attendance history downloads as an `.xlsx` file with the layout above.
5. Attendance recorded before this change stays valid and shows correctly in the Excel file.

## Non-goals and anti-goals

- No verification of online presence: no barcodes, QR codes, camera, meeting-platform integration (Zoom, Teams, Meet) or per-student links.
- No late marking and no sound check (both were tried earlier and removed).
- No new Python packages. The Excel file is written with the standard library, like the Excel import.
- Anti-goal: online students must never be mixed into the in-class statuses. A lecturer reading "Present" must be able to trust it means a spot-check result.
- Anti-goal: a student who forgot to choose must not silently lose a whole lecture without a clear message on their page.

## Constraints

- The app already stores sessions, hidden spot checks (`spot_check`), answers (`response`) and per-session results (`attendance_record`). The database file of the live installation must upgrade in place without losing students, courses or sessions. The existing migration code in `app/db.py` adds columns by name (`ADDED_COLUMNS`).
- Spot-check times are never sent to a student before the check opens. Raw coordinates are never stored. These rules stay.
- Time comes from the injected `Clock`.
- Students log in with their email address (stored in `student.student_number`). The Excel file shows that email.
- Hebrew names must show correctly in Excel.

## Design (decisions marked "my call" are mine, not the user's)

### Choosing

- A new table records the choice: one row per (session, student) with `mode` (`in_class` or `online`) and `chosen_at`. It is created by `schema.sql`.
- My call: the choice is **final for the student**. Only the lecturer can change it. While the lecture is open the lecturer can **reset** one student's choice from the live table (a "Reset choice" button next to the student). That deletes the choice row so the student sees the two buttons again; the student's earlier spot-check answers are kept. After the lecture ends the existing override sets the final status, which now also accepts "Online".
- My call: a student who has not chosen sees a two-button card ("I'm in class" / "I'm online") for each open session of their courses, above everything else in the Attendance section. Spot checks are **not shown** to a student until they choose In class. A student who chooses In class late still gets the checks that are still open.
- My call: students who answered spot checks **before this feature existed** (older sessions) have no choice row. For those sessions a student with at least one answer is treated as in class, exactly as now.
- Lecturer endpoint: `POST /api/lecturer/sessions/{id}/students/{student_id}/reset-choice` (only while the session is open).
- Endpoint: `POST /api/sessions/{id}/mode` with `{"mode": "in_class" | "online"}`. Rejected with a clear reason if the session is not open, the student is not enrolled, or a choice already exists. The result for Online includes the course link and/or code.

### Online link or code

- My call: the link and/or code is a **per-course setting**, one text field (`course.online_url`, default empty). The lecturer sets it on the Setup tab when creating or editing a course. If it is empty, an online student sees "Your lecturer has not added a meeting link yet."
- The student page shows the link (clickable if it looks like a URL) and the code text, after choosing Online and on every later visit during that session.

### Status and counting

- New status **Online**. The status set becomes Present, Partial, Absent, Flagged, Online.
- My call, the order the status is computed in (the first rule that fits wins): (1) the lecturer's override, if any; (2) the student chose **Online**: status Online, and any spot-check answers they have are ignored (this can only happen after a lecturer reset or on mixed data); (3) the existing Flagged rule; (4) no answers: Absent; (5) answered at least the needed number: Present; (6) otherwise Partial. A student who chose In class and answered nothing is Absent, like today. Their page tells them how many checks they have answered so far, so nothing is silent.
- Online students get no spot checks, and the Flagged rule ignores them.
- My call: the **attendance rate** counts Present and Online as attended. The Excel file also shows each count separately so the lecturer can compute any other split.
- My call, which lectures count: a closed lecture counts (as an Excel column and in every rate) if at least one spot check opened **or** at least one student chose a mode in it. The Excel rate and the percentage on the lecturer's Students tab use the same lectures and the same rule, so they always agree. The percentage code (`course_percentages`) is changed to match.
- The live attendance table gets a column "Where" showing In class, Online or "not chosen". The status column shows the computed status. The lecturer override list gains "Online".

### Excel history

- New lecturer endpoint `GET /api/lecturer/courses/{id}/export.xlsx` (replacing the course CSV export; the per-session CSV stays). Download button on the lecturer page, available at any time.
- One sheet. Columns: Email, Name, then one column per **closed** lecture, oldest first, headed with date and start time (for example `2026-11-30 13:00`), then totals: Present, Partial, Absent, Flagged, Online, Attendance rate.
- My call: only closed lectures appear, using the rule above (a spot check opened or someone chose a mode). The currently open lecture is not included until it ends. Cancelled lectures are left out.
- Cell text: the effective status (the lecturer's override if there is one). Overridden cells are marked with a cell comment or a trailing asterisk and the reason is on a second sheet "Overrides" (session, student, status, reason). My call: keep it simple, a trailing `*` plus the sheet.
- Header row bold and frozen, first two columns frozen, column widths set, right-to-left not required.
- Written with the standard library (`zipfile` plus XML). The existing Excel import in `app/csvio.py` is the reference for the file format.

### Documents and tests

- Update `README.md` and the HANDOFF note. Root requirement documents (SRS, use cases) are not rewritten in this change.
- Tests cover: choosing (each mode, a second choice, closed session, not enrolled), the statuses, the table column, the Excel file (the layout, the totals, an overridden cell, Hebrew text, an empty course), and the in-place upgrade of an older database file.

## What is left to the builder

The exact look of the two-button card and the link display, the wording of messages, column widths, the exact cell styling, and the internal structure of the Excel writer.

## Open items

- None the user has to decide before building. The calls above can be changed.
