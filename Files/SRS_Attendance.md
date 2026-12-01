# Software Requirements Specification (SRS)

**Project:** Smart Classroom Web Application (attendance, comments, polls, lecture summary, homework review)
**Version:** 2.4  |  **Date:** 2026-11-30
**Team:** _<names / IDs>_

Priority legend: **M** = Must, **S** = Should, **C** = Could.

**Change note (version 2.4, 2026-11-30):** This version makes the document match the software as built at the end of 2026-11-30. Attendance: each student now chooses "In class" or "Online" for each lecture. In class works with hidden spot checks as before; Online students see the course's meeting link or code, get the status Online, and their choice is trusted. The lecturer can reset a student's choice while the lecture is open. The attendance code was replaced by the "smartclass v2" version: checks are drawn at random times anywhere in the session, missed checks still count, statuses are computed when the session closes, overrides are possible only after it closes, and Flagged now means that answers came from more than one device. The per-course CSV report is replaced by one Excel (.xlsx) file with the full attendance history. Students register with their email address, can belong to several courses, and have a home page plus one page per course. Location answers wait for the best fix and show the distance when outside the radius. Homework was redesigned: an assignment has a questions PDF and a deadline, students upload up to 5 versions, the AI checks each version against the questions and against other students' work, the student gets an AI opinion and the lecturer a similarity note, and the lecturer sends a grade. The opt-in "add my work to the dataset" checkbox is removed. The PDF limit is 20 MB. Sources: `smartclass/README.md`, `HANDOFF.md`, `docs/superpowers/specs/2026-11-30-online-attendance-design.md` and `docs/superpowers/specs/2026-11-30-homework-redesign-design.md`.

**Change note (version 2.3, 2026-11-30, partly replaced by 2.4):** The geolocation design is back, and the sound check is removed. Attendance again uses hidden random spot checks with the "N of M" rule. A check is answered by the phone's location when the lecture has a classroom point, or by a one-tap "I'm here" otherwise. The four statuses Present, Partial, Absent and Flagged return. Removed: the "I'm in class" or "I'm online" choice, the sound check and its threshold, late marking, the lecture link, and the statuses In class, In class (late), Online, Online (late) and Missing. Raw coordinates are never stored. The build steps are in `docs/superpowers/plans/2026-11-30-geolocation-attendance-revert.md`. (Version 2.4 brings back an In class or Online choice and an Online status, in a different form.)

**Change note (version 2.2, 2026-11-29, replaced by 2.3):** The attendance feature was redesigned. Removed: hidden random spot checks, the "N of M" rule, browser location answers, the classroom point and radius, and the Flagged status. Added: each student chooses "I'm in class" or "I'm online"; a sound check started by the lecturer verifies in-class presence; late marking; six statuses; a lecturer override with a reason; and a per-course report. Device registration is unchanged. The reasons and decisions are in `docs/superpowers/specs/2026-11-29-attendance-redesign-design.md`.

Items marked **[assumed]** are the team's working assumptions. They have not been confirmed by the lecturer or the team and should be reviewed (see section 8).

---

## 1. Introduction

### 1.1 Purpose
This document specifies the requirements of a web application that helps a lecturer run a class: it records attendance automatically, collects student comments and quick polls, summarizes a lecture video, and checks and grades homework.

### 1.2 Scope
The application has five features, in priority order:

1. **Attendance** (most important). Sessions open and close automatically from the timetable. In each session every student chooses "In class" or "Online". For in-class students the server opens up to M short spot checks at hidden random times (default 4 checks of 60 seconds). The student's registered device answers each check: with its location when the lecture has a classroom point, or with a one-tap "I'm here" otherwise. A student who answers at least N checks (default 3) is Present. Online students see the course's meeting link or code and are counted separately with the status Online; their choice is trusted. The lecturer can reset a student's choice, override any status with a reason, and download at any time one Excel (.xlsx) file with the full attendance history of a course.
2. **Comments and suggestions.** Students send short comments to the lecturer, live during a lecture or afterwards. The lecturer can pop a comment up for the whole class.
3. **Quick polls and quizzes.** The lecturer creates a poll on the spot about the current material, with or without a correct answer. Students vote and the results are shown live.
4. **Lecture summary.** The lecturer uploads an MP4 of a lecture and an outside AI service produces a summary. Students read the summary of each previous lecture and download the MP4 from the summary page.
5. **Homework review.** The lecturer publishes an assignment with a questions PDF and a deadline. A student may upload up to 5 versions of their work before the deadline. An outside AI service checks each version against the questions and against other students' work. The student gets an AI opinion that says only what is wrong, the lecturer gets the same opinion plus a similarity note, and the lecturer sends a grade.

