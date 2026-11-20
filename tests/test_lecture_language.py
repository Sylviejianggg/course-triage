"""A lecture keeps the language it was segmented in (ADR 0023), end to end on DEMO1000.

The recorded DEMO run is English. Its w1l2 is then marked as segmented in Chinese, as if the
setting had been "zh" at the time; the configuration stays English throughout. The content
stays English (only a real run writes Chinese); what is tested is which language each step uses.
"""

import inspect
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from course_triage.cli import (
    EXIT_FAILED,
    EXIT_OK,
    run_all,
    run_map,
    run_notes,
    run_render,
    run_segment,
)
from course_triage.config import Config, Course
from course_triage.demo.build import cassette_dir, write_inbox
from course_triage.evals.checks import check_course
from course_triage.pipelines import map as map_
from course_triage.pipelines import notes, segment
from course_triage.pipelines.index import knowledge_index
from course_triage.renderers.strings import EN, ZH
from course_triage.store import connect
from tests.renderers.test_obsidian_links import lands


@pytest.fixture
def config(tmp_path: Path) -> Config:
    config = Config(
        data_dir=tmp_path / "data",
        courses=(Course("DEMO1000", "T1"),),
        output=tmp_path / "out",
        cassettes=cassette_dir(),
    )
    assert config.language == "en"
    write_inbox(config.inbox_dir / "DEMO1000")
    assert run_all(config, {}, llm=True) == EXIT_OK
    return config


def segmented_in_chinese(config: Config, *, drop: str | None = None) -> None:
    """Record w1l2 as segmented in Chinese; drop its map or notes so they are made again."""
    conn = connect(config.db_path)
    (tid,) = conn.execute(
        "SELECT t.id FROM transcript t JOIN lecture l ON l.id = t.lecture_id WHERE l.seq = 2"
    ).fetchone()
    conn.execute("UPDATE output_language SET language = 'zh' WHERE transcript_id = ?", (tid,))
    if drop is not None:
        conn.execute(f"DELETE FROM {drop} WHERE transcript_id = ?", (tid,))
    conn.close()


def spy(monkeypatch: pytest.MonkeyPatch, module: Any) -> list[str]:
    """Record the language of every request ``module`` builds."""
    real: Callable[..., Any] = module.build_request
    languages: list[str] = []

    def build_request(*args: Any, **kwargs: Any) -> Any:
        bound = inspect.signature(real).bind(*args, **kwargs)
        bound.apply_defaults()
        languages.append(bound.arguments["language"])
        return real(*args, **kwargs)

    monkeypatch.setattr(module, "build_request", build_request)
    return languages


def test_segmenting_asks_for_the_configured_language(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = Config(
        data_dir=tmp_path / "data",
        courses=(Course("DEMO1000", "T1"),),
        output=tmp_path / "out",
        cassettes=cassette_dir(),
        language="zh",
    )
    write_inbox(config.inbox_dir / "DEMO1000")
    assert run_all(config, {}, llm=False) == EXIT_OK  # import only
    languages = spy(monkeypatch, segment)
    assert run_segment(config, {}, mode="replay") == EXIT_FAILED  # no Chinese recording
    assert languages == ["zh", "zh"]


@pytest.mark.parametrize(
    ("module", "drop", "run"), [(map_, "lecture_map", run_map), (notes, "lecture_notes", run_notes)]
)
def test_map_and_notes_follow_the_lecture_not_the_setting(
    config: Config, monkeypatch: pytest.MonkeyPatch, module: Any, drop: str, run: Any
) -> None:
    segmented_in_chinese(config, drop=drop)
    languages = spy(monkeypatch, module)
    # No Chinese recording exists, so the replay fails: the request was not the English one.
    assert run(config, {}, mode="replay") == EXIT_FAILED
    assert languages == ["zh"]


def test_render_and_checks_use_each_lectures_language(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    segmented_in_chinese(config)
    capsys.readouterr()
    assert run_render(config) == EXIT_OK
    assert "DEMO1000: 1 of 2 lectures (w1l2) are not in the configured language 'en'" in (
        capsys.readouterr().out
    )
    out = config.output_dir / "DEMO1000"
    w1l1, w1l2 = (out / "w1l1-map.md").read_text(), (out / "w1l2-map.md").read_text()
    assert EN.map_note in w1l1 and ZH.map_note in w1l2
    assert ZH.notes_logistics in (out / "w1l2-notes.md").read_text()
    index = (out / "index.md").read_text()
    assert f"\n# {EN.index_title.format(course='DEMO1000')}\n" in index  # the setting's
    for key in ("w1l1", "w1l2"):  # Obsidian links, the default, name each lecture's headings
        notes_md = (out / f"{key}-notes.md").read_text()
        lands(index, f"{key}-notes.md", notes_md)
        lands((out / f"{key}-map.md").read_text(), f"{key}-notes.md", notes_md)
    # Layer 1 checks the Chinese files against the Chinese fixed text.
    conn = connect(config.db_path)
    checked = check_course(conn, "DEMO1000", "T1", config.output_dir)
    entries = knowledge_index(conn, 1)
    conn.close()
    assert {(e.seq, e.language) for e in entries} == {(1, "en"), (2, "zh")}
    assert [c.key for c in checked] == ["w1l1", "w1l2"]
    assert all(not c.failures for c in checked)


def test_no_notice_when_every_lecture_is_in_the_setting(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    assert run_render(config) == EXIT_OK
    assert "configured language" not in capsys.readouterr().out


def test_every_segmented_lecture_has_a_language(config: Config) -> None:
    conn: sqlite3.Connection = connect(config.db_path)
    rows = conn.execute(
        "SELECT DISTINCT s.transcript_id, o.language FROM section s"
        " LEFT JOIN output_language o USING (transcript_id)"
    ).fetchall()
    conn.close()
    assert [r["language"] for r in rows] == ["en", "en"]
