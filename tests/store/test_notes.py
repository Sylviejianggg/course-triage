import sqlite3

import pytest

from course_triage.models import (
    GRADED_TITLE,
    KnowledgePoint,
    LogisticsNote,
    MapRow,
    Section,
    Segment,
)
from course_triage.store import transaction
from course_triage.store.courses import ensure_course, ensure_lecture
from course_triage.store.maps import add_map
from course_triage.store.notes import add_notes, notes_of, unnoted_transcripts
from course_triage.store.sections import add_sections
from course_triage.store.transcripts import add_transcript
from tests.store.conftest import HASH_A

SECTIONS = [
    Section(1, 0, 5000, "content", "Reading a CSV file"),
    Section(2, 5000, 9000, "graded", GRADED_TITLE),
    Section(3, 9000, 12000, "logistics", "Assessment"),
]
ROWS = [
    MapRow(1, "red", "inferred", None, "read_csv", "this_row", None, (), "q", 0),
    MapRow(2, "red", "assessment_info", None, GRADED_TITLE, "transcript", None, (), None, None),
    MapRow(3, "yellow", "inferred", None, "exam 60%", "this_row", None, (), "q", 9000),
]


def point(first: int, last: int, **changes: object) -> KnowledgePoint:
    fields: dict[str, object] = {
        "topic": "Loading data",
        "title": "read_csv",
        "first_section": first,
        "last_section": last,
        "slides": "w1l1",
        "pages": (2,),
        "body": "`pd.read_csv(path)` returns a DataFrame. 💬",
        "evidence_quote": "read CSV",
        "evidence_ms": 1000,
        "related": ("lab1",),
        "problems": (),
    }
    fields.update(changes)
    return KnowledgePoint(**fields)  # type: ignore[arg-type]


@pytest.fixture
def transcript_id(conn: sqlite3.Connection) -> int:
    with transaction(conn):
        lecture_id = ensure_lecture(conn, ensure_course(conn, "DEMO1000", "T1"), 1, 1)
        tid = add_transcript(
            conn, lecture_id, "folder_import", "vtt", HASH_A, [Segment(0, 12000, "x")]
        )
        assert tid is not None
        add_sections(conn, tid, SECTIONS, "en")
        add_map(conn, tid, "m", ROWS, [])
    return tid


def test_round_trip(conn: sqlite3.Connection, transcript_id: int) -> None:
    logistics = [LogisticsNote("Final exam is 60%, hurdle 40%", 3)]
    points = [point(1, 1), point(1, 3, slides=None, pages=(), problems=("evidence: x",))]
    assert notes_of(conn, transcript_id) is None
    with transaction(conn):
        add_notes(conn, transcript_id, "claude-sonnet-5-5", logistics, points)
    assert notes_of(conn, transcript_id) == (logistics, points)


def test_needs_a_transaction(conn: sqlite3.Connection, transcript_id: int) -> None:
    with pytest.raises(RuntimeError, match="inside transaction"):
        add_notes(conn, transcript_id, "m", [], [point(1, 1)])


def test_no_logistics_from_a_graded_section(conn: sqlite3.Connection, transcript_id: int) -> None:
    """Red line (design §9), enforced by the schema too."""
    with pytest.raises(sqlite3.IntegrityError, match="graded section"), transaction(conn):
        add_notes(conn, transcript_id, "m", [LogisticsNote("A1 task 2 hint", 2)], [])
    assert notes_of(conn, transcript_id) is None


def test_no_point_from_graded_sections_only(conn: sqlite3.Connection, transcript_id: int) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="graded sections only"), transaction(conn):
        add_notes(conn, transcript_id, "m", [], [point(2, 2)])
    with transaction(conn):
        add_notes(conn, transcript_id, "m", [], [point(1, 3)])  # spanning a graded § is fine


def test_pages_need_slides(conn: sqlite3.Connection, transcript_id: int) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"), transaction(conn):
        add_notes(conn, transcript_id, "m", [], [point(1, 1, slides=None)])


def test_unnoted_transcripts(conn: sqlite3.Connection, transcript_id: int) -> None:
    assert unnoted_transcripts(conn, 1) == [(transcript_id, 1, 1)]
    with transaction(conn):
        add_notes(conn, transcript_id, "m", [], [point(1, 1)])
    assert unnoted_transcripts(conn, 1) == []


def test_a_point_saved_with_an_invisible_title_still_reads_back(
    conn: sqlite3.Connection, transcript_id: int
) -> None:
    """Notes now refuse such a title, but one saved before that must still load: a stricter
    check on reading would make the lecture fail every step after."""
    points = [point(1, 1, title="\u200b")]
    with transaction(conn):
        add_notes(conn, transcript_id, "m", [], points)
    assert notes_of(conn, transcript_id) == ([], points)