Out of scope: proving that a student who taps "I'm here" or chooses "Online" is really attending, stopping a phone from faking its location, integration with Moodle, Zoom, Google Meet or Classroom, building or training our own AI models, grades computed by the AI, exporting homework grades, native mobile apps, push notifications, and production hosting beyond the course demo.

### 1.3 Definitions

| Term | Meaning |
|------|---------|
| Course | A taught subject with a weekly timetable and enrolled students. A student can be enrolled in several courses |
| Session | One lecture meeting of a course, created automatically from the timetable or started by hand with "Start now" |
| Spot check | A short window (default 60 seconds) at a hidden random time during a session, in which each in-class student's page answers once |
| M, N | M is the number of spot checks planned per session (default 4, 1 to 20). N is the number a student must answer to be Present (default 3, 1 to M). Both are set per course |
| Classroom point | An optional latitude, longitude and radius in metres set on a lecture. Without it, students answer by tap only |
| Location answer | An answer that carries the phone's location. The server keeps only the distance to the classroom point, never the coordinates |
| Tap answer | An answer made by pressing "I'm here" |
| Choice (Where) | A student's answer, per session, to "Where are you?": In class or Online. It is stored with its time |
| Meeting link | A per-course text with the online meeting link and/or code, shown to students who chose Online |
| Device token | A random secret stored on the student's device that binds the device to one student |
| Device conflict | An attempt to register a student's email address from another device while the first device is still bound. It is refused and not recorded |
| Attendance status | Present / Partial / Absent / Flagged / Online |
| Counted lecture | A closed, not cancelled session in which at least one spot check opened or at least one student made a choice. Only counted lectures appear in the Excel history and in attendance percentages |
| Attendance rate | The share of counted lectures in which a student's effective status was Present or Online |
| Excel history | The `.xlsx` file with one row per student and one column per counted lecture of a course |
| Comment | A short text message from a student to the lecturer |
| Poll | A question with 2 to 6 answer options, created by the lecturer, one vote per student |
| AI service | An outside service that takes a file and returns generated text. We call it; we do not build it |
| AI job | One request to the AI service for a lecture summary or a homework check |
| Assignment | A homework task of a course: a title, a questions PDF and a deadline |
| Version | One PDF a student uploads for an assignment. Versions are numbered 1, 2, 3 in upload order |
| Sample documents | PDFs the lecturer uploads for an assignment (for example sample solutions). They carry neutral ids and are reachable only by the AI service and the lecturer |
| Comparison set | The files one AI check compares a version with: the sample documents and the latest finished version of each other student, within the limits of FR-10.11 |
| AI opinion | The student-facing text of an AI check: only what is wrong or missing, never the answers |
| Similarity note | The lecturer-only text of an AI check: how similar the work is to the comparison set, in anonymous terms |
| Grade | A number from 0 to 100 with an optional comment, given by the lecturer to one finished version |
| Quiz | A poll in which the lecturer marks one option as correct |

---

## 2. Overall Description

### 2.1 Product perspective
A self-contained web application: a mobile-first student home page with one page per course, a lecturer dashboard, and a server with a database and local file storage. Features 4 and 5 call an outside AI service over the internet.

### 2.2 User classes

| User | Description |
|------|-------------|
| Student | Uses a phone or computer browser during the lecture, in the room or online; wants minimal effort. May be enrolled in several courses |
| Lecturer | Wants reliable attendance data with no actions during the lecture; optionally runs polls, reads comments, uploads videos, and grades homework. There is one lecturer login for the whole application |
| Administrator | Enters courses, timetables, student lists, and homework assignments; may be the lecturer (in the demo it is the same login) |

### 2.3 Constraints
- Web-based only; no native apps and no dedicated hardware.
- No use of IP address, Bluetooth, Wi-Fi scanning, or room codes as presence evidence. Browser location is used only to answer an open spot check, and only with the student's permission.
- Browsers share the location only over HTTPS (localhost also works). Without it, students answer by tap.
- Browsers cannot run pages in the background on a locked phone, so a spot check is answered only while the student's course page is open.
- Features 4 and 5 depend on an outside AI service; the choice of provider is open (section 8). One AI request for a homework check carries at most about 14 MB of raw PDF.
- No new Python packages: the Excel file is written with the standard library.
- Keep it simple: the team prefers dropping a feature detail over adding complexity.

