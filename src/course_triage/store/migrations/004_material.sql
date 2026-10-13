-- 004: course materials from the inbox: slides and course documents (ADR 0016).
--
-- Slides belong to a week (week set, seq NULL) or to one lecture (both set); documents
-- (outline, past exams, practice and lab tasks) belong to the whole course.
-- name is the file name without its extension. Editing a file imports a new version under the
-- same name; queries use the newest version of each name.

CREATE TABLE material (
    id            INTEGER PRIMARY KEY,
    course_id     INTEGER NOT NULL REFERENCES course (id) ON DELETE CASCADE,
    kind          TEXT NOT NULL CHECK (kind IN ('slides', 'outline', 'past_exam', 'practice')),
    name          TEXT NOT NULL CHECK (name <> ''),
    week          INTEGER CHECK (week BETWEEN 0 AND 20),
    seq           INTEGER CHECK (seq >= 1),
    format        TEXT NOT NULL CHECK (format IN ('pdf', 'md')),
    content_hash  TEXT NOT NULL CHECK (length(content_hash) = 64),
    imported_at   TEXT NOT NULL,
    UNIQUE (course_id, kind, name, content_hash),
    CHECK ((kind = 'slides') = (week IS NOT NULL)),
    CHECK (seq IS NULL OR week IS NOT NULL)
) STRICT;

CREATE TABLE material_page (
    material_id  INTEGER NOT NULL REFERENCES material (id) ON DELETE CASCADE,
    page         INTEGER NOT NULL CHECK (page >= 1),
    text         TEXT NOT NULL,
    PRIMARY KEY (material_id, page)
) STRICT;
