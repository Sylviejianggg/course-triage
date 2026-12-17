"""Notes in the order the lecture taught them (ADR 0030 decisions 11-13): points by §, a topic the
lecturer comes back to continued under a new number, logistics where they were said."""

import re

from course_triage.evals.checks import notes_file_failures
from course_triage.models import KnowledgePoint, LogisticsNote, MapRow, Section
from course_triage.renderers.html import lecture_page, page_href
from course_triage.renderers.obsidian import Lecture, _point_anchors, render_map, render_notes
from course_triage.renderers.strings import EN, ZH
from tests.renderers.test_obsidian import anchors_of, links_into

NOTES = "w1l1-notes.md"


def sections(*kinds: str) -> list[Section]:
    return [
        Section(n, (n - 1) * 60_000, n * 60_000, kind, f"Section {n}")
        for n, kind in enumerate(kinds, 1)
    ]


def rows(n: int) -> list[MapRow]:
    return [
        MapRow(s, "red", "inferred", None, f"Row {s}", "this_row", None, (), "q", None)
        for s in range(1, n + 1)
    ]


def point(topic: str, title: str, first: int, last: int | None = None) -> KnowledgePoint:
    return KnowledgePoint(
        topic, title, first, last or first, None, (), f"Body of {title}.", "q", None, ()
    )


def headings(md: str) -> list[str]:
    return re.findall(r"^#{2,3} .+$", md, re.MULTILINE)


def test_points_follow_the_lecture_and_a_returning_topic_continues() -> None:
    # As stored before ADR 0030: a topic's points kept together, §4 before §3.
    points = [
        point("Missing values", "NaN", 1),
        point("Missing values", "isna", 2),
        point("Missing values", "Back to NaN", 4),
        point("Joins", "Inner join", 3),
    ]
    md = render_notes(Lecture("C", 1, 1), sections(*["content"] * 4), rows(4), [], points)
    assert headings(md)[1:] == [
        "## 1. Missing values",
        "### NaN",
        "### isna",
        "## 2. Joins",
        "### Inner join",
        "## 3. Missing values (continued from 1)",
        "### Back to NaN",
    ]
    # Each place links to the other.
    first = md.split("## 1. Missing values", 1)[1].split("###", 1)[0]
    target = f"{NOTES}#3-missing-values-continued-from-1"
    assert f"*Continued in [3. Missing values (continued from 1)]({target})*" in first
    later = md.split("## 3. Missing values (continued from 1)", 1)[1].split("###", 1)[0]
    assert f"*Continued from [1. Missing values]({NOTES}#1-missing-values)*" in later
    assert set(links_into(md, NOTES)) <= anchors_of(md)


def test_the_same_title_ignoring_case_is_the_same_topic() -> None:
    points = [point("Joins", "Inner", 1), point("Other", "X", 2), point("joins", "Outer", 3)]
    md = render_notes(Lecture("C", 1, 1), sections(*["content"] * 3), rows(3), [], points)
    assert "## 3. joins (continued from 1)" in md


def test_a_topic_said_three_times_links_each_place_to_the_next() -> None:
    points = [point("A", "a1", 1), point("B", "b", 2), point("A", "a2", 3), point("C", "c", 4)]
    points += [point("A", "a3", 5)]
    md = render_notes(Lecture("C", 1, 1), sections(*["content"] * 5), rows(5), [], points)
    middle = md.split("## 3. A (continued from 1)", 1)[1].split("###", 1)[0]
    assert (
        f"*Continued from [1. A]({NOTES}#1-a) · continued in "
        f"[5. A (continued from 3)]({NOTES}#5-a-continued-from-3)*"
    ) in middle


def lecture_with_logistics() -> tuple[list[Section], list[LogisticsNote], list[KnowledgePoint]]:
    secs = sections("logistics", "content", "content", "content")
    logistics = [
        LogisticsNote("A quiz runs every week.", 1),
        LogisticsNote("Lab 1 practises this.", 2),
        LogisticsNote("Next week: joins.", 4),
    ]
    points = [point("Loading", "read_csv", 2), point("Loading", "head", 3)]
    points += [point("Joins", "Inner join", 4)]
    return secs, logistics, points


def test_logistics_are_written_where_they_were_said() -> None:
    secs, logistics, points = lecture_with_logistics()
    md = render_notes(Lecture("C", 1, 1), secs, rows(4), logistics, points)
    assert headings(md) == [
        f"## {EN.notes_logistics}",
        "## 1. Course logistics",  # before the first topic: a numbered heading of its own
        "## 2. Loading",
        "### read_csv",
        "### Course logistics (§2)",  # inside a topic: does not split it; its § tells it apart
        "### head",
        "## 3. Joins",
        "### Inner join",
        "## 4. Course logistics",  # after the last point
    ]
    blocks = re.split(r"^#{2,3} .+$", md, flags=re.MULTILINE)
    assert "- A quiz runs every week. (§1)" in blocks[2]
    assert "- Lab 1 practises this. (§2)" in blocks[5]
    assert "- Next week: joins. (§4)" in blocks[9]


def test_section_0_lists_where_logistics_were_said() -> None:
    secs, logistics, points = lecture_with_logistics()
    md = render_notes(Lecture("C", 1, 1), secs, rows(4), logistics, points)
    zero = md.split(f"## {EN.notes_logistics}", 1)[1].split("\n## ", 1)[0]
    assert re.findall(r"^- .+$", zero, re.MULTILINE) == [
        f"- 00:00 · §1: [1. Course logistics]({NOTES}#1-course-logistics)",
        f"- 01:00 · §2: [2. Loading]({NOTES}#course-logistics-2)",
        f"- 03:00 · §4: [4. Course logistics]({NOTES}#4-course-logistics)",
    ]
    assert "A quiz runs every week" not in zero  # the details are where they were said
    assert set(links_into(md, NOTES)) <= anchors_of(md)