### 2.4 Assumptions
- Every student has a device with a browser and an internet connection during the lecture.
- Students keep their course page open during the lecture to receive spot checks and polls.
- A phone's location indoors is accurate enough for a radius the lecturer chooses. Indoor accuracy was about 10 to 20 metres in the tools test, so the setup page suggests 30 to 50 metres as a start. The radius must be checked in the real room. **[assumed]**
- The AI service accepts the files we send (an MP4 or PDFs) or can be fed text derived from them. **[assumed]**
- Students who choose Online are telling the truth; nothing verifies it.

---

## 3. Functional Requirements

### 3.1 Course setup

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-1.1 | The administrator shall create a course with a weekly timetable (day, start time, end time). | M |
| FR-1.2 | The administrator shall import the course's student list from pasted `email,name` lines, a CSV file or an Excel (.xlsx) file. The email address is the student's login. A malformed file is rejected as a whole. | S |
| FR-1.3 | The administrator shall set per course M (spot checks per session, 1 to 20, default 4), N (answers needed for Present, default 3, between 1 and M) and the window (seconds each check stays open, 10 to 600, default 60). | M |
| FR-1.4 | The administrator may set per lecture a classroom point: latitude, longitude and radius in metres. A radius is required when a point is given; a radius without a point is ignored. A "Use my location" button fills the point from the lecturer's browser and shows its accuracy. There is no default radius; the page suggests 30 to 50 metres as a start. | S |
| FR-1.5 | The administrator shall be able to set per course a meeting link or code (free text, at most 500 characters), when the course is created or later in the course settings. It may be empty. | S |
| FR-1.6 | For the selected course the setup page shall show the full direct link to that course's student page (`/course/{id}`) with a Copy button, so the lecturer can send it to the class. | S |

### 3.2 Student registration and device binding

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-2.1 | A student shall register once with their email address (letter case is ignored), producing a device token stored on the device. An address that is on no course list is refused. | M |
| FR-2.2 | Every request from the student page shall carry the device token automatically; the student never types it. | M |
| FR-2.3 | A student shall be bound to one device token. A new device shall replace the old one only after lecturer approval. | S |
| FR-2.4 | Only one active session per student is allowed; a new login ends the previous one. | M |
| FR-2.5 | The system may require passkey (WebAuthn) user verification on each spot-check answer. | C |
| FR-2.6 | An attempt to register a student's email address from another device shall be refused with a message telling the student to ask the lecturer to approve a new device. The attempt is not recorded. | M |
| FR-2.7 | After registering, the student's home page (`/student`) shall list the student's courses, one link per course, marked "open now" while a session of that course is open. | S |
| FR-2.8 | Each course shall have its own student page (`/course/{id}`) showing only that course: attendance, polls, comments, recordings, homework and the student's attendance history, with a link back to the home page. A student who is not enrolled in the course sees "You are not enrolled in this course." | S |

### 3.3 Automatic sessions

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-3.1 | The system shall open a session automatically at the timetabled start time and close it at the timetabled end time, with no lecturer action. | M |
| FR-3.2 | The lecturer may cancel a single session (e.g. a holiday) from the dashboard. | S |

