-- 011: why each lecture's step last failed (ADR 0029 decision 2).
--
-- For the user only: `status` shows it. It never decides whether a request is sent again;
-- the `.failed` marker beside the cassette does that (ADR 0025 decision 3). One row per
-- transcript and step, the latest failure: written in its own transaction when the step fails
-- on that lecture, deleted by the step's own write when it succeeds. error is the program's
-- own message, never a model reply or transcript text. This migration only adds a table.

CREATE TABLE lecture_failure (
    transcript_id  INTEGER NOT NULL REFERENCES transcript (id) ON DELETE CASCADE,
    step           TEXT NOT NULL CHECK (step IN ('segment', 'map', 'notes')),
    run_id         INTEGER REFERENCES run (id) ON DELETE SET NULL,  -- the run it failed in
    error          TEXT NOT NULL CHECK (error <> ''),
    failed_at      TEXT NOT NULL,
    PRIMARY KEY (transcript_id, step)
) STRICT;
