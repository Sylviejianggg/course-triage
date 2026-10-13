-- 006: lecture notes: logistics said in the lecture, and knowledge points (ADR 0015).
--
-- A point's level is not stored: it is the highest map level among the § it covers, worked
-- out when read, so notes and map always agree. problems, as in 005, lists what the program
-- could not verify.

CREATE TABLE lecture_notes (
    transcript_id  INTEGER PRIMARY KEY REFERENCES lecture_map (transcript_id) ON DELETE CASCADE,
    model          TEXT NOT NULL CHECK (model <> ''),
    created_at     TEXT NOT NULL
) STRICT;

CREATE TABLE notes_logistics (
    transcript_id  INTEGER NOT NULL REFERENCES lecture_notes (transcript_id) ON DELETE CASCADE,
    idx            INTEGER NOT NULL CHECK (idx >= 0),
    text           TEXT NOT NULL CHECK (text <> ''),
    section        INTEGER NOT NULL,
    problems       TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(problems)),
    PRIMARY KEY (transcript_id, idx)
) STRICT;

CREATE TABLE knowledge_point (
    transcript_id   INTEGER NOT NULL REFERENCES lecture_notes (transcript_id) ON DELETE CASCADE,
    idx             INTEGER NOT NULL CHECK (idx >= 0),
    topic           TEXT NOT NULL CHECK (topic <> ''),
    title           TEXT NOT NULL CHECK (title <> ''),
    first_section   INTEGER NOT NULL CHECK (first_section >= 1),
    last_section    INTEGER NOT NULL,
    slides          TEXT,
    pages           TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(pages)),
    body            TEXT NOT NULL CHECK (body <> ''),
    evidence_quote  TEXT NOT NULL,
    evidence_ms     INTEGER CHECK (evidence_ms >= 0),
    related         TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(related)),
    problems        TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(problems)),
    PRIMARY KEY (transcript_id, idx),
    CHECK (first_section <= last_section),
    CHECK (slides IS NOT NULL OR pages = '[]')
) STRICT;

-- Red line (design §9), as in 003 and 005: nothing in the notes comes from a graded § alone.
CREATE TRIGGER notes_logistics_graded BEFORE INSERT ON notes_logistics
WHEN (SELECT kind FROM section WHERE transcript_id = NEW.transcript_id AND n = NEW.section)
     = 'graded'
BEGIN
    SELECT RAISE(ABORT, 'no logistics may come from a graded section');
END;

CREATE TRIGGER knowledge_point_graded BEFORE INSERT ON knowledge_point
WHEN NOT EXISTS (
    SELECT 1 FROM section
    WHERE transcript_id = NEW.transcript_id
      AND n BETWEEN NEW.first_section AND NEW.last_section
      AND kind <> 'graded'
)
AND EXISTS (
    SELECT 1 FROM section
    WHERE transcript_id = NEW.transcript_id AND n BETWEEN NEW.first_section AND NEW.last_section
)
BEGIN
    SELECT RAISE(ABORT, 'no knowledge point may come from graded sections only');
END;
