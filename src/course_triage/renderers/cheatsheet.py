"""Cheat sheet: which 📌 key points go on a fixed number of pages, and at what layout (ADR 0022).

Pure functions, no LLM and no database: the points come from ``store.cheatsheet``. The order
is fixed in code (decision 4): all 🔴 first; if they do not fit, shrink the layout in the order
font size → columns → margins, down to a floor; if 🔴 still do not fit, raise ``SheetOverflow``
saying by how much (never drop a 🔴). Then add 🟡 in lecture order until the next one does not
fit. ⚪ never goes on, nor a point from a logistics § or a graded § (ADR 0030 decision 10: a
📌 may quote what the lecturer said about graded work, but a cheat sheet is no place for it;
those left off are counted). A point with no level to take (no §, a § that does not exist, or a §
without a map row: in practice one cited only from the slides) counts as 🟡, except a 🫥, which
stays off: slide asides (NB boxes) land there and are rarely examined. Both are reported.
Whether points fit is an estimate (characters per page, 10% kept free), not a PDF.

The page model below is the simplest that lets every step of decision 4 add room; the numbers
are guesses to be checked against a real print-out, and each is a single constant.
"""

import html
import math
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from course_triage.models import DEFAULT_LANGUAGE, KEY_POINT_KINDS, SheetPoint
from course_triage.renderers.strings import strings_for

# A4 landscape, in millimetres.
PAGE_WIDTH_MM = 297.0
PAGE_HEIGHT_MM = 210.0
MM_PER_PT = 25.4 / 72

# The steps of decision 4.2, tried in this order; the last value of each is its floor.
FONT_SIZES_PT = (7.0, 6.5, 6.0)  # default 7pt, floor 6pt (ADR 0022)
COLUMNS = (4, 3)  # fewer columns: fewer gaps between them, so more room for text
MARGINS_MM = (10.0, 5.0)

COLUMN_GAP_MM = 4.0
CHAR_WIDTH_EM = 0.5  # average width of a Latin character in a sans-serif font
WIDE_CHAR_UNITS = 2  # a CJK character is about twice as wide (ADR 0023: Chinese output)
LINE_HEIGHT_EM = 1.2
MARKER_UNITS = 2  # the ⚠️ / 🫥 / bullet in front of each point
HEADING_UNITS = 20  # a lecture heading ('w1l1') with the space around it
SPARE = 0.10  # decision 4.8: keep 10% free, the estimate is rough


@dataclass(frozen=True, slots=True)
class Layout:
    font_pt: float
    columns: int
    margin_mm: float

    def chars_per_line(self) -> int:
        usable = PAGE_WIDTH_MM - 2 * self.margin_mm - (self.columns - 1) * COLUMN_GAP_MM
        char_mm = self.font_pt * MM_PER_PT * CHAR_WIDTH_EM
        return max(1, math.floor(usable / self.columns / char_mm))

    def lines_per_column(self) -> int:
        line_mm = self.font_pt * MM_PER_PT * LINE_HEIGHT_EM
        return max(1, math.floor((PAGE_HEIGHT_MM - 2 * self.margin_mm) / line_mm))

    def chars_per_page(self) -> int:
        return self.chars_per_line() * self.lines_per_column() * self.columns


def layouts() -> list[Layout]:
    """Every layout decision 4.2 tries, in order: font size down to its floor, then columns,
    then margins, each step keeping the earlier ones at their floor."""
    font, cols, margin = FONT_SIZES_PT[0], COLUMNS[0], MARGINS_MM[0]
    out = [Layout(font, cols, margin)]
    for font in FONT_SIZES_PT[1:]:
        out.append(Layout(font, cols, margin))
    for cols in COLUMNS[1:]:
        out.append(Layout(font, cols, margin))
    for margin in MARGINS_MM[1:]:
        out.append(Layout(font, cols, margin))
    return out


@dataclass(frozen=True, slots=True)
class Entry:
    kind: str  # one of KEY_POINT_KINDS
    text: str
    idx: int  # its place among the lecture's 📌, from 0


