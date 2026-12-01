# Main Use Cases (Client Stories)

**Project:** Smart Classroom Web Application
**Version:** 1.3  |  **Date:** 2026-11-30
**Related:** `SRS_Attendance.md` (v2.4). Requirement IDs refer to it.

**Change note (1.3):** Students register with their email address, can be in several courses, and use one page per course (UC2, new UC15). Each student chooses In class or Online per lecture (new UC14); the lecturer can reset the choice. UC3 and UC4 follow the attendance system as built: random check times, missed checks still count, statuses at session close, best-fix location with a distance message. UC5 now has the Where column, overrides after the session, and the Excel history instead of the course CSV. UC12 and UC13 are rewritten for the homework redesign (questions PDF, deadline, up to 5 versions, AI opinion, similarity note); grading is the new UC16. The dataset opt-in is gone.

**Change note (1.2):** UC3 and UC4 now describe hidden spot checks answered by location or by tap. The in-class or online choice and the sound check are removed. (Replaced in 1.3: an In class or Online choice is back, see UC14.)

Items marked **[assumed]** are the team's working assumptions and have not been confirmed.

---

## 1. Actors

| Actor | Who they are |
|-------|--------------|
| Student | Attends the lecture in the room or online, with a phone or computer browser open on the course's student page. May be enrolled in several courses |
| Lecturer | Teaches the course; wants attendance with no effort during the lecture. One lecturer login serves all courses |
| Administrator | Sets up courses, lectures, and student lists once per semester; may be the lecturer |
| AI service | An outside service that returns generated text from a file. A system actor: we call it, we do not build it |
| Scheduler | The system's own clock-driven loop that opens and closes sessions and spot checks. A system actor |

## 2. Use case list

| # | Use case | Main actor | Feature | Priority |
|---|----------|------------|---------|----------|
| UC1 | Set up a course and its lectures | Administrator | Attendance | Must |
| UC2 | Register a device | Student | Attendance | Must |
| UC3 | Run a session's hidden spot checks | Scheduler | Attendance | Must |
| UC4 | Answer a spot check | Student | Attendance | Must |
| UC5 | Follow, export, and correct attendance | Lecturer | Attendance | Must |
| UC6 | Send a comment | Student | Comments | Should |
| UC7 | Read comments and pop one up for the class | Lecturer | Comments | Should |
| UC8 | Run a poll or quiz | Lecturer | Polls | Should |
| UC9 | Vote or answer a quiz | Student | Polls | Should |
| UC10 | Upload a lecture recording and get a summary | Lecturer, AI service | Summary | Should |
| UC11 | Read a summary and download the recording | Student | Summary | Should |
| UC12 | Submit homework versions and read the AI opinion | Student, AI service | Homework | Should |
| UC13 | Create assignments and read students' work | Lecturer, Administrator, AI service | Homework | Should |
| UC14 | Choose In class or Online | Student | Attendance | Must |
| UC15 | Open my courses | Student | Attendance | Should |
| UC16 | Grade a homework version | Lecturer | Homework | Should |

```mermaid
flowchart LR
    Admin([Administrator]) --- UC1
    Student([Student]) --- UC2 & UC4 & UC6 & UC9 & UC11 & UC12 & UC14 & UC15
    Lecturer([Lecturer]) --- UC5 & UC7 & UC8 & UC10 & UC13 & UC16
    Admin --- UC13
    Scheduler([Scheduler]) --- UC3
    AI([AI service]) --- UC10 & UC12 & UC13
```

---

## 3. Use cases

### UC1: Set up a course and its lectures
- **Actor:** Administrator
- **Goal:** Have a course ready so sessions run by themselves all semester.
- **Precondition:** The administrator is logged in.
- **Main steps:**
  1. The administrator creates a course, optionally changes M (spot checks per session, 1 to 20, default 4), N (answers needed for Present, default 3) and the window (10 to 600 seconds, default 60), and types the meeting link or code for online students (it can also be set later).
  2. The administrator adds each weekly lecture: day, start time, end time. Optionally the administrator sets the classroom point: latitude, longitude and radius in metres, typed or filled by pressing "Use my location" while standing in the room. The page shows the location's accuracy and suggests a radius of 30 to 50 metres as a start.
  3. The administrator imports the student list: pasted `email,name` lines, a CSV file or an Excel (.xlsx) file. The email address is the student's login.
  4. The system confirms how many students were enrolled.
  5. The setup page shows the direct link to the course's student page with a Copy button; the lecturer sends it to the class.
