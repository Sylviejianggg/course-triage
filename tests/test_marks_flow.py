"""Marking the rendered maps (M4), end to end on DEMO1000: render reads the marks first.

The recorded DEMO run gives w1l2 these levels: §1 ⚪ · §2-§5 🔴 · §6 graded · §7 ⚪ · §8 🟡.
"""

import hashlib
import re
from pathlib import Path

import pytest

from course_triage.cli import EXIT_OK, run_all, run_render
from course_triage.config import Config, Course
from course_triage.demo.build import cassette_dir, write_inbox
from course_triage.evals.checks import check_course
from course_triage.models import Label
from course_triage.renderers.obsidian import split_front_matter
from course_triage.store import connect
from course_triage.store.labels import labels_of


@pytest.fixture
def config(tmp_path: Path) -> Config:
    config = Config(
        data_dir=tmp_path / "data",
        courses=(Course("DEMO1000", "T1"),),
        output=tmp_path / "out",
        cassettes=cassette_dir(),
    )
    write_inbox(config.inbox_dir / "DEMO1000")
    assert run_all(config, {}, llm=True) == EXIT_OK
    return config


def path(config: Config, name: str) -> Path:
    return config.output_dir / "DEMO1000" / name


def set_level_cell(config: Config, section: int, cell: str) -> None:
    """Edit the Level cell of a § in w1l2's map, as a reader would in Obsidian."""
    file = path(config, "w1l2-map.md")
    text = file.read_text(encoding="utf-8")
    row = re.compile(rf"^(\| §{section} \|[^|]*\|[^|]*\|) [^|]* \|", re.MULTILINE)
    edited, count = row.subn(rf"\1 {cell} |", text)
    assert count == 1
    file.write_text(edited, encoding="utf-8")


def stored(config: Config) -> list[Label]:
    conn = connect(config.db_path)
    (transcript_id,) = conn.execute(
        "SELECT t.id FROM transcript t JOIN lecture l ON l.id = t.lecture_id WHERE l.seq = 2"
    ).fetchone()
    labels = labels_of(conn, transcript_id)
    conn.close()
    return labels


def is_ours(file: Path) -> bool:
    """Still a file render may update: its body matches its hash."""
    digest, body = split_front_matter(file.read_text(encoding="utf-8"))
    return digest == hashlib.sha256(body.encode()).hexdigest()


def test_words_become_labels_and_symbols(config: Config) -> None:
    set_level_cell(config, 3, "yellow")  # a correction, typed as a word (ADR 0018 revision)
    set_level_cell(config, 4, "红 考 Quiz 1")  # examined, typed in Chinese
    assert run_render(config) == EXIT_OK
    assert stored(config) == [
        Label(3, "correction", level="yellow"),
        Label(4, "examined", assessment="Quiz 1"),
    ]
    map_text = path(config, "w1l2-map.md").read_text(encoding="utf-8")
    assert "| 🟡 ✏️ |" in map_text and "| 🔴 📝 Quiz 1 |" in map_text
    assert "yellow |" not in map_text and "考" not in map_text
    assert is_ours(path(config, "w1l2-map.md"))


def test_marks_become_labels_and_the_map_is_rewritten_with_them(config: Config) -> None:
    set_level_cell(config, 3, "🟡")  # a correction
    set_level_cell(config, 4, "🔴 📝 Quiz 1")  # examined
    assert run_render(config) == EXIT_OK
    assert stored(config) == [
        Label(3, "correction", level="yellow"),
        Label(4, "examined", assessment="Quiz 1"),
    ]
    map_text = path(config, "w1l2-map.md").read_text(encoding="utf-8")
    assert "| 🟡 ✏️ |" in map_text and "| 🔴 📝 Quiz 1 |" in map_text
    assert is_ours(path(config, "w1l2-map.md"))  # rewritten: future renders update it
    # The notes and the index follow the corrected level.
    notes = path(config, "w1l2-notes.md").read_text()
    assert "*§3 · 🟡 · slides w1l2 p.3 · related: lab1*" in notes
    assert "| W1L2 | §3 | 🟡 |" in path(config, "index.md").read_text()
    # Layer 1 sees the marks as the stored ones.
    conn = connect(config.db_path)
    assert all(not c.failures for c in check_course(conn, "DEMO1000", "T1", config.output_dir))
    conn.close()
    # Rendering again changes nothing.
    assert run_render(config) == EXIT_OK
    assert path(config, "w1l2-map.md").read_text(encoding="utf-8") == map_text


