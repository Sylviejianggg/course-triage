"""A "<" right before a letter reads as an HTML tag: Obsidian then shows the rest of the note as
code, and a "<T>" vanishes from the page. The renderer escapes it."""

import re
from dataclasses import replace

import pytest

from course_triage.evals.checks import map_file_failures, notes_file_failures
from course_triage.models import Label
from course_triage.pipelines.index import IndexEntry
from course_triage.renderers.html import fragment, nested_ids, page_href
from course_triage.renderers.obsidian import (
    escape_tags,
    only_level_cells_differ,
    read_marks,
    render_index,
    render_map,
    render_notes,
)
from tests.renderers.test_obsidian import demo

FORMULA = "The sum over i<j of a b = 12"
ESCAPED = "The sum over i\\<j of a b = 12"


@pytest.mark.parametrize(
    ("text", "escaped"),
    [
        (FORMULA, ESCAPED),
        ("a List<String>, </div> and <!-- x", "a List\\<String>, \\</div> and \\<!-- x"),
        ("i < j, 1<2, n<=m, a<-b", "i < j, 1<2, n<=m, a<-b"),  # no tag starts like this
        ("`i<j` but i<j", "`i<j` but i\\<j"),
        ("``a ` i<j`` then i<j", "``a ` i<j`` then i\\<j"),
        ("`List\n<T>` and i<j", "`List\n<T>` and i\\<j"),  # code may go on to the next line
        ("a lone ` and i<j\n\nnext ` one", "a lone ` and i\\<j\n\nnext ` one"),
        ("\\`i<j\\` and \\\\<j", "\\`i\\<j\\` and \\\\\\<j"),
        ("| a ` | i<j | ` |\n|---|---|---|", "| a ` | i\\<j | ` |\n|---|---|---|"),
        ("i<j\n```c\nif (i<n)\n```\ni<j", "i\\<j\n```c\nif (i<n)\n```\ni\\<j"),
        ("> ```c\n> if (i<n)\n> ```\n\ni<j", "> ```c\n> if (i<n)\n> ```\n\ni\\<j"),
        ("- ```c\n  if (i<n)\n  ```\n- i<j", "- ```c\n  if (i<n)\n  ```\n- i\\<j"),
        ("a\n\n    if (i<n)\n\ni<j", "a\n\n    if (i<n)\n\ni\\<j"),
        ("```c\ni<n\n````\ni<j", "```c\ni<n\n````\ni\\<j"),  # a longer fence closes too
        ("```x``` is code\n\ni<j", "```x``` is code\n\ni\\<j"),
        ("$\\sum_{i<j}$, $$a<b$$ and i<j", "$\\sum_{i<j}$, $$a<b$$ and i\\<j"),
        # a formula that markdown alone would read as a list, a heading or two paragraphs
        ("$$\nx\n+ \\sum_{i<j} a\n$$\ni<j", "$$\nx\n+ \\sum_{i<j} a\n$$\ni\\<j"),
        ("$$\nx<y\n=\nb\n\nz<w\n$$\n\ni<j", "$$\nx<y\n=\nb\n\nz<w\n$$\n\ni\\<j"),
        ("$$ never closed\n\n- i<j", "$$ never closed\n\n- i\\<j"),
        ("[$n i<j](a.md#$n%20i%3Cj)", "[$n i\\<j](a.md#$n%20i%3Cj)"),
        ("$5 for i<j, $6 for more", "$5 for i\\<j, $6 for more"),
        ("<https://example.com/a> [x](<a b.md>)", "<https://example.com/a> [x](<a b.md>)"),
        ("a\rb\r\n| i<j |\r\n|---|\r\n| i<j |", "a\rb\r\n| i\\<j |\r\n|---|\r\n| i\\<j |"),
        (ESCAPED, ESCAPED),  # never twice
    ],
)
def test_escape_tags(text: str, escaped: str) -> None:
    assert escape_tags(text) == escaped


def test_every_file_escapes_the_text_it_is_given() -> None:
    lecture, inp, rows, key_points, logistics, points = demo("w1l1")
    secs = [replace(inp.sections[0], title=FORMULA), *inp.sections[1:]]
    rows[0] = replace(rows[0], summary=FORMULA)
    key_points[0] = replace(key_points[0], text=FORMULA)
    logistics[0] = replace(logistics[0], text=FORMULA)
    points[0] = replace(points[0], topic=f"{FORMULA} 1", title=f"{FORMULA} 2", body=FORMULA)
    p = points[0]
    entry = IndexEntry(
        p.title, p.topic, 1, 1, p.first_section, p.last_section, "red", None, (), (), True
    )
    files = [
        render_map(lecture, secs, rows, key_points, points),
        render_notes(lecture, secs, rows, logistics, points),
        render_index("DEMO1000", [entry]),
    ]
    for md in files:
        assert ESCAPED in md
        assert not re.search(r"(?<!\\)<[A-Za-z]", md)
    # layer 1 still knows its own headings and rows
    assert map_file_failures(files[0], secs, rows) == []
    assert notes_file_failures(files[1], secs, points, logistics=logistics) == []


def test_marks_on_a_map_written_before_the_escape_are_kept() -> None:
    """Such a map differs from the new one in more than its Level cells, but not by its
    reader's hand: it is still read and rewritten."""
    lecture, inp, rows, key_points, _, points = demo("w1l1")
    rows[0] = replace(rows[0], summary=FORMULA)
    new = render_map(lecture, inp.sections, rows, key_points, points)
    old = new.replace("\\<", "<")
    assert old != new
    assert only_level_cells_differ(old, new)


def test_notes_written_before_the_escape_pass_layer_1() -> None:
    lecture, inp, rows, _, logistics, points = demo("w1l1")
    points[0] = replace(points[0], title="Over i<j")
    new = render_notes(lecture, inp.sections, rows, logistics, points)
    old = new.replace("\\<", "<")
    assert old != new
    assert notes_file_failures(old, inp.sections, points, logistics=logistics) == []


@pytest.mark.parametrize("typed", ["i<j quiz", "`a\\<b`"])
def test_an_assessment_with_a_tag_in_it_is_read_back_as_typed(typed: str) -> None:
    lecture, inp, rows, key_points, _, points = demo("w1l1")
    n = rows[0].section
    labels = [Label(section=n, kind="examined", assessment=typed)]
    md = render_map(lecture, inp.sections, rows, key_points, points, labels)
    assert read_marks(md)[n].assessment == typed
    assert map_file_failures(md, inp.sections, rows, labels) == []


def test_an_obsidian_link_still_lands_on_the_heading_in_html() -> None:
    md = escape_tags("## 1. Sums\n\n### Over i<j\n")
    assert nested_ids(md, "notes") == {("1. Sums", "Over i<j"): "notes-over-ij"}
    assert "<h3" in (out := fragment(md, "notes", "w1l1")) and "Over i&lt;j</h3>" in out


def test_a_title_the_model_escaped_itself_is_found_by_its_obsidian_link() -> None:
    md = "## 1. A\n\n### i\\<j\n\n## 2. B\n\n### i\\<j\n"
    nested = {"w1l1-notes.md": nested_ids(md, "notes")}
    href = "w1l1-notes.md#2.%20B#i%5C%3Cj"
    assert page_href(href, "w1l1", nested) == "#notes-ij-1"
