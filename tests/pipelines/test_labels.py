"""The reader's marks on a map: rendered, read back, turned into labels (M4)."""

import pytest

from course_triage.models import GRADED_TITLE, Label, MapRow, RowMarks, Section
from course_triage.pipelines.labels import corrected, to_labels
from course_triage.renderers.obsidian import level_cell, only_level_cells_differ, read_marks

SECTIONS = [
    Section(1, 0, 5000, "content", "Reading a CSV file"),
    Section(2, 5000, 9000, "graded", GRADED_TITLE),
    Section(3, 9000, 12000, "content", "Dates"),
]
ROWS = [
    MapRow(1, "yellow", "inferred", None, "read_csv", "this_row", None, (), "q", 0),
    MapRow(2, "red", "assessment_info", None, GRADED_TITLE, "transcript", None, (), None, None),
    MapRow(3, "red", "inferred", None, "dates", "this_row", None, (), "q", 9000),
]


def table(*level_cells: str) -> str:
    rows = "\n".join(
        f"| §{n} | 00:0{n} | Topic {n} | {cell} | Inferred | Summary | This row |"
        for n, cell in enumerate(level_cells, 1)
    )
    return "# Map\n\n| § | Time | Topic | Level | Basis | Summary | Where to study |\n" + (
        f"|---|---|---|---|---|---|---|\n{rows}\n\n## 📌 Key points\n"
    )


# ---------------------------------------------------------------- the Level cell


@pytest.mark.parametrize(
    ("labels", "cell"),
    [
        ([], "🟡"),
        ([Label(1, "correction", level="red")], "🔴 ✏️"),
        ([Label(1, "examined", assessment="Quiz 1")], "🟡 📝 Quiz 1"),
        ([Label(1, "examined")], "🟡 📝"),
        (
            [Label(1, "correction", level="red"), Label(1, "examined", assessment="Final")],
            "🔴 ✏️ 📝 Final",
        ),
        ([Label(3, "examined")], "🟡"),  # another §
    ],
)
def test_level_cell(labels: list[Label], cell: str) -> None:
    assert level_cell(ROWS[0], labels) == cell


@pytest.mark.parametrize(
    ("cell", "marks"),
    [
        ("🟡", RowMarks("yellow", False, "")),
        ("🔴", RowMarks("red", False, "")),
        ("🔴 ✏️ 📝 Quiz 1", RowMarks("red", True, "Quiz 1")),
        ("⚪️", RowMarks("white", False, "")),  # with the emoji presentation selector
        ("🟡📝Final exam", RowMarks("yellow", True, "Final exam")),
        ("🟡 → 🔴", RowMarks(None, False, "")),  # two levels: ambiguous
        ("", RowMarks(None, False, "")),
        ("red", RowMarks(None, False, "")),
    ],
)
def test_read_marks(cell: str, marks: RowMarks) -> None:
    assert read_marks(table(cell))[1] == marks


def test_what_is_rendered_reads_back() -> None:
    labels = [Label(1, "correction", level="red"), Label(1, "examined", assessment="Quiz 1")]
    rendered = table(*(level_cell(r, labels) for r in ROWS))
    assert to_labels(read_marks(rendered), ROWS, SECTIONS) == (labels, [])


def test_only_level_cells_differ() -> None:
    assert only_level_cells_differ(table("🟡", "🔴"), table("🔴 ✏️", "🔴 📝 Quiz 1"))
    assert not only_level_cells_differ(table("🟡"), table("🟡") + "My own note.\n")
    assert not only_level_cells_differ(table("🟡"), table("🟡").replace("Summary", "Edited"))


# ---------------------------------------------------------------- marks → labels


def marks(**by_section: RowMarks) -> dict[int, RowMarks]:
    return {int(k[1:]): v for k, v in by_section.items()}


def test_a_changed_symbol_is_a_correction_and_an_unchanged_one_is_not() -> None:
    labels, problems = to_labels(
        marks(s1=RowMarks("red", False, ""), s3=RowMarks("red", False, "")), ROWS, SECTIONS
    )
    assert labels == [Label(1, "correction", level="red")]
    assert problems == []


def test_examined_marks() -> None:
    labels, _ = to_labels(marks(s3=RowMarks("red", True, "Quiz 1")), ROWS, SECTIONS)
    assert labels == [Label(3, "examined", assessment="Quiz 1")]


def test_graded_rows_are_never_labelled() -> None:
    labels, problems = to_labels(marks(s2=RowMarks("red", True, "Assignment 1")), ROWS, SECTIONS)
    assert labels == []
    assert problems == ["§2 is graded: always red, never marked; ignored"]
    # The graded row as rendered, untouched: nothing to say.
    assert to_labels(marks(s2=RowMarks("red", False, "")), ROWS, SECTIONS) == ([], [])


def test_unreadable_marks_are_reported_and_examined_still_counts() -> None:
    labels, problems = to_labels(
        marks(s1=RowMarks(None, True, ""), s9=RowMarks("red", False, "")), ROWS, SECTIONS
    )
    assert labels == [Label(1, "examined")]
    assert problems == [
        "§1: write exactly one of 🔴 🟡 ⚪ in the Level column",
        "§9 is not in this lecture",
    ]


def test_corrected_rows() -> None:
    rows = corrected(ROWS, [Label(1, "correction", level="white"), Label(3, "examined")])
    assert [r.level for r in rows] == ["white", "red", "red"]
    assert [r.level for r in ROWS] == ["yellow", "red", "red"]  # the model's stay as they were
