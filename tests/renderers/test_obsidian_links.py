"""Links Obsidian can follow to a heading (ADR 0024): the heading's text, encoded for a link.

Obsidian decodes the anchor and looks for a heading with that text in the target file, so each
test decodes every link the way it does and finds the heading.
"""

import re
from dataclasses import replace
from urllib.parse import unquote

import pytest

from course_triage.pipelines.index import IndexEntry
from course_triage.pipelines.notes import level_of
from course_triage.renderers.obsidian import (
    obsidian_anchor,
    render_index,
    render_map,
    render_notes,
)
from course_triage.renderers.strings import EN
from tests.renderers.test_chinese import zh_demo
from tests.renderers.test_obsidian import Demo, demo, links_into

KEYS = ("w1l1", "w1l2")


def headings_of(markdown: str) -> set[str]:
    return {h.strip() for h in re.findall(r"^#{1,6} (.+)$", markdown, re.MULTILINE)}


def lands(markdown: str, file: str, target: str) -> list[str]:
    """The links from ``markdown`` into ``file``; each must name a heading of ``target``."""
    anchors = links_into(markdown, file)
    assert anchors, f"no links into {file}"
    for a in anchors:
        assert unquote(a) in headings_of(target), a
        assert not re.search(r"[ ()<>\[\]#|^`]", a), a  # nothing left that ends a link early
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
    map_md = render_map(lecture, inp.sections, rows, key_points, points)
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