- **Alternatives and failures:**
  - A row is malformed: the whole file is rejected and the row number is shown; nothing is imported.
  - A time, M, N, the window or the classroom point is out of range, or a point is given without a radius: it is rejected. A radius without a point is ignored.
  - The meeting link is longer than 500 characters: it is rejected.
  - The browser cannot give a location (no HTTPS, refused): the page says so and the administrator types the point or leaves it empty. Without a point, students answer by tap.
- **Result:** Sessions will open and close from the timetable with no further action.
- **SRS:** FR-1.1–FR-1.6

### UC2: Register a device
- **Actor:** Student
- **Goal:** Link their phone or computer to their student identity once, so later answers need no typing.
- **Precondition:** The student's email address is on at least one course's student list.
- **Main steps:**
  1. The student opens the home page (`/student`) or a course link and enters their email address (letter case does not matter).
  2. The system checks the address is enrolled and gives the browser a device token.
  3. The student sees their courses (UC15).
- **Alternatives and failures:**
  - The address is not on any course list: registration is refused with "This email address is not on a course list. Ask your lecturer."
  - The student already has a device: a new device is refused until the lecturer approves it. The attempt is not recorded.
  - The student logs in on a second browser: the first login ends.
- **Result:** The device is bound to the student; all later requests carry the token automatically.
- **SRS:** FR-2.1–FR-2.4, FR-2.6

### UC3: Run a session's hidden spot checks
- **Actor:** Scheduler
- **Goal:** Check, at moments nobody can predict, that each in-class student's page is open and answering.
- **Precondition:** A session of the course opens, from the timetable or from "Start now".
- **Main steps:**
  1. When the session opens, the system plans M spot checks at random times over the rest of the session, never overlapping. The planned times are never sent to students.
  2. At each planned time the Scheduler opens the check and tells the course's pages (SSE). The open check is also part of the state of each student who chose In class (UC14).
  3. In-class students answer it (UC4) while the window is open.
  4. At the end of the window the Scheduler closes the check.
  5. When the session ends, the system computes each enrolled student's status: the lecturer's override if any, else Online, Flagged, Absent, Present or Partial. Every planned check counts in the total, also the ones that never opened.
- **Alternatives and failures:**
  - The session is shorter than M windows: it gets fewer and, if needed, shorter checks, never overlapping, at least one.
  - The server was down while a check should have been open: the check is closed and still counts in the total.
  - The lecturer ends the session early: checks that never opened still count, so a student can end Partial.
  - The lecturer cancels the session: its checks are closed and no status is kept.
- **Result:** Each in-class student has answered some of the session's checks, and every enrolled student has a status.
- **SRS:** FR-3.1, FR-4.1–FR-4.4, FR-4.10, FR-5.1, FR-5.3, FR-5.4

### UC4: Answer a spot check
- **Actor:** Student
- **Goal:** Be counted as attending with no effort, or at most one tap.
- **Precondition:** The student is registered and enrolled, chose In class for the session (UC14), has the course page open, and a check of the open session is open.
- **Main steps:**
  1. The page learns that a check is open, from a live event or by re-reading its state when the phone wakes up, and shows a countdown.
  2. If the lecture has a classroom point, the page asks the browser for its location. It keeps the most accurate fix for up to about 12 seconds, stopping early once it is within 25 metres, and sends it with the answer. The student does nothing.
  3. The server computes the distance to the classroom point. Inside the radius it records the answer with the method "location" and the distance. It never stores the coordinates.
  4. The page shows that the check is answered and how many checks the student answered in this session.
- **Alternatives and failures:**
  - The lecture has no classroom point, the page is not on HTTPS, the student refuses the location, or the browser has no location or cannot find one: the page explains why and shows "I'm here", and the student taps it. The answer is recorded with the method "tap". The student can also press "Use my location" to try again.
  - The location is outside the radius: the server records nothing and returns the rounded distance and the radius. The page says about how far the student seems to be, the limit and the phone's accuracy, and shows "I'm here".
  - The location is unusable or the lecture has no point: the server refuses it, and the page shows "I'm here".
  - The student answers twice, or two answers arrive together: only one is recorded; the other is told "already answered", which the page treats as success.
  - The window has closed, the session is over, or the student is not enrolled: the answer is refused and the page says why.
  - The student has not chosen yet, or chose Online: the answer is refused (`choose_first`, `online_student`).
  - The phone sleeps through the whole window: the check is missed.
