# Homework System Redesign: Design

Date: 2026-11-30. App: `smartclass/` (FastAPI, SQLite, vanilla JavaScript). Status: draft for approval.

## Intent

Today a homework assignment is only a title. Students upload a PDF, and an AI compares it with sample files and with other students' work, but the AI never sees the questions, and students have no questions file to read. The lecturer cannot open a student's file and cannot send a grade. The redesign gives every assignment a questions file, makes the AI check each submission against those questions and against the other students' work, lets students improve and resubmit before a deadline, and lets the lecturer read the work, read the AI's critique and send a grade.

## What the user decided

- The AI checks a student's work against **the questions themselves** and against **other students' work**.
- The lecturer sees **the student's work and the AI's critique**, and **sends a grade**.
- The student sees **their own work, the AI's opinion and the lecturer's grade**.
- The student sees the AI's opinion **as soon as it is ready**. The opinion **never gives the answer**. It only says **what is wrong**.
- A student can **upload new versions until the deadline**, at most **5 versions**.

## Goals

1. An assignment has a title, a questions file (PDF) that students can download, and a deadline.
2. Each uploaded version is checked by the AI against the questions file and against the others' work.
3. The student reads an AI opinion that points out mistakes and missing parts, without solutions.
4. The lecturer opens each student's versions (the files), reads the AI's critique and the similarity note, and sends a grade with an optional comment.
5. The student sees the grade, and which version it was given for.
6. Assignments created before this change keep working.

## Non-goals and anti-goals

- No AI grade. Only the lecturer sets a grade.
- No file types other than PDF (same as today), no ZIP or code files, no online editor.
- No grades export to Excel in this change.
- Anti-goal: the student-facing opinion must never contain a correct answer, a solution, an example solution excerpt, another student's name or any text of another student's work.
- Anti-goal: the similarity note must never reach a student.
- Anti-goal: names, emails and file names of students are never sent to the AI.

## Constraints

- Existing stack and patterns: `HomeworkService` (`app/homework.py`), `AiJobRunner` and `ai.py` (Gemini or the fake client in tests), `FileService` (`app/files.py`, PDF check, 10 MB limit, random file names, no public link), uploads capped in `app/limits.py`.
- The live database upgrades in place (new columns through `ADDED_COLUMNS` in `app/db.py`, new tables through `schema.sql`). Existing assignments, submissions, reviews and dataset documents stay.
- Time comes from the injected `Clock`. The deadline is a local time string like the session times.
- Student pages are per course (`/course/{id}`); the homework card sits on the course page.
- No new Python packages. Files are served only to the right person through authenticated endpoints, never by a public path.

## Design (decisions marked "my call" are mine, not the user's)

### Assignment

