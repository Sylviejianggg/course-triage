"""Rendering in Simplified Chinese (ADR 0023): the fixed text changes, nothing else breaks.

The DEMO1000 data stays English; titles of knowledge points are given the "English（中文）"
form the Chinese notes will use, so the anchors are tested with Chinese in them.
"""

import re
from dataclasses import replace

import pytest

from course_triage.evals.checks import map_file_failures, notes_file_failures
from course_triage.pipelines.index import IndexEntry
from course_triage.pipelines.notes import level_of
from course_triage.renderers.html import STYLE, _style, index_page, lecture_page, page_href
from course_triage.renderers.obsidian import (
    github_slug,
    only_level_cells_differ,
    read_marks,
    render_index,
    render_map,
    render_notes,
    topic_sort_key,
)
from course_triage.renderers.strings import EN, ZH
from tests.renderers.test_html import Anchors
from tests.renderers.test_obsidian import Demo, anchors_of, demo, links_into

CHINESE = "（中文标题）"


def zh_demo(key: str) -> Demo:
    lecture, inp, rows, key_points, logistics, points = demo(key)
    points = [replace(p, title=p.title + CHINESE) for p in points]
    return replace(lecture, language="zh"), inp, rows, key_points, logistics, points


def rendered(key: str) -> tuple[Demo, str, str]:
    d = zh_demo(key)
    lecture, inp, rows, key_points, logistics, points = d
    map_md = render_map(lecture, inp.sections, rows, key_points, points)
    notes_md = render_notes(lecture, inp.sections, rows, logistics, points)
    return d, map_md, notes_md


@pytest.mark.parametrize("key", ["w1l1", "w1l2"])
def test_every_link_lands_on_a_heading(key: str) -> None:
    _, map_md, notes_md = rendered(key)
    targets = links_into(map_md, f"{key}-notes.md")
    assert targets
    assert set(targets) <= anchors_of(notes_md)
    back = links_into(notes_md, f"{key}-map.md")
    assert back == [github_slug(ZH.key_points)] == ["-本节要点"]
    assert set(back) <= anchors_of(map_md)


def test_the_fixed_text_is_chinese() -> None:
    _, map_md, notes_md = rendered("w1l2")
    assert map_md.startswith(
        "# DEMO1000 · 第 1 周第 2 讲 · 讲次地图\n\n> [!NOTE]\n> **这张地图是预测**"
    )
    assert ZH.map_header in map_md and f"## {ZH.key_points}" in map_md
    assert f"## {ZH.notes_logistics}" in notes_md
    english = (
        EN.map_header,
        EN.key_points,
        EN.notes_logistics,
        EN.graded_mark,
        "Recording §",
        "This row",
        "watch the recording",
        "Study it in",
    )
    for text in english:
        assert text not in map_md + notes_md, text


def test_a_document_named_in_the_evidence_column_takes_chinese_brackets() -> None:
    # Brackets as a Chinese input method types them; English keeps its own (tested there).
    _, map_md, _ = rendered("w1l2")
    assert "| 往年考题（past_exam） |" in map_md
    assert "往年考题 (" not in map_md


def test_a_graded_section_takes_the_chinese_mark() -> None:
    """ADR 0030 decision 4: the title is the model's; the mark is the program's."""
    (_, inp, _, _, _, _), map_md, notes_md = rendered("w1l2")
    graded = next(s for s in inp.sections if s.kind == "graded")
    row = next(line for line in map_md.splitlines() if line.startswith(f"| §{graded.n} |"))
    cells = [c.strip() for c in row.split("|")[1:-1]]
    assert (cells[2], cells[3]) == (f"{graded.title}（计分）", "🔴")
    assert re.search(rf"^\*§{graded.n} · 🔴[^*]*\*（计分）$", notes_md, re.MULTILINE)


def test_layer_one_checks_pass_on_chinese_files() -> None:
    (_, inp, rows, _, _, points), map_md, notes_md = rendered("w1l2")
    assert map_file_failures(map_md, inp.sections, rows, (), ZH) == []
    assert notes_file_failures(notes_md, inp.sections, points, ZH) == []
    # and they do read the language: English fixed text does not fit a Chinese file
    assert map_file_failures(map_md, inp.sections, rows, (), EN)
    assert notes_file_failures(notes_md, inp.sections, points, EN)


def test_citations_take_chinese_brackets() -> None:
    _, map_md, notes_md = rendered("w1l1")
    key_points = [line for line in map_md.splitlines() if line.startswith("- ")]
    assert "- x（§9）" in key_points
    assert any(line.endswith("（w1l1 p.4）") for line in key_points)
    logistics = notes_md.split(f"## 1. {ZH.notes_logistics_block}")[1].split("##")[0]
    assert re.search(r"^- .*（§\d+）$", logistics, re.MULTILINE)
    assert not re.search(r" \(§\d+\)", map_md + notes_md)


def test_layer_one_reads_the_chinese_graded_mark() -> None:
    """Decision 7 on a Chinese file: the mark it looks for is the Chinese one."""
    (_, inp, rows, _, logistics, points), map_md, notes_md = rendered("w1l2")
    n = next(s.n for s in inp.sections if s.kind == "graded")
    unmarked = map_md.replace("（计分）", "", 1)
    assert f"map file: graded §{n} is not marked as graded" in map_file_failures(
        unmarked, inp.sections, rows, (), ZH
    )
    bare = notes_md.replace("*（计分）", "*", 1)
    assert "notes file: 0 points marked as graded for 1 from graded §" in notes_file_failures(
        bare, inp.sections, points, ZH, logistics
    )