### 3.4 Spot checks and the In class or Online choice

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-4.1 | When a session opens, the server shall plan M spot checks at hidden random times over the rest of the session. The checks never overlap. | M |
| FR-4.2 | When M windows do not fit in the session, the server shall plan fewer checks (at least one) and, if needed, a shorter window. A session that opens after its start time (for example after a server restart) is planned from the current time. | M |
| FR-4.3 | The open time of a spot check shall never be sent to a student before the check opens. | M |
| FR-4.4 | When a check opens, the server shall tell every connected page of the course (SSE). The open check, with the seconds left, shall also be part of the student's state, so a page that wakes up from sleep still finds it. A check is shown only to students who chose In class, and is answered by location only on the page of its own course. | M |
| FR-4.5 | When a check is open and the lecture has a classroom point, the student page shall ask the browser for its location without any action from the student. It shall keep the most accurate position the phone reports for up to about 12 seconds, stopping early when the accuracy is 25 metres or better, and send it as a location answer. A "Use my location" button lets the student try again. | M |
| FR-4.6 | When the lecture has no classroom point, the location is refused or unavailable, the page is not on HTTPS, the browser does not support it, or the location answer is refused (outside the radius or unusable), the student page shall show an "I'm here" button that sends a tap answer, with a short message saying why. | M |
| FR-4.7 | The server shall accept a location answer only when the distance to the classroom point is at most the radius. Outside the radius it shall record nothing and reply `outside` with the reason `not_inside_radius`, the rounded distance and the radius; the page then tells the student about how far they seem to be, the limit and the phone's accuracy. Coordinates that are not usable, and a lecture with no point, shall get `outside` with the reason `no_location`. | M |
| FR-4.8 | The server shall accept an answer only from an enrolled student who chose In class, has a valid device token, and answers while the check and its session are open, and only once per student per check. Any other answer shall be refused with a clear reason (`unknown_check`, `choose_first`, `online_student`, `no_device_token`, `not_enrolled`, `window_closed`). A second answer gets `already_answered`; the database keeps only one answer per student per check. | M |
| FR-4.9 | The server shall store only the method (location or tap), the distance, the device token and the time. It shall never store the coordinates. The student page shall never show them. | M |
| FR-4.10 | A check whose window passed while the server was down shall be closed and still count in the session's total. Checks that never opened because the session ended early also count in the total. | M |
| FR-4.11 | The student page shall show an in-class student how many checks they have answered in the current session. | S |
| FR-4.12 | While a session is open, each enrolled student shall choose "I'm in class" or "I'm online" for it, on a two-button card shown above everything else in the attendance section. The choice is stored with its time and is final for the student: a second choice is refused (`already_chosen`), and a choice for a closed session is refused (`session_closed`). Spot checks are not shown until the student chose In class. | M |
| FR-4.13 | A student who chose Online shall see the course's meeting link or code (clickable when it looks like a link) on every visit during that session, or "Your lecturer has not added a meeting link yet." when it is empty. Online students get no spot checks. The choice is trusted. | M |
| FR-4.14 | While the session is open, the lecturer shall be able to reset one student's choice from the attendance table ("Reset choice"). The student then sees the two buttons again; answers already given are kept. | S |

### 3.5 Attendance status

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-5.1 | When the session closes, the server shall compute each enrolled student's status using the rule in 3.5.1. During the session the table shows answers, not statuses. | M |
| FR-5.2 | After the session has closed, the lecturer shall be able to override any student's status to any of the five statuses. A reason is required, and the override and its reason are recorded and shown in the table and the exports. | M |
| FR-5.3 | Only counted lectures (section 1.3) shall appear in the Excel history and in attendance percentages. A cancelled session keeps no status. | M |
| FR-5.4 | An Online student's spot-check answers, if any (for example after a reset), shall be ignored for the status and for the Flagged rule. | M |

#### 3.5.1 Status rule

The first rule that fits wins.

| Status | Condition |
|--------|-----------|
| (override) | The lecturer's override, if any (FR-5.2), comes first |
| **Online** | The student chose Online for this session |
| **Flagged** | In this session the student's answers came from more than one device token, or one device token answered for more than one student |
| **Absent** | Answered no check (this includes a student who never chose) |
| **Present** | Answered at least min(N, number of checks planned for the session) checks. Planned checks include the ones that never opened |
| **Partial** | Answered at least one check, but fewer than needed for Present |

The lecturer can set any of the five statuses on any student after the session closed (FR-5.2). Sessions recorded before the choice existed have no choice rows; a student with answers there is treated as in class.

### 3.6 Lecturer dashboard and attendance export

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-6.1 | The dashboard shall show, per session, each student's Where (In class, Online or "not chosen"), checks answered out of the checks planned (by location and by tap), and, after the session closes, the computed and effective status. It updates live. | M |
| FR-6.2 | The dashboard shall show per student their attendance percentage: the share of counted lectures in which the effective status was Present or Online. | S |
| FR-6.3 | The lecturer shall download a session's attendance as CSV, and at any time the full attendance history of a course as one Excel (.xlsx) file. The per-course CSV report is replaced by the Excel file. | M |
| FR-6.4 | A session export (CSV) shall have exactly the columns `student_number` (the email), `name`, `answered`, `total`, `status`, `override_note`. The Excel history shall have a sheet "Attendance" with the columns Email, Name, one column per counted lecture (oldest first, headed with the date and start time, for example `2026-11-30 13:00`), then Present, Partial, Absent, Flagged, Online and Attendance rate. Each lecture cell holds the effective status in plain words, with a trailing `*` when it was overridden; a student with no record shows "Absent". A second sheet "Overrides" lists every override (Lecture, Email, Name, Status, Reason). An open lecture is left out until it closes. A course with no counted lectures gives a file with the header row only. | M |

