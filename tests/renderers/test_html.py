from html.parser import HTMLParser
from pathlib import Path

import pytest

from course_triage.renderers.html import (
    fragment,
    index_page,
    lecture_page,
    page_href,
    write_page,
)
from course_triage.renderers.obsidian import Lecture, split_front_matter

EXAMPLES = Path(__file__).parent.parent.parent / "examples" / "DEMO1000"


def example(name: str) -> str:
    _, body = split_front_matter((EXAMPLES / name).read_text(encoding="utf-8"))
    return body


def demo_pages() -> dict[str, str]:
    """The HTML pages of the committed DEMO1000 example, by file name."""
    pages = {"index.html": index_page("DEMO1000", example("index.md"))}
    for seq in (1, 2):
        key = f"w1l{seq}"
        pages[f"{key}.html"] = lecture_page(
            Lecture("DEMO1000", 1, seq),
            example(f"{key}-map.md"),
            example(f"{key}-notes.md"),
            index=True,
        )
    return pages


class Anchors(HTMLParser):
    def __init__(self, page: str) -> None:
        super().__init__()
        self.ids: set[str] = set()
        self.hrefs: list[str] = []
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if a.get("id"):
            self.ids.add(str(a["id"]))
        if tag == "a" and a.get("href"):
            self.hrefs.append(str(a["href"]))


@pytest.mark.parametrize(
    ("href", "here", "page"),
    [
        ("w1l1-notes.md#parsing-dates", "w1l1", "#notes-parsing-dates"),
        ("w1l1-notes.md", "w1l1", "#notes"),
        ("w1l1-map.md#-key-points", "w1l1", "#map--key-points"),
        ("w1l2-notes.md#x", "w1l1", "w1l2.html#notes-x"),
        ("w1l2-notes.md#x", "index", "w1l2.html#notes-x"),
        ("index.md", "w1l1", "index.html"),
        ("https://example.com/a.md", "w1l1", "https://example.com/a.md"),
    ],
)
def test_page_href(href: str, here: str, page: str) -> None:
    assert page_href(href, here) == page


def test_every_link_lands_on_an_anchor() -> None:
    pages = {name: Anchors(page) for name, page in demo_pages().items()}
    checked = 0
    for name, page in pages.items():
        for href in page.hrefs:
            target, _, anchor = href.partition("#")
            target = target or name
            assert target in pages, f"{name}: {href}"
            if anchor:
                assert anchor in pages[target].ids, f"{name}: {href}"
            checked += 1
    assert checked > 20  # the maps, notes and index do link to each other


def test_the_lecture_page() -> None:
    page = demo_pages()["w1l1.html"]
    assert page.startswith("<!doctype html>")
    assert "<title>DEMO1000 · Week 1, lecture 1</title>" in page
    assert page.index('<section id="map">') < page.index('<section id="notes">')
    assert '<nav><a href="index.html">Knowledge index</a></nav>' in page
    assert "<table>" in page and "<td>§4</td>" in page
    assert '<blockquote class="note">' in page and "[!NOTE]" not in page
    # self-contained: nothing runs, nothing is fetched
    assert "<script" not in page and "src=" not in page and "<link" not in page


def test_a_lecture_without_notes_or_index() -> None:
    page = lecture_page(Lecture("C", 2, 1), example("w1l1-map.md"), None, index=False)
    assert '<section id="notes">' not in page and "<nav>" not in page


def test_the_note_keeps_its_lines() -> None:
    out = fragment("> [!NOTE]\n> first\n> second\n\n> a quote\n> goes on\n", "map", "w1l1")
    assert '<blockquote class="note">\n<p>first<br />\nsecond</p>' in out
    assert "<blockquote>\n<p>a quote\ngoes on</p>" in out


def test_raw_html_in_the_text_is_escaped() -> None:
    out = fragment("Use <script>alert(1)</script> and `<b>`.\n", "notes", "w1l1")
    assert "<script>" not in out and "&lt;script&gt;" in out


def test_write_page_leaves_an_identical_page_alone(tmp_path: Path) -> None:
    path = tmp_path / "html" / "w1l1.html"
    write_page(path, "a")
    before = path.stat().st_mtime_ns
    write_page(path, "a")
    assert path.stat().st_mtime_ns == before
    write_page(path, "b")
    assert path.read_text() == "b"


def test_write_page_replaces_a_page_that_is_not_utf8(tmp_path: Path) -> None:
    # A page saved in another encoding used to stop the whole render with a traceback.
    path = tmp_path / "html" / "w1l1.html"
    path.parent.mkdir()
    path.write_bytes(b"<p>caf\xe9</p>")
    write_page(path, "<p>café</p>")
    assert path.read_text(encoding="utf-8") == "<p>café</p>"
