import hashlib
import re
from dataclasses import replace
from pathlib import Path

import pytest

from course_triage.evals.checks import map_file_failures
from course_triage.models import KeyPoint, KnowledgePoint, LogisticsNote, MapRow
from course_triage.pipelines.index import IndexEntry
from course_triage.pipelines.map import to_map
from course_triage.pipelines.map_inputs import LectureInput
from course_triage.pipelines.notes import level_of, to_notes
from course_triage.renderers.obsidian import (
    Lecture,
    Slugs,
    Written,
    clock,
    github_slug,
    render_index,
    render_map,
    render_notes,
    split_front_matter,
    write_file,
)
from tests.pipelines.test_map import full_input
from tests.pipelines.test_map import reference as reference_map
from tests.pipelines.test_notes import reference as reference_notes

Demo = tuple[
    Lecture, LectureInput, list[MapRow], list[KeyPoint], list[LogisticsNote], list[KnowledgePoint]
]


def demo(key: str) -> Demo:
    inp = full_input(key)
    rows, key_points = to_map(reference_map(key, inp), inp)
    logistics, points = to_notes(reference_notes(key, inp), inp)
    return Lecture("DEMO1000", 1, int(key[-1]), ""), inp, rows, key_points, logistics, points


def anchors_of(markdown: str) -> set[str]:
    slugs = Slugs()
    return {slugs(h) for h in re.findall(r"^#{1,6} (.+)$", markdown, re.MULTILINE)}


def links_into(markdown: str, file: str) -> list[str]:
    return re.findall(rf"\]\({re.escape(file)}#([^)]+)\)", markdown)


@pytest.mark.parametrize(
    ("ms", "text"), [(3_000, "00:03"), (125_000, "02:05"), (3_725_000, "1:02:05")]
)
def test_clock(ms: int, text: str) -> None:
    assert clock(ms) == text


@pytest.mark.parametrize(
    ("heading", "slug"),
    [
        ("Reading a CSV with pd.read_csv", "reading-a-csv-with-pdread_csv"),
        ("Selecting rows: loc vs iloc", "selecting-rows-loc-vs-iloc"),
        ("📌 Key points", "-key-points"),
        ("0. Course logistics & assessment", "0-course-logistics--assessment"),
    ],
)
def test_github_slug(heading: str, slug: str) -> None:
    assert github_slug(heading) == slug


def test_repeated_headings_get_numbered_anchors() -> None:
    slugs = Slugs()
    assert [slugs("Example"), slugs("Example"), slugs("Example")] == [
        "example",
        "example-1",
        "example-2",
    ]


@pytest.mark.parametrize("key", ["w1l1", "w1l2"])
def test_every_link_lands_on_a_heading(key: str) -> None:
    lecture, inp, rows, key_points, logistics, points = demo(key)
    map_md = render_map(lecture, inp.sections, rows, key_points, points)
    notes_md = render_notes(lecture, inp.sections, rows, logistics, points)
    targets = links_into(map_md, f"{key}-notes.md")
    assert targets  # the map does link into the notes
    assert set(targets) <= anchors_of(notes_md)
    assert set(links_into(notes_md, f"{key}-map.md")) <= anchors_of(map_md)


def test_the_map_page() -> None:
    lecture, inp, rows, key_points, _, points = demo("w1l2")
    md = render_map(lecture, inp.sections, rows, key_points, points)
    assert md.startswith(
        "# DEMO1000 · Week 1, lecture 2: map\n\n> [!NOTE]\n> **This map is a prediction**"
    )
    table = [line for line in md.splitlines() if re.match(r"\| §\d", line)]
    assert len(table) == len(rows)
    assert (  # the title is the model's, the mark the program's (ADR 0030 decision 4)
        "| §6 | 01:56 | Assignment 1 (Graded) | 🔴 | Assessment info "
        "| Assignment 1 | This row · [notes](w1l2-notes.md#assignment-1) |" in md
    )
    assert "| Past exam (past_exam) |" in md
    for heading in ("## 📌 Key points", "### 🫥 Easy to forget"):
        assert heading in md
    assert all(r.evidence_quote is None or r.evidence_quote not in md for r in rows)  # not shown
    assert "Unverified references" not in md