- **Result:** At most one recorded answer per student per check.
- **SRS:** FR-4.4–FR-4.9, FR-4.11, NFR-2, NFR-7

### UC5: Follow, export, and correct attendance
- **Actor:** Lecturer
- **Goal:** See who attended, in the room or online, take the data away, and fix mistakes.
- **Precondition:** At least one session exists.
- **Main steps:**
  1. During a session the lecturer opens the dashboard and sees, per student, Where (In class, Online or "not chosen") and checks answered out of the checks planned, by location and by tap. The table updates live.
  2. If a student chose wrongly, the lecturer presses "Reset choice" next to the student while the session is open. The student sees the two buttons again; earlier answers are kept.
  3. After the session closes, each student has a status: Present, Partial, Absent, Flagged or Online. The setup page shows each student's attendance percentage (Present or Online over counted lectures).
  4. To correct a status after the session closed, the lecturer picks any of the five statuses and types a reason. The reason is required.
  5. At any time the lecturer presses "Download Excel" and gets the full history of the course: one row per student, one column per counted lecture with the status in plain words, the totals per status and the attendance rate, plus an "Overrides" sheet. The lecturer can also export one session as CSV.
- **Alternatives and failures:**
  - The lecturer cancels a session (a holiday): it never counts and is left out of the Excel file and percentages.
  - The session is still open: there is no status to override yet, and the session is not yet in the Excel file.
  - No lecture has been counted yet: the Excel file has the header row only.
- **Result:** The lecturer has an up-to-date spreadsheet. Overridden cells carry a `*`, and the computed status stays visible next to any override in the table.
- **SRS:** FR-3.2, FR-4.14, FR-5.1–FR-5.3, FR-6.1–FR-6.4

### UC6: Send a comment
- **Actor:** Student
- **Goal:** Tell the lecturer a question, remark, or suggestion.
- **Precondition:** The student is registered and enrolled, on the course page.
- **Main steps:**
  1. The student types up to 500 characters in the comment box and sends it.
  2. The system stores it, linked to the open session if one exists.
  3. The student sees that it was sent.
- **Alternatives and failures:**
  - Empty or too long: rejected with a message.
  - No session is open: the comment is stored and reaches the lecturer's comment list. **[assumed]** This is what "offline" means here: the lecturer does not need to be online.
- **Result:** The lecturer can read the comment (UC7).
- **SRS:** FR-7.1–FR-7.3

### UC7: Read comments and pop one up for the class
- **Actor:** Lecturer
- **Goal:** React to what students say, and share a good question with everyone.
- **Main steps:**
  1. During a session, comments appear on the dashboard within 2 seconds, with the student's name and time.
  2. The lecturer picks a comment and presses "pop up".
  3. Every connected student page shows the comment text without the author's name.
  4. The lecturer dismisses it, or it disappears when the session closes.
- **Alternatives and failures:**
  - Between sessions the lecturer reads the stored list instead.
- **Result:** The class sees the chosen comment and the lecturer stays in control of the screen.
- **SRS:** FR-7.2, FR-7.4, FR-7.6, FR-7.7

### UC8: Run a poll or quiz
- **Actor:** Lecturer
- **Goal:** Ask the class a question about the current material and see the answers live.
- **Precondition:** A session is open.
- **Main steps:**
  1. The lecturer types a question and 2 to 6 options. Optionally the lecturer marks one option correct, which makes it a quiz.
  2. The poll opens at once on every connected student page.
  3. Live counts per option are shown to the lecturer, without voter names.
  4. The lecturer closes the poll. Students see the results; in a quiz each student also sees the correct answer and whether they were right.
- **Alternatives and failures:**
  - Fewer than 2 or more than 6 options: rejected.
  - The session ends first: the poll closes with it.
  - In a quiz the correct answer is never sent to students before it closes.
- **Result:** The lecturer knows how well the material landed. No scores are saved.
- **SRS:** FR-8.1–FR-8.8

