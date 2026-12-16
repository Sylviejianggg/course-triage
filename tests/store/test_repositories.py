import sqlite3
from pathlib import Path

import pytest

from course_triage.models import RunStatus, Segment
from course_triage.store import connect, runs, transaction
from course_triage.store.courses import ensure_course, ensure_lecture
from course_triage.store.db import StoreError
from course_triage.store.runs import finish_left_open, finish_run, start_run
from course_triage.store.transcripts import add_transcript, latest_transcript, segments_of
from tests.store.conftest import HASH_A, HASH_B

SEGMENTS = [
    Segment(0, 4_000, "Welcome to week one.", 0.97),
    Segment(4_000, 9_500, "This will be on the final.", 0.88),
    Segment(9_500, 12_000, "Questions?"),
]


@pytest.fixture
def lecture_id(conn: sqlite3.Connection) -> int:
    course_id = ensure_course(conn, "DEMO1000", "T1", "Intro to Data Wrangling")
    return ensure_lecture(conn, course_id, week=1, seq=1)


def import_(conn: sqlite3.Connection, lecture_id: int, content_hash: str) -> int | None:
    with transaction(conn):
        return add_transcript(conn, lecture_id, "folder_import", "vtt", content_hash, SEGMENTS)


def test_ensure_course_is_idempotent_and_keeps_existing_title(conn: sqlite3.Connection) -> None:
    first = ensure_course(conn, "DEMO1000", "T1", "Intro")
    assert ensure_course(conn, "DEMO1000", "T1") == first
    assert conn.execute("SELECT title FROM course").fetchone()["title"] == "Intro"
    assert ensure_course(conn, "DEMO1000", "T1", "Renamed") == first
    assert conn.execute("SELECT title FROM course").fetchone()["title"] == "Renamed"
    assert ensure_course(conn, "DEMO1000", "T2") != first


def test_ensure_lecture_is_idempotent(conn: sqlite3.Connection) -> None:
    course_id = ensure_course(conn, "DEMO1000", "T1")
    first = ensure_lecture(conn, course_id, 1, 1, starts_at="2026-09-14T23:00:00Z")
    assert ensure_lecture(conn, course_id, 1, 1) == first
    row = conn.execute("SELECT starts_at FROM lecture").fetchone()
    assert row["starts_at"] == "2026-09-14T23:00:00Z"


def test_add_transcript_round_trips_segments(conn: sqlite3.Connection, lecture_id: int) -> None:
    transcript_id = import_(conn, lecture_id, HASH_A)
    assert transcript_id is not None
    assert segments_of(conn, transcript_id) == SEGMENTS


def test_overlapping_cues_are_read_ending_where_the_next_one_starts(
    conn: sqlite3.Connection, lecture_id: int
) -> None:
    """Rolling captions end a second after the next one starts. Read back, each ends where the
    next begins, so sections built from them meet end to end; the words and the stored times
    stay as the platform gave them, so transcripts imported earlier are covered too."""
    cues = [Segment(0, 3000, "a"), Segment(2000, 5000, "b"), Segment(4000, 6000, "c")]
    cues += [Segment(6000, 7000, "d")]
    with transaction(conn):
        transcript_id = add_transcript(conn, lecture_id, "folder_import", "vtt", HASH_A, cues)
    assert transcript_id is not None
    assert segments_of(conn, transcript_id) == [
        Segment(0, 2000, "a"),
        Segment(2000, 4000, "b"),
        Segment(4000, 6000, "c"),
        Segment(6000, 7000, "d"),
    ]
    stored = conn.execute("SELECT end_ms FROM segment ORDER BY idx").fetchall()
    assert [row[0] for row in stored] == [3000, 5000, 6000, 7000]


def test_cues_out_of_order_are_left_for_segment_to_report(
    conn: sqlite3.Connection, lecture_id: int
) -> None:
    """Cutting cannot fix cues that start before the previous one (it would leave a cue that
    ends before it starts): they stay as they are, and segmenting blames the transcript."""
    cues = [Segment(10000, 12000, "a"), Segment(0, 2000, "b"), Segment(0, 1000, "c")]
    with transaction(conn):
        transcript_id = add_transcript(conn, lecture_id, "folder_import", "vtt", HASH_A, cues)
    assert transcript_id is not None
    assert segments_of(conn, transcript_id) == cues


