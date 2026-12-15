"""LLM call records: tokens and cost per response, and the monthly spend they add up to."""

import sqlite3
from dataclasses import astuple, dataclass


@dataclass(frozen=True)
class LlmCall:
    run_id: int | None
    purpose: str
    requested_model: str
    served_model: str
    mode: str  # 'live' or 'replay'
    request_hash: str
    stop_reason: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: float
    started_at: str  # ISO 8601 UTC
    duration_ms: int
    provider: str = "anthropic"  # 'anthropic' or an OpenAI-compatible one (ADR 0025)


def add_llm_call(conn: sqlite3.Connection, call: LlmCall) -> int:
    if not conn.in_transaction:
        raise RuntimeError("add_llm_call() must be called inside transaction()")
    row = conn.execute(
        """
        INSERT INTO llm_call (
            run_id, purpose, requested_model, served_model, mode, request_hash, stop_reason,
            input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cost_usd,
            started_at, duration_ms, provider
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        RETURNING id
        """,
        astuple(call),
    ).fetchone()
    call_id: int = row["id"]
    return call_id


@dataclass(frozen=True)
class LiveUsage:
    calls: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: float
    models: tuple[str, ...]  # as the provider served them


def last_call_id(conn: sqlite3.Connection) -> int:
    """The newest call's id, 0 if none: live_usage_after it counts only what comes next."""
    row = conn.execute("SELECT coalesce(max(id), 0) AS last FROM llm_call").fetchone()
    last: int = row["last"]
    return last


def live_usage_after(conn: sqlite3.Connection, call_id: int) -> LiveUsage:
    """Live calls recorded after ``call_id``: how many, their tokens and what they cost."""
    row = conn.execute(
        """
        SELECT count(*) AS calls,
               coalesce(sum(input_tokens), 0) AS input_tokens,
               coalesce(sum(output_tokens), 0) AS output_tokens,
               coalesce(sum(cache_read_tokens), 0) AS cache_read_tokens,
               coalesce(sum(cache_write_tokens), 0) AS cache_write_tokens,
               coalesce(sum(cost_usd), 0.0) AS cost_usd,
               coalesce(group_concat(DISTINCT served_model), '') AS models
        FROM llm_call
        WHERE id > ? AND mode = 'live'
        """,
        (call_id,),
    ).fetchone()
    fields = dict(row)
    models = tuple(sorted(m for m in fields.pop("models").split(",") if m))
    return LiveUsage(**fields, models=models)


def run_spend(conn: sqlite3.Connection, run_id: int) -> tuple[int, float]:
    """Number of live calls a run made, and what they cost."""
    row = conn.execute(
        """
        SELECT count(*) AS calls, coalesce(sum(cost_usd), 0.0) AS spent
        FROM llm_call
        WHERE run_id = ? AND mode = 'live'
        """,
        (run_id,),
    ).fetchone()
    return row["calls"], row["spent"]


def live_spend(conn: sqlite3.Connection, month: str) -> float:
    """Total cost of live calls started in ``month`` ('YYYY-MM', UTC)."""
    row = conn.execute(
        """
        SELECT coalesce(sum(cost_usd), 0.0) AS spent
        FROM llm_call
        WHERE mode = 'live' AND substr(started_at, 1, 7) = ?
        """,
        (month,),
    ).fetchone()
    spent: float = row["spent"]
    return spent


def answerers(conn: sqlite3.Connection, provider: str) -> dict[str, list[str]]:
    """Per purpose, every ``served_model`` recorded for ``provider``, in first-seen order.

    For subscription mode it reads ``<agent>/<model>``: who answered each step.
    """
    rows = conn.execute(
        """
        SELECT purpose, served_model
        FROM llm_call
        WHERE provider = ?
        GROUP BY purpose, served_model
        ORDER BY min(id)
        """,
        (provider,),
    ).fetchall()
    found: dict[str, list[str]] = {}
    for row in rows:
        found.setdefault(row["purpose"], []).append(row["served_model"])
    return found


@dataclass(frozen=True)
class Spend:
    purpose: str
    calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


def spend_by_purpose(conn: sqlite3.Connection) -> list[Spend]:
    """Tokens and cost of every recorded call, live or replayed, per purpose (segment, map...).

    A replayed call records the usage of the response it replays: what that response cost.
    """
    rows = conn.execute(
        """
        SELECT purpose, count(*) AS calls, sum(input_tokens) AS input_tokens,
               sum(output_tokens) AS output_tokens, sum(cost_usd) AS cost_usd
        FROM llm_call
        GROUP BY purpose
        ORDER BY min(id)
        """
    ).fetchall()
    return [Spend(**dict(row)) for row in rows]