def test_a_point_spanning_a_graded_section_links_from_every_row_it_takes_in() -> None:
    """A graded row is a row like the others (ADR 0030): its notes are linked from it."""
    lecture, inp, rows, key_points, _, points = demo("w1l2")
    points[0] = replace(points[0], first_section=5, last_section=7)
    md = render_map(lecture, inp.sections, rows, key_points, points)
    for n in (5, 6):  # §7 is chatter, with nowhere to study it
        assert re.search(rf"^\| §{n} .*\[notes\]\(w1l2-notes\.md#", md, re.MULTILINE), n
    assert map_file_failures(md, inp.sections, rows) == []


def test_unverified_references_are_marked_and_listed() -> None:
    lecture, inp, rows, key_points, _, _ = demo("w1l1")
    rows[3] = replace(rows[3], problems=("evidence: the quote is not on line 9",))
    md = render_map(lecture, inp.sections, rows, key_points)
    assert re.search(r"^\| §4 .* ⚠️ \|", md, re.MULTILINE)
    assert md.rstrip().endswith("- §4: evidence: the quote is not on line 9")


def test_a_key_point_page_without_a_material_is_marked() -> None:
    # The page cannot be shown on its own: the ⚠️ and the list keep it from going unseen.
    lecture, inp, rows, key_points, _, _ = demo("w1l1")
    out = reference_map("w1l1", inp)
    point = out.key_points[0].model_copy(update={"material": None, "page": 99, "section": 4})
    _, key_points = to_map(out.model_copy(update={"key_points": [point]}), inp)
    md = render_map(lecture, inp.sections, rows, key_points)
    assert re.search(r"^- .* \(§4\) ⚠️$", md, re.MULTILINE)
    assert md.rstrip().endswith("source: page 99 given without a material")


def test_the_notes_say_which_sections_have_no_notes() -> None:
    """Sections that should have notes and have none (``coverage_gaps``) are named at the end,
    runs of § as a range; the red ones again in brackets."""
    lecture, inp, rows, _, logistics, points = demo("w1l1")
    md = render_notes(lecture, inp.sections, rows, logistics, points[:1])  # only §4
    line = (
        "No notes for these sections: §5\u2013§9 (🔴 §6\u2013§7, §9). Watch the recording for them."
    )
    assert md.count(line) == 1
    assert md.index("\n---\n") < md.index(line) < md.index("Before an exam, review")


def test_the_sections_without_notes_follow_the_corrected_map() -> None:
    # Levels are worked out when rendering (ADR 0015): a § the reader marks red shows as red.
    lecture, inp, rows, _, logistics, points = demo("w1l1")
    rows[7] = replace(rows[7], level="red")  # §8, content, white on the map
    md = render_notes(lecture, inp.sections, rows, logistics, points[:1])
    assert "No notes for these sections: §5\u2013§9 (🔴 §6\u2013§9). Watch" in md


def test_notes_covering_every_section_say_nothing_more() -> None:
    lecture, inp, rows, _, logistics, points = demo("w1l1")
    assert "No notes for" not in render_notes(lecture, inp.sections, rows, logistics, points)


def test_a_red_logistics_section_with_a_logistics_line_has_notes() -> None:
    # §3 is logistics: its notes are the logistics lines from it, not points.
    lecture, inp, rows, _, logistics, points = demo("w1l1")
    rows[2] = replace(rows[2], level="red")
    assert "No notes for" not in render_notes(lecture, inp.sections, rows, logistics, points)
    elsewhere = [n for n in logistics if n.section != 3]
    md = render_notes(lecture, inp.sections, rows, elsewhere, points)
    assert "No notes for these sections: §3 (🔴 §3). Watch" in md


