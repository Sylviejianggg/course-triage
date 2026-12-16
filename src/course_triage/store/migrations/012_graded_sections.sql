-- 012: a graded § is written as the lecturer taught it, marked as graded, always red (ADR 0030).
--
-- The section title is no longer fixed, and SQLite cannot drop a CHECK in place, so section is
-- rebuilt, as material was in 008. map_row and label point at section, so they are rebuilt with
-- it: all three are copied before any old one is dropped, children first, because with foreign
-- keys on, dropping section while a table still points at it would delete that table's rows.
-- Renaming the new section also renames the references in the new map_row and label.
--
-- What the database still insists on for a graded §: its map row is red, with assessment info
-- as the basis and no source (the program sets both, ADR 0030 decision 3), and it takes no
-- label (always red: nothing to correct). The triggers that kept everything else out go.
-- Rows written under the old rule (the fixed graded row) meet the new trigger as they are.

DROP TRIGGER key_point_graded;
DROP TRIGGER notes_logistics_graded;
DROP TRIGGER knowledge_point_graded;

CREATE TABLE section_new (
    transcript_id  INTEGER NOT NULL REFERENCES transcript (id) ON DELETE CASCADE,
    n              INTEGER NOT NULL CHECK (n >= 1),
    start_ms       INTEGER NOT NULL CHECK (start_ms >= 0),
    end_ms         INTEGER NOT NULL,
    kind           TEXT NOT NULL CHECK (kind IN ('content', 'logistics', 'chatter', 'graded')),
    title          TEXT NOT NULL CHECK (title <> ''),
    PRIMARY KEY (transcript_id, n),
    CHECK (start_ms < end_ms)
) STRICT;

INSERT INTO section_new SELECT * FROM section;

CREATE TABLE map_row_new (
    transcript_id   INTEGER NOT NULL REFERENCES lecture_map (transcript_id) ON DELETE CASCADE,
    section         INTEGER NOT NULL,
    level           TEXT NOT NULL CHECK (level IN ('red', 'yellow', 'white')),
    basis           TEXT NOT NULL CHECK (basis IN ('lecturer_quote', 'assessment_info',
                        'past_exam', 'practice_lab', 'ed_staff', 'inferred')),
    basis_source    TEXT,
    summary         TEXT NOT NULL CHECK (summary <> ''),
    where_kind      TEXT NOT NULL CHECK (where_kind IN ('slides', 'this_row', 'transcript', 'none')),
    where_material  TEXT,
    where_pages     TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(where_pages)),
    evidence_quote  TEXT,
    evidence_ms     INTEGER CHECK (evidence_ms >= 0),
    problems        TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(problems)),
    PRIMARY KEY (transcript_id, section),
    FOREIGN KEY (transcript_id, section) REFERENCES section_new (transcript_id, n) ON DELETE CASCADE,
    CHECK (basis_source IS NULL
           OR basis IN ('assessment_info', 'past_exam', 'practice_lab', 'ed_staff')),
    CHECK (where_kind = 'slides' OR (where_material IS NULL AND where_pages = '[]'))
) STRICT;

INSERT INTO map_row_new SELECT * FROM map_row;

CREATE TABLE label_new (
    transcript_id  INTEGER NOT NULL,
    section        INTEGER NOT NULL,
    kind           TEXT NOT NULL CHECK (kind IN ('correction', 'examined')),
    level          TEXT CHECK (level IN ('red', 'yellow', 'white')),
    assessment     TEXT NOT NULL DEFAULT '',
    recorded_at    TEXT NOT NULL,
    PRIMARY KEY (transcript_id, section, kind),
    FOREIGN KEY (transcript_id, section) REFERENCES section_new (transcript_id, n) ON DELETE CASCADE,
    CHECK ((kind = 'correction') = (level IS NOT NULL)),
    CHECK (kind = 'examined' OR assessment = '')
) STRICT;

INSERT INTO label_new SELECT * FROM label;

DROP TABLE label;    -- and its trigger label_graded, made again below
DROP TABLE map_row;  -- and its trigger map_row_graded, replaced below
DROP TABLE section;
ALTER TABLE section_new RENAME TO section;
ALTER TABLE map_row_new RENAME TO map_row;
ALTER TABLE label_new RENAME TO label;

CREATE TRIGGER map_row_graded BEFORE INSERT ON map_row
WHEN (SELECT kind FROM section WHERE transcript_id = NEW.transcript_id AND n = NEW.section)
     = 'graded'
 AND (NEW.level <> 'red' OR NEW.basis <> 'assessment_info' OR NEW.basis_source IS NOT NULL)
BEGIN
    SELECT RAISE(ABORT, 'a graded section is always red, with assessment info as the basis');
END;

CREATE TRIGGER label_graded BEFORE INSERT ON label
WHEN (SELECT kind FROM section WHERE transcript_id = NEW.transcript_id AND n = NEW.section)
     = 'graded'
BEGIN
    SELECT RAISE(ABORT, 'no label on a graded section');
END;
