-- 009: the output language of each segmented transcript (ADR 0023).
--
-- A lecture's language is set when it is segmented, from the configured `language`, and kept:
-- its § titles are written in it, and its map, notes and rendered files follow them. Changing
-- the setting later affects new lectures only.
--
-- One row per transcript, written in the same transaction as its sections. It is a property of
-- the output made from the transcript, not of the transcript itself (whose spoken language is
-- whatever the lecture was), so it does not go on `transcript`; `section` has a row per §.

CREATE TABLE output_language (
    transcript_id  INTEGER PRIMARY KEY REFERENCES transcript (id) ON DELETE CASCADE,
    language       TEXT NOT NULL CHECK (language IN ('en', 'zh'))
) STRICT;

-- Everything segmented before this migration was written in English, the only language then.
INSERT INTO output_language (transcript_id, language)
SELECT DISTINCT transcript_id, 'en' FROM section;
