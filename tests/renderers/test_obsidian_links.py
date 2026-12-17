"""Links Obsidian can follow to a heading (ADR 0024): the heading's text, encoded for a link.

Obsidian decodes the anchor and looks for a heading with that text in the target file, so each
test decodes every link the way it does and finds the heading.
"""

import re
from collections.abc import Callable
from dataclasses import replace
from urllib.parse import unquote

import pytest

from course_triage.models import KnowledgePoint
from course_triage.pipelines.index import IndexEntry
from course_triage.pipelines.notes import level_of
from course_triage.renderers.html import index_page, lecture_page
from course_triage.renderers.obsidian import (
    Lecture,
    github_slug,
    obsidian_anchor,
    render_index,
    render_map,
    render_notes,
)
from course_triage.renderers.strings import EN
from tests.renderers.test_chinese import zh_demo
from tests.renderers.test_html import Anchors
from tests.renderers.test_obsidian import Demo, demo, links_into

KEYS = ("w1l1", "w1l2")


def headings_of(markdown: str) -> list[tuple[int, str]]:
    """(level, text) of each heading, in order."""
    found = re.findall(r"^(#{1,6}) (.+)$", markdown, re.MULTILINE)
    return [(len(hashes), text.strip()) for hashes, text in found]


def obsidian_target(anchor: str, markdown: str) -> int | None:
    """Which heading of ``markdown`` Obsidian opens for ``anchor``, by its place among them.

    The first heading with the anchor's text; ``Parent#Heading`` looks only under Parent.
    """
    *parents, name = (unquote(part) for part in anchor.split("#"))
    headings = headings_of(markdown)
    start, end = 0, len(headings)
    for parent in parents:
        at = next((i for i in range(start, end) if headings[i][1] == parent), None)
        if at is None:
            return None
        start = at + 1
        end = next((i for i in range(start, end) if headings[i][0] <= headings[at][0]), end)
    return next((i for i in range(start, end) if headings[i][1] == name), None)


def lands(markdown: str, file: str, target: str) -> list[str]:
    """The links from ``markdown`` into ``file``; each must name a heading of ``target``."""
    anchors = links_into(markdown, file)
    assert anchors, f"no links into {file}"
    for a in anchors:
        assert obsidian_target(a, target) is not None, a
        for part in a.split("#"):  # nothing left in a heading's text that ends a link early
            assert not re.search(r"[ ()<>\[\]#|^`]", part), a
    return anchors


@pytest.mark.parametrize(
    ("heading", "anchor"),
    [
        ("Inspecting data: head, info, describe", "Inspecting%20data:%20head,%20info,%20describe"),
        ("Reading a CSV（读取 CSV）", "Reading%20a%20CSV（读取%20CSV）"),  # Chinese stays readable
        ("📌 Key points", "📌%20Key%20points"),
        ("df[col] | x # (y)", "df%5Bcol%5D%20%7C%20x%20%23%20%28y%29"),
        ("5% `z` ^a", "5%25%20%60z%60%20%5Ea"),
    ],
)
def test_obsidian_anchor(heading: str, anchor: str) -> None:
    assert obsidian_anchor(heading) == anchor
    assert unquote(anchor) == heading


def obsidian(d: Demo) -> Demo:
    lecture, *rest = d
    return (replace(lecture, links="obsidian"), *rest)  # type: ignore[return-value]


@pytest.mark.parametrize("make", [demo, zh_demo], ids=["en", "zh"])
@pytest.mark.parametrize("key", KEYS)
def test_map_and_notes_link_to_heading_text(key: str, make: object) -> None:
    lecture, inp, rows, key_points, logistics, points = obsidian(make(key))  # type: ignore[operator]
    map_md = render_map(lecture, inp.sections, rows, key_points, points, (), logistics)
    notes_md = render_notes(lecture, inp.sections, rows, logistics, points)
    lands(map_md, f"{key}-notes.md", notes_md)
    back = lands(notes_md, f"{key}-map.md", map_md)
    assert [unquote(a) for a in back] == [lecture.strings.key_points]


def test_the_index_links_to_heading_text() -> None:
    entries, notes = [], {}
    for key in KEYS:
        lecture, inp, rows, _, logistics, points = obsidian(zh_demo(key))
        notes[key] = render_notes(lecture, inp.sections, rows, logistics, points)
        entries += [
            IndexEntry(
                p.title,
                p.topic,
                1,
                lecture.seq,
                p.first_section,
                p.last_section,
                level_of(p, rows),
                p.slides,
                p.pages,
                p.related,
                True,
                language="zh",
                logistics=tuple(n.section for n in logistics),
            )
            for p in points
        ]
    md = render_index("DEMO1000", entries, "en", "obsidian")
    for key in KEYS:
        lands(md, f"{key}-notes.md", notes[key])


