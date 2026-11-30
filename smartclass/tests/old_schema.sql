PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS student (
    id INTEGER PRIMARY KEY,
    student_number TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    device_token TEXT UNIQUE,
    login_id TEXT,
    registered_at TEXT
);

CREATE TABLE IF NOT EXISTS course (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    late_after_minutes INTEGER NOT NULL DEFAULT 10,
    online_url TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS timetable_slot (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES course(id),
    weekday INTEGER NOT NULL,            -- 0 = Monday
    start_time TEXT NOT NULL,            -- HH:MM
    end_time TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS enrollment (
    course_id INTEGER NOT NULL REFERENCES course(id),
    student_id INTEGER NOT NULL REFERENCES student(id),
    PRIMARY KEY (course_id, student_id)
);

CREATE TABLE IF NOT EXISTS session (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES course(id),
    slot_id INTEGER REFERENCES timetable_slot(id),
    day TEXT NOT NULL,                   -- YYYY-MM-DD
    start TEXT NOT NULL,                 -- YYYY-MM-DDTHH:MM:SS (local)
    "end" TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'  -- open | closed | cancelled
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_session_slot_day ON session(slot_id, day) WHERE slot_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS check_in (
    session_id INTEGER NOT NULL REFERENCES session(id),
    student_id INTEGER NOT NULL REFERENCES student(id),
    mode TEXT NOT NULL,                  -- in_class | online
    chosen_at TEXT NOT NULL,
    late INTEGER NOT NULL,
    PRIMARY KEY (session_id, student_id)
);

CREATE TABLE IF NOT EXISTS sound_check (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES session(id),
    started_at TEXT NOT NULL,
    closes_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'collecting', -- collecting | scoring (transient, while closing) | closed | void
    lecturer_audio TEXT
);

CREATE TABLE IF NOT EXISTS sound_result (
    sound_check_id INTEGER NOT NULL REFERENCES sound_check(id),
    student_id INTEGER NOT NULL REFERENCES student(id),
    audio_path TEXT,
    score REAL,
    matched INTEGER,
    PRIMARY KEY (sound_check_id, student_id)
);

CREATE TABLE IF NOT EXISTS attendance_record (
    session_id INTEGER NOT NULL REFERENCES session(id),
    student_id INTEGER NOT NULL REFERENCES student(id),
    status TEXT NOT NULL,                -- In class | In class (late) | Online | Online (late) | Missing | Absent
    override_status TEXT,
    override_note TEXT,
    PRIMARY KEY (session_id, student_id)
);

CREATE TABLE IF NOT EXISTS comment (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES course(id),
    session_id INTEGER REFERENCES session(id),
    student_id INTEGER NOT NULL REFERENCES student(id),
    text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    popped_up INTEGER NOT NULL DEFAULT 0 -- 0 never | 1 showing | 2 dismissed
);

CREATE TABLE IF NOT EXISTS poll (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES session(id),
    question TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open', -- open | closed
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS poll_option (
    id INTEGER PRIMARY KEY,
    poll_id INTEGER NOT NULL REFERENCES poll(id),
    text TEXT NOT NULL,
    is_correct INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS poll_vote (
    poll_id INTEGER NOT NULL REFERENCES poll(id),
    student_id INTEGER NOT NULL REFERENCES student(id),
    option_id INTEGER NOT NULL REFERENCES poll_option(id),
    UNIQUE (poll_id, student_id)
);

CREATE TABLE IF NOT EXISTS lecture_summary (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL UNIQUE REFERENCES session(id),
    video_path TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending', -- pending | running | done | failed
    summary_text TEXT,
    error TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS homework_assignment (
    id INTEGER PRIMARY KEY,
    course_id INTEGER NOT NULL REFERENCES course(id),
    title TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS homework_submission (
    id INTEGER PRIMARY KEY,
    assignment_id INTEGER NOT NULL REFERENCES homework_assignment(id),
    student_id INTEGER NOT NULL REFERENCES student(id),
    pdf_path TEXT NOT NULL,
    add_to_dataset INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending', -- pending | running | done | failed
    review_text TEXT,
    error TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dataset_document (
    id INTEGER PRIMARY KEY,
    assignment_id INTEGER NOT NULL REFERENCES homework_assignment(id),
    neutral_id TEXT NOT NULL,
    pdf_path TEXT NOT NULL,
    source TEXT NOT NULL,                -- sample | student
    UNIQUE (assignment_id, neutral_id)
);