@dataclass(frozen=True, slots=True)
class Block:
    """The points of one lecture, formulas → ⚠️ → 🫥. Only the lecture is printed, no source."""

    week: int
    seq: int
    entries: tuple[Entry, ...]

    @property
    def lecture(self) -> str:
        return lecture_key(self.week, self.seq)


@dataclass(frozen=True, slots=True)
class Sheet:
    layout: Layout
    pages: int
    blocks: tuple[Block, ...]
    no_level: tuple[str, ...]  # 'w1l1 #3': points with no § to take a level from
    left_out: tuple[tuple[str, int], ...]  # ('w1l2', 2): 🟡 that did not fit, per lecture
    graded: tuple[tuple[str, int], ...]  # ('w1l2', 1): points from a graded §, per lecture
    used: int  # estimated characters, out of
    room: int  # what the pages hold at this layout, less the spare 10%


class SheetOverflow(Exception):
    """The 🔴 points do not fit even at the smallest layout (decision 4.3)."""

    def __init__(self, needed: int, room: int, pages: int, layout: Layout) -> None:
        self.needed, self.room, self.pages, self.layout = needed, room, pages, layout
        self.over = needed - room
        self.percent = math.ceil(100 * self.over / room)
        super().__init__(
            f"the 🔴 key points need about {needed} characters but {pages} page(s) hold about"
            f" {room} even at the smallest layout ({layout.font_pt:g}pt, {layout.columns}"
            f" columns, {layout.margin_mm:g}mm margins): about {self.over} too many"
            f" ({self.percent}% over)"
        )


def lecture_key(week: int, seq: int) -> str:
    return f"w{week}l{seq}"


