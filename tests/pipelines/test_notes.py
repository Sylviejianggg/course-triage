from dataclasses import replace
from typing import Any

import pytest

from course_triage.demo.build import answer_key
from course_triage.models import MapRow
from course_triage.pipelines.map import GRADED_RULE, Evidence, to_map
from course_triage.pipelines.map_inputs import LectureInput
from course_triage.pipelines.notes import (
    PURPOSE,
    SYSTEM,
    LogisticsOut,
    NotesError,
    NotesOut,
    PointOut,
    TopicOut,
    build_request,
    coverage_gaps,
    level_of,
    meta_problems,
    notes_and_repeats,
    to_notes,
    weekdays,
)
from tests.pipelines.test_map import BUILT, full_input
from tests.pipelines.test_map import reference as reference_map


def map_rows(key: str, inp: LectureInput) -> list[MapRow]:
    return to_map(reference_map(key, inp), inp)[0]


def reference(key: str, inp: LectureInput) -> NotesOut:
    """Notes that cover the answer key: one point per content and graded section (ADR 0030),
    logistics for the logistics ones."""
    of = inp.section_of_line
    logistics, topics = [], []
    for s in answer_key(BUILT[key])["sections"]:
        if s["kind"] == "logistics":
            logistics.append(
                LogisticsOut(text=" ".join(c[0] for c in s["concepts"]), section=s["n"])
            )
        if s["kind"] not in ("content", "graded"):
            continue
        line = next(
            line
            for line in inp.lines
            if of[line.n] == s["n"] and s["key_quote"].lower() in line.text.lower()
        )
        slides, pages = (
            (key, [int(s["where"][7:])]) if s["where"].startswith("slides:") else (None, [])
        )
        related = {
            "practice_lab": ["lab1" if key == "w1l1" else "lab2"],
            "past_exam": ["past_exam"],
        }
        point = PointOut(
            title=s["title"],
            first_section=s["n"],
            last_section=s["n"],
            slides=slides,
            pages=pages,
            body="Covers " + ", ".join(c[0] for c in s["concepts"]) + ".",
            evidence=Evidence(line=line.n, quote=s["key_quote"]),
            related=related.get(s["basis"][0], []),
        )
        topics.append(TopicOut(title=s["title"], points=[point]))
    return NotesOut(logistics=logistics, topics=topics)


def edit_point(out: NotesOut, index: int, **changes: Any) -> NotesOut:
    topics = list(out.topics)
    t = topics[index]
    topics[index] = t.model_copy(update={"points": [t.points[0].model_copy(update=changes)]})
    return out.model_copy(update={"topics": topics})


def test_points_are_put_in_section_order() -> None:
    """A reply in reverse order rendered §9 before §4. Points follow their first §, across
    topics (ADR 0030 decision 11); points that start in the same § keep the reply's order."""
    inp = full_input("w1l1")
    out = reference("w1l1", inp)
    expected = to_notes(out, inp)
    first, second, *rest = out.topics
    merged = first.model_copy(update={"points": [second.points[0], first.points[0]]})
    shuffled = out.model_copy(update={"topics": [*rest[::-1], merged]})
    logistics, points = to_notes(shuffled, inp)
    assert logistics == expected[0]
    assert [(p.first_section, p.title) for p in points] == sorted(
        (p.first_section, p.title) for p in expected[1]
    )
    same = first.points[0].model_copy(update={"title": "Second at §4"})
    tied = out.model_copy(
        update={"topics": [*rest, first.model_copy(update={"points": [first.points[0], same]})]}
    )
    _, points = to_notes(tied, inp)
    assert [p.title for p in points[:2]] == [first.points[0].title, "Second at §4"]


