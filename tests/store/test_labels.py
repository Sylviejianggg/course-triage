"""Labels on map rows (migration 007): corrections and examined marks, per §."""

import sqlite3

import pytest

from course_triage.models import GRADED_TITLE, Label, Section, Segment
from course_triage.store import transaction
from course_triage.store.courses import ensure_course, ensure_lecture
from course_triage.store.labels import labels_of, replace_labels
from course_triage.store.sections import add_sections
from course_triage.store.transcripts import add_transcript
from tests.store.conftest import HASH_A

SECTIONS = [
    Section(1, 0, 5000, "content", "Reading a CSV file"),
    Section(2, 5000, 9000, "graded", GRADED_TITLE),
    Section(3, 9000, 12000, "content", "Dates"),
]


@pytest.fixture
def transcript_id(conn: sqlite3.Connection) -> int:
    with transaction(conn):
        lecture_id = ensure_lecture(conn, ensure_course(conn, "DEMO1000", "T1"), 1, 1)
        tid = add_transcript(
            conn, lecture_id, "folder_import", "vtt", HASH_A, [Segment(0, 12000, "x")]
        )
        assert tid is not None
        add_sections(conn, tid, SECTIONS, "en")
    return tid


def replace(conn: sqlite3.Connection, transcript_id: int, labels: list[Label]) -> None:
    with transaction(conn):
        replace_labels(conn, transcript_id, labels)


def test_round_trip(conn: sqlite3.Connection, transcript_id: int) -> None:
    labels = [
        Label(1, "correction", level="red"),
        Label(1, "examined", assessment="Quiz 1"),
        Label(3, "examined"),
    ]
    replace(conn, transcript_id, labels)
    assert labels_of(conn, transcript_id) == labels


def test_the_file_is_the_source_of_truth(conn: sqlite3.Connection, transcript_id: int) -> None:
    replace(conn, transcript_id, [Label(1, "examined"), Label(3, "examined")])
    replace(conn, transcript_id, [Label(3, "examined")])  # the mark on §1 was removed
    assert labels_of(conn, transcript_id) == [Label(3, "examined")]


def test_an_unchanged_label_keeps_when_it_was_recorded(
    conn: sqlite3.Connection, transcript_id: int
) -> None:
    def recorded() -> dict[int, str]:
        rows = conn.execute("SELECT section, recorded_at FROM label").fetchall()
        return {r["section"]: r["recorded_at"] for r in rows}

    replace(conn, transcript_id, [Label(1, "examined"), Label(3, "correction", level="red")])
    conn.execute("UPDATE label SET recorded_at = '2026-01-01T00:00:00Z'")
    replace(conn, transcript_id, [Label(1, "examined"), Label(3, "correction", level="white")])
    first = recorded()
    assert first[1] == "2026-01-01T00:00:00Z"  # unchanged
    assert first[3] != "2026-01-01T00:00:00Z"  # the level changed: a new correction


def test_needs_a_transaction(conn: sqlite3.Connection, transcript_id: int) -> None:
    with pytest.raises(RuntimeError, match="transaction"):
        replace_labels(conn, transcript_id, [])


def test_no_label_on_a_graded_section(conn: sqlite3.Connection, transcript_id: int) -> None:
    with pytest.raises(sqlite3.IntegrityError, match="graded"):
        replace(conn, transcript_id, [Label(2, "examined")])
    assert labels_of(conn, transcript_id) == []


def test_one_label_of_each_kind_per_section(conn: sqlite3.Connection, transcript_id: int) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        replace(conn, transcript_id, [Label(1, "examined"), Label(1, "examined", assessment="x")])


def test_a_label_needs_an_existing_section(conn: sqlite3.Connection, transcript_id: int) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        replace(conn, transcript_id, [Label(9, "examined")])


@pytest.mark.parametrize(
    ("sql", "values"),
    [
        ("'correction', NULL, ''", "a correction without a level"),
        ("'examined', 'red', ''", "an examined mark with a level"),
        ("'correction', 'red', 'Quiz 1'", "a correction naming an assessment"),
    ],
)
def test_the_table_refuses_inconsistent_rows(
    conn: sqlite3.Connection, transcript_id: int, sql: str, values: str
) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO label (transcript_id, section, kind, level, assessment, recorded_at) "
            f"VALUES (?, 1, {sql}, '2026-01-01T00:00:00Z')",
            (transcript_id,),
        )


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"kind": "guess"}, "label kind"),
        ({"kind": "correction"}, "has a level"),
        ({"kind": "examined", "level": "red"}, "has a level"),
        ({"kind": "correction", "level": "red", "assessment": "Quiz 1"}, "assessment"),
    ],
)
def test_label_model_validates(fields: dict[str, str], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Label(1, **fields)  # type: ignore[arg-type]
