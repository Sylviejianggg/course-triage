-- 005: lecture maps: a row per §, and 📌 key points (design §6; ADR 0004, 0011, 0016).
--
-- problems is a JSON list of what the program could not verify (evidence not on the cited
-- line, a page that does not exist...). Empty means every reference checked out. Such rows are
-- kept, shown with ⚠️ and counted by the evaluation, not rejected.

CREATE TABLE lecture_map (
    transcript_id  INTEGER PRIMARY KEY REFERENCES transcript (id) ON DELETE CASCADE,
    model          TEXT NOT NULL CHECK (model <> ''),       -- the model that served the map
    created_at     TEXT NOT NULL
) STRICT;

CREATE TABLE map_row (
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
    FOREIGN KEY (transcript_id, section) REFERENCES section (transcript_id, n) ON DELETE CASCADE,
    CHECK (basis_source IS NULL
           OR basis IN ('assessment_info', 'past_exam', 'practice_lab', 'ed_staff')),
    CHECK (where_kind = 'slides' OR (where_material IS NULL AND where_pages = '[]'))
) STRICT;

CREATE TABLE key_point (
    transcript_id  INTEGER NOT NULL REFERENCES lecture_map (transcript_id) ON DELETE CASCADE,
    idx            INTEGER NOT NULL CHECK (idx >= 0),
    kind           TEXT NOT NULL CHECK (kind IN ('formula', 'mistake', 'forget')),
    text           TEXT NOT NULL CHECK (text <> ''),
    section        INTEGER,                -- may name a § that does not exist: see problems
    material       TEXT,
    page           INTEGER CHECK (page >= 1),
    problems       TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(problems)),
    PRIMARY KEY (transcript_id, idx)
) STRICT;

-- Red line (design §9), as for section titles in 003: the row of a graded § is only ever the
-- fixed one the program writes, and no key point may come from a graded §.
CREATE TRIGGER map_row_graded BEFORE INSERT ON map_row
WHEN (SELECT kind FROM section WHERE transcript_id = NEW.transcript_id AND n = NEW.section)
     = 'graded'
 AND (NEW.summary <> 'Graded task walkthrough' OR NEW.evidence_quote IS NOT NULL
      OR NEW.where_kind <> 'transcript')
BEGIN
    SELECT RAISE(ABORT, 'a graded section only gets the fixed map row');
END;

CREATE TRIGGER key_point_graded BEFORE INSERT ON key_point
WHEN (SELECT kind FROM section WHERE transcript_id = NEW.transcript_id AND n = NEW.section)
     = 'graded'
BEGIN
    SELECT RAISE(ABORT, 'no key point may come from a graded section');
END;
