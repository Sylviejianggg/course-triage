"""Read-only HTML pages for readers without Obsidian (ADR 0019).

Per course, in ``html/``: ``w1l1.html`` (the map, then the notes: one lecture prints as one
PDF) and ``index.html``. Pages are converted from the rendered markdown, so the two never
disagree. Heading anchors keep the markdown's GitHub-style slugs, prefixed with the part of the
page they are in (``map-``, ``notes-``), and links between markdown files become links between
pages. Raw HTML in the text is escaped. Pages are self-contained: inline CSS, no scripts,
nothing fetched. They are rewritten on every render; the reader's marks live in the markdown.
"""

import html
import re
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import unquote

from markdown_it.token import Token

from course_triage.models import DEFAULT_LANGUAGE
from course_triage.renderers.obsidian import MARKDOWN, Lecture, Slugs, github_slug, unescape_tags
from course_triage.renderers.strings import Strings, strings_for

_LINK = re.compile(r"^(w\d+l\d+)-(map|notes)\.md(?:#(.*))?$")
NOTE_MARKER = "[!NOTE]"

STYLE = """\
body{font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif;
max-width:60rem;margin:0 auto;padding:1rem;color:#1f2328;background:#fff}
a{color:#0969da}
nav{font-size:.9rem}
table{border-collapse:collapse;display:block;overflow-x:auto;font-size:.9rem}
th,td{border:1px solid #d0d7de;padding:.3rem .5rem;text-align:left;vertical-align:top}
th{background:#f6f8fa}
blockquote{margin:1rem 0;padding:.5rem 1rem;border-left:.25rem solid #d0d7de;color:#59636e}
blockquote.note{border-color:#0969da;background:#f0f6ff;color:inherit}
code{font:.9em ui-monospace,SFMono-Regular,Menlo,monospace;background:#f6f8fa;padding:.1em .3em}
pre{background:#f6f8fa;padding:.75rem;overflow-x:auto}
pre code{padding:0}
@media print{
body{max-width:none;padding:0;font-size:11pt}
nav{display:none}
#notes{break-before:page}
table{display:table}
thead{display:table-header-group}
tr,pre,blockquote{break-inside:avoid}
a{color:inherit;text-decoration:none}
}"""


# The id of a heading by the Obsidian link through its parent: (parent's text, its text).
Nested = Mapping[tuple[str, str], str]


def page_href(href: str, here: str, nested: Mapping[str, Nested] | None = None) -> str:
    """Where a markdown link points among the pages; ``here`` is the key of this page.

    markdown-it percent-encodes the link, but a heading's id keeps its characters (a Chinese
    title, ADR 0023), so the anchor is decoded first. It is then made a GitHub anchor: an
    Obsidian link names the heading's text (ADR 0024), and a GitHub anchor stays as it is.
    A repeated heading's Obsidian link reaches the first one, as in Obsidian, unless it names
    a parent heading (``2.%20Topic#Title``): then ``nested``, by markdown file, says which.
    """
    if href == "index.md":
        return "index.html"
    match = _LINK.match(href)
    if match is None:
        return href
    key, part, anchor = match.groups()
    target = part
    if anchor:
        *parents, name = (unescape_tags(unquote(a)) for a in anchor.split("#"))
        file = (nested or {}).get(f"{key}-{part}.md", {})
        found = file.get((parents[-1], name)) if parents else None
        target = found or f"{part}-{github_slug(name)}"
    return f"#{target}" if key == here else f"{key}.html#{target}"


def _heading_ids(tokens: list[Token], part: str) -> list[tuple[int, str, str]]:
    """(level, text, id) of each heading: GitHub anchors, prefixed with ``part``."""
    slugs = Slugs()
    return [
        (int(t.tag[1]), tokens[i + 1].content, f"{part}-{slugs(tokens[i + 1].content)}")
        for i, t in enumerate(tokens)
        if t.type == "heading_open"
    ]