### UC9: Vote or answer a quiz
- **Actor:** Student
- **Goal:** Answer the lecturer's question with one tap.
- **Precondition:** A poll is open and the student has the course page open.
- **Main steps:**
  1. The poll appears on the student page.
  2. The student taps one option and sees that the vote was recorded.
  3. When the poll closes, the student sees the results, and for a quiz whether they were right.
- **Alternatives and failures:**
  - A second vote is rejected.
  - The poll has closed: the vote is rejected.
  - The page was closed: the student misses the poll.
- **SRS:** FR-8.2, FR-8.3, FR-8.6, FR-8.7

### UC10: Upload a lecture recording and get a summary
- **Actors:** Lecturer, AI service
- **Goal:** Give students a written summary of a lecture without writing it by hand.
- **Precondition:** The lecturer has an MP4 file of a lecture.
- **Main steps:**
  1. The lecturer picks the session and uploads the MP4.
  2. The system stores the file and replies at once; the job shows "pending".
  3. In the background the system sends the video to the AI service.
  4. The AI service returns the summary text and the job shows "done".
  5. The summary appears for the lecturer and the course's students (UC11).
- **Alternatives and failures:**
  - Not an MP4, or over the size limit: rejected with a message.
  - The AI service fails or times out: the job shows "failed" with a clear message, the lecturer retries. Attendance, comments, and polls keep working.
  - The server restarts: the pending job runs afterwards.
- **Result:** A stored summary linked to the session.
- **SRS:** FR-9.1–FR-9.5, NFR-8, NFR-9

### UC11: Read a summary and download the recording
- **Actor:** Student
- **Goal:** Catch up on a previous lecture.
- **Precondition:** The student is enrolled and a summary exists.
- **Main steps:**
  1. The student opens the list of previous lectures on the course page.
  2. The student opens a lecture and reads its summary.
  3. The student presses the link on the page to download the MP4 recording.
- **Alternatives and failures:**
  - A student not enrolled in the course, or a visitor with the file path, is refused.
  - The summary is not ready or failed: the page says so; the recording link is shown when a recording exists.
- **Result:** The student has the summary and the recording. The recording is download only, with no player in the app. **[assumed]**
- **SRS:** FR-9.4, FR-9.7, FR-9.8, NFR-10

### UC12: Submit homework versions and read the AI opinion
- **Actors:** Student, AI service
- **Goal:** Find out what is wrong in their work before the deadline, improve it, and see the lecturer's grade.
- **Precondition:** The student is enrolled and an assignment exists. Uploading is the student's choice; nobody is required to.
- **Main steps:**
  1. On the course page the student sees the assignment's title, deadline and "N of 5 versions used", and downloads the questions PDF.
  2. The student uploads a PDF. The page tells them: "An AI compares your work with your classmates' work. Names are never shown or sent."
  3. In the background the system sends the questions PDF, the student's version and the comparison set (sample documents and other students' latest finished work, at most 8 files and 14 MB in total) to the AI service, without names or email addresses; the version shows "pending".
  4. The AI service returns two texts. The AI opinion, which says only what is wrong or missing and never gives the answers, appears on the student's page as soon as it is ready. The similarity note goes to the lecturer only.
  5. The student may upload an improved version, up to 5 counted versions, until the deadline. The page lists every own version with its time, status, PDF download and AI opinion.
  6. When the lecturer grades (UC16), the student sees "Graded: N/100", the comment, and, if a newer version exists, which version was graded.
- **Alternatives and failures:**
  - Not a PDF, or over 20 MB: rejected.
  - The deadline has passed, or 5 versions are used: the upload is refused and the form is replaced by the reason.
  - The AI service fails or times out: the version shows "The review failed. Try uploading again." It does not count toward the 5; the lecturer can also retry it.
  - The assignment was created before the redesign: it has no deadline and no version cap.
  - The student is the first to submit: their version is compared only with the sample documents.
- **Result:** The student has a private AI opinion per version and, later, a grade. The student never sees the similarity note, the sample documents or any other student's work or name.
- **SRS:** FR-10.2, FR-10.4–FR-10.6, FR-10.11, FR-10.12, FR-10.15–FR-10.17, NFR-9, NFR-11

