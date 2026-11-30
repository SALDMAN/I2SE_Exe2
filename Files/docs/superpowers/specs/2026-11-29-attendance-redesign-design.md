# Attendance Redesign: Design

Date: 2026-11-29. Replaces the attendance part of `SRS_Attendance.md` (v2.1) and `smartclass/app/attendance.py`. Comments, polls, summaries and homework are unchanged.

## Why

The current system uses hidden spot checks answered by a tap or by browser location. Online students cheat it easily: they can leave the page open without watching the lecture, and they can fake their location. The lecturer also cannot tell, at a glance, who is in the room and who is online. The team wants a simpler system that separates in-class from online students, makes in-class presence hard to fake, and costs the lecturer one button press.

## Goals

1. Each student declares "I'm in class" or "I'm online" for each session.
2. In-class presence is verified by a sound check that the lecturer starts with one button.
3. Online attendance is recorded as statistics. The lecturer decides what to do with them.
4. Late arrival is recorded per option.
5. The lecturer can override any status, with a reason.
6. The lecturer gets a document with every student and their attendance counts, at the press of a button.

## Non-goals

- Verifying online students. They are trusted and reported as statistics.
- Stopping a student who replays a recording into a phone microphone. Accepted for a classroom demo.
- Native phone apps. Students use the existing web page.
- Zoom, Meet or Teams integration. Online students watch in an outside app.

## Anti-goals

- A student wrongly marked Missing with no way to fix it. The lecturer override must stay one step.
- Keeping raw audio after the comparison. Files must be deleted when the check closes, even if a comparison fails.

## Session flow

1. A session opens from the timetable, or the lecturer presses "Start now" (existing behaviour, kept).
2. Each enrolled student sees two buttons: **I'm in class** and **I'm online**.
   - In class: the student is marked In class.
   - Online: the student is marked Online and sees the course's lecture URL or code.
3. A choice made more than `late_after_minutes` after the session start (default 10, set per course) is marked late. Late In class and late Online are separate statuses.
4. A student can choose once. Changing the choice is a lecturer override.
5. The lecturer may press **Sound check** at any time while the session is open, as often as wanted. Each press is one sound check.
6. When the session closes, statuses are computed.

## Sound check

- Pressing the button creates a sound check and tells every connected page (existing server-sent events) to start recording.
- The lecturer's page and every in-class student's page record the microphone for 10 seconds.
- Each page sends its raw recording to the server as a small mono WAV file (8 kHz, 16-bit, about 160 KB for 10 seconds). The page makes the WAV itself with the Web Audio API, so the server needs no audio decoder or extra package. Sending raw audio is the team's decision.
- The server reads the WAV with the standard library and turns it into a loudness envelope (about 20 values per second).
- Audio is stored only until the comparison is done. When a sound check closes and every score is saved, the server deletes all audio files of that check, including the lecturer's. Only the score and the result stay. (My call on when "end of usage" is.)
- The server compares each student's envelope with the lecturer's, allowing a small time shift of up to 1.5 seconds, and stores a similarity score and a result: match or no match.
- Only students who chose "I'm in class" take part. Online students' pages ignore the event.
- A student whose page sends nothing (phone asleep, microphone refused) gets no match.
- After the check closes the student sees their result: matched or not matched, with the text "If you are in class, tell your lecturer."
- The browser needs HTTPS for the microphone, which the existing Cloudflare tunnel provides. `localhost` also works.

## Statuses

| Status | Meaning |
|---|---|
| In class | Chose in class on time and was not found missing. |
| In class (late) | Same, chose after the late limit. |
| Online | Chose online on time. |
| Online (late) | Chose online after the late limit. |
| Missing | Chose in class, at least one sound check ran, and none matched. |
| Absent | Made no choice. |

- An in-class student is In class if no sound check ran, or at least one matched. (My call.)
- The lecturer can set any of the six statuses on any student, with a required reason. Override stores the reason, and exports mark overridden rows.

## Report

- One button per course downloads a CSV (written as `utf-8-sig`, as today). One row per student with: student number, name, sessions held, In class, In class (late), Online, Online (late), Missing, Absent, and an attendance rate. (My call on the exact columns.)
- A second button per session downloads one row per student with status and override reason.
- Statistics for online students are shown on the lecturer's screen and in the CSV, with no automatic penalty.

## Constraints

- Same stack as today. No new packages. The comparison is plain Python.
- Time comes from `Clock` only, so tests can freeze it.
- A student's own history page shows their statuses.

## What is removed

- Hidden spot checks, the "N of M" rule, `spot_check` and `response` tables.
- Browser location answers and the `LocationChecker`, and the lecture room coordinates and radius.
- The Flagged status. The device registration and "one device per student" rule stay, because they identify students and are not part of this redesign.

## Left to the builder

- The envelope function and similarity measure (suggested: normalised correlation of the two envelopes, sliding by up to 1.5 seconds). The match threshold must be a named setting, because it needs tuning in a real classroom.
- Database migration for the existing file. A fresh database is acceptable for the demo because the old attendance data is test data.
- Page layout for the two buttons, the sound check button and the result message.

## Calls I made, for checking

1. Raw audio is uploaded (team decision) as a small WAV made in the browser, and deleted when the sound check closes (my call on timing). Limit each upload to 300 KB and one upload per student per check.
2. Late limit is counted from the session start and is 10 minutes by default.
3. A choice is final for the student.
4. An in-class student is not Missing if no sound check ran.
5. One matched check is enough to avoid Missing.
6. The match threshold is unproven and must be tuned. A short spike with real phones is the first build task.
7. The lecture URL or code is one field per course.