### 3.7 Comments and suggestions

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-7.1 | An enrolled student shall be able to send a text comment of up to 500 characters to the lecturer of a course. | S |
| FR-7.2 | While a session is open, a comment shall appear on the lecturer dashboard within 2 seconds (SSE), and shall be linked to that session. | S |
| FR-7.3 | A comment sent while no session is open shall be stored and shown to the lecturer in the course's comment list. **[assumed]** This is how "offline" is understood: the student does not need the lecturer to be online. A comment typed with no network connection is not queued on the device. | S |
| FR-7.4 | The lecturer shall see each comment with the student's name and the time received. **[assumed]** | S |
| FR-7.5 | The lecturer shall be able to filter the comment list by session and export it as CSV. | C |
| FR-7.6 | During an open session the lecturer shall be able to pop up one chosen comment on every connected student page within 2 seconds (SSE). The popped-up comment shows the text without the author's name. **[assumed]** | S |
| FR-7.7 | The lecturer shall be able to dismiss the popped-up comment; it also disappears when the session closes. | S |

### 3.8 Quick polls

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-8.1 | During an open session the lecturer shall create a poll in one step: a question, 2 to 6 text options, and optionally one option marked correct. A poll with a correct option is a quiz. | S |
| FR-8.2 | A new poll shall open for votes immediately and appear on the student page (SSE). | S |
| FR-8.3 | An enrolled student shall be able to vote once per poll; a second vote shall be rejected. The vote is a single tap. | S |
| FR-8.4 | The lecturer shall see the vote counts per option update live. The lecturer sees counts only, not who voted for what. **[assumed]** | S |
| FR-8.5 | The lecturer shall close a poll; a poll also closes when its session closes. After closing, votes are rejected. | S |
| FR-8.6 | When a poll closes, students shall see the results. In a quiz, each student also sees the correct answer and whether their own answer was right. **[assumed]** | S |
| FR-8.7 | The correct option of a quiz shall never be sent to students before the quiz closes. | S |
| FR-8.8 | Quiz results are not saved as grades or scores across lectures. **[assumed]** | S |

### 3.9 Lecture summary

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-9.1 | The lecturer shall upload one MP4 file for a session, up to the size limit in NFR-9. | S |
| FR-9.2 | After upload, the server shall create an AI job and send the video to the AI service. The upload request shall return immediately; the work runs in the background. | S |
| FR-9.3 | The page shall show the job state: pending, done, or failed. | S |
| FR-9.4 | When the job is done, the summary text shall be stored and shown to the lecturer and to the course's enrolled students. | S |
| FR-9.5 | When the AI service fails or times out, the job shall be marked failed with a clear message, and the lecturer shall be able to retry. | S |
| FR-9.6 | The lecturer shall be able to download the summary as a text file. | C |
| FR-9.7 | An enrolled student shall see the list of previous lectures of the course that have a summary, and open each summary. | S |
| FR-9.8 | Each summary page shall have a link to download the MP4 recording of that lecture. Only the course's enrolled students and the lecturer can download it. The recording is download only; the app has no video player. **[assumed]** | S |

### 3.10 Homework review

