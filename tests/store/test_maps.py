import sqlite3

import pytest

from course_triage.models import KeyPoint, MapRow, Section, Segment
from course_triage.store import transaction
from course_triage.store.courses import ensure_course, ensure_lecture
from course_triage.store.maps import add_map, map_of, unmapped_transcripts
from course_triage.store.sections import add_sections
from course_triage.store.transcripts import add_transcript
from tests.store.conftest import HASH_A

SECTIONS = [
    Section(1, 0, 5000, "content", "Reading a CSV file"),
    Section(2, 5000, 9000, "graded", "Assignment 1 walkthrough"),
]


def row(section: int, **changes: object) -> MapRow:
    fields: dict[str, object] = {
        "section": section,
        "level": "red",
        "basis": "past_exam",
        "basis_source": "past_exam",
        "summary": "read_csv returns a DataFrame",
        "where_kind": "slides",
        "where_material": "w1l1",
        "where_pages": (2, 3),
        "evidence_quote": "read CSV",
        "evidence_ms": 1200,
        "problems": ("evidence: the quote is not on line 4",),
    }
    fields.update(changes)
    return MapRow(**fields)  # type: ignore[arg-type]


GRADED_ROW = MapRow(
    2,
    "red",
    "assessment_info",
    None,
    "Assignment 1 walkthrough",
    "transcript",
    None,
    (),
    None,
    None,
)
KEY_POINTS = [
    KeyPoint("forget", "Dates stay text unless parse_dates", None, "w1l1", 4),
    KeyPoint("mistake", "df.dropna() alone → df = df.dropna()", 1, None, None, ("x",)),
]


@pytest.fixture
def transcript_id(conn: sqlite3.Connection) -> int:
    with transaction(conn):
        lecture_id = ensure_lecture(conn, ensure_course(conn, "DEMO1000", "T1"), 1, 1)
        tid = add_transcript(
            conn, lecture_id, "folder_import", "vtt", HASH_A, [Segment(0, 9000, "x")]
        )
        assert tid is not None
        add_sections(conn, tid, SECTIONS, "en")
    return tid


def test_round_trip(conn: sqlite3.Connection, transcript_id: int) -> None:
    assert map_of(conn, transcript_id) is None
    with transaction(conn):
        add_map(conn, transcript_id, "claude-sonnet-5-5", [row(1), GRADED_ROW], KEY_POINTS)
    assert map_of(conn, transcript_id) == ([row(1), GRADED_ROW], KEY_POINTS)
    assert conn.execute("SELECT model FROM lecture_map").fetchone()[0] == "claude-sonnet-5-5"


def test_needs_a_transaction(conn: sqlite3.Connection, transcript_id: int) -> None:
    with pytest.raises(RuntimeError, match="inside transaction"):
        add_map(conn, transcript_id, "m", [row(1)], [])


# What the lecturer said about a graded task, as any row has it (ADR 0030 decision 3).
TAUGHT_GRADED_ROW = row(
    2,
    basis="assessment_info",
    basis_source=None,
    summary="Assignment 1, task 2: the lecturer says to read the part on duplicate trips",
    where_kind="this_row",
    where_material=None,
    where_pages=(),
)


def test_a_graded_section_takes_what_the_lecturer_said(
    conn: sqlite3.Connection, transcript_id: int
) -> None:
    said = KeyPoint("forget", "Task 2 reports the trips left", 2, None, None)
    with transaction(conn):
        add_map(conn, transcript_id, "m", [row(1), TAUGHT_GRADED_ROW], [said])
    assert map_of(conn, transcript_id) == ([row(1), TAUGHT_GRADED_ROW], [said])


@pytest.mark.parametrize(
    "bad",
    [
        row(2, level="yellow", basis="assessment_info", basis_source=None),
        row(2, basis="lecturer_quote", basis_source=None),
        row(2, basis="assessment_info", basis_source="outline"),
    ],
)
def test_a_graded_section_is_always_red_on_assessment_info(
    conn: sqlite3.Connection, transcript_id: int, bad: MapRow
) -> None:
    """ADR 0030 decisions 3 and 6: the program sets both, the schema insists."""
    with pytest.raises(sqlite3.IntegrityError, match="always red"), transaction(conn):
        add_map(conn, transcript_id, "m", [row(1), bad], [])
    assert map_of(conn, transcript_id) is None  # nothing half-written


def test_a_row_needs_an_existing_section(conn: sqlite3.Connection, transcript_id: int) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"), transaction(conn):
        add_map(conn, transcript_id, "m", [row(1), GRADED_ROW, row(3)], [])


@pytest.mark.parametrize(
    "bad",
    [
        row(1, basis="inferred"),  # a source for a basis that takes none
        row(1, where_kind="this_row"),  # pages without slides
    ],
)
def test_row_checks(conn: sqlite3.Connection, transcript_id: int, bad: MapRow) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"), transaction(conn):
        add_map(conn, transcript_id, "m", [bad, GRADED_ROW], [])


def test_unmapped_transcripts(conn: sqlite3.Connection, transcript_id: int) -> None:
    assert unmapped_transcripts(conn, 1) == [(transcript_id, 1, 1)]
    with transaction(conn):
        add_map(conn, transcript_id, "m", [row(1), GRADED_ROW], [])
    assert unmapped_transcripts(conn, 1) == []