def test_a_topic_does_not_pull_a_later_point_ahead_of_another_topic() -> None:
    """Before ADR 0030 a topic kept its points together: §4, §9, then the other topic's §5."""
    inp = full_input("w1l1")
    out = reference("w1l1", inp)
    a, b, *_ = out.topics
    late = a.points[0].model_copy(
        update={"title": "Back to it", "first_section": 9, "last_section": 9}
    )
    topics = [a.model_copy(update={"points": [a.points[0], late]}), b]
    _, points = to_notes(out.model_copy(update={"topics": topics}), inp)
    assert [p.first_section for p in points] == sorted(p.first_section for p in points)
    assert points[-1].title == "Back to it"


def test_a_cleaner_copy_from_a_repeated_topic_takes_the_first_copys_place() -> None:
    """The first topic has a bad copy of its point; the reply repeats the topic with a good
    copy. The good one is kept, in the first copy's topic and place."""
    inp = full_input("w1l1")
    out = reference("w1l1", inp)
    a, b, *rest = out.topics
    good = a.points[0]
    bad = good.model_copy(update={"evidence": Evidence(line=0, quote="not said here")})
    sibling = b.points[0].model_copy(
        update={"title": "Sibling", "first_section": 9, "last_section": 9}
    )
    topics = [
        a.model_copy(update={"points": [bad, sibling]}),
        *rest,
        a.model_copy(update={"points": [good]}),
    ]
    _, points = to_notes(out.model_copy(update={"topics": topics}), inp)
    assert points[0].title == good.title and points[0].problems == ()
    assert [p.first_section for p in points] == sorted(p.first_section for p in points)
    assert sum(p.title == good.title for p in points) == 1


def test_two_topics_with_the_same_title_stay_apart() -> None:
    """Two "Examples" topics at §4 and §9 are not one topic: merging them would put §9 first."""
    inp = full_input("w1l1")
    out = reference("w1l1", inp)
    topics = list(out.topics)
    topics[0] = topics[0].model_copy(update={"title": "Examples"})
    topics[-1] = topics[-1].model_copy(update={"title": "Examples"})
    _, points = to_notes(out.model_copy(update={"topics": topics}), inp)
    assert [p.first_section for p in points] == sorted(p.first_section for p in points)


def test_copies_that_point_to_different_documents_are_both_kept() -> None:
    """Merging them would drop one copy's related documents from the notes and the index."""
    inp = full_input("w1l1")
    out = reference("w1l1", inp)
    first = out.topics[0]
    other = first.points[0].model_copy(update={"related": ["past_exam"]})
    topics = [first.model_copy(update={"points": [*first.points, other]}), *out.topics[1:]]
    _, points = to_notes(out.model_copy(update={"topics": topics}), inp)
    assert [p.related for p in points[:2]] == [tuple(first.points[0].related), ("past_exam",)]
    assert points[0].problems == points[1].problems == ()


def test_a_point_given_twice_is_shown_once_and_flagged() -> None:
    """The model repeated its first topic: same topic title, title, body and § range. The
    copies add nothing but repeated headings."""
    inp = full_input("w1l1")
    out = reference("w1l1", inp)
    expected = to_notes(out, inp)[1]
    topics = [*out.topics, out.topics[0], out.topics[0]]
    _, points = to_notes(out.model_copy(update={"topics": topics}), inp)
    assert [p.title for p in points] == [p.title for p in expected]
    assert [p.problems for p in points] == [()] * len(points)  # the point itself is fine
    assert notes_and_repeats(out.model_copy(update={"topics": topics}), inp)[2] == 1


def test_the_same_point_for_another_part_of_the_lecture_is_kept() -> None:
    """The lecturer came back to it: dropping the copy would leave that § without a point."""
    inp = full_input("w1l1")
    out = reference("w1l1", inp)
    later = out.topics[-1].points[0].last_section
    again = (
        out.topics[0].points[0].model_copy(update={"first_section": later, "last_section": later})
    )
    last = out.topics[-1]
    topics = [*out.topics[:-1], last.model_copy(update={"points": [*last.points, again]})]
    _, points = to_notes(out.model_copy(update={"topics": topics}), inp)
    assert [(p.title, p.first_section) for p in points].count((again.title, later)) == 1
    assert len(points) == len(to_notes(out, inp)[1]) + 1


