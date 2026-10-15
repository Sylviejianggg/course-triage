-- 007: labels the user writes on the rendered maps, for layer-2 evaluation (ADR 0005, M4).
--
-- correction: while studying, the user changed the level of a § (the level they set).
-- examined:   after an assessment, the user marked a § as examined (its name, if given).
-- A label points at a § (stable across renders, ADR 0011), never at question content.
-- The map file is the source of truth: `labels` replaces a lecture's labels with what the
-- file shows, so removing a mark removes the label.

CREATE TABLE label (
    transcript_id  INTEGER NOT NULL,
    section        INTEGER NOT NULL,
    kind           TEXT NOT NULL CHECK (kind IN ('correction', 'examined')),
    level          TEXT CHECK (level IN ('red', 'yellow', 'white')),
    assessment     TEXT NOT NULL DEFAULT '',
    recorded_at    TEXT NOT NULL,
    PRIMARY KEY (transcript_id, section, kind),
    FOREIGN KEY (transcript_id, section) REFERENCES section (transcript_id, n) ON DELETE CASCADE,
    CHECK ((kind = 'correction') = (level IS NOT NULL)),
    CHECK (kind = 'examined' OR assessment = '')
) STRICT;

-- A graded § is always red and shows only its time (design §9): there is nothing to correct,
-- and marking assessed work as examined would only count the assessment itself.
CREATE TRIGGER label_graded BEFORE INSERT ON label
WHEN (SELECT kind FROM section WHERE transcript_id = NEW.transcript_id AND n = NEW.section)
     = 'graded'
BEGIN
    SELECT RAISE(ABORT, 'no label on a graded section');
END;
