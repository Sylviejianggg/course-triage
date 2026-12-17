"""How links are written (ADR 0024), end to end on DEMO1000: a change keeps the marks."""

from dataclasses import replace
from pathlib import Path

import pytest

from course_triage.cli import EXIT_OK, run_all, run_render
from course_triage.config import Config, Course
from course_triage.demo.build import cassette_dir, write_inbox
from course_triage.renderers.obsidian import github_slug
from course_triage.store.db import connect
from tests.renderers.test_html import Anchors
from tests.renderers.test_obsidian import links_into
from tests.renderers.test_obsidian_links import lands
from tests.test_marks_flow import is_ours, set_level_cell


@pytest.fixture
def config(tmp_path: Path) -> Config:
    config = Config(
        data_dir=tmp_path / "data",
        courses=(Course("DEMO1000", "T1"),),
        output=tmp_path / "out",
        cassettes=cassette_dir(),
        html=True,
        links="github",
    )
    write_inbox(config.inbox_dir / "DEMO1000")
    assert run_all(config, {}, llm=True) == EXIT_OK
    return config


def text(config: Config, name: str) -> str:
    return (config.output_dir / "DEMO1000" / name).read_text(encoding="utf-8")


def test_a_marked_map_takes_the_new_links(config: Config) -> None:
    assert "w1l2-notes.md#what-a-missing-value-is-nan)" in text(config, "w1l2-map.md")
    set_level_cell(config, 3, "🟡")  # a correction: the map now differs in its Level column
    assert run_render(replace(config, links="obsidian")) == EXIT_OK
    map_md = text(config, "w1l2-map.md")
    assert "| 🟡 ✏️ |" in map_md  # the mark was read and kept
    assert is_ours(config.output_dir / "DEMO1000" / "w1l2-map.md")  # rewritten, still ours
    notes_md = text(config, "w1l2-notes.md")
    lands(map_md, "w1l2-notes.md", notes_md)
    lands(notes_md, "w1l2-map.md", map_md)
    lands(text(config, "index.md"), "w1l2-notes.md", notes_md)


@pytest.mark.parametrize("links", ["obsidian", "github"])
def test_every_html_link_lands_in_either_style(config: Config, links: str) -> None:
    assert run_render(replace(config, links=links)) == EXIT_OK
    if links == "obsidian":
        assert "%20" in links_into(text(config, "w1l1-map.md"), "w1l1-notes.md")[0]
    folder = config.output_dir / "DEMO1000" / "html"
    pages = {p.name: Anchors(p.read_text(encoding="utf-8")) for p in folder.glob("*.html")}
    checked = 0
    for name, page in pages.items():
        for href in page.hrefs:
            target, _, anchor = href.partition("#")
            target = target or name
            assert target in pages, f"{name}: {href}"
            if anchor:
                assert anchor in pages[target].ids, f"{name}: {href}"
                checked += 1
    assert checked > 20


def test_html_index_reaches_a_repeated_title(config: Config) -> None:
    """A title w1l2's notes have twice: the index page lands on the second one too."""
    conn = connect(config.db_path)
    (tid,) = conn.execute(
        "SELECT t.id FROM transcript t JOIN lecture l ON l.id = t.lecture_id WHERE l.seq = 2"
    ).fetchone()
    titles = [
        t
        for (t,) in conn.execute(
            "SELECT title FROM knowledge_point WHERE transcript_id = ? ORDER BY idx", (tid,)
        )
    ]
    conn.execute(
        "UPDATE knowledge_point SET topic = 'More' WHERE transcript_id = ? AND idx >= 2", (tid,)
    )
    conn.execute(
        "UPDATE knowledge_point SET title = ? WHERE transcript_id = ? AND idx = 3", (titles[0], tid)
    )
    conn.commit()
    conn.close()
    assert run_render(replace(config, links="obsidian")) == EXIT_OK
    index = Anchors(text(config, "html/index.html"))
    assert f"w1l2.html#notes-{github_slug(titles[0])}-1" in index.hrefs