def test_of_two_copies_the_one_that_checks_out_is_kept() -> None:
    inp = full_input("w1l1")
    out = reference("w1l1", inp)
    good = out.topics[0].points[0]
    bad = good.model_copy(update={"evidence": Evidence(line=0, quote="not said here")})
    first = out.topics[0].model_copy(update={"points": [bad, good]})
    _, points = to_notes(out.model_copy(update={"topics": [first, *out.topics[1:]]}), inp)
    assert points[0].problems == ()


@pytest.mark.parametrize("key", BUILT)
def test_notes_covering_the_answer_key_pass_every_check(key: str) -> None:
    inp = full_input(key)
    logistics, points = to_notes(reference(key, inp), inp)
    assert [p.problems for p in points] == [()] * len(points)
    assert [n.problems for n in logistics] == [()] * len(logistics)
    assert coverage_gaps(inp.sections, map_rows(key, inp), points, logistics) == ([], [])


def test_coverage_gaps_name_what_is_missing() -> None:
    inp = full_input("w1l1")
    out = reference("w1l1", inp)
    logistics, points = to_notes(out.model_copy(update={"topics": out.topics[2:]}), inp)
    # §4 and §5 had the first two points; §4 is red on the map
    assert coverage_gaps(inp.sections, map_rows("w1l1", inp), points, logistics) == ([4, 5], [4])


def red(rows: list[MapRow], *sections: int) -> list[MapRow]:
    return [replace(r, level="red") if r.section in sections else r for r in rows]


def test_a_red_logistics_section_has_notes_when_a_logistics_line_is_from_it() -> None:
    inp = full_input("w1l1")
    logistics, points = to_notes(reference("w1l1", inp), inp)
    rows = red(map_rows("w1l1", inp), 3)  # §3 is logistics, yellow on the map
    assert [n.section for n in logistics] == [2, 3]
    assert coverage_gaps(inp.sections, rows, points, logistics) == ([], [])
    # without the line from §3, the red §3 has no notes
    assert coverage_gaps(inp.sections, rows, points, logistics[:1]) == ([], [3])
    # a line with a problem is still in the notes (with ⚠️), as a point with one is
    flagged = [logistics[0], replace(logistics[1], problems=("meta: x",))]
    assert coverage_gaps(inp.sections, rows, points, flagged) == ([], [])


def test_logistics_lines_are_notes_even_without_points() -> None:
    # ADR 0030 decision 13: render writes a notes file for logistics alone, so the red
    # logistics §3 has notes; the red content § still need points.
    inp = full_input("w1l1")
    logistics, _ = to_notes(reference("w1l1", inp), inp)
    rows = red(map_rows("w1l1", inp), 3)
    assert coverage_gaps(inp.sections, rows, [], logistics)[1] == [4, 6, 7, 9]


def test_a_logistics_line_does_not_cover_a_content_section() -> None:
    # A content § needs a knowledge point; what was said about the course there is not one.
    inp = full_input("w1l1")
    out = reference("w1l1", inp)
    logistics, points = to_notes(out.model_copy(update={"topics": out.topics[1:]}), inp)
    aside = [*logistics, replace(logistics[0], section=4)]
    assert coverage_gaps(inp.sections, map_rows("w1l1", inp), points, aside) == ([4], [4])


def test_a_red_chatter_section_without_a_point_has_no_notes() -> None:
    inp = full_input("w1l1")
    logistics, points = to_notes(reference("w1l1", inp), inp)
    rows = red(map_rows("w1l1", inp), 1)  # §1 is chatter
    assert coverage_gaps(inp.sections, rows, points, logistics) == ([], [1])


