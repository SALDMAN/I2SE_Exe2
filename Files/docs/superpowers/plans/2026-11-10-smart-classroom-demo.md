# Smart Classroom Demo Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (native, one session). Steps use checkboxes.

**Goal:** A working web app where all five features run live: attendance (location auto-answer and tap), comments, polls and quizzes, AI lecture summary from an MP4, and AI homework review.

**Architecture:** One FastAPI process. Plain-SQL services over one SQLite file. A one-second scheduler reads all state from the database. An `AiClient` interface has a fake and a Gemini implementation. Pages are Jinja2 shells with vanilla JavaScript that talks to a JSON API and listens to SSE.

**Tech Stack:** Python 3.12+, fastapi, uvicorn, jinja2, sse-starlette, python-multipart, httpx, pytest (versions pinned in `requirements.txt`).

**Spec:** `SRS_Attendance.md` (v2.1), `Design_Attendance.md`, `Components_Attendance.md`, `TechStack_Attendance.md`, `TestingStrategy_Attendance.md`.

## Global Constraints

- Seven packages only. No ORM, no JS framework, no build step.
- Defaults: M = 4, N = 3, window = 60 s. No default radius (FR-1.4).
- Spot-check times are never sent before the check opens (NFR-6). A quiz's `is_correct` is never sent before close (FR-8.7).
- Raw coordinates are never stored; only `method` and `distance_m` (NFR-7).
- Uploads: PDF max 10 MB, MP4 max 500 MB, type checked by content (NFR-9). Files live in `data/uploads/`, downloaded only through checked endpoints (NFR-10).
- Dataset documents have no student-facing download. The AI gets neutral ids `doc-N` (FR-10.9, FR-10.10).
- AI job timeout: 10 min summary, 2 min review (NFR-8). The Gemini key comes from `GEMINI_API_KEY`; the model name is a setting (`GEMINI_MODEL`, default `gemini-3.5-flash-lite`).
- Time comes from `Clock` only; the random source is injected.

## Deviations from the design files (decided here)

1. Repositories are folded into the services: each service runs plain SQL through one small `Database` class. Fewer files; same rules.
2. Entities are `sqlite3.Row` objects, not dataclasses (the schema file is the entity list).
3. A "Start now" button on a timetable slot creates a session immediately, so the demo does not wait for a real timetable hour. Timetable-driven opening stays the normal path.

## Review Focus

1. Two taps or a tap plus a location answer arriving together: one is recorded, the other says `already_answered`.
2. A phone that sleeps and wakes: the page re-fetches `/api/state`, so an open spot check or poll is not lost.
3. A session shorter than M windows: fewer, shorter checks, never overlapping, at least one.
4. Student with no location point on the lecture, or bad coordinates (NaN, out of range): falls back to tap, never crashes.
5. A review text that contains a student name or number: redacted before it is saved.

## File structure (under `smartclass/`)

| File | Responsibility |
|------|----------------|
| `requirements.txt`, `run.py`, `README.md` | Pinned packages, start script, how to run |
| `app/schema.sql`, `app/db.py` | Tables and the locked `Database` helper |
| `app/clock.py`, `app/events.py`, `app/location.py` | Clock and FakeClock, EventHub, haversine |
| `app/files.py`, `app/csvio.py` | Safe saving of uploads, CSV import and export |
| `app/courses.py`, `app/attendance.py` | Courses, students, devices; spot checks, answers, statuses |
| `app/polls.py`, `app/comments.py` | Polls and quizzes; comments and pop-up |
| `app/ai.py`, `app/summaries.py`, `app/homework.py`, `app/jobs.py` | AiClient (fake and Gemini), summary and homework services, job runner |
| `app/scheduler.py`, `app/main.py`, `app/auth.py`, `app/routes_*.py` | One-second loop, app factory, login, routes |
| `app/templates/`, `app/static/` | Register, student, lecturer pages |
| `tests/` | One file per service plus API flow and load test |

## Tasks

- [ ] **T1 Foundation:** venv, schema, `Database`, `Clock`, `EventHub`, `LocationChecker`. Tests: schema `UNIQUE` rules, haversine known distance, FakeClock.
- [ ] **T2 Courses and devices:** create course/slot, CSV import (all-or-nothing), register device, re-login, new-device block and approval. Tests per rule.
- [ ] **T3 Attendance:** open sessions, hidden check times (non-overlapping), tap and location answers, close, statuses, override, cancel, flagged. Tests with FakeClock and a fixed random source; boundaries N-1, N, N+1.
- [ ] **T4 Polls and comments:** quiz secrecy, one vote, close, comment storage, pop-up and dismiss. Tests.
- [ ] **T5 Files, AI, summaries, homework:** upload validation, FakeAiClient, Gemini client, job runner, redaction, dataset rules. Tests with FakeAiClient and a temp folder.
- [ ] **T6 Scheduler, auth, routes, SSE:** wire everything; API flow tests through `TestClient`.
- [ ] **T7 Pages:** register, student and lecturer pages; manual check in a browser.
- [ ] **T8 Verify:** full `pytest`, load test of 200 responses, run the app, run a real Gemini homework review once.

## Self-review

Every SRS "Must" feature in the five features maps to T3 to T7. No task depends on a name not defined earlier: service names follow `Design_Attendance.md` section 1.2.
