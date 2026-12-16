import sqlite3

import pytest

from course_triage.models import GRADED_TITLE, Section, Segment
from course_triage.store import transaction
from course_triage.store.courses import ensure_course, ensure_lecture
from course_triage.store.sections import (
    add_sections,
    output_language_of,
    sections_of,
    unsegmented_transcripts,
)
from course_triage.store.transcripts import add_transcript
from tests.store.conftest import HASH_A

SECTIONS = [
    Section(1, 0, 5000, "chatter", "Welcome"),
    Section(2, 5200, 9000, "content", "Reading a CSV file"),
    Section(3, 9000, 12000, "graded", GRADED_TITLE),
]


@pytest.fixture
def transcript_id(conn: sqlite3.Connection) -> int:
    with transaction(conn):
        lecture_id = ensure_lecture(conn, ensure_course(conn, "DEMO1000", "T1"), 1, 1)
        tid = add_transcript(
            conn, lecture_id, "folder_import", "vtt", HASH_A, [Segment(0, 12000, "x")]
        )
    assert tid is not None
    return tid


def test_round_trip(conn: sqlite3.Connection, transcript_id: int) -> None:
    with transaction(conn):
        add_sections(conn, transcript_id, SECTIONS, "en")
    assert sections_of(conn, transcript_id) == SECTIONS


@pytest.mark.parametrize("language", ["en", "zh"])
def test_the_language_is_stored_with_the_sections(
    conn: sqlite3.Connection, transcript_id: int, language: str
) -> None:
    assert output_language_of(conn, transcript_id) == "en"  # nothing recorded yet
    with transaction(conn):
        add_sections(conn, transcript_id, SECTIONS, language)
    assert output_language_of(conn, transcript_id) == language


def test_an_unknown_language_stores_nothing(conn: sqlite3.Connection, transcript_id: int) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"), transaction(conn):
        add_sections(conn, transcript_id, SECTIONS, "fr")
    assert sections_of(conn, transcript_id) == []


def test_needs_a_transaction(conn: sqlite3.Connection, transcript_id: int) -> None:
    with pytest.raises(RuntimeError, match="inside transaction"):
        add_sections(conn, transcript_id, SECTIONS, "en")


@pytest.mark.parametrize(
    ("sections", "problem"),
    [
        ([], "at least one section"),
        ([SECTIONS[1]], "numbered 1..N"),
        ([SECTIONS[0], Section(2, 4000, 9000, "content", "x")], "§2 starts before §1 ends"),
    ],
)
def test_bad_section_lists_are_rejected(
    conn: sqlite3.Connection, transcript_id: int, sections: list[Section], problem: str
) -> None:
    with pytest.raises(ValueError, match=problem), transaction(conn):
        add_sections(conn, transcript_id, sections, "en")
    assert sections_of(conn, transcript_id) == []


def test_sections_go_with_their_transcript(conn: sqlite3.Connection, transcript_id: int) -> None:
    with transaction(conn):
        add_sections(conn, transcript_id, SECTIONS, "en")
    conn.execute("DELETE FROM transcript WHERE id = ?", (transcript_id,))
    assert conn.execute("SELECT count(*) FROM section").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM output_language").fetchone()[0] == 0


def test_a_graded_section_takes_any_title() -> None:
    """It says which task it is about (ADR 0030)."""
    assert Section(1, 0, 10, "graded", "Assignment 1, task 2").title == "Assignment 1, task 2"


@pytest.mark.parametrize(
    ("args", "problem"),
    [
        ((0, 0, 10, "content", "t"), "start at 1"),
        ((1, 10, 10, "content", "t"), "time range"),
        ((1, 0, 10, "lecture", "t"), "not in"),
        ((1, 0, 10, "content", " "), "needs a title"),
        ((1, 0, 10, "graded", " "), "needs a title"),
    ],
)
def test_section_checks_itself(args: tuple[int, int, int, str, str], problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        Section(*args)


def test_unsegmented_transcripts_uses_the_newest_transcript(
    conn: sqlite3.Connection, transcript_id: int
) -> None:
    assert unsegmented_transcripts(conn, 1) == [(transcript_id, 1, 1)]
    with transaction(conn):
        add_sections(conn, transcript_id, SECTIONS, "en")
    assert unsegmented_transcripts(conn, 1) == []
    # A newer transcript of the same lecture (e.g. a corrected re-export) needs segmenting.
    with transaction(conn):
        newer = add_transcript(conn, 1, "folder_import", "json", "c" * 64, [Segment(0, 9000, "y")])
    assert unsegmented_transcripts(conn, 1) == [(newer, 1, 1)]


def test_a_section_saved_with_an_invisible_title_still_reads_back(
    conn: sqlite3.Connection, transcript_id: int
) -> None:
    """Segmenting now refuses such a title, but one saved before that must still load: a
    stricter check on reading would make the lecture fail every step after."""
    sections = [Section(1, 0, 12000, "content", "\u200b")]
    with transaction(conn):
        add_sections(conn, transcript_id, sections, "en")
    assert sections_of(conn, transcript_id) == sections
