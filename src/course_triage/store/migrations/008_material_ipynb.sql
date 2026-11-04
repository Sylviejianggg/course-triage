-- 008: materials can be Jupyter notebooks, one page per cell (ADR 0016 revision).
--
-- SQLite cannot change a CHECK constraint in place, so material is rebuilt. Both tables are
-- copied before either old one is dropped: with foreign keys on, dropping material while
-- material_page still points at it would delete every page. Renaming the new parent also
-- renames the reference in the new material_page.

CREATE TABLE material_new (
    id            INTEGER PRIMARY KEY,
    course_id     INTEGER NOT NULL REFERENCES course (id) ON DELETE CASCADE,
    kind          TEXT NOT NULL CHECK (kind IN ('slides', 'outline', 'past_exam', 'practice')),
    name          TEXT NOT NULL CHECK (name <> ''),
    week          INTEGER CHECK (week BETWEEN 0 AND 20),
    seq           INTEGER CHECK (seq >= 1),
    format        TEXT NOT NULL CHECK (format IN ('pdf', 'md', 'ipynb')),
    content_hash  TEXT NOT NULL CHECK (length(content_hash) = 64),
    imported_at   TEXT NOT NULL,
    UNIQUE (course_id, kind, name, content_hash),
    CHECK ((kind = 'slides') = (week IS NOT NULL)),
    CHECK (seq IS NULL OR week IS NOT NULL)
) STRICT;

INSERT INTO material_new SELECT * FROM material;

CREATE TABLE material_page_new (
    material_id  INTEGER NOT NULL REFERENCES material_new (id) ON DELETE CASCADE,
    page         INTEGER NOT NULL CHECK (page >= 1),
    text         TEXT NOT NULL,
    PRIMARY KEY (material_id, page)
) STRICT;

INSERT INTO material_page_new SELECT * FROM material_page;

DROP TABLE material_page;
DROP TABLE material;
ALTER TABLE material_new RENAME TO material;
ALTER TABLE material_page_new RENAME TO material_page;