def test_marks_on_a_chinese_map_are_read() -> None:
    _, map_md, _ = rendered("w1l1")
    row = next(line for line in map_md.splitlines() if line.startswith("| §4 |"))
    level = row.split("|")[4]
    marked = map_md.replace(row, row.replace(level, " 🔴 ✏️ 📝 Quiz 1 "), 1)
    marks = read_marks(marked)
    assert (marks[4].level, marks[4].examined, marks[4].assessment) == ("red", True, "Quiz 1")
    assert only_level_cells_differ(marked, map_md)


def index_entries() -> tuple[list[IndexEntry], dict[str, str]]:
    entries, notes = [], {}
    for key in ("w1l1", "w1l2"):
        (lecture, _, rows, _, _, points), _, notes[key] = rendered(key)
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
                not p.problems,
            )
            for p in points
        ]
    return entries, notes


def test_the_index_is_grouped_by_topic_and_links_to_the_notes() -> None:
    entries, notes = index_entries()
    md = render_index("DEMO1000", entries, "zh")
    assert md.startswith("# DEMO1000 · 知识点索引\n") and ZH.index_header in md
    # Brackets as a Chinese input method types them (the English index has half-width ones)
    numbered = render_index("DEMO1000", entries, "zh", lecture_number=lambda w, s: s)
    assert "| W1L2（Lecture 2） |" in numbered
    topics = re.findall(r"^\| ([^|]+) \| \[", md, re.MULTILINE)
    assert topics and topics == sorted(topics, key=topic_sort_key)
    marked = render_index("DEMO1000", [replace(entries[0], graded=True)], "zh")
    assert f"[{entries[0].title}](" in marked and ")（计分） |" in marked
    for key in ("w1l1", "w1l2"):
        assert set(links_into(md, f"{key}-notes.md")) <= anchors_of(notes[key])


def test_chinese_topics_sort_by_the_english_term_in_their_brackets() -> None:
    # Titles start in Chinese (ADR 0023 decision 4); by character code they would come out as
    # Hash tables, Arrays, Linked lists.
    entries, _ = index_entries()
    topics = ["链表（Linked lists）", "哈希表（Hash tables）", "数组（Arrays）", "课程概览"]
    md = render_index("DEMO1000", [replace(entries[0], topic=t) for t in topics], "zh")
    found = re.findall(r"^\| ([^|]+) \| \[", md, re.MULTILINE)
    assert found == ["数组（Arrays）", "哈希表（Hash tables）", "链表（Linked lists）", "课程概览"]


def test_an_index_links_to_each_lectures_own_headings() -> None:
    """The index is in the configured language; a lecture keeps its own (ADR 0023)."""
    (lecture, inp, rows, _, logistics, points), _, _ = rendered("w1l1")
    # Titled like the English logistics heading: in English notes its anchor would get "-1".
    p = replace(points[0], title=EN.notes_logistics)
    notes_md = render_notes(lecture, inp.sections, rows, logistics, [p])
    entry = IndexEntry(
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
    md = render_index("DEMO1000", [entry], "en")
    assert md.startswith("# DEMO1000 · Knowledge index\n")
    assert links_into(md, "w1l1-notes.md") == [github_slug(EN.notes_logistics)]
    assert set(links_into(md, "w1l1-notes.md")) <= anchors_of(notes_md)


def test_chinese_html_pages() -> None:
    entries, _ = index_entries()
    pages = {"index.html": index_page("DEMO1000", render_index("DEMO1000", entries, "zh"), "zh")}
    for key in ("w1l1", "w1l2"):
        (lecture, *_), map_md, notes_md = rendered(key)
        pages[f"{key}.html"] = lecture_page(lecture, map_md, notes_md, index=True)
    page = pages["w1l1.html"]
    assert '<html lang="zh-Hans">' in page
    assert "<title>DEMO1000 · 第 1 周第 1 讲</title>" in page
    assert '<nav><a href="index.html">知识点索引</a></nav>' in page
    assert '"PingFang SC"' in page and "<script" not in page and "<link" not in page
    parsed = {name: Anchors(p) for name, p in pages.items()}
    checked = 0
    for name, p in parsed.items():
        for href in p.hrefs:
            target, _, anchor = href.partition("#")
            target = target or name
            assert target in parsed, f"{name}: {href}"
            if anchor:
                assert anchor in parsed[target].ids, f"{name}: {href}"
            checked += 1
    assert checked > 20


def test_english_pages_keep_their_style() -> None:
    assert _style(EN) == STYLE


def test_an_encoded_chinese_anchor_is_decoded() -> None:
    # markdown-it percent-encodes link targets; heading ids keep the characters
    assert page_href("w1l2-notes.md#x%E4%B8%AD%E6%96%87", "w1l1") == "w1l2.html#notes-x中文"


def test_the_notes_say_in_chinese_which_sections_have_no_notes() -> None:
    lecture, inp, rows, _, logistics, points = zh_demo("w1l1")
    md = render_notes(lecture, inp.sections, rows, logistics, points[:1])  # only §4
    assert md.count("这几节没有笔记：§5–§9（🔴 §6–§7、§9）。请看录播。") == 1
    assert "No notes for" not in md