| ID | Requirement | Priority |
|----|-------------|----------|
| FR-10.1 | The lecturer shall create a homework assignment for a course with a title, a questions PDF and a deadline (local date and time); all three are required. The lecturer can change each of them later, also after the deadline (moving it forward reopens uploads). Versions already checked are not checked again when the questions file is replaced. The lecturer may also upload sample documents (for example sample solutions) for the assignment. | S |
| FR-10.2 | A student shall be able, but is never required, to upload a PDF version for an assignment of a course they are enrolled in, and to download the assignment's questions PDF. Up to 5 versions are allowed until the deadline; a version whose AI check failed does not count. The deadline check and the count run in one database transaction. A refused upload gets a clear reason (`deadline_passed`, `version_limit`, not enrolled, not a PDF, too large), and after the deadline or the fifth counted version the upload form is replaced by the reason. The page shows "N of 5 versions used". Assignments created before version 2.4 have no deadline and no cap. | S |
| FR-10.3 | Replaced in version 2.4 by FR-10.11. (Was: the student chooses at upload whether the PDF may join the dataset.) The opt-in checkbox was removed; other students' work is now compared by design. | S |
| FR-10.4 | After each upload, the server shall create an AI job that sends the questions PDF (when there is one), the student's version and the comparison set (FR-10.11) to the AI service. One call produces two separate texts: the AI opinion (FR-10.12) and the similarity note (FR-10.13). | S |
| FR-10.5 | The student shall see all their own versions, each with its number, time, status (pending, done, failed), a link to download their own PDF, and the AI opinion as soon as it is ready, plus the grade (FR-10.15). A student sees only their own work. The page refreshes when a check finishes or a grade is saved. | S |
| FR-10.6 | When the AI service fails or times out, the version shall be marked failed with a clear message. The student sees "The review failed. Try uploading again." (a failed version does not count), and the lecturer can retry the check. | S |
| FR-10.7 | A version uploaded before version 2.4 whose student opted in to the dataset at the time shall be added to the assignment's sample documents after its own check has finished, never twice for the same file. Such documents stay in the comparison set; versions uploaded before 2.4 without the opt-in are never sent to the AI for comparison. | S |
| FR-10.8 | The lecturer shall see, per assignment, a table of students (name, number of versions, latest status, grade). Opening a student shows every version with its PDF, the AI opinion, the similarity note and the error if any, and the grade form. | S |
| FR-10.9 | Sample documents and other students' work shall be reachable only by the AI service and the lecturer. No page or endpoint shall let a student list, open, or download them. | M |
| FR-10.10 | Replaced in version 2.4 by FR-10.12. (Was: anonymous examples of homework done right are shown to the student inside the review.) The AI opinion now never contains example solutions or excerpts. | S |
| FR-10.11 | The comparison set of a version shall be: the lecturer's sample documents (and legacy opt-in documents, FR-10.7, without counting the same work twice), then the latest finished version of each other student uploaded since version 2.4, newest first. A student's own files are never in it. One AI request carries at most 8 comparison files and at most 14 MB of raw PDF in total, including the questions file and the student's version; files that do not fit are left out. The comparison is made once, against the work that exists when the version is checked. The student page tells students: "An AI compares your work with your classmates' work. Names are never shown or sent." | S |
| FR-10.12 | The AI opinion shall state only what is wrong or missing, question by question, with a short hint of what to look at. It shall contain no correct answer, no solution, no example excerpt, no comparison with classmates and no name, and stay under about 300 words. This rule is enforced only by the instructions given to the AI (section 7). | S |
| FR-10.13 | The similarity note shall say, in anonymous terms, whether the work looks too similar to the comparison set, and shall always begin with "Compared with N works." It is shown only to the lecturer and is never part of any student response. | M |
| FR-10.14 | The lecturer shall be able to retry a failed check and to press "Check again" on a finished or failed version, which runs the check again against the current comparison set. | S |
| FR-10.15 | The lecturer shall be able to send, and change at any time, a grade from 0 to 100 (one decimal) with an optional comment of up to 1000 characters for a student and assignment. The grade is given to the latest finished version, or to a finished version the lecturer names; pending and failed versions cannot be graded. The student sees "Graded: N/100" and the comment, and, when a newer version exists, a note such as "for version 2 (your latest is version 4)". | S |
| FR-10.16 | Homework files shall be downloaded only through authenticated endpoints: the questions PDF by enrolled students and the lecturer, a version's PDF by the student who uploaded it and by the lecturer. | M |
| FR-10.17 | Student names, email addresses and file names shall never be sent to the AI service; files carry neutral ids. Names, student numbers and document ids are removed from both AI texts before they are stored. | M |
| FR-10.18 | When the questions PDF and the student's version together are over 14 MB, the AI check shall not run; the version is marked failed with a clear message to the lecturer, who can still open and read the work. | S |

---

## 4. External Interface Requirements