- A lecturer creates an assignment with a **title**, a **questions PDF** and a **deadline** (date and time).
- My call: the questions file and the deadline are **required** for new assignments. The lecturer can later replace the questions file and change the deadline at any time, also after it has passed (moving it forward reopens uploads for everyone). Versions already checked are **not** re-checked when the questions file is replaced; the lecturer's "Check again" does that per version. Old assignments have neither: for them the AI runs as it does now (no questions), uploads stay open, and the lecturer can attach a questions file and a deadline.
- Students download the questions file through `GET /api/assignments/{id}/questions` (enrolled students only).
- The existing sample documents (the lecturer's `dataset_document` files with neutral ids) stay.

### Versions

- Each upload is a new **version** (numbered 1, 2, 3 for that student and assignment). The student sees all their own versions, each with its status and AI opinion.
- Rejections, with a clear message: `deadline_passed`, `version_limit` (5 reached), `not_enrolled`, not a PDF, too large.
- My call: **legacy assignments** (no deadline) have **no version cap**, so nobody is locked out after the upgrade. The cap of 5 and the deadline apply to assignments created after this change.
- My call: versions are numbered by upload order (1, 2, 3, ...), failed ones included, and the student sees "version 2: check failed". A version whose AI check **failed** (an AI error, not the student's fault) does not count towards the 5. The existing lecturer **retry** stays and is always allowed, so a student may end with a sixth counted version after a retry; that is accepted.
- My call: the 5-version count and the deadline check run in one database transaction, so two quick uploads cannot pass the limit.

### AI check

- Inputs for each version: the **questions PDF** (when there is one), the **student's PDF**, and a **comparison set**.
- My call, the comparison set: the **latest finished version of each other student** on the same assignment, **uploaded after this change**, plus the lecturer's sample documents (`source='sample'`). Work uploaded **before** this change is shared only if that student opted in at the time: those `source='student'` documents stay in the set, and are not counted twice. Pre-change submissions without the opt-in are **never** sent. The old "add my work to the dataset" checkbox is removed for new uploads, because other students' work is now compared by design.
- My call, size limit: one AI request carries at most **8 comparison files and 14 MB of raw PDF in total, including the questions file and the student's work**, newest first (the lecturer's sample documents first, then the others' latest versions, dropping the oldest when over the limit), so a Gemini request does not fail on size. The similarity note says "compared with N works" so the lecturer knows how wide the comparison was.
- My call: a similarity note is computed once, when that version is checked, against the work that existed then. The first student to submit is therefore compared with nothing. The lecturer has a **"Check again"** button on each version that re-runs the check against today's set (it costs one AI call each time). The student page tells students in plain words: "An AI compares your work with your classmates' work. Names are never shown or sent."
- Output, two separate texts from one AI call:
  - **Student opinion** (`review_text`): only what is wrong or missing, question by question, with a short hint of what to look at. No correct answers, no solutions, no example excerpt, no comparison with classmates, under 300 words.
  - **Similarity note** (`similarity_text`, lecturer only): whether the work looks too similar to others' work, in anonymous terms (for example "very similar to another student's submission, in questions 2 and 3"), under 150 words.
- The existing privacy rules stay: neutral ids, no names or file names to the AI, `redact()` over both texts before saving.
- The rule "no answers" is enforced by the instructions to the AI, so the lecturer reads critiques with that in mind (known limit, not a guarantee).

### Grade

- The lecturer sets, per student and assignment, a **grade** (a number from 0 to 100, one decimal allowed) and an optional **comment** (up to 1000 characters). My call: it can be sent or changed at any time, including before the deadline. A grade record stores which version it was given for. If the student uploads a newer version afterwards, the grade stays and the student sees "Graded: version 2 (your latest is version 4)".
- The student sees the grade and the comment as soon as the lecturer saves it.

### Pages

- **Student, course page, Homework card:** per assignment: title, deadline (and "closed" after it), questions download, upload button (disabled with the reason when closed or at 5 versions, "3 of 5 versions used"), the list of own versions (time, status, file link to download their own PDF, AI opinion), and the grade with the comment.
- **Lecturer, homework section of the course:** per assignment: edit title, questions file and deadline; per student a row with the number of versions and the grade; opening a student shows every version with the file link, the AI opinion, the similarity note, and the grade form. A "retry" button stays for failed checks.
- Files are downloaded through `GET /api/submissions/{id}/file` (the owning student only) and `GET /api/lecturer/submissions/{id}/file` (lecturer only).
- Live update: the page refreshes when a check finishes or a grade is saved (the existing event hub).

### Data (sketch, builder decides the exact shape)

- `homework_assignment`: new `questions_path`, `deadline`.
- `homework_submission`: new `similarity_text`; the version number is computed from the order of the student's submissions.
- New table `homework_grade`: one row per (assignment, student): `grade`, `comment`, `submission_id` (the graded version), `graded_at`.

### Documents and tests

- Update `README.md` and the HANDOFF note.
- Tests cover: creating an assignment with a questions file and deadline; student download of the questions; the 5-version limit and the deadline; failed checks not counting; the AI input includes the questions and the comparison set (with the fake client recording its inputs); the two outputs saved separately; the student view never carries `similarity_text`; grades (range, comment, version marker, update); file download authorization (another student gets 403/404); legacy assignments; the in-place upgrade of an older database file.

- My call: there is one lecturer role, as everywhere else in the app, so any lecturer can grade and download any course's work. No per-course ownership check is added.

## What is left to the builder

Page look and wording, the exact prompt text (within the rules above), the table shapes, how the Gemini request carries the extra PDF, and the structure of the code.

## Open items

- None the user has to decide before building. The calls above can be changed.