def test_the_notes_page() -> None:
    lecture, inp, rows, _, logistics, points = demo("w1l2")
    md = render_notes(lecture, inp.sections, rows, logistics, points)
    assert "## 0. Course logistics & assessment" in md
    assert "not summarised" not in md  # no fixed line for a graded § (ADR 0030)
    # Written as taught, its § and level marked as graded (decision 4).
    assert "### Assignment 1\n\n*§6 · 🔴* (Graded)\n\n" in md
    assert "### What a missing value is\n\n*§2 · 🔴 · slides w1l2 p.2 · related: lab2*" in md


def test_the_index_is_grouped_by_topic_and_links_to_the_notes() -> None:
    entries, notes = [], {}
    for key in ("w1l1", "w1l2"):
        lecture, inp, rows, _, logistics, points = demo(key)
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
                not p.problems,
            )
            for p in points
        ]
    entries[0] = replace(entries[0], verified=False)
    entries[1] = replace(entries[1], graded=True)
    md = render_index("DEMO1000", entries)
    rows = re.findall(r"^\| ([^|]+) \| \[([^\]]+)\]", md, re.MULTILINE)
    assert len(rows) == len(entries)
    topics = [topic for topic, _ in rows]
    assert topics == sorted(topics, key=str.casefold)
    for key in ("w1l1", "w1l2"):
        assert set(links_into(md, f"{key}-notes.md")) <= anchors_of(notes[key])
    assert md.count(" ⚠️ |") == 1
    assert md.count(" (Graded)") == 1
    assert f"[{entries[1].title}](" in md.split(" (Graded)")[0].rsplit("\n", 1)[1]
    assert "| W1L2 |" in md  # no timetable: no lecture number
    numbered = render_index("DEMO1000", entries, lecture_number=lambda w, s: 10 * w + s)
    assert "| W1L2 (Lecture 12) |" in numbered and "| W1L2 |" not in numbered


def test_the_index_groups_a_topic_across_lectures_in_lecture_order() -> None:
    """ADR 0030 decision 11: topics A to Z, the same topic (ignoring case) together, and in a
    topic the points in the order they were taught; points taught together keep notes order."""

    def entry(topic: str, title: str, week: int, seq: int, section: int) -> IndexEntry:
        return IndexEntry(title, topic, week, seq, section, section, "red", None, (), (), True)

    entries = [
        entry("Missing values", "Zeta", 1, 2, 3),
        entry("Joins", "Inner join", 2, 1, 1),
        entry("Missing values", "Alpha", 1, 2, 5),
        entry("Missing values", "Beta", 1, 2, 5),
        entry("missing Values", "Gamma", 1, 1, 7),
        entry("Joins", "Anti join", 2, 1, 4),
    ]
    md = render_index("DEMO1000", entries)
    rows = re.findall(r"^\| ([^|]+) \| \[([^\]]+)\]", md, re.MULTILINE)
    assert rows == [
        ("Joins", "Inner join"),
        ("Joins", "Anti join"),
        ("missing Values", "Gamma"),
        ("Missing values", "Zeta"),
        ("Missing values", "Alpha"),
        ("Missing values", "Beta"),
    ]


def test_write_file_keeps_what_the_reader_edited(tmp_path: Path) -> None:
    path = tmp_path / "C" / "w1l1-map.md"
    lecture = Lecture("C", 1, 1)
    assert write_file(path, lecture, "C", "map", "# v1\n") is Written.NEW
    digest, body = split_front_matter(path.read_text())
    assert (digest, body) == (hashlib.sha256(b"# v1\n").hexdigest(), "# v1\n")
    assert write_file(path, lecture, "C", "map", "# v1\n") is Written.UNCHANGED
    assert write_file(path, lecture, "C", "map", "# v2\n") is Written.UPDATED
    path.write_text(path.read_text() + "\nMy own note.\n")
    assert write_file(path, lecture, "C", "map", "# v3\n") is Written.EDITED
    assert path.read_text().endswith("My own note.\n")


def test_write_file_never_touches_a_file_it_did_not_write(tmp_path: Path) -> None:
    path = tmp_path / "w1l1-map.md"
    path.write_text("# My own map\n")
    assert write_file(path, None, "C", "map", "# generated\n") is Written.FOREIGN
    assert path.read_text() == "# My own map\n"