- **Student pages:** a mobile-first home page (`/student`) with registration by email and the list of the student's courses ("open now" while a session is open), and one page per course (`/course/{id}`). The course page shows "no active session", or the active session with the "I'm in class" / "I'm online" card; after In class, the number of checks answered and, while a check is open, a countdown with either "Checking your location", a distance message, or the "I'm here" button; after Online, the meeting link or code. It also shows the open poll or quiz, a popped-up comment when the lecturer shows one, a comment box, previous lectures with their summaries and MP4 download links, the student's attendance history, and the homework card (questions download, deadline, versions used, upload, own versions with AI opinions, grade, and the note that an AI compares the work).
- **Lecturer dashboard:** course list with M, N, window and meeting link, the direct link to each course's student page with a Copy button, timetable with the classroom point per lecture, a "Use my location" button and the radius hint, student import (paste, CSV or Excel), session list, attendance table with Where, checks answered, status, "Reset choice" and an override control, "Export CSV (session)" and "Download Excel" buttons, comment list with a "pop up" action, poll and quiz creation and live results, video upload, and a Homework tab (create and edit assignments, sample documents, the student table, each student's versions with AI opinion, similarity note, "Check again", retry and the grade form).
- **Communication:** HTTPS for all traffic; SSE (Server-Sent Events) for spot checks, polls, comments, homework updates and dashboard updates.
- **AI service:** one outbound HTTPS client behind a small interface, so the provider can be changed or replaced by a fake for tests and demos. Request and response format depend on the provider chosen.

---

## 5. Non-Functional Requirements