def text_units(text: str) -> int:
    """Width of ``text`` in Latin characters: a wide (CJK) character counts as two."""
    return sum(WIDE_CHAR_UNITS if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def cost(points: Iterable[SheetPoint]) -> int:
    """Estimated characters ``points`` take: their text, a marker each, and a heading for each
    lecture. Lines left part-empty are what the 10% spare is for."""
    points = list(points)
    lectures = {(p.week, p.seq) for p in points}
    return sum(MARKER_UNITS + text_units(p.text) for p in points) + HEADING_UNITS * len(lectures)


def room(layout: Layout, pages: int) -> int:
    return math.floor(layout.chars_per_page() * pages * (1 - SPARE))


def level_of(point: SheetPoint) -> str:
    """Decision 3: the level of its § after corrections. A point with no level to take counts
    as 🟡, so it goes on only if there is room; a 🫥 counts as ⚪ (2026-11-21 revision)."""
    if point.section_kind is None or point.level is None:
        return "white" if point.kind == "forget" else "yellow"
    return point.level


def build_sheet(points: Sequence[SheetPoint], pages: int) -> Sheet:
    """Choose the layout and the points for ``pages`` pages. Raises ``SheetOverflow``."""
    if pages < 1:
        raise ValueError("a cheat sheet needs at least one page")
    usable = [p for p in points if p.section_kind not in ("logistics", "graded")]  # decision 2
    graded = _per_lecture(p for p in points if p.section_kind == "graded")
    ordered = sorted(usable, key=lambda p: (p.week, p.seq, p.idx))
    reds = [p for p in ordered if level_of(p) == "red"]
    yellows = [p for p in ordered if level_of(p) == "yellow"]  # ⚪: never (decision 4.5)
    no_level = tuple(
        f"{lecture_key(p.week, p.seq)} #{p.idx + 1}"
        for p in ordered
        if p.section_kind is None or p.level is None
    )

    tried = layouts()
    layout = next((lay for lay in tried if cost(reds) <= room(lay, pages)), None)
    if layout is None:
        smallest = tried[-1]
        raise SheetOverflow(cost(reds), room(smallest, pages), pages, smallest)

    chosen, space = list(reds), room(layout, pages)
    left: list[SheetPoint] = []
    for i, p in enumerate(yellows):  # decision 4.4: in lecture order, stop at the first misfit
        if cost([*chosen, p]) > space:
            left = yellows[i:]
            break
        chosen.append(p)

    return Sheet(
        layout=layout,
        pages=pages,
        blocks=_blocks(chosen),
        no_level=no_level,
        left_out=_per_lecture(left),
        graded=graded,
        used=cost(chosen),
        room=space,
    )


def _per_lecture(points: Iterable[SheetPoint]) -> tuple[tuple[str, int], ...]:
    """How many of ``points`` each lecture has, in lecture order."""
    counts: dict[str, int] = {}
    for p in sorted(points, key=lambda p: (p.week, p.seq, p.idx)):
        key = lecture_key(p.week, p.seq)
        counts[key] = counts.get(key, 0) + 1
    return tuple(counts.items())


def _blocks(points: Iterable[SheetPoint]) -> tuple[Block, ...]:
    by_lecture: dict[tuple[int, int], list[SheetPoint]] = {}
    for p in points:
        by_lecture.setdefault((p.week, p.seq), []).append(p)
    rank = {kind: i for i, kind in enumerate(KEY_POINT_KINDS)}  # formula → ⚠️ → 🫥
    return tuple(
        Block(
            week,
            seq,
            tuple(
                Entry(p.kind, p.text, p.idx)
                for p in sorted(by_lecture[(week, seq)], key=lambda p: (rank[p.kind], p.idx))
            ),
        )
        for week, seq in sorted(by_lecture)
    )


# What goes in front of each point on the page (MARKER_UNITS of room).
MARKERS = {"formula": "•", "mistake": "⚠️", "forget": "🫥"}
COLUMN_RULE = "0.2mm solid #888"  # the thin line between columns (decision 5)
FONTS = '-apple-system,BlinkMacSystemFont,"Helvetica Neue",Helvetica,Arial,sans-serif'

STYLE = """\
@page{{size:A4 landscape;margin:{margin}mm}}
body{{margin:0;font:{font}pt/{line} {fonts};color:#000;background:#fff}}
main{{column-count:{columns};column-gap:{gap}mm;column-rule:{rule}}}
p.note{{margin:0 0 .4em;font-style:italic}}
h2{{font-size:1em;margin:.3em 0 .1em;break-after:avoid}}
ul{{list-style:none;margin:0;padding:0}}
li{{margin:0;break-inside:avoid}}
li>span{{display:inline-block;width:1.4em}}"""


def sheet_name(first_week: int, last_week: int) -> str:
    """The file a cheat sheet for these weeks is written to, in the course's output folder."""
    return f"cheatsheet-w{first_week}-w{last_week}.html"


def render_sheet(
    sheet: Sheet,
    course: str,
    first_week: int,
    last_week: int,
    language: str = DEFAULT_LANGUAGE,
) -> str:
    """The cheat sheet as one self-contained HTML page (decision 5): A4 landscape, the columns
    and margins of ``sheet.layout``, a thin line between columns, inline CSS, no scripts and
    nothing fetched. Only the lecture keys are printed with the points: no pages, no §."""
    S = strings_for(language)
    lay = sheet.layout
    style = STYLE.format(
        margin=f"{lay.margin_mm:g}",
        font=f"{lay.font_pt:g}",
        line=f"{LINE_HEIGHT_EM:g}",
        fonts=f"{S.html_fonts},{FONTS}" if S.html_fonts else FONTS,
        columns=lay.columns,
        gap=f"{COLUMN_GAP_MM:g}",
        rule=COLUMN_RULE,
    )
    title = (
        S.cheatsheet_title_week.format(course=course, week=first_week)
        if first_week == last_week
        else S.cheatsheet_title.format(course=course, first=first_week, last=last_week)
    )
    body = [f'<p class="note">{html.escape(S.cheatsheet_note)}</p>', "<main>"]
    for block in sheet.blocks:
        body.append(f"<h2>{html.escape(block.lecture)}</h2>\n<ul>")
        body.extend(
            f"<li><span>{MARKERS[e.kind]}</span>{html.escape(e.text)}</li>" for e in block.entries
        )
        body.append("</ul>")
    body.append("</main>")
    return (
        "<!doctype html>\n"
        f'<html lang="{S.html_lang}">\n<head>\n<meta charset="utf-8">\n'
        f"<title>{html.escape(title)}</title>\n<style>\n{style}\n</style>\n</head>\n<body>\n"
        + "\n".join(body)
        + "\n</body>\n</html>\n"
    )
