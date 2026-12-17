import shutil
import sqlite3
from pathlib import Path

import pytest

from course_triage.cli import EXIT_OK, run_demo
from course_triage.models import Label, SheetPoint
from course_triage.renderers.cheatsheet import (
    FONT_SIZES_PT,
    Layout,
    SheetOverflow,
    build_sheet,
    cost,
    layouts,
    room,
)
from course_triage.store import connect, transaction
from course_triage.store.cheatsheet import sheet_points
from course_triage.store.labels import replace_labels
from course_triage.store.status import course_id_of


def point(
    text: str,
    level: str | None = "red",
    *,
    week: int = 1,
    seq: int = 1,
    idx: int = 0,
    kind: str = "formula",
    section: int | None = 1,
    section_kind: str | None = "content",
) -> SheetPoint:
    return SheetPoint(week, seq, idx, kind, text, section, section_kind, level)


def texts(points: list[SheetPoint], pages: int = 2) -> list[str]:
    return [e.text for b in build_sheet(points, pages).blocks for e in b.entries]


def test_every_red_goes_on_and_no_white() -> None:
    points = [
        point("red one", idx=0),
        point("white one", "white", idx=1),
        point("red two", idx=2, seq=2),
        point("yellow one", "yellow", idx=3, seq=2),
    ]
    assert texts(points) == ["red one", "red two", "yellow one"]


def test_logistics_points_stay_off() -> None:
    points = [point("Quiz in week 4", section_kind="logistics"), point("a formula", idx=1)]
    assert texts(points) == ["a formula"]


def test_the_corrected_level_decides() -> None:
    # The query gives the corrected level: a ⚪ the reader raised to 🔴 arrives as red.
    assert texts([point("raised", "red")]) == ["raised"]
    assert texts([point("lowered", "white")]) == []


def test_no_level_counts_as_yellow_and_a_forget_stays_off() -> None:
    # In real lectures these are the points cited only from the slides; 🫥 there are NB asides.
    points = [
        point("no §", None, idx=2, section=None, section_kind=None),
        point("missing §", None, week=2, idx=0, section=9, section_kind=None),
        point("no map row", None, week=2, idx=1, section=3, section_kind="content"),
        point("an NB aside", None, week=2, idx=2, kind="forget", section=None, section_kind=None),
    ]
    sheet = build_sheet(points, 2)
    assert [e.text for b in sheet.blocks for e in b.entries] == ["no §", "missing §", "no map row"]
    assert sheet.no_level == ("w1l1 #3", "w2l1 #1", "w2l1 #2", "w2l1 #3")


def test_a_point_with_no_level_never_forces_an_overflow() -> None:
    # Counted as 🔴 before, a long point with no § could make the sheet fail; as 🟡 it is left out.
    points = [
        point("x" * 100_000, None, section=None, section_kind=None),
        point("a red one", idx=1),
    ]
    sheet = build_sheet(points, 1)
    assert [e.text for b in sheet.blocks for e in b.entries] == ["a red one"]
    assert sheet.left_out == (("w1l1", 1),)


def test_blocks_by_lecture_then_formula_mistake_forget_without_sources() -> None:
    points = [
        point("w2 forget", week=2, idx=0, kind="forget"),
        point("w1 forget", idx=0, kind="forget"),
        point("w1 mistake", idx=1, kind="mistake"),
        point("w1 formula", idx=2, kind="formula"),
    ]
    sheet = build_sheet(points, 2)
    assert [b.lecture for b in sheet.blocks] == ["w1l1", "w2l1"]
    assert [e.text for e in sheet.blocks[0].entries] == ["w1 formula", "w1 mistake", "w1 forget"]
    # idx only numbers the point in the terminal report; it is not printed.
    assert {f for f in type(sheet.blocks[0].entries[0]).__slots__} == {"kind", "text", "idx"}


def test_layouts_shrink_font_then_columns_then_margins() -> None:
    first = layouts()[0]
    assert first == Layout(7.0, 4, 10.0)
    assert layouts() == [
        Layout(7.0, 4, 10.0),
        Layout(6.5, 4, 10.0),
        Layout(6.0, 4, 10.0),
        Layout(6.0, 3, 10.0),
        Layout(6.0, 3, 5.0),
    ]
    assert min(FONT_SIZES_PT) == 6.0
    rooms = [room(lay, 1) for lay in layouts()]
    assert rooms == sorted(set(rooms)), "every step must make more room"


def test_more_reds_pick_later_layouts_in_order_and_never_below_6pt() -> None:
    seen: list[Layout] = []
    for n in range(1000, 30000, 20):
        reds = [point("x" * n)]
        try:
            layout = build_sheet(reds, 1).layout
        except SheetOverflow:
            break
        if not seen or seen[-1] != layout:
            seen.append(layout)
    assert seen == layouts()
    assert all(lay.font_pt >= 6.0 for lay in seen)


def test_reds_that_do_not_fit_at_the_floor_raise_with_how_much() -> None:
    reds = [point("x" * 200, idx=i) for i in range(2000)]
    with pytest.raises(SheetOverflow) as caught:
        build_sheet(reds, 1)
    err = caught.value
    smallest = layouts()[-1]
    assert err.layout == smallest
    assert err.needed == cost(reds)
    assert err.over == err.needed - room(smallest, 1) > 0
    assert f"about {err.over} too many" in str(err)
    # Fewer reds: every one of them goes on, none is dropped to make room.
    assert len(build_sheet(reds[:50], 1).blocks[0].entries) == 50


