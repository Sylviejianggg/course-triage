import sqlite3

from course_triage.models import KeyPoint, Label, MapRow, Section, Segment, SheetPoint
from course_triage.store import transaction
from course_triage.store.cheatsheet import sheet_points
from course_triage.store.courses import ensure_course, ensure_lecture
from course_triage.store.labels import replace_labels
from course_triage.store.maps import add_map
from course_triage.store.sections import add_sections
from course_triage.store.transcripts import add_transcript

SECTIONS = [
    Section(1, 0, 4000, "logistics", "Quiz dates"),
    Section(2, 4000, 9000, "content", "Joins"),
]


def row(section: int, level: str) -> MapRow:
    return MapRow(section, level, "inferred", None, "x", "this_row", None, (), "q", 0)


def lecture(
    conn: sqlite3.Connection,
    course_id: int,
    week: int,
    seq: int,
    digest: str,
    key_points: list[KeyPoint],
    levels: tuple[str, str] = ("white", "yellow"),
) -> int:
    with transaction(conn):
        lecture_id = ensure_lecture(conn, course_id, week, seq)
        tid = add_transcript(
            conn, lecture_id, "folder_import", "vtt", digest * 64, [Segment(0, 9000, "x")]
        )
        assert tid is not None
        add_sections(conn, tid, SECTIONS, "en")
        add_map(conn, tid, "m", [row(1, levels[0]), row(2, levels[1])], key_points)
    return tid


def test_points_carry_lecture_section_kind_and_corrected_level(conn: sqlite3.Connection) -> None:
    with transaction(conn):
        course = ensure_course(conn, "DEMO1000", "T1")
    tid = lecture(
        conn,
        course,
        1,
        1,
        "a",
        [
            KeyPoint("forget", "Quiz is in week 4", 1, None, None),
            KeyPoint("formula", "inner join keeps matches", 2, None, None),
            KeyPoint("mistake", "no § at all", None, "w1l1", 3),
            KeyPoint("forget", "a § that does not exist", 9, None, None),
        ],
    )
    with transaction(conn):
        replace_labels(conn, tid, [Label(2, "correction", level="red")])

    assert sheet_points(conn, course, 1, 1) == [
        SheetPoint(1, 1, 0, "forget", "Quiz is in week 4", 1, "logistics", "white"),
        SheetPoint(1, 1, 1, "formula", "inner join keeps matches", 2, "content", "red"),
        SheetPoint(1, 1, 2, "mistake", "no § at all", None, None, None),
        SheetPoint(1, 1, 3, "forget", "a § that does not exist", 9, None, None),
    ]


def test_only_the_weeks_asked_for_in_lecture_order(conn: sqlite3.Connection) -> None:
    with transaction(conn):
        course = ensure_course(conn, "DEMO1000", "T1")
        other = ensure_course(conn, "OTHR2000", "T1")
    point = [KeyPoint("formula", "f", 2, None, None)]
    lecture(conn, course, 3, 1, "c", point)
    lecture(conn, course, 1, 2, "b", point)
    lecture(conn, course, 1, 1, "a", point)
    lecture(conn, course, 4, 1, "d", point)
    lecture(conn, other, 2, 1, "e", point)

    got = [(p.week, p.seq) for p in sheet_points(conn, course, 1, 3)]
    assert got == [(1, 1), (1, 2), (3, 1)]
    assert sheet_points(conn, course, 2, 2) == []


def test_only_the_newest_transcript_of_a_lecture(conn: sqlite3.Connection) -> None:
    with transaction(conn):
        course = ensure_course(conn, "DEMO1000", "T1")
    lecture(conn, course, 1, 1, "a", [KeyPoint("formula", "old", 2, None, None)])
    lecture(conn, course, 1, 1, "b", [KeyPoint("formula", "new", 2, None, None)])
    assert [p.text for p in sheet_points(conn, course, 1, 1)] == ["new"]