def test_github_links_are_unchanged_by_default() -> None:
    lecture, inp, rows, _, logistics, points = demo("w1l1")
    assert lecture.links == "github"
    notes_md = render_notes(lecture, inp.sections, rows, logistics, points)
    assert "w1l1-map.md#-key-points)" in notes_md and EN.key_points == "📌 Key points"


def repeated_title() -> tuple[Demo, int, int]:
    """DEMO w1l1 in two topics, a point of the second titled as one of the first.

    Two topics may each have an "Example": Obsidian opens the first heading with a text."""
    lecture, inp, rows, key_points, logistics, points = obsidian(demo("w1l1"))
    points = [p if i < 3 else replace(p, topic="Selecting and more") for i, p in enumerate(points)]
    points[4] = replace(points[4], title=points[1].title)
    return (lecture, inp, rows, key_points, logistics, points), 1, 4


def point_heading(notes_md: str, i: int) -> int:
    """The place among the headings of the ``i``-th knowledge point's heading."""
    levels = [n for n, (level, _) in enumerate(headings_of(notes_md)) if level == 3]
    return levels[i]


def rendered_with_a_repeat(
    retitle: Callable[[list[KnowledgePoint]], None] = lambda _: None,
) -> tuple[str, str, str, str, int, int]:
    """Map, notes, index and the repeated title of ``repeated_title``, with the Obsidian links;
    ``retitle`` changes the points first."""
    (lecture, inp, rows, key_points, logistics, points), first, again = repeated_title()
    retitle(points)
    notes_md = render_notes(lecture, inp.sections, rows, logistics, points)
    map_md = render_map(lecture, inp.sections, rows, key_points, points, (), logistics)
    entries = [
        IndexEntry(
            p.title,
            p.topic,
            1,
            1,
            p.first_section,
            p.last_section,
            level_of(p, rows),
            p.slides,
            p.pages,
            p.related,
            True,
            logistics=tuple(n.section for n in logistics),
        )
        for p in points
    ]
    index_md = render_index("DEMO1000", entries, "en", "obsidian")
    return map_md, notes_md, index_md, points[first].title, first, again


def test_a_repeated_title_is_reached_through_its_topic() -> None:
    map_md, notes_md, index_md, title, first, again = rendered_with_a_repeat()
    reached = {obsidian_target(a, notes_md) for a in lands(map_md, "w1l1-notes.md", notes_md)}
    assert {point_heading(notes_md, first), point_heading(notes_md, again)} <= reached
    anchors = lands(index_md, "w1l1-notes.md", notes_md)
    title = obsidian_anchor(title)
    reaches = {obsidian_target(a, notes_md): a for a in anchors if a.endswith(title)}
    assert reaches.keys() == {point_heading(notes_md, first), point_heading(notes_md, again)}
    assert re.fullmatch(
        r"\d+\.%20Selecting%20and%20more#" + title, reaches[point_heading(notes_md, again)]
    )
    # A title said once keeps the plain link.
    assert all("#" not in a for a in anchors if not a.endswith(title))


def test_a_topic_heading_said_twice_is_not_a_way_in() -> None:
    """Obsidian looks under the first heading with the topic's text: when a title elsewhere is
    that text too, the link through it would open nothing, and the plain link opens the file."""

    def clash(points: list[KnowledgePoint]) -> None:
        points[0] = replace(points[0], title="5. Selecting and more")

    _, notes_md, index_md, title, _, _ = rendered_with_a_repeat(clash)
    assert "## 5. Selecting and more" in notes_md  # after "1. Course logistics"
    anchors = lands(index_md, "w1l1-notes.md", notes_md)
    assert obsidian_anchor(title) in anchors  # plain: Obsidian opens the first one


def test_html_follows_a_link_through_a_topic() -> None:
    """The HTML pages land where Obsidian does, on the second heading of a repeated title."""
    map_md, notes_md, index_md, title, _, _ = rendered_with_a_repeat()
    lecture = Lecture("DEMO1000", 1, 1, links="obsidian")
    pages = {
        "w1l1.html": Anchors(lecture_page(lecture, map_md, notes_md, index=True)),
        "index.html": Anchors(index_page("DEMO1000", index_md, notes={"w1l1": notes_md})),
    }
    for name, page in pages.items():
        for href in page.hrefs:
            target, _, anchor = href.partition("#")
            if anchor:
                assert anchor in pages[target or name].ids, f"{name}: {href}"
    again = f"notes-{github_slug(title)}-1"
    assert f"w1l1.html#{again}" in pages["index.html"].hrefs
    assert f"#{again}" in pages["w1l1.html"].hrefs