def test_logistics_said_in_a_row_make_one_block() -> None:
    secs = sections("logistics", "logistics", "content")
    logistics = [LogisticsNote("Slides go up weekly.", 1), LogisticsNote("Exam is 60%.", 2)]
    md = render_notes(Lecture("C", 1, 1), secs, rows(3), logistics, [point("A", "a", 3)])
    assert headings(md)[1:] == ["## 1. Course logistics", "## 2. A", "### a"]
    assert f"- 00:00 · §1–§2: [1. Course logistics]({NOTES}#1-course-logistics)" in md


def test_obsidian_links_reach_each_logistics_heading() -> None:
    secs = sections(*["content"] * 4)
    logistics = [LogisticsNote("Lab 1.", 1), LogisticsNote("Lab 2.", 3)]
    points = [point("A", "a1", 1), point("A", "a2", 2), point("B", "b1", 3), point("B", "b2", 4)]
    lecture = Lecture("C", 1, 1, links="obsidian")
    md = render_notes(lecture, secs, rows(4), logistics, points)
    assert f"[1. A]({NOTES}#Course%20logistics%20%28§1%29)" in md
    assert f"[2. B]({NOTES}#Course%20logistics%20%28§3%29)" in md
    # the HTML page follows the same links to the right heading
    page = lecture_page(
        lecture, render_map(lecture, secs, rows(4), [], points, (), logistics), md, False
    )
    targets = re.findall(r'href="#(notes-[^"]+)"', page)
    assert len(set(targets)) == len(targets) and all(f'id="{t}"' in page for t in targets)
    assert page_href(f"{NOTES}#1.%20A", "w1l1") == "#notes-1-a"


def test_two_logistics_blocks_in_one_topic_are_each_reached() -> None:
    """Two blocks inside one topic: their headings differ by §, so §0 reaches each, in
    Obsidian, on GitHub and on the HTML page."""
    secs = sections(*["content"] * 3)
    logistics = [LogisticsNote("Lab 1.", 1), LogisticsNote("Lab 2.", 2)]
    points = [point("A", "a1", 1), point("A", "a2", 2), point("A", "a3", 3)]
    for links in ("obsidian", "github"):
        lecture = Lecture("C", 1, 1, links=links)
        md = render_notes(lecture, secs, rows(3), logistics, points)
        zero = md.split("\n## 1. A", 1)[0]
        assert len(set(links_into(zero, NOTES))) == 2
        page = lecture_page(lecture, render_map(lecture, secs, rows(3), [], points), md, False)
        at = re.findall(r'href="#(notes-course-logistics[^"]*)"', page)
        assert len(set(at)) == 2 and all(f'id="{t}"' in page for t in at)


def test_the_map_and_index_link_to_point_headings_after_logistics() -> None:
    secs, logistics, points = lecture_with_logistics()
    lecture = Lecture("C", 1, 1)
    notes = render_notes(lecture, secs, rows(4), logistics, points)
    the_map = render_map(lecture, secs, rows(4), [], points, (), logistics)
    assert links_into(the_map, NOTES) and set(links_into(the_map, NOTES)) <= anchors_of(notes)
    slugs = _point_anchors(points, EN, "github", [n.section for n in logistics])
    assert slugs == ["read_csv", "head", "inner-join"]


def test_a_lecture_with_only_logistics_has_notes() -> None:
    secs = sections("logistics", "chatter")
    logistics = [LogisticsNote("The exam is in week 11.", 1)]
    lecture = Lecture("C", 1, 1)
    md = render_notes(lecture, secs, rows(2), logistics, [])
    assert headings(md) == [f"## {EN.notes_logistics}", "## 1. Course logistics"]
    assert "- The exam is in week 11. (§1)" in md
    assert notes_file_failures(md, secs, [], EN, logistics) == []
    the_map = render_map(lecture, secs, rows(2), [], [], (), logistics)
    assert EN.study_in_notes.format(href=NOTES) in the_map


def test_inner_logistics_headings_are_not_counted_as_points() -> None:
    secs, logistics, points = lecture_with_logistics()
    md = render_notes(Lecture("C", 1, 1), secs, rows(4), logistics, points)
    assert notes_file_failures(md, secs, points, EN, logistics) == []
    swapped = md.replace("### head", "### tmp").replace("### read_csv", "### head")
    swapped = swapped.replace("### tmp", "### read_csv")
    assert notes_file_failures(swapped, secs, points, EN, logistics) == [
        "notes file: the headings are not the notes in the order taught"
    ]


def test_chinese_notes_continue_and_place_logistics_in_chinese() -> None:
    secs = sections("content", "content", "content")
    logistics = [LogisticsNote("下周有测验。", 2)]
    points = [point("Missing values（缺失值）", "NaN", 1), point("Joins（连接）", "inner", 2)]
    points += [point("Missing values（缺失值）", "fillna", 3)]
    md = render_notes(Lecture("C", 1, 1, language="zh"), secs, rows(3), logistics, points)
    assert headings(md) == [
        f"## {ZH.notes_logistics}",
        "## 1. Missing values（缺失值）",
        "### NaN",
        "## 2. Joins（连接）",
        "### inner",
        "## 3. 课程安排",
        "## 4. Missing values（缺失值）（接 1）",
        "### fillna",
    ]
    assert f"*接 [1. Missing values（缺失值）]({NOTES}#1-missing-values缺失值)*" in md
    assert (
        f"*后面接着讲：[4. Missing values（缺失值）（接 1）]({NOTES}#4-missing-values缺失值接-1)*"
        in md
    )
    assert f"- 01:00 · §2：[3. 课程安排]({NOTES}#3-课程安排)" in md