def test_a_map_with_other_edits_is_kept_but_its_marks_still_count(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    set_level_cell(config, 4, "🔴 📝 Quiz 1")
    run_render(config)
    file = path(config, "w1l2-map.md")
    file.write_text(file.read_text(encoding="utf-8") + "\nMy own note.\n", encoding="utf-8")
    set_level_cell(config, 4, "🔴")  # the 📝 removed
    set_level_cell(config, 1, "🟡")
    capsys.readouterr()
    assert run_render(config) == EXIT_OK
    assert "kept: edited by you DEMO1000/w1l2-map.md" in capsys.readouterr().err
    assert stored(config) == [Label(1, "correction", level="yellow")]
    assert "My own note." in file.read_text(encoding="utf-8")


def test_a_mark_on_a_graded_row_is_reported_not_stored(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    set_level_cell(config, 6, "🔴 📝 Assignment 1")
    capsys.readouterr()
    run_render(config)
    assert "§6 is graded: always red, never marked; ignored" in capsys.readouterr().err
    assert stored(config) == []
    # The graded row goes back to 🔴, marked as graded: nothing was carried over.
    assert "| Assignment 1, task 2 (Graded) | 🔴 | Assessment info |" in path(
        config, "w1l2-map.md"
    ).read_text(encoding="utf-8")


def test_a_deleted_map_keeps_its_labels_and_comes_back_with_them(config: Config) -> None:
    set_level_cell(config, 3, "🟡")
    run_render(config)
    path(config, "w1l2-map.md").unlink()
    assert run_render(config) == EXIT_OK
    assert stored(config) == [Label(3, "correction", level="yellow")]
    assert "| 🟡 ✏️ |" in path(config, "w1l2-map.md").read_text(encoding="utf-8")


def test_other_text_in_a_level_cell_is_reported_before_it_is_dropped(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    set_level_cell(config, 8, "🟡 check this later")
    capsys.readouterr()
    assert run_render(config) == EXIT_OK
    err = capsys.readouterr().err
    assert "§8: 'check this later' is not a mark" in err
    assert "check this later" not in path(config, "w1l2-map.md").read_text(encoding="utf-8")


def test_a_map_that_is_not_utf8_is_kept_and_the_rest_is_still_rendered(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    # An editor saved the map in another encoding: render used to stop on it, and the
    # files after it (here w1l2's notes and the index) were never written.
    broken = path(config, "w1l1-map.md")
    damaged = broken.read_bytes() + b"\xff\xfe saved as Latin-1\n"
    broken.write_bytes(damaged)
    path(config, "w1l2-notes.md").unlink()
    path(config, "index.md").unlink()
    capsys.readouterr()
    assert run_render(config) == EXIT_OK
    err = capsys.readouterr().err
    assert "DEMO1000/w1l1-map.md: not UTF-8 text" in err
    assert broken.read_bytes() == damaged  # the reader's file is left as it is
    assert path(config, "w1l2-notes.md").is_file()
    assert path(config, "index.md").is_file()


def test_marks_alone_are_not_reported(config: Config, capsys: pytest.CaptureFixture[str]) -> None:
    set_level_cell(config, 3, "yellow ✏️")
    set_level_cell(config, 4, "🔴 exam Quiz 1")
    capsys.readouterr()
    assert run_render(config) == EXIT_OK
    assert "is not a mark" not in capsys.readouterr().err


def remove_row(config: Config, section: int) -> None:
    """Delete a § of w1l2's map, its whole table row, as a reader might in Obsidian."""
    file = path(config, "w1l2-map.md")
    text = file.read_text(encoding="utf-8")
    edited, count = re.subn(rf"^\| §{section} \|.*\n", "", text, flags=re.MULTILINE)
    assert count == 1
    file.write_text(edited, encoding="utf-8")


def test_a_removed_row_takes_its_marks_and_says_so(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    """Removing a row undoes its marks, as editing them away would: the file is the source
    of truth. Only the removal is said, since nothing else on the map shows it."""
    set_level_cell(config, 3, "🟡")
    set_level_cell(config, 4, "🔴 📝 Quiz 1")
    set_level_cell(config, 8, "🔴 📝 Final exam")
    assert run_render(config) == EXIT_OK
    remove_row(config, 3)
    remove_row(config, 5)  # no marks: nothing to say
    capsys.readouterr()
    assert run_render(config) == EXIT_OK
    err = capsys.readouterr().err
    assert "DEMO1000/w1l2-map.md: §3: row removed from the map; its marks were removed too" in err
    assert "§5" not in err
    assert stored(config) == [
        Label(4, "examined", assessment="Quiz 1"),
        Label(8, "correction", level="red"),
        Label(8, "examined", assessment="Final exam"),
    ]
    # Said once: the next render has nothing left to remove.
    assert run_render(config) == EXIT_OK
    assert "row removed" not in capsys.readouterr().err

    remove_row(config, 4)
    remove_row(config, 8)
    assert run_render(config) == EXIT_OK
    err = capsys.readouterr().err
    assert "§4, §8: rows removed from the map; their marks were removed too" in err
    assert stored(config) == []