def test_a_point_takes_the_highest_level_of_its_sections() -> None:
    inp = full_input("w1l1")
    rows = map_rows("w1l1", inp)
    _, points = to_notes(
        edit_point(reference("w1l1", inp), 1, first_section=5, last_section=6), inp
    )
    assert [r.level for r in rows[4:6]] == ["yellow", "red"]
    assert level_of(points[1], rows) == "red"
    assert level_of(points[0], rows) == "red"  # §4 alone


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"first_section": 12, "last_section": 12}, "outside §1..§9"),
        ({"first_section": 5, "last_section": 4}, "runs backwards"),
    ],
)
def test_a_broken_structure_is_rejected(changes: dict[str, int], problem: str) -> None:
    inp = full_input("w1l1")
    out = edit_point(reference("w1l1", inp), 1, **changes)
    with pytest.raises(NotesError, match=f"knowledge point 2: .*{problem}") as raised:
        to_notes(out, inp)
    # the message goes to the log: no course content in it
    assert out.topics[1].points[0].title not in str(raised.value)
    assert out.topics[1].title not in str(raised.value)


def test_notes_without_points_or_logistics_are_rejected() -> None:
    inp = full_input("w1l1")
    with pytest.raises(NotesError, match="no knowledge points and no logistics"):
        to_notes(NotesOut(logistics=[], topics=[]), inp)


def test_notes_with_only_logistics_are_kept() -> None:
    """ADR 0030 decision 13: a lecture that only ran the course still has notes."""
    inp = full_input("w1l1")
    out = reference("w1l1", inp)
    logistics, points = to_notes(out.model_copy(update={"topics": []}), inp)
    assert points == [] and logistics == to_notes(out, inp)[0]


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"title": " "}, "has no title"),
        ({"body": "　\n"}, "has no body"),  # a full-width space, as a Chinese answer may use
        ({"title": "\u200b\u2060"}, "has no title"),  # only zero-width characters
        ({"body": "\u200b\n\u2060"}, "has no body"),
    ],
)
def test_a_point_without_a_title_or_body_is_rejected(changes: dict[str, str], problem: str) -> None:
    """The database refuses an empty one: it must fail this lecture, not the whole run."""
    inp = full_input("w1l1")
    with pytest.raises(NotesError, match=f"knowledge point 2: .*{problem}"):
        to_notes(edit_point(reference("w1l1", inp), 1, **changes), inp)


def test_a_logistics_line_of_invisible_characters_is_dropped() -> None:
    inp = full_input("w1l1")
    out = reference("w1l1", inp)
    blank = LogisticsOut(text="\ufeff\u200b", section=out.logistics[0].section)
    logistics, _ = to_notes(out.model_copy(update={"logistics": [*out.logistics, blank]}), inp)
    assert logistics == to_notes(out, inp)[0]


@pytest.mark.parametrize("title", [" \t", "\ufeff"])
def test_a_topic_without_a_title_is_rejected(title: str) -> None:
    inp = full_input("w1l1")
    out = reference("w1l1", inp)
    topics = list(out.topics)
    topics[1] = topics[1].model_copy(update={"title": title})
    with pytest.raises(NotesError, match="topic 2 has no title"):
        to_notes(out.model_copy(update={"topics": topics}), inp)


def problems_of(key: str, index: int, **changes: Any) -> tuple[str, ...]:
    inp = full_input(key)
    _, points = to_notes(edit_point(reference(key, inp), index, **changes), inp)
    return points[index].problems


def test_unverifiable_references_are_flagged() -> None:
    assert problems_of("w1l1", 0, evidence=Evidence(line=0, quote="good morning everyone")) == (
        "evidence: line 0 is in §1, outside §4..§4",
    )
    assert problems_of("w1l1", 0, pages=[9]) == ("slides: 'w1l1' has no page 9 (1..6)",)
    assert problems_of("w1l1", 0, related=["exam-2019"]) == (
        "related: no document 'exam-2019' was given",
    )