def test_yellows_fill_in_lecture_order_until_the_next_misfit() -> None:
    lay = layouts()[0]
    reds = [point("r" * 100, idx=i) for i in range(10)]
    space = room(lay, 1) - cost(reds)
    # Lecture w2l1: a yellow that fits, then one too long for what is left, then a short one
    # that would fit but comes after the misfit; w3l1: one more yellow that never goes on.
    fits = point("y" * 50, "yellow", week=2, idx=0)
    too_long = point("z" * space, "yellow", week=2, idx=1)
    short = point("s", "yellow", week=2, idx=2)
    later = point("t", "yellow", week=3, idx=0)
    sheet = build_sheet([*reds, later, short, too_long, fits], 1)
    placed = [e.text for b in sheet.blocks for e in b.entries]
    assert placed == [p.text for p in reds] + [fits.text]
    assert sheet.left_out == (("w2l1", 2), ("w3l1", 1))
    assert sheet.layout == lay
    assert sheet.used <= sheet.room


def test_the_same_input_gives_the_same_sheet() -> None:
    points = [point(f"p{i}", "yellow" if i % 2 else "red", week=i % 3, idx=i) for i in range(30)]
    assert build_sheet(points, 2) == build_sheet(list(reversed(points)), 2)


def test_wide_characters_take_more_room() -> None:
    assert cost([point("术" * 100)]) > cost([point("x" * 100)])


def test_at_least_one_page() -> None:
    with pytest.raises(ValueError, match="at least one page"):
        build_sheet([], 0)


# DEMO1000, replayed offline: the store a real run would leave behind.


@pytest.fixture(scope="module")
def demo_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp = tmp_path_factory.mktemp("demo")
    assert run_demo(tmp / "out", {}, work_dir=tmp / "work") == EXIT_OK
    return tmp / "work" / "triage.db"


def demo_rows(conn: sqlite3.Connection, where: str) -> set[str]:
    return {
        r[0]
        for r in conn.execute(
            "SELECT k.text FROM key_point AS k JOIN map_row AS m "
            "ON m.transcript_id = k.transcript_id AND m.section = k.section "
            f"JOIN section AS s ON s.transcript_id = k.transcript_id AND s.n = k.section {where}"
        )
    }


def test_demo1000_sheet(demo_db: Path) -> None:
    conn = connect(demo_db)
    course = course_id_of(conn, "DEMO1000", "T1")
    assert course is not None
    points = sheet_points(conn, course, 1, 1)
    sheet = build_sheet(points, 2)
    placed = {e.text for b in sheet.blocks for e in b.entries}

    reds = demo_rows(conn, "WHERE m.level = 'red' AND s.kind NOT IN ('logistics', 'graded')")
    logistics = demo_rows(conn, "WHERE s.kind = 'logistics'")
    graded = demo_rows(conn, "WHERE s.kind = 'graded'")  # none yet; ADR 0030 allows them
    assert reds and logistics
    assert reds <= placed
    assert not (logistics | graded) & placed
    assert sheet.no_level == ()
    assert [b.lecture for b in sheet.blocks] == ["w1l1", "w1l2"]

    # Lower a 🟡 § to ⚪ on the map: its 📌 leaves the sheet. Raise it to 🔴: it is back.
    tid, section, text = conn.execute(
        "SELECT k.transcript_id, k.section, k.text FROM key_point AS k JOIN map_row AS m "
        "ON m.transcript_id = k.transcript_id AND m.section = k.section "
        "JOIN section AS s ON s.transcript_id = k.transcript_id AND s.n = k.section "
        "WHERE m.level = 'yellow' AND s.kind = 'content'"
    ).fetchone()
    assert text in placed
    for level, present in (("white", False), ("red", True)):
        with transaction(conn):
            replace_labels(conn, tid, [Label(section, "correction", level=level)])
        again = build_sheet(sheet_points(conn, course, 1, 1), 2)
        assert (text in {e.text for b in again.blocks for e in b.entries}) is present
    conn.close()


def test_graded_points_stay_off_and_are_counted() -> None:
    # ADR 0030 decision 10: a 📌 may quote a graded §, but the cheat sheet never carries it.
    points = [
        point("assignment hint", section_kind="graded"),
        point("a formula", idx=1),
        point("another hint", "yellow", idx=0, seq=2, section_kind="graded"),
    ]
    sheet = build_sheet(points, 2)
    assert [e.text for b in sheet.blocks for e in b.entries] == ["a formula"]
    assert sheet.graded == (("w1l1", 1), ("w1l2", 1))


def add_graded_point(conn: sqlite3.Connection, text: str) -> None:
    """A 📌 on DEMO1000's graded §, as the map may write one under ADR 0030."""
    tid, n = conn.execute("SELECT transcript_id, n FROM section WHERE kind = 'graded'").fetchone()
    idx = conn.execute(
        "SELECT max(idx) + 1 FROM key_point WHERE transcript_id = ?", (tid,)
    ).fetchone()[0]
    with transaction(conn):
        conn.execute(
            "INSERT INTO key_point (transcript_id, idx, kind, text, section) "
            "VALUES (?, ?, 'mistake', ?, ?)",
            (tid, idx, text, n),
        )


def test_demo1000_graded_point_stays_off(demo_db: Path, tmp_path: Path) -> None:
    db = tmp_path / "triage.db"
    shutil.copy(demo_db, db)
    conn = connect(db)
    add_graded_point(conn, "Lecturer: drop the duplicate rows before you count")
    course = course_id_of(conn, "DEMO1000", "T1")
    assert course is not None
    points = sheet_points(conn, course, 0, 20)
    conn.close()
    graded = [p for p in points if p.section_kind == "graded"]
    assert [(p.text, p.level) for p in graded] == [
        ("Lecturer: drop the duplicate rows before you count", "red")
    ]
    sheet = build_sheet(points, 2)
    assert graded[0].text not in {e.text for b in sheet.blocks for e in b.entries}
    assert sheet.graded == (("w1l2", 1),)
