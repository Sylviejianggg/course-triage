-- 001: courses, lectures, transcripts, Ed discussion, sync runs.
--
-- Conventions
--   * STRICT tables: SQLite is dynamically typed by default; STRICT makes it enforce column types.
--   * Timestamps are ISO 8601 UTC text ('2026-10-04T05:36:00Z'); SQLite has no datetime type.
--   * content_hash is a hex SHA-256 of the source content. UNIQUE on it is what makes imports
--     idempotent: importing the same file twice inserts nothing the second time.

CREATE TABLE course (
    id      INTEGER PRIMARY KEY,
    code    TEXT NOT NULL CHECK (code <> ''),
    term    TEXT NOT NULL CHECK (term <> ''),
    title   TEXT NOT NULL DEFAULT '',
    UNIQUE (code, term)
) STRICT;

CREATE TABLE lecture (
    id         INTEGER PRIMARY KEY,
    course_id  INTEGER NOT NULL REFERENCES course (id) ON DELETE CASCADE,
    week       INTEGER NOT NULL CHECK (week BETWEEN 0 AND 20),
    seq        INTEGER NOT NULL CHECK (seq >= 1),          -- 1st, 2nd... lecture of that week
    title      TEXT NOT NULL DEFAULT '',
    starts_at  TEXT,
    UNIQUE (course_id, week, seq)
) STRICT;

-- One lecture can have several transcripts (e.g. a corrected re-export); the newest wins.
CREATE TABLE transcript (
    id            INTEGER PRIMARY KEY,
    lecture_id    INTEGER NOT NULL REFERENCES lecture (id) ON DELETE CASCADE,
    source        TEXT NOT NULL CHECK (source <> ''),      -- transcript source plugin name
    format        TEXT NOT NULL CHECK (format IN ('vtt', 'json')),
    content_hash  TEXT NOT NULL UNIQUE CHECK (length(content_hash) = 64),
    imported_at   TEXT NOT NULL
) STRICT;

CREATE TABLE segment (
    transcript_id  INTEGER NOT NULL REFERENCES transcript (id) ON DELETE CASCADE,
    idx            INTEGER NOT NULL CHECK (idx >= 0),
    start_ms       INTEGER NOT NULL CHECK (start_ms >= 0),
    end_ms         INTEGER NOT NULL,
    text           TEXT NOT NULL,
    confidence     REAL CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
    PRIMARY KEY (transcript_id, idx),
    CHECK (start_ms < end_ms)
) STRICT;

CREATE TABLE ed_thread (
    id            INTEGER PRIMARY KEY,
    course_id     INTEGER NOT NULL REFERENCES course (id) ON DELETE CASCADE,
    ed_id         INTEGER NOT NULL,
    kind          TEXT NOT NULL CHECK (kind IN ('announcement', 'question', 'post')),
    category      TEXT NOT NULL DEFAULT '',
    title         TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    content_hash  TEXT NOT NULL CHECK (length(content_hash) = 64),  -- changes when edited
    synced_at     TEXT NOT NULL,
    UNIQUE (course_id, ed_id)
) STRICT;

-- Thread body, answers and comments. Authors are stored ONLY as anonymous tags (ADR 0007):
-- the CHECK below makes it impossible to store anything else in this column.
CREATE TABLE ed_post (
    id          INTEGER PRIMARY KEY,
    thread_id   INTEGER NOT NULL REFERENCES ed_thread (id) ON DELETE CASCADE,
    ed_id       INTEGER NOT NULL,
    parent_id   INTEGER REFERENCES ed_post (id) ON DELETE CASCADE,
    kind        TEXT NOT NULL CHECK (kind IN ('body', 'answer', 'comment')),
    author      TEXT NOT NULL CHECK (
                    author = 'staff'
                    OR author GLOB 'student-[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]'
                ),
    body        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    UNIQUE (thread_id, ed_id),
    CHECK (kind = 'comment' OR parent_id IS NULL)          -- only comments hang off another post
) STRICT;

CREATE TABLE run (
    id           INTEGER PRIMARY KEY,
    command      TEXT NOT NULL,
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    status       TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'failed', 'login_expired')),
    error        TEXT,
    -- a run is finished exactly when it is no longer 'running'
    CHECK ((status = 'running') = (finished_at IS NULL))
) STRICT;
