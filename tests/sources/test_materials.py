import sqlite3
from collections.abc import Iterator
from importlib.resources import files
from pathlib import Path

import pytest

from course_triage.models import Material
from course_triage.sources.materials import (
    markdown_pages,
    scan_materials,
    sync_materials,
)
from course_triage.store import connect, transaction
from course_triage.store.courses import ensure_course
from course_triage.store.materials import course_documents, lecture_slides
from tests.sources.tiny_pdf import tiny_pdf

DEMO = files("course_triage.demo").joinpath("demo1000")


def write(path: Path, data: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(data, encoding="utf-8")
    return path


@pytest.fixture
def course_dir(tmp_path: Path) -> Path:
    """An inbox with DEMO1000's slides and documents, a PDF, and a few mistakes."""
    root = tmp_path / "inbox" / "DEMO1000"
    write(root / "slides" / "w1l1.md", DEMO.joinpath("slides", "w1l1.md").read_text("utf-8"))
    write(
        root / "slides" / "w1-intro.pdf", tiny_pdf(["Welcome to week 1", "NB: always look first"])
    )
    write(root / "slides" / "w2-scanned.pdf", tiny_pdf(["", ""]))
    write(root / "slides" / "week1.pdf", tiny_pdf(["x"]))
    write(root / "slides" / "w1l2-notes.txt", "x")
    write(root / "docs" / "outline" / "outline.md", DEMO.joinpath("outline.md").read_text("utf-8"))
    write(
        root / "docs" / "past_exams" / "2025.md", DEMO.joinpath("past_exam.md").read_text("utf-8")
    )
    write(root / "docs" / "readme.md", "x")
    write(root / "docs" / "lectures" / "x.md", "x")
    return root


def test_scan(course_dir: Path) -> None:
    scan = scan_materials(course_dir)
    got = sorted((m.kind, m.name, m.week, m.seq, m.format, len(m.pages)) for m in scan.materials)
    assert got == [
        ("outline", "outline", None, None, "md", 1),
        ("past_exam", "2025", None, None, "md", 1),
        ("slides", "w1-intro", 1, None, "pdf", 2),
        ("slides", "w1l1", 1, 1, "md", 6),
    ]
    assert sorted(scan.skipped) == [
        "DEMO1000/docs/lectures: put documents in one of docs/outline/, docs/past_exams/, "
        "docs/practice/",
        "DEMO1000/docs/readme.md: put documents in one of docs/outline/, docs/past_exams/, "
        "docs/practice/",
        "DEMO1000/slides/w1l2-notes.txt: only .pdf and .md are read",
        "DEMO1000/slides/w2-scanned.pdf: no text in this PDF (scanned pages are not supported)",
        "DEMO1000/slides/week1.pdf: name must start with w<week> or w<week>l<seq>",
    ]


def test_pdf_text_per_page(course_dir: Path) -> None:
    [pdf] = [m for m in scan_materials(course_dir).materials if m.format == "pdf"]
    assert pdf.pages == ("Welcome to week 1", "NB: always look first")


@pytest.mark.parametrize(
    ("name", "week", "seq"),
    [
        ("w4.pdf", 4, None),
        ("w4-relations.pdf", 4, None),
        ("w4l2-plpgsql.pdf", 4, 2),
        ("W10L1.md", 10, 1),
        ("w4_l2 notes.pdf", 4, None),
    ],
)
def test_slide_names(tmp_path: Path, name: str, week: int, seq: int | None) -> None:
    write(tmp_path / "C" / "slides" / name, tiny_pdf(["x"]) if name.endswith(".pdf") else "x")
    [m] = scan_materials(tmp_path / "C").materials
    assert (m.week, m.seq) == (week, seq)


def test_markdown_pages() -> None:
    assert markdown_pages("intro\n## Page 1\na\n## Page 2\nb\n") == ["a", "b"]
    assert markdown_pages("# One page\ntext\n") == ["# One page\ntext"]
    with pytest.raises(ValueError, match=r"numbered 1\.\.N"):
        markdown_pages("## Page 1\na\n## Page 3\nb")


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(tmp_path / "triage.db")
    with transaction(conn):
        ensure_course(conn, "DEMO1000", "T1")
    yield conn
    conn.close()


def names(materials: list[Material]) -> list[str]:
    return [m.name for m in materials]


def test_sync_and_query(conn: sqlite3.Connection, course_dir: Path) -> None:
    result = sync_materials(conn, 1, course_dir)
    assert (result.new, result.existing, len(result.skipped)) == (4, 0, 5)
    again = sync_materials(conn, 1, course_dir)
    assert (again.new, again.existing) == (0, 4)

    assert names(lecture_slides(conn, 1, 1, 1)) == ["w1-intro", "w1l1"]
    assert names(lecture_slides(conn, 1, 1, 2)) == ["w1-intro"]  # the week's slides only
    assert names(lecture_slides(conn, 1, 2, 1)) == []
    assert [(m.kind, m.name) for m in course_documents(conn, 1)] == [
        ("outline", "outline"),
        ("past_exam", "2025"),
    ]
    [w1l1] = [m for m in lecture_slides(conn, 1, 1, 1) if m.name == "w1l1"]
    assert w1l1.pages[3].startswith("# Dates")  # page 4


def test_an_edited_file_replaces_its_old_version(
    conn: sqlite3.Connection, course_dir: Path
) -> None:
    sync_materials(conn, 1, course_dir)
    write(course_dir / "slides" / "w1l1.md", "## Page 1\nCorrected slides\n")
    assert sync_materials(conn, 1, course_dir).new == 1
    [w1l1] = [m for m in lecture_slides(conn, 1, 1, 1) if m.name == "w1l1"]
    assert w1l1.pages == ("Corrected slides",)


def test_a_renamed_file_keeps_only_its_new_name(conn: sqlite3.Connection, course_dir: Path) -> None:
    """Renaming w1-intro to w1l2-intro narrows it from the whole week to lecture 2."""
    sync_materials(conn, 1, course_dir)
    old = course_dir / "slides" / "w1-intro.pdf"
    old.rename(course_dir / "slides" / "w1l2-intro.pdf")
    assert sync_materials(conn, 1, course_dir).new == 1
    assert names(lecture_slides(conn, 1, 1, 1)) == ["w1l1"]
    assert names(lecture_slides(conn, 1, 1, 2)) == ["w1l2-intro"]


def test_a_course_without_an_inbox(conn: sqlite3.Connection, tmp_path: Path) -> None:
    result = sync_materials(conn, 1, tmp_path / "nothing")
    assert (result.new, result.existing, result.skipped) == (0, 0, [])


@pytest.mark.parametrize(
    ("kind", "week", "seq", "problem"),
    [
        ("lecture_notes", None, None, "not in"),
        ("slides", None, None, "slides need a week"),
        ("outline", 3, None, "slides need a week"),
        ("slides", None, 2, "slides need a week"),
    ],
)
def test_material_checks_itself(kind: str, week: int | None, seq: int | None, problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        Material(kind, "x", week, seq, "md", "0" * 64, ("text",))
