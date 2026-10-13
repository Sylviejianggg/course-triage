-- 003: § sections of a transcript (design §6; ADR 0011, 0015).
--
-- A section is one topic of a lecture, numbered §1, §2, ... in lecture order. The sections of
-- a transcript cover it end to end with no overlap; the code checks that before writing.
--
-- Times are stored, not line numbers: lines are rebuilt from the cleaned text and can move when
-- the ASR rules change, cue times never do.

CREATE TABLE section (
    transcript_id  INTEGER NOT NULL REFERENCES transcript (id) ON DELETE CASCADE,
    n              INTEGER NOT NULL CHECK (n >= 1),
    start_ms       INTEGER NOT NULL CHECK (start_ms >= 0),
    end_ms         INTEGER NOT NULL,
    kind           TEXT NOT NULL CHECK (kind IN ('content', 'logistics', 'chatter', 'graded')),
    title          TEXT NOT NULL CHECK (title <> ''),
    PRIMARY KEY (transcript_id, n),
    CHECK (start_ms < end_ms),
    -- Red line (design §9): a walkthrough of assessed work never gets a descriptive title,
    -- which could carry a hint. The pipeline sets this title; the database insists on it.
    CHECK (kind <> 'graded' OR title = 'Graded task walkthrough')
) STRICT;