### UC13: Create assignments and read students' work
- **Actors:** Lecturer, Administrator, AI service
- **Goal:** Publish homework with its questions and see each student's work with the AI's critique.
- **Main steps:**
  1. The lecturer or administrator creates an assignment for a course: a title, a questions PDF and a deadline. Optionally they upload sample documents (for example sample solutions).
  2. Later they can change the title, replace the questions file, or move the deadline (moving it forward reopens uploads).
  3. The Homework tab shows a table of students who uploaded: name, number of versions, latest status and grade.
  4. Opening a student shows every version with its PDF, the AI opinion, and the similarity note, which starts with "Compared with N works."
  5. The lecturer presses "Check again" on a version to run the check against today's comparison set, or retries a failed check.
- **Alternatives and failures:**
  - A field is missing, the questions file is not a PDF or is over 20 MB, or the deadline is not a valid date and time: the assignment is rejected.
  - The questions PDF and a student's version together exceed 14 MB: the check fails with a clear message; the lecturer can still open and read the work.
  - Replacing the questions file does not re-check existing versions; "Check again" does that per version.
  - No student can list, open, or download sample documents or other students' work.
- **Result:** The lecturer sees every student's work with the AI's critique and the similarity note, ready to grade (UC16).
- **SRS:** FR-10.1, FR-10.7–FR-10.9, FR-10.13, FR-10.14, FR-10.16, FR-10.18

### UC14: Choose In class or Online
- **Actor:** Student
- **Goal:** Tell the system where they attend today, and, when online, get the meeting link.
- **Precondition:** The student is registered and enrolled, and a session of the course is open.
- **Main steps:**
  1. On the course page the student sees two buttons above everything else: "I'm in class" and "I'm online".
  2. The student taps one. The system stores the choice with its time.
  3. In class: from now on the student gets the session's open spot checks (UC4) and sees how many they answered.
  4. Online: the student sees the course's meeting link or code (clickable when it is a link) on every visit during the session, and gets no spot checks. At the end the student's status is Online.
- **Alternatives and failures:**
  - The student tries to choose again: refused as "already chosen". Only the lecturer can reset the choice (UC5).
  - The session has closed: the choice is refused.
  - The course has no meeting link: the student sees "Your lecturer has not added a meeting link yet."
  - The student never chooses: they get no spot checks and end Absent.
- **Result:** One choice per student per session; online students are counted separately and trusted.
- **SRS:** FR-4.12–FR-4.14, FR-5.4, NFR-2

### UC15: Open my courses
- **Actor:** Student
- **Goal:** Reach the right course quickly when enrolled in several.
- **Precondition:** The student is registered.
- **Main steps:**
  1. The student opens `/student` and sees "My courses", one link per course, marked "open now" while a session is open.
  2. The student opens a course, or uses the direct link the lecturer sent (`/course/{id}`).
  3. The course page shows only that course: attendance, poll, comments, recordings, homework and the student's history, with a "My courses" link back.
- **Alternatives and failures:**
  - The student opens the page of a course they are not enrolled in: the page says "You are not enrolled in this course."
  - The student is not registered yet: the page asks for the email address first (UC2).
- **Result:** The student works in one course at a time.
- **SRS:** FR-1.6, FR-2.7, FR-2.8

### UC16: Grade a homework version
- **Actor:** Lecturer
- **Goal:** Give the student a grade and a comment for their work.
- **Precondition:** The student has at least one finished (checked) version of the assignment.
- **Main steps:**
  1. The lecturer opens the student in the Homework tab (UC13) and reads the work, the AI opinion and the similarity note.
  2. The lecturer types a grade from 0 to 100 and an optional comment (up to 1000 characters) and sends it.
  3. The grade is attached to the latest finished version. The student sees it at once (UC12).
  4. The lecturer can change the grade at any time.
- **Alternatives and failures:**
  - The grade is not a number, or is outside 0 to 100: rejected.
  - The student has no finished version (only pending or failed ones): the grade is refused.
  - The student uploads a newer version after grading: the grade stays on the graded version, and the student sees "for version N (your latest is version M)".
- **Result:** One grade per student per assignment. Grades are not exported to Excel or CSV.
- **SRS:** FR-10.15

---

## 4. Not use cases (scope notes)
- No student or lecturer account management beyond UC1 and UC2: the lecturer and administrator use one login from environment settings, with one lecturer role for all courses.
- No Zoom, Meet, or Classroom integration, and no verification of online presence: the Online choice is trusted.
- No proof that a student who taps "I'm here" is in the room: the tap is trusted.
- No push notification when the page is closed.
- No AI grades and no export of homework grades.