def test_pages_without_slides_are_flagged_and_not_stored() -> None:
    """The database refuses pages with no slides named: flag them, keep the point, drop them."""
    inp = full_input("w1l1")
    _, points = to_notes(edit_point(reference("w1l1", inp), 0, slides=None, pages=[2]), inp)
    assert points[0].problems == ("slides: no material named",)
    assert points[0].pages == ()


CELLS = ("In:\nfor x in xs:\n    total += x\nOut:\n42", "In:\ntotal = 0")


def code_flags(
    body: str, pages: tuple[int, ...] = (1,), name: str | None = "w1l1", fmt: str = "ipynb"
) -> tuple[str, ...]:
    inp = full_input("w1l1")
    inp = replace(inp, slides=(replace(inp.slides[0], format=fmt, pages=CELLS),))
    out = edit_point(reference("w1l1", inp), 0, body=body, slides=name, pages=list(pages))
    return to_notes(out, inp)[1][0].problems


@pytest.mark.parametrize(
    "code",
    [
        "for x in xs:\n    total += x",
        "total += x",  # the indent of a fragment is not part of the code
        "for x in xs:\n\n    ...\n    total += x",
        "42",  # output is on the page too
    ],
)
def test_code_copied_from_the_cited_page_passes(code: str) -> None:
    assert code_flags(f"Add up.\n\n```python\n{code}\n```\n") == ()


@pytest.mark.parametrize(
    ("body", "pages", "problem"),
    [
        ("```python\nfor y in xs:\n    total += y\n```", (1,), "2 of 2"),
        ("```python\nfor x in xs:  # each item\n    total += x\n```", (1,), "1 of 2"),
        ("```python\ntotal = 0\n```", (1,), "1 of 1"),  # on a page the point does not cite
        ("```\nfor y in xs:\n", (1,), "1 of 1"),  # a block that never closes
    ],
)
def test_code_not_on_the_cited_pages_is_flagged(
    body: str, pages: tuple[int, ...], problem: str
) -> None:
    assert code_flags(body, pages) == (f"code: {problem} lines not on the cited pages",)


def test_code_is_only_checked_against_exact_text() -> None:
    changed = "```python\ntotal = 1\n```"
    assert code_flags(changed, fmt="pdf") == ()
    assert code_flags(changed, name=None, pages=()) == ()


def test_what_comes_from_a_graded_section_is_kept() -> None:
    """ADR 0030 decision 2: the model saw §6 of w1l2 and writes it up as taught."""
    inp = full_input("w1l2")
    out = reference("w1l2", inp)
    line = next(
        line.n
        for line in inp.lines
        if inp.section_of_line[line.n] == 6 and "point of the task" in line.text
    )
    invented = PointOut(
        title="Assignment 1 task 2",
        first_section=6,
        last_section=6,
        slides=None,
        pages=[],
        body="Due in week four. Read the part about duplicate trips.",
        evidence=Evidence(line=line, quote="deciding that is the point of the task"),
        related=[],
    )
    across = (
        out.topics[-1]
        .points[0]
        .model_copy(
            update={"title": "Across the walkthrough", "first_section": 5, "last_section": 8}
        )
    )
    out = out.model_copy(
        update={
            "logistics": [*out.logistics, LogisticsOut(text="Assignment 1 due week 4", section=6)],
            "topics": [*out.topics, TopicOut(title="A1", points=[invented, across])],
        }
    )
    logistics, points = to_notes(out, inp)
    assert [n.section for n in logistics if "Assignment" in n.text] == [6]
    (said,) = [p for p in points if p.title == "Assignment 1 task 2"]
    assert said.problems == ()
    spanning = [p for p in points if p.title == "Across the walkthrough"]
    assert [(p.first_section, p.last_section) for p in spanning] == [(5, 8)]  # that is fine


