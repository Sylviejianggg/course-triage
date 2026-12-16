"""What ``course-triage status`` shows: how far each lecture got, and the latest runs.

Counts and states only: no titles, summaries or other course content.
"""

import sqlite3
from dataclasses import dataclass

from course_triage.store.failures import STEPS


@dataclass(frozen=True)
class LectureProgress:
    week: int
    seq: int
    sections: int  # 0: not segmented yet
    mapped: bool
    noted: bool
    language: str | None  # set when it was segmented (ADR 0023)
    corrected: int  # rows whose level you changed on the map (ADR 0018)
    examined: int  # rows you marked as examined
    unchecked: int  # map rows, key points, knowledge points, logistics the program could not check


@dataclass(frozen=True)
class RunRecord:
    command: str
    started_at: str
    status: str
    error: str | None


@dataclass(frozen=True)
class LectureFailure:
    week: int
    seq: int
    step: str
    error: str  # the program's own message, never a model reply or transcript text
    failed_at: str


def course_id_of(conn: sqlite3.Connection, code: str, term: str) -> int | None:
    row = conn.execute("SELECT id FROM course WHERE code = ? AND term = ?", (code, term)).fetchone()
    return None if row is None else int(row["id"])


def lecture_progress(conn: sqlite3.Connection, course_id: int) -> list[LectureProgress]:
    """One row per lecture, for its newest transcript (the one every step works on)."""
    rows = conn.execute(
        """
        SELECT l.week, l.seq,
               (SELECT count(*) FROM section WHERE transcript_id = t.id) AS sections,
               EXISTS (SELECT 1 FROM lecture_map WHERE transcript_id = t.id) AS mapped,
               EXISTS (SELECT 1 FROM lecture_notes WHERE transcript_id = t.id) AS noted,
               (SELECT language FROM output_language WHERE transcript_id = t.id) AS language,
               (SELECT count(*) FROM label
                WHERE transcript_id = t.id AND kind = 'correction') AS corrected,
               (SELECT count(*) FROM label
                WHERE transcript_id = t.id AND kind = 'examined') AS examined,
               (SELECT count(*) FROM map_row
                WHERE transcript_id = t.id AND problems <> '[]')
             + (SELECT count(*) FROM key_point
                WHERE transcript_id = t.id AND problems <> '[]')
             + (SELECT count(*) FROM knowledge_point
                WHERE transcript_id = t.id AND problems <> '[]')
             + (SELECT count(*) FROM notes_logistics
                WHERE transcript_id = t.id AND problems <> '[]') AS unchecked
        FROM lecture AS l
        JOIN transcript AS t ON t.id = (
            SELECT id FROM transcript
            WHERE lecture_id = l.id
            ORDER BY imported_at DESC, id DESC
            LIMIT 1
        )
        WHERE l.course_id = ?
        ORDER BY l.week, l.seq
        """,
        (course_id,),
    ).fetchall()
    return [
        LectureProgress(
            week=row["week"],
            seq=row["seq"],
            sections=row["sections"],
            mapped=bool(row["mapped"]),
            noted=bool(row["noted"]),
            language=row["language"],
            corrected=row["corrected"],
            examined=row["examined"],
            unchecked=row["unchecked"],
        )
        for row in rows
    ]


def lecture_failures(conn: sqlite3.Connection, course_id: int) -> list[LectureFailure]:
    """Why each lecture's step last failed, for its newest transcript (ADR 0029 decision 2).
    In lecture order, then in the order the steps run."""
    rows = conn.execute(
        """
        SELECT l.week, l.seq, f.step, f.error, f.failed_at
        FROM lecture AS l
        JOIN lecture_failure AS f ON f.transcript_id = (
            SELECT id FROM transcript
            WHERE lecture_id = l.id
            ORDER BY imported_at DESC, id DESC
            LIMIT 1
        )
        WHERE l.course_id = ?
        ORDER BY l.week, l.seq
        """,
        (course_id,),
    ).fetchall()
    failures = [LectureFailure(**dict(row)) for row in rows]
    return sorted(failures, key=lambda f: (f.week, f.seq, STEPS.index(f.step)))


def recent_runs(conn: sqlite3.Connection, limit: int) -> list[RunRecord]:
    rows = conn.execute(
        "SELECT command, started_at, status, error FROM run ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [RunRecord(**dict(row)) for row in rows]


def latest_failure(conn: sqlite3.Connection) -> RunRecord | None:
    row = conn.execute(
        "SELECT command, started_at, status, error FROM run WHERE status <> 'succeeded'"
        " AND status <> 'running' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return None if row is None else RunRecord(**dict(row))


def failed_since(conn: sqlite3.Connection) -> list[str]:
    """Commands whose last finished run did not succeed, newest failure first. `run` records
    each step as its own run and ends with render, so the newest row alone would hide them."""
    rows = conn.execute(
        """
        SELECT f.command FROM run f
        WHERE f.status NOT IN ('succeeded', 'running')
          AND NOT EXISTS (
              SELECT 1 FROM run s
              WHERE s.command = f.command AND s.status = 'succeeded' AND s.id > f.id
          )
        GROUP BY f.command
        ORDER BY max(f.id) DESC
        """
    ).fetchall()
    return [row["command"] for row in rows]


def courses_in_store(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    """(code, term) of every course the database has, configured or not."""
    rows = conn.execute("SELECT code, term FROM course ORDER BY code, term").fetchall()
    return [(row["code"], row["term"]) for row in rows]