| ID | Category | Requirement | Priority |
|----|----------|-------------|----------|
| NFR-1 | Usability | For attendance the lecturer shall perform no action during a lecture. Polls, comments, choice resets, and uploads are optional lecturer actions. | M |
| NFR-2 | Usability | After first registration, a student shall choose In class or Online with one tap per lecture, answer a spot check with no action (location) or one tap ("I'm here"), and vote in a poll with one tap. | M |
| NFR-3 | Performance | The system shall handle at least 200 simultaneous students per session; a spot check, poll, or comment shall reach its audience and an answer shall be acknowledged within 2 seconds. | M |
| NFR-4 | Compatibility | The student page shall work on current Chrome and Safari on Android, iOS, and desktop. | M |
| NFR-5 | Security | Device tokens shall be random (at least 128 bits) and sent only over HTTPS. | M |
| NFR-6 | Security | The planned open times of spot checks shall never be sent to students before a check opens (FR-4.3). | M |
| NFR-7 | Privacy | The system shall store only: student email and name, device token, the In class or Online choice with its time, spot-check answers (method, distance, device token, time), attendance records and overrides, comments, poll votes, uploaded files with their AI results, and homework grades. The phone's coordinates are used only to compute the distance and are never stored or shown. The location is read only while a check is open and only with the student's permission. No IP-based or other sensor data is collected. | M |
| NFR-8 | Reliability | A slow, failing, or unreachable AI service shall never block or break attendance, comments, or polls. AI calls run in the background with a timeout (default 10 minutes for a summary, 2 minutes for a homework check; an 85-minute lecture took about 3.5 minutes in the tools test). **[assumed]** | M |
| NFR-9 | Limits | Uploads are limited to 500 MB for MP4 and 20 MB for PDF (questions, versions and sample documents); other files and larger files are rejected with a clear message. One homework AI request carries at most 14 MB of raw PDF and 8 comparison files. The demo uses a short MP4. **[assumed]** | S |
| NFR-10 | Security | Uploaded files shall be stored outside the web-served folder under random names, and each file shall be downloadable only by its owner and the lecturer (a questions PDF also by the course's enrolled students). | S |
| NFR-11 | Privacy | A student's homework shall never be shown to other students. It is compared with other students' work only by the AI, anonymously, and students are told so on the page. The similarity note never reaches a student. Data sent to the AI service is limited to the files named in FR-9.2 and FR-10.4, with neutral ids and without names or email addresses. | M |

---

## 6. Data Requirements

| Entity | Key fields |
|--------|-----------|
| Student | id, student number (the email address), name, device token, login id, registered at |
| Course | id, name, M, N, window (seconds), meeting link |
| TimetableSlot | course, weekday, start time, end time, latitude, longitude, radius (all optional) |
| Enrollment | course, student; a student can have several |
| Session | id, course, start, end, status (open / closed / cancelled), classroom point copied from the lecture |
| SpotCheck | id, session, opens at, closes at, status (scheduled / open / closed) |
| Response | spot check, student, device token, time, method (location / tap), distance in metres; one per student per check |
| SessionMode | session, student, mode (in class / online), chosen at; one per student per session |
| DeviceConflict | Removed in version 2.4: refused registrations are no longer recorded |
| AttendanceRecord | session, student, answered, total, computed status, override status, override reason |
| Comment | id, course, session (optional), student, text, created at, popped up (never / showing / dismissed) |
| Poll | id, session, question, status (open / closed) |
| PollOption | id, poll, text, is correct (quiz only) |
| PollVote | poll, student, option; one vote per student per poll |
| LectureSummary | id, session, video file path, status (pending / done / failed), summary text, error message |
| HomeworkAssignment | id, course, title, questions file path, deadline (both empty for assignments created before 2.4) |
| HomeworkSubmission | id, assignment, student, PDF file path, status (pending / done / failed), AI opinion, similarity note, error message, created at, shared (yes for versions since 2.4), add to dataset (legacy opt-in only) |
| HomeworkGrade | assignment, student, graded version, grade, comment, graded at; one per student per assignment |
| DatasetDocument | id, assignment, PDF file path, neutral id, source (sample / student, the latter only from legacy opt-in) |

---

## 7. Known Limitations

1. The "I'm here" tap and the Online choice are trusted. A student outside the room whose location is refused or unavailable can still tap, and anyone can choose Online. A phone can also fake its location. Spot checks show that the student's page was open and answered, not that the student is in the room. This is accepted for a classroom demo.
2. Phone location indoors can be off by tens of metres. The radius must be chosen generously and checked in the real room.
3. Location needs HTTPS (or localhost). Over plain HTTP every student answers by tap.
4. A student could hand their device to someone else. Device binding and one active session reduce this risk; the optional passkey would reduce it further. None removes it. There are no push notifications: a student whose page is closed or whose phone is locked misses a spot check or poll.
5. Summaries and homework opinions are generated by an outside AI service. They can be wrong or incomplete and are advisory only; only the lecturer grades. Quality and speed depend on the provider.
6. The "never give the answers" rule of the AI opinion is enforced only by the instructions given to the AI. It is not guaranteed, so the lecturer reads opinions with that in mind.
7. A similarity note is made once, against the work that existed when the version was checked: the first student to submit is compared with nothing until the lecturer presses "Check again". Only up to 8 files and 14 MB fit in one comparison.
8. Homework grades are not part of the Excel or CSV exports.
9. There is one lecturer role and one lecturer login: any lecturer can see, grade and download the work of any course. There is no password reset.
10. A version whose questions file and work together exceed 14 MB cannot be checked, and because only finished versions can be graded, it cannot be graded either (see section 8).

---

## 8. Open Questions

1. Which AI service and model will be used, and what does it accept (video, PDF, text)? The tools test decides; the team does not know yet.
2. Team size, deadline, and role assignments (see SOW).
3. Why the team rejected IP address as an in-room signal. It stays excluded either way.
4. Should the lecturer be able to grade a version that is too large for the AI check? Today the software grades only finished versions, so such a version cannot be graded until the student uploads a smaller file (see Known Limitation 10). The README and the code now agree on this.

Decided:
- The lecturer sees the same AI opinion the student gets, plus a lecturer-only similarity note, and sends the grade (FR-10.8, FR-10.13, FR-10.15).
- Students see lecture summaries and can download the MP4 (FR-9.4, FR-9.8).
- The AI in the demo is basic: simple prompts on short samples, with a fake service as fallback. Attendance, comments and polls run fully.
- The administrator sets M, N, the window and the meeting link per course, and an optional classroom point per lecture (FR-1.3 to FR-1.5).
- Attendance is hidden random spot checks answered by location or by tap, with the "N of M" rule, for students who chose In class; Online students are counted separately and trusted (FR-4.1 to FR-4.14, 3.5.1).
- A location answer from outside the radius is refused, and the student then taps (FR-4.7). **[assumed]**
- Flagged means answers from more than one device token for one student, or one token answering for several students, in the same session (3.5.1).
- The attendance rate counts Present and Online as attended; the Excel history replaces the course CSV (FR-6.2 to FR-6.4).
- Polls and quizzes share one tool (FR-8.1); comments go to the lecturer, who can pop one up for the class (FR-7.6).
- Sample documents and other students' work are reachable only by the AI service and the lecturer; students never get the similarity note (FR-10.9, FR-10.13).
- Homework is compared with other students' work by design; the opt-in checkbox is removed (FR-10.3, FR-10.11).
