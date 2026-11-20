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