def test_reimporting_same_content_is_a_no_op(conn: sqlite3.Connection, lecture_id: int) -> None:
    assert import_(conn, lecture_id, HASH_A) is not None
    assert import_(conn, lecture_id, HASH_A) is None
    assert conn.execute("SELECT count(*) FROM transcript").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM segment").fetchone()[0] == len(SEGMENTS)


def test_latest_transcript_is_the_newest_import(conn: sqlite3.Connection, lecture_id: int) -> None:
    assert latest_transcript(conn, lecture_id) is None
    import_(conn, lecture_id, HASH_A)
    newer = import_(conn, lecture_id, HASH_B)
    latest = latest_transcript(conn, lecture_id)
    assert latest is not None
    assert latest.id == newer
    assert latest.content_hash == HASH_B


def test_add_transcript_requires_a_transaction(conn: sqlite3.Connection, lecture_id: int) -> None:
    with pytest.raises(RuntimeError, match="inside transaction"):
        add_transcript(conn, lecture_id, "folder_import", "vtt", HASH_A, SEGMENTS)


def test_failed_segment_insert_leaves_no_transcript(
    conn: sqlite3.Connection, lecture_id: int
) -> None:
    bad = [*SEGMENTS, Segment(0, 1, "x")]
    object.__setattr__(bad[-1], "confidence", 2.0)  # bypass model validation to hit the DB CHECK
    with pytest.raises(sqlite3.IntegrityError), transaction(conn):
        add_transcript(conn, lecture_id, "folder_import", "vtt", HASH_A, bad)
    assert conn.execute("SELECT count(*) FROM transcript").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM segment").fetchone()[0] == 0


def test_deleting_a_course_cascades(conn: sqlite3.Connection, lecture_id: int) -> None:
    import_(conn, lecture_id, HASH_A)
    conn.execute("DELETE FROM course")
    for table in ("lecture", "transcript", "segment"):
        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_run_lifecycle(conn: sqlite3.Connection) -> None:
    run_id = start_run(conn, "sync")
    finish_run(conn, run_id, RunStatus.FAILED, "boom")
    row = conn.execute("SELECT status, error, finished_at FROM run").fetchone()
    assert (row["status"], row["error"]) == ("failed", "boom")
    assert row["finished_at"] is not None

    with pytest.raises(RuntimeError, match="already finished"):
        finish_run(conn, run_id, RunStatus.SUCCEEDED)
    with pytest.raises(ValueError, match="final status"):
        finish_run(conn, start_run(conn, "sync"), RunStatus.RUNNING)


def test_runs_left_open_are_finished_even_if_one_cannot_be(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What a stopped process finishes on its way out: one database it cannot write to does
    not keep it from the others."""
    monkeypatch.setattr(runs, "_left_open", set())
    gone, kept = tmp_path / "gone.db", tmp_path / "kept.db"
    for path, command in ((gone, "sync"), (kept, "segment")):
        conn = connect(path)
        start_run(conn, command)
        finish_run(conn, start_run(conn, "render"), RunStatus.SUCCEEDED)
        conn.close()
    gone.unlink()
    gone.mkdir()  # can no longer be opened
    with pytest.raises((StoreError, sqlite3.Error)):
        finish_left_open("stopped")
    conn = connect(kept)
    rows = conn.execute("SELECT command, status, error FROM run ORDER BY id").fetchall()
    conn.close()
    assert [tuple(r) for r in rows] == [
        ("segment", "failed", "stopped"),
        ("render", "succeeded", None),
    ]
    assert runs._left_open == set()


@pytest.mark.parametrize(
    ("args", "message"),
    [((5, 5, "x"), "time range"), ((-1, 5, "x"), "time range"), ((0, 5, "x", 1.2), "confidence")],
)
def test_segment_validates(args: tuple[float | str, ...], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Segment(*args)
