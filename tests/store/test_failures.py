"""Why each lecture's step last failed (ADR 0029 decision 2): for the user, never for a decision."""

import sqlite3

import pytest

from course_triage.models import KnowledgePoint, MapRow, Section, Segment
from course_triage.store import transaction
from course_triage.store.courses import ensure_course, ensure_lecture
from course_triage.store.failures import record_failure
from course_triage.store.maps import add_map
from course_triage.store.notes import add_notes
from course_triage.store.runs import start_run
from course_triage.store.sections import add_sections
from course_triage.store.status import lecture_failures
from course_triage.store.transcripts import add_transcript
from tests.store.conftest import HASH_A, HASH_B

SECTIONS = [Section(1, 0, 5000, "content", "Reading a CSV file")]
ROW = MapRow(1, "red", "past_exam", "past_exam", "read_csv", "transcript", None, (), "read CSV", 0)
POINT = KnowledgePoint("CSV", "read_csv", 1, 1, None, (), "read_csv reads it", "read CSV", 0, ())


@pytest.fixture
def course_id(conn: sqlite3.Connection) -> int:
    with transaction(conn):
        return ensure_course(conn, "DEMO1000", "T1")


def transcript(conn: sqlite3.Connection, course_id: int, content_hash: str = HASH_A) -> int:
    with transaction(conn):
        lecture_id = ensure_lecture(conn, course_id, 1, 1)
        tid = add_transcript(
            conn, lecture_id, "folder_import", "vtt", content_hash, [Segment(0, 5000, "x")]
        )
    assert tid is not None
    return tid


@pytest.fixture
def transcript_id(conn: sqlite3.Connection, course_id: int) -> int:
    return transcript(conn, course_id)


@pytest.fixture
def run_id(conn: sqlite3.Connection) -> int:
    return start_run(conn, "map")


def fail(conn: sqlite3.Connection, transcript_id: int, step: str, run_id: int, error: str) -> None:
    with transaction(conn):
        record_failure(conn, transcript_id, step, run_id, error)


def failures(conn: sqlite3.Connection, course_id: int) -> list[tuple[int, int, str, str]]:
    return [(f.week, f.seq, f.step, f.error) for f in lecture_failures(conn, course_id)]


def test_a_failure_is_read_back(
    conn: sqlite3.Connection, course_id: int, transcript_id: int, run_id: int
) -> None:
    fail(conn, transcript_id, "map", run_id, "invalid map: no row for §1")
    [failure] = lecture_failures(conn, course_id)
    assert (failure.week, failure.seq, failure.step) == (1, 1, "map")
    assert failure.error == "invalid map: no row for §1"
    assert failure.failed_at.endswith("Z") and len(failure.failed_at) == 20


def test_only_the_latest_failure_of_a_step_is_kept(
    conn: sqlite3.Connection, course_id: int, transcript_id: int, run_id: int
) -> None:
    fail(conn, transcript_id, "map", run_id, "first")
    second = start_run(conn, "map")
    fail(conn, transcript_id, "map", second, "second")
    assert failures(conn, course_id) == [(1, 1, "map", "second")]
    stored = conn.execute("SELECT run_id FROM lecture_failure").fetchall()
    assert [r["run_id"] for r in stored] == [second]


def test_steps_are_listed_in_the_order_they_run(
    conn: sqlite3.Connection, course_id: int, transcript_id: int, run_id: int
) -> None:
    fail(conn, transcript_id, "notes", run_id, "c")
    fail(conn, transcript_id, "segment", run_id, "a")
    fail(conn, transcript_id, "map", run_id, "b")
    assert [f[2] for f in failures(conn, course_id)] == ["segment", "map", "notes"]


def test_recording_needs_a_transaction(
    conn: sqlite3.Connection, transcript_id: int, run_id: int
) -> None:
    with pytest.raises(RuntimeError, match="transaction"):
        record_failure(conn, transcript_id, "map", run_id, "x")


def test_the_database_refuses_an_unknown_step_or_an_empty_error(
    conn: sqlite3.Connection, transcript_id: int, run_id: int
) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        fail(conn, transcript_id, "render", run_id, "x")
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        fail(conn, transcript_id, "map", run_id, "")


def test_each_step_clears_its_own_failure_when_it_succeeds(
    conn: sqlite3.Connection, course_id: int, transcript_id: int, run_id: int
) -> None:
    for step in ("segment", "map", "notes"):
        fail(conn, transcript_id, step, run_id, f"{step} failed")
    with transaction(conn):
        add_sections(conn, transcript_id, SECTIONS, "en")
    assert [f[2] for f in failures(conn, course_id)] == ["map", "notes"]
    with transaction(conn):
        add_map(conn, transcript_id, "m", [ROW], [])
    assert [f[2] for f in failures(conn, course_id)] == ["notes"]
    with transaction(conn):
        add_notes(conn, transcript_id, "m", [], [POINT])
    assert failures(conn, course_id) == []


def test_a_success_that_is_rolled_back_keeps_the_failure(
    conn: sqlite3.Connection, course_id: int, transcript_id: int, run_id: int
) -> None:
    fail(conn, transcript_id, "segment", run_id, "segment failed")
    with pytest.raises(ZeroDivisionError), transaction(conn):
        add_sections(conn, transcript_id, SECTIONS, "en")
        _ = 1 / 0
    assert [f[2] for f in failures(conn, course_id)] == ["segment"]


def test_only_the_newest_transcript_of_a_lecture_is_shown(
    conn: sqlite3.Connection, course_id: int, transcript_id: int, run_id: int
) -> None:
    """A re-imported transcript starts over: the old one's failure is not about it."""
    fail(conn, transcript_id, "segment", run_id, "old")
    newer = transcript(conn, course_id, HASH_B)
    assert failures(conn, course_id) == []
    fail(conn, newer, "segment", run_id, "new")
    assert failures(conn, course_id) == [(1, 1, "segment", "new")]


def test_a_failure_goes_with_its_transcript(
    conn: sqlite3.Connection, course_id: int, transcript_id: int, run_id: int
) -> None:
    fail(conn, transcript_id, "segment", run_id, "x")
    conn.execute("DELETE FROM transcript WHERE id = ?", (transcript_id,))
    assert conn.execute("SELECT count(*) FROM lecture_failure").fetchone()[0] == 0