def test_notes_whose_points_are_all_on_graded_sections_are_kept() -> None:
    """ADR 0030: a graded § is taught like any other, so these are notes."""
    inp = full_input("w1l2")
    out = reference("w1l2", inp)
    on_graded = [
        t.model_copy(
            update={
                "points": [
                    p.model_copy(update={"first_section": 6, "last_section": 6}) for p in t.points
                ]
            }
        )
        for t in out.topics
    ]
    logistics, points = to_notes(out.model_copy(update={"topics": on_graded, "logistics": []}), inp)
    assert logistics == [] and {(p.first_section, p.last_section) for p in points} == {(6, 6)}


def test_request_has_slides_map_and_document_names_only() -> None:
    inp = full_input("w1l2")
    request = build_request(inp, map_rows("w1l2", inp))
    assert (request.purpose, request.system) == (PURPOSE, SYSTEM)
    assert '<slides name="w1l2"' in request.prompt
    assert "<map>\n§1 white (none):" in request.prompt
    assert (
        "<course_documents>\noutline (outline)\npast_exam (past_exam)\nlab1 (practice)"
        in request.prompt
    )
    assert "Question 1" not in request.prompt  # document contents stay out
    assert "<ed_thread" not in request.prompt
    assert "bike hire" in request.prompt  # graded lines sent too (ADR 0030)
    assert GRADED_RULE in request.system


@pytest.mark.parametrize(
    ("text", "problems"),
    [
        # w1l1 says Wednesday (the quiz) and Thursday (the next class), never another day.
        ("本周只有一次课（周一）。", ("text: '周一' is not said in the lecture or on its slides",)),
        (
            "The quiz closes on Friday.",
            ("text: 'Friday' is not said in the lecture or on its slides",),
        ),
        ("星期天截止。", ("text: '星期天' is not said in the lecture or on its slides",)),
        ("每周小测周三上午 11:59 截止。", ()),
        ("The quiz closes on Wednesday; the next class is on Thursday.", ()),
        # "once a week" and the like hold the characters of a weekday, not a weekday
        ("每周一次小测。", ()),
        ("每周五个小时，本周一共两讲，本周日程不变。", ()),
    ],
)
def test_a_weekday_nobody_said_is_flagged_in_logistics(
    text: str, problems: tuple[str, ...]
) -> None:
    inp = full_input("w1l1")
    out = reference("w1l1", inp).model_copy(
        update={"logistics": [LogisticsOut(text=text, section=3)]}
    )
    logistics, _ = to_notes(out, inp)
    assert logistics[0].problems == problems


@pytest.mark.parametrize(
    "shown",
    [
        "Test: Fri 30 Oct",
        "QUIZ DUE FRI 30 OCT",
        "截止时间Friday 5pm",
        "周一、三、五上课",
        "周五十点",
    ],
)
def test_a_weekday_on_the_slides_is_not_flagged(shown: str) -> None:
    """The model reads the slides too: a day given only there is not invented."""
    inp = full_input("w1l1")
    slides = replace(inp.slides[0], pages=(*inp.slides[0].pages, shown))
    out = reference("w1l1", inp).model_copy(
        update={"logistics": [LogisticsOut(text="期中测验在周五。", section=3)]}
    )
    logistics, _ = to_notes(out, replace(inp, slides=(slides, *inp.slides[1:])))
    assert logistics[0].problems == ()


@pytest.mark.parametrize(
    ("text", "days"),
    [
        ("小测周五十一点截止", ["周五"]),
        ("周三个人作业截止，周五直接提交", ["周三", "周五"]),
        ("周二题目发布，周四回放", ["周二", "周四"]),
        ("周一、三、五上课", ["周一", "三", "五"]),
        ("作业周天晚上截止", ["周天"]),
        ("在Friday截止", ["Friday"]),
        ("Due Fri 5 pm, not Tues", ["Fri", "Tues"]),
        # amounts a week, and words that start with the same characters
        ("每周三到四小时，每周五六个小时，每周三十分钟", []),
        ("每周一次，一周五天，每周三道题，每周一测", []),
        ("本周一共两讲，本周日程和本周日期不变，每周日志", []),
        ("Sat in person, closed book, about the Sun", []),
    ],
)
def test_weekdays_named_in_a_note(text: str, days: list[str]) -> None:
    assert list(weekdays(text).values()) == days