def nested_ids(markdown: str, part: str) -> Nested:
    """Where an Obsidian link through a parent heading lands in ``markdown``'s HTML: the first
    heading with the text among those under the parent."""
    ids: dict[tuple[str, str], str] = {}
    parents: list[tuple[int, str]] = []
    for level, written, id_ in _heading_ids(MARKDOWN.parse(markdown), part):
        text = unescape_tags(written)  # a link names the heading as it reads
        while parents and parents[-1][0] >= level:
            parents.pop()
        for _, parent in parents:
            ids.setdefault((parent.strip(), text.strip()), id_)
        parents.append((level, text))
    return ids


def _callout(inline: Token) -> bool:
    """Turn a ``> [!NOTE]`` paragraph into the note's own lines; False if it is not one."""
    children = inline.children or []
    if not children or children[0].content != NOTE_MARKER:
        return False
    rest = children[2:] if len(children) > 1 and children[1].type == "softbreak" else children[1:]
    for c in rest:
        if c.type == "softbreak":
            c.type, c.tag = "hardbreak", "br"
    inline.children = rest
    return True


def fragment(
    markdown: str, part: str, here: str, nested: Mapping[str, Nested] | None = None
) -> str:
    """One rendered markdown file as HTML, its anchors prefixed with ``part``; ``nested``: the
    files its links go into, as ``page_href`` takes them."""
    tokens = MARKDOWN.parse(markdown)
    ids = iter(_heading_ids(tokens, part))
    for i, t in enumerate(tokens):
        if t.type == "heading_open":
            t.attrSet("id", next(ids)[2])
        elif t.type == "blockquote_open" and tokens[i + 1].type == "paragraph_open":
            if _callout(tokens[i + 2]):
                t.attrSet("class", "note")
        elif t.type == "inline":
            for c in t.children or []:
                if c.type == "link_open":
                    c.attrSet("href", page_href(str(c.attrGet("href")), here, nested))
    return str(MARKDOWN.renderer.render(tokens, MARKDOWN.options, {}))


def _style(strings: Strings) -> str:
    """The page style; a language with its own fonts puts them before the default ones."""
    if not strings.html_fonts:
        return STYLE
    return STYLE + (
        "\nbody{font-family:-apple-system,BlinkMacSystemFont,"
        f'"Segoe UI",{strings.html_fonts},Helvetica,Arial,sans-serif}}'
    )


def _page(strings: Strings, title: str, nav: str, body: str) -> str:
    return (
        "<!doctype html>\n"
        f'<html lang="{strings.html_lang}">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{html.escape(title)}</title>\n<style>\n{_style(strings)}\n</style>\n</head>\n<body>\n"
        f"{nav}{body}</body>\n</html>\n"
    )


def lecture_page(lecture: Lecture, map_md: str, notes_md: str | None, index: bool) -> str:
    """The map and, once written, the notes of one lecture; ``index``: the course has one."""
    S = lecture.strings
    nav = f'<nav><a href="index.html">{html.escape(S.index_link)}</a></nav>\n' if index else ""
    nested = {} if notes_md is None else {f"{lecture.key}-notes.md": nested_ids(notes_md, "notes")}
    body = f'<section id="map">\n{fragment(map_md, "map", lecture.key, nested)}</section>\n'
    if notes_md is not None:
        # The notes link to their own headings too: §0, and a topic to where it continues.
        notes_html = fragment(notes_md, "notes", lecture.key, nested)
        body += f'<section id="notes">\n{notes_html}</section>\n'
    return _page(S, lecture.heading, nav, body)


def index_page(
    course: str,
    index_md: str,
    language: str = DEFAULT_LANGUAGE,
    notes: Mapping[str, str] | None = None,
) -> str:
    """``notes``: the notes markdown by lecture key, for links through a parent heading."""
    S = strings_for(language)
    title = S.index_title.format(course=course)
    nested = {f"{key}-notes.md": nested_ids(md, "notes") for key, md in (notes or {}).items()}
    return _page(S, title, "", fragment(index_md, "index", "index", nested))


def write_page(path: Path, text: str) -> None:
    """Write a page unless it already says exactly this.

    Bytes are compared, so a page saved in another encoding is replaced, not decoded.
    """
    if path.is_file() and path.read_bytes() == text.encode("utf-8"):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
