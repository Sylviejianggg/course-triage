-- 002: one row per LLM response, live or replayed from a cassette (ADR 0006).
--
-- cost_usd is what the call costs (or, for a replay, what it cost when it was recorded).
-- Only mode = 'live' rows count against the monthly budget.

CREATE TABLE llm_call (
    id                  INTEGER PRIMARY KEY,
    run_id              INTEGER REFERENCES run (id) ON DELETE SET NULL,
    purpose             TEXT NOT NULL CHECK (purpose <> ''),      -- e.g. 'clean', 'map'
    requested_model     TEXT NOT NULL CHECK (requested_model <> ''),
    served_model        TEXT NOT NULL CHECK (served_model <> ''), -- differs after a fallback
    mode                TEXT NOT NULL CHECK (mode IN ('live', 'replay')),
    request_hash        TEXT NOT NULL CHECK (length(request_hash) = 64),
    stop_reason         TEXT NOT NULL,
    input_tokens        INTEGER NOT NULL CHECK (input_tokens >= 0),
    output_tokens       INTEGER NOT NULL CHECK (output_tokens >= 0),
    cache_read_tokens   INTEGER NOT NULL CHECK (cache_read_tokens >= 0),
    cache_write_tokens  INTEGER NOT NULL CHECK (cache_write_tokens >= 0),
    cost_usd            REAL NOT NULL CHECK (cost_usd >= 0),
    started_at          TEXT NOT NULL,
    duration_ms         INTEGER NOT NULL CHECK (duration_ms >= 0)
) STRICT;