def test_text_about_our_own_inputs_is_flagged() -> None:
    inp = full_input("w1l1")
    out = reference("w1l1", inp)
    leaky = LogisticsOut(
        text="The map says quizzes are worth 20%; line 12 has the time.", section=3
    )
    out = edit_point(
        out.model_copy(update={"logistics": [leaky]}), 0, body="As §4 shows, use read_csv."
    )
    logistics, points = to_notes(out, inp)
    assert logistics[0].problems == ("text: mentions 'The map says'", "text: mentions 'line 12'")
    assert points[0].problems == ("text: mentions '§4'",)


def test_a_row_number_is_not_a_transcript_line() -> None:
    """Row 1 of an array ("第 1 行") or line 3 of a program is subject matter: only a number
    among the transcript lines of the point's own § reads as one of ours."""
    inp = full_input("w1l1")
    out = reference("w1l1", inp)
    point = out.topics[-1].points[0]
    of = inp.section_of_line
    own = [n for n, s in of.items() if point.first_section <= s <= point.last_section]
    assert min(own) > 3
    for body, problems in [
        ("`L[1, :]` 取第 1 行。", ()),
        ("The bug is on line 3 of the program.", ()),
        (f"见第 {own[0]} 行。", (f"text: mentions '第 {own[0]} 行'",)),
        (f"See line {own[-1]}.", (f"text: mentions 'line {own[-1]}'",)),
        # a range counts when any of it is ours
        (f"See lines 3-{own[0]}.", (f"text: mentions 'lines 3-{own[0]}'",)),
        (f"见第 3 到 {own[0]} 行。", (f"text: mentions '第 3 到 {own[0]} 行'",)),
        ("Lines 1 to 3 of the program open the file.", ()),
        ("The transcript line 3 says so.", ("text: mentions 'transcript line'",)),
        ("字幕第 1 行说过。", ("text: mentions '字幕第'",)),
    ]:
        _, points = to_notes(edit_point(out, len(out.topics) - 1, body=body), inp)
        assert points[-1].problems == problems, body

    # the line it cites is ours too, wherever that is
    cited = edit_point(
        out, len(out.topics) - 1, body="See line 0.", evidence=Evidence(line=0, quote="x")
    )
    assert "text: mentions 'line 0'" in to_notes(cited, inp)[1][-1].problems


@pytest.mark.parametrize(
    "text",
    [
        "Join the transcript table on student_id.",
        "Use the map function on each element.",
        "Lines of code are cheap.",
        "```python\nprint('line 12')  # § 3 of the spec\n```",
        # Chinese notes (ADR 0023): the same narrowness
        "对每个元素调用 map function（映射函数）。",
        "这张地图（map）用 GeoPandas 画出来。",
        "给视频加上字幕（subtitles）。",
        "```python\n# 第 3 行读取文件\n```",
    ],
)
def test_subject_matter_is_not_flagged_as_meta(text: str) -> None:
    assert meta_problems(text, "text") == []


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("地图显示这一节很重要。", "地图显示"),
        ("讲次地图上标了 🔴。", "讲次地图上标"),
        ("字幕里讲师说过这一点。", "字幕里"),
        ("见第 12 行。", "第 12 行"),
        ("见第12行的例子。", "第12行"),
        ("如 §4 所示，用 read_csv。", "§4"),
    ],
)
def test_chinese_text_about_our_own_inputs_is_flagged(text: str, found: str) -> None:
    assert meta_problems(text, "text") == [f"text: mentions {found!r}"]
