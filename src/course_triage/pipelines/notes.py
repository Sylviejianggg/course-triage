"""Lecture notes: every knowledge point of one lecture, in lecture order (ADR 0015).

The model is given the transcript (graded sections too, written up only as the lecturer said
them: ADR 0030), this lecture's slides, this lecture's map, and the names of the course
documents. It returns the logistics
said in this lecture and a two-level tree: topics, then knowledge points. The program:

- rejects a broken structure (a § that does not exist, a range that runs backwards);
- flags references it cannot verify (evidence not on the cited line or outside the point's
  range, a slide page or a related document that was not given), as the map does, code that is
  not on the pages the point cites, and text that talks about our own inputs ("the map says",
  "line 12") instead of the subject;
- flags a weekday in the logistics that is neither said in the lecture nor on its slides:
  logistics cite no evidence line, and a wrong day costs a student a class or a deadline;
- puts the points in § order (ADR 0030 decision 11); a lecture with logistics and no point
  still has notes (decision 13);
- derives each point's level from the map, so notes and map always agree.

Copyright (ADR 0015): the notes are a summary in the model's own words; code and formulas from
the slides may be quoted with their page.
"""

import re
import sqlite3
from collections.abc import Collection, Sequence

from pydantic import BaseModel, Field

from course_triage.llm import LlmClient, LlmError, LlmRequest
from course_triage.llm.models import Effort
from course_triage.models import (
    DEFAULT_LANGUAGE,
    LEVELS,
    KnowledgePoint,
    LogisticsNote,
    MapRow,
    Material,
    Section,
    is_blank,
)
from course_triage.pipelines.clean import Cleaner
from course_triage.pipelines.language import CHINESE, CHINESE_TITLES
from course_triage.pipelines.map import (
    GRADED_RULE,
    Evidence,
    lecture_input,
    material_problems,
    quote_on_line,
)
from course_triage.pipelines.map_inputs import LectureInput, render_materials, render_transcript
from course_triage.store import transaction
from course_triage.store.maps import map_of
from course_triage.store.materials import course_documents
from course_triage.store.notes import add_notes, notes_of
from course_triage.store.sections import output_language_of

PURPOSE = "notes"
DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_EFFORT: Effort | None = None  # the model's default
MAX_TOKENS = 64_000

_SYSTEM = """\
You write lecture notes for a university student: every knowledge point of one lecture, in \
the order the lecture taught them, complete enough to study from without watching the \
recording. The student uses them to revise and to look things up later.

You are given the lecture transcript (speech recognition, so expect misheard words), grouped \
into numbered sections (§) of numbered lines; the slides for this lecture; the lecture map, \
which gives each section's priority and summary; and the names of the course documents.

{graded_rule}

Write:
- logistics: how the course runs, as said in this lecture: dates, deadlines, weights, exam \
format, rules, what to read or prepare. One short line each, with the § it was said in. What \
will be examined is not logistics: mark it with 💬 in the body of the point it is about. \
Say each thing once: dates, deadlines and weights go in logistics; what a task asks for, \
hints and reminders go in the body of the point they are about. A logistics line never \
repeats a point, and a point never repeats a logistics line.
- topics, in lecture order. Each topic is a title and its knowledge points. Each point has:
  - title: a short name a student would search for.
  - first_section and last_section: the § range it covers.
  - slides and pages: the slides name and pages that cover it, or null and [] if it was \
said only in class.
  - body: markdown. Write it all: definitions, rules, formulas and worked examples, in your \
own words; formulas from the slides may be copied exactly. Where the lecture compares several \
things on the same properties, use a table. Mark what the lecturer stressed with 💬, common \
mistakes with ⚠️, and anything said in class but not on the slides with 🎬.
  - evidence: one line number in the point's range and a short exact quote from that line \
(at most 15 words).
  - related: names of course documents that practise or examine this point; [] if none.

When the lecture teaches programming, the code is what the student must learn: show it, do \
not describe it. In the body of every point that rests on code, put the code that carries the \
idea in a fenced block, copied line for line from the pages the point cites (a page with In: \
and Out: is a notebook cell: its code and its output). Never retype, rename, tidy or comment \
it: explanation goes outside the block, and a line of just ... marks a gap. Leave out what \
teaches nothing: set-up, and code repeated unchanged. When code is refined step by step, show \
each step that changes the idea, and a bug next to its fix. Leave output out, unless the \
output is the point.

Every section that teaches something must be covered by at least one point; every red \
section of the map especially. Leave out chatter. Do not add anything the lecture did not \
teach. Write for the student: never mention the map, the transcript, line numbers or § \
numbers in the text you write; they belong only in the fields that ask for them. \
{language_rule}
"""

# The lines about the output language (ADR 0023); English as it always was.
_LANGUAGE_RULE = {
    "en": "Write in English; keep code, identifiers and quoted words exactly as given.",
    "zh": f"{CHINESE}\n{CHINESE_TITLES}",
}


def system_prompt(language: str = DEFAULT_LANGUAGE) -> str:
    return _SYSTEM.format(graded_rule=GRADED_RULE, language_rule=_LANGUAGE_RULE[language])


SYSTEM = system_prompt()


# Talk about our own inputs, which a student should never read in the notes. Narrow on purpose:
# "the transcript table" or "the map function" are subject matter in some courses. The Chinese
# half (ADR 0023) is as narrow: "地图" alone, or "字幕" in a course about video, stays allowed.
# Both halves apply to every language; neither can match the other's text.
_META = re.compile(
    r"\bthe (?:lecture )?map (?:says|shows|gives|lists|marks|rates)\b"
    r"|\b(?:lecture|transcript) lines?\b"
    r"|\blines? (?P<line>\d+(?:\s?(?:-|\u2013|to)\s?\d+)?)\b|§\s*\d+"
    r"|(?:讲次)?地图(?:上|里|中)?(?:说|显示|标|列出|给出|认为)"
    r"|(?:字幕|转录稿)(?:里|中|上|第)|第\s*(?P<row>\d+(?:\s*[-\u2013到至]\s*\d+)?)\s*行",
    re.IGNORECASE,
)


_FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})[^\n]*\n(.*?)(?:^[ \t]*\1[ \t]*$|\Z)", re.M | re.S)
ELIDED = "..."  # the one line of a code block that is not copied


def without_code(text: str) -> str:
    return _FENCE.sub("", text)


def meta_problems(text: str, what: str, own: Collection[int] | None = None) -> list[str]:
    """``own``: the transcript lines the text was written from. Bare line numbers outside them
    are subject matter: row 1 of an array, line 3 of a program. None: any number is flagged."""

    def ours(m: re.Match[str]) -> bool:
        numbers = [int(n) for n in re.findall(r"\d+", m["line"] or m["row"] or "")]
        if own is None or not numbers:
            return True
        return any(numbers[0] <= n <= numbers[-1] for n in own)

    return [
        f"{what}: mentions {m.group()!r}" for m in _META.finditer(without_code(text)) if ours(m)
    ]


_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_CHINESE_DAYS = "一二三四五六日"
# ASCII look-arounds, not \b: a Chinese character next to "Friday" is no word boundary.
_ENGLISH_DAY = re.compile(
    r"(?<![a-z])(?:(mon|tue|wed|thu|fri|sat|sun)(?:s|nes|rs|ur)?days?"
    r"|(mon|tue|wed|thu|fri)(?:s|rs?)?)(?![a-z])",
    re.IGNORECASE,
)
# "每周三次" is three times a week, "每周三" every Wednesday: what follows tells them apart.
_AMOUNT = (
    r"(?:[次节份场篇道堂天门遍页位百]|个(?!人)|题(?!目)|回(?!放)|小时|分钟|学[时分]|十(?![一二]?[点时])"
    r"|[到至]?[两一二三四五六七八九十\d]+(?:个|次|天|节|小时))"
)
_DAY = rf"(?:一(?![共起直样般些定测章旦切律])|[二三四五六]|日(?![程常期志均历]))(?!{_AMOUNT})"
_CHINESE_DAY = re.compile(rf"(?:周|星期|礼拜)(?:{_DAY}(?:[、/]{_DAY})*|天(?![天数气]))")
# In what the model was given, the same characters count however they are used: a day too many
# there only means one invented day is not flagged.
_GIVEN_SHORT = re.compile(r"(?<![A-Za-z])(Sat|Sun|SAT|SUN)(?![A-Za-z])")
_GIVEN_CHINESE = re.compile(rf"(?:周|星期|礼拜)([{_CHINESE_DAYS}天和及与\W]+)")


def _chinese_day(char: str) -> str:
    return "sun" if char == "天" else _DAYS[_CHINESE_DAYS.index(char)]


def weekdays(text: str) -> dict[str, str]:
    """Each weekday a note names -> how it is first written there. Left out when in doubt
    ("本周一起" may be "together this week"): a correct line must not be flagged."""
    days: dict[str, str] = {}
    for m in _ENGLISH_DAY.finditer(text):
        days.setdefault((m[1] or m[2]).lower(), m.group())
    for m in _CHINESE_DAY.finditer(text):
        first, *rest = re.split("[、/]", m.group())
        days.setdefault(_chinese_day(first[-1]), first)
        for char in rest:
            days.setdefault(_chinese_day(char), char)
    return days


def given_weekdays(text: str) -> set[str]:
    """Every weekday the lecture or its slides may name, read loosely."""
    days = {(m[1] or m[2]).lower() for m in _ENGLISH_DAY.finditer(text)}
    days |= {m[1].lower() for m in _GIVEN_SHORT.finditer(text)}
    for m in _GIVEN_CHINESE.finditer(text):
        days |= {_chinese_day(c) for c in m[1] if c in _CHINESE_DAYS + "天"}
    return days


def weekday_problems(text: str, given: Collection[str], what: str) -> list[str]:
    """``given``: the weekdays in what the model was given. The whole lecture counts, not only
    the cited §: a day is often said once and meant again later."""
    return [
        f"{what}: {written!r} is not said in the lecture or on its slides"
        for day, written in weekdays(text).items()
        if day not in given
    ]


def _squeeze(line: str) -> str:
    return " ".join(line.split())


def code_problems(
    body: str, name: str | None, pages: Sequence[int], slides: dict[str, Material]
) -> list[str]:
    """Code blocks must be copied from the cited pages, whitespace aside, line by line.

    PDF is left out: its extracted text does not keep code exact, so every block would look
    wrong.
    """
    material = slides.get(name) if name is not None else None
    if material is None or material.format == "pdf":
        return []
    cited = {
        _squeeze(line)
        for p in pages
        if 1 <= p <= len(material.pages)
        for line in material.pages[p - 1].splitlines()
    }
    copied = [
        _squeeze(line)
        for match in _FENCE.finditer(body)
        for line in match.group(2).splitlines()
        if line.strip() and _squeeze(line) != ELIDED
    ]
    missing = sum(line not in cited for line in copied)
    return [f"code: {missing} of {len(copied)} lines not on the cited pages"] if missing else []


class LogisticsOut(BaseModel):
    text: str
    section: int


class PointOut(BaseModel):
    title: str
    first_section: int
    last_section: int
    slides: str | None
    pages: list[int]
    body: str = Field(description="Markdown")
    evidence: Evidence
    related: list[str] = Field(description="Names of course documents, or empty")


class TopicOut(BaseModel):
    title: str
    points: list[PointOut]


class NotesOut(BaseModel):
    logistics: list[LogisticsOut]
    topics: list[TopicOut] = Field(description="In lecture order")


class NotesError(LlmError):
    pass


def render_map(rows: Sequence[MapRow]) -> str:
    out = ["<map>"]
    for r in rows:
        where = r.where_kind
        if r.where_kind == "slides":
            where = f"{r.where_material} p.{','.join(map(str, r.where_pages))}"
        out.append(f"§{r.section} {r.level} ({where}): {r.summary}")
    out.append("</map>")
    return "\n".join(out)


def render_document_names(documents: Sequence[Material]) -> str:
    names = "\n".join(f"{m.name} ({m.kind})" for m in documents)
    return f"<course_documents>\n{names}\n</course_documents>"


def build_request(
    inp: LectureInput,
    rows: Sequence[MapRow],
    model: str = DEFAULT_MODEL,
    effort: Effort | None = DEFAULT_EFFORT,
    language: str = DEFAULT_LANGUAGE,
) -> LlmRequest[NotesOut]:
    slides_only = LectureInput(inp.lines, inp.sections, inp.slides, (), ())
    parts = [p for p in (render_materials(slides_only),) if p]
    parts += [render_map(rows)]
    if inp.documents:
        parts.append(render_document_names(inp.documents))
    parts += [render_transcript(inp), "Write the notes for this lecture."]
    return LlmRequest(
        purpose=PURPOSE,
        model=model,
        system=system_prompt(language),
        prompt="\n\n".join(parts),
        output_type=NotesOut,
        max_tokens=MAX_TOKENS,
        effort=effort,
    )


def to_notes(out: NotesOut, inp: LectureInput) -> tuple[list[LogisticsNote], list[KnowledgePoint]]:
    logistics, points, _ = notes_and_repeats(out, inp)
    return logistics, points


def notes_and_repeats(
    out: NotesOut, inp: LectureInput
) -> tuple[list[LogisticsNote], list[KnowledgePoint], int]:
    """The notes, and how many points the reply gave more than once (each shown once)."""
    sections = {s.n: s for s in inp.sections}
    problems = []
    if not any(t.points for t in out.topics) and not out.logistics:
        problems.append("no knowledge points and no logistics")
    # Named by position, not title: the message reaches stderr and the scheduled run's log,
    # and titles are course content.
    for i, p in enumerate((p for t in out.topics for p in t.points), 1):
        span = f"knowledge point {i}: § range {p.first_section}..{p.last_section}"
        if p.first_section not in sections or p.last_section not in sections:
            problems.append(f"{span} is outside §1..§{len(sections)}")
        elif p.first_section > p.last_section:
            problems.append(f"{span} runs backwards")
        # the database refuses an empty one
        if is_blank(p.title):
            problems.append(f"{span} has no title")
        if is_blank(p.body):
            problems.append(f"{span} has no body")
    problems += [
        f"topic {i} has no title"
        for i, t in enumerate(out.topics, 1)
        if t.points and is_blank(t.title)
    ]
    if problems:
        raise NotesError(
            "invalid notes: " + "; ".join(problems) + ". The response is in the cassette; "
            "run again with mode 'record' to ask the model again"
        )

    heard = [line.text for line in inp.lines]
    shown = [page for m in inp.slides for page in m.pages]
    given = given_weekdays("\n".join(heard + shown))
    logistics = []
    for item in out.logistics:
        flags = [] if item.section in sections else [f"§{item.section} does not exist"]
        flags += meta_problems(item.text, "text")
        flags += weekday_problems(item.text, given, "text")
        if not is_blank(item.text):
            logistics.append(LogisticsNote(" ".join(item.text.split()), item.section, tuple(flags)))

    visible = inp.line_by_n()
    of = inp.section_of_line
    slides = {m.name: m for m in inp.slides}
    documents = {m.name for m in inp.documents}
    points = []
    topic_of: list[int] = []  # each point's topic, by position: two topics may share a title
    for i, t in enumerate(out.topics):
        for p in t.points:
            found: list[str] = []
            line = visible.get(p.evidence.line)
            if line is None:
                found.append(f"evidence: line {p.evidence.line} is not in the transcript sent")
            else:
                if not p.first_section <= of[line.n] <= p.last_section:
                    found.append(
                        f"evidence: line {line.n} is in §{of[line.n]}, outside "
                        f"§{p.first_section}..§{p.last_section}"
                    )
                if not quote_on_line(p.evidence.quote, line.text):
                    found.append(f"evidence: the quote is not on line {line.n}")
            if p.slides is not None or p.pages:
                found += material_problems(p.slides, p.pages, slides, "slides")
            found += code_problems(p.body, p.slides, p.pages, slides)
            found += [
                f"related: no document {name!r} was given"
                for name in p.related
                if name not in documents
            ]
            own = {n for n, s in of.items() if p.first_section <= s <= p.last_section}
            own.add(p.evidence.line)
            found += meta_problems(f"{p.title}\n{p.body}", "text", own)
            topic_of.append(i)
            points.append(
                KnowledgePoint(
                    topic=" ".join(t.title.split()),
                    title=" ".join(p.title.split()),
                    first_section=p.first_section,
                    last_section=p.last_section,
                    slides=p.slides,
                    # flagged above; the database refuses pages of no slides
                    pages=tuple(p.pages) if p.slides is not None else (),
                    body=p.body.strip(),
                    evidence_quote=p.evidence.quote,
                    evidence_ms=line.start_ms if line is not None else None,
                    related=tuple(p.related),
                    problems=tuple(found),
                )
            )
    points, repeats = _ordered_once(list(zip(topic_of, points, strict=True)))
    if not points and not logistics:  # blank ones dropped: stored empty, never asked again
        raise NotesError(
            "invalid notes: no knowledge points and no logistics. The response is in the "
            "cassette; run again with mode 'record' to ask the model again"
        )
    return logistics, points, repeats


def _ordered_once(
    points: Sequence[tuple[int, KnowledgePoint]],
) -> tuple[list[KnowledgePoint], int]:
    """Points, each with its topic's position, in § order (ADR 0030 decision 11): by first §,
    points that start in the same § as given. A topic the lecturer came back to is split there;
    the notes continue it under a new number.

    A copy that a reader could not tell apart (same topic title, title, body, § range, slides,
    pages and related documents) is shown once: the copy with the fewest problems. It is not
    flagged, as the point itself is fine; how many points were repeated is returned for the
    terminal. The same point for another part of the lecture stays, or that part would look
    uncovered."""
    copies: dict[tuple[object, ...], list[tuple[int, KnowledgePoint]]] = {}
    for t, p in points:
        seen = (
            *(p.topic, p.title, p.body),
            *(p.first_section, p.last_section, p.slides, p.pages, p.related),
        )
        copies.setdefault(seen, []).append((t, p))
    unique = []
    for same in copies.values():
        # The content of the first copy with the fewest problems, in the first copy's topic:
        # a later repeat of the topic must not pull the point away from its siblings.
        t = same[0][0]
        unique.append((t, min((p for _, p in same), key=lambda p: len(p.problems))))
    ordered = sorted(unique, key=lambda tp: tp[1].first_section)  # stable: ties as given
    return [p for _, p in ordered], sum(len(same) > 1 for same in copies.values())


def level_of(point: KnowledgePoint, rows: Sequence[MapRow]) -> str:
    """The highest map level among the § the point covers."""
    covered = [r.level for r in rows if point.first_section <= r.section <= point.last_section]
    return min(covered, key=LEVELS.index) if covered else "white"


def coverage_gaps(
    sections: Sequence[Section],
    rows: Sequence[MapRow],
    points: Sequence[KnowledgePoint],
    logistics: Sequence[LogisticsNote],
) -> tuple[list[int], list[int]]:
    """(content § with no point, red § with no notes): what "write it all" missed.

    A logistics § is written up as logistics lines, not points: a red one with a line from it
    has notes, even in notes with no point (ADR 0030 decision 13). So is a graded § where the
    lecturer only gave a deadline (decision 7). A content § needs a point,
    whatever logistics were said in it. A line or point with problems still counts: it is in the
    notes, marked ⚠️ and listed as unverified."""
    covered = {n for p in points for n in range(p.first_section, p.last_section + 1)}
    content = [s.n for s in sections if s.kind == "content" and s.n not in covered]
    kind = {s.n: s.kind for s in sections}
    noted = covered | {
        n.section for n in logistics if kind.get(n.section) in ("logistics", "graded")
    }
    red = {r.section for r in rows if r.level == "red"}  # graded § too (ADR 0030 decision 5)
    return content, sorted(n for n in red if n not in noted)


def notes_transcript(
    conn: sqlite3.Connection,
    llm: LlmClient,
    cleaner: Cleaner,
    course_id: int,
    transcript_id: int,
    week: int,
    seq: int,
    model: str = DEFAULT_MODEL,
    effort: Effort | None = DEFAULT_EFFORT,
) -> tuple[LectureInput, list[MapRow], list[LogisticsNote], list[KnowledgePoint], int]:
    """Write notes for one mapped transcript, unless it already has notes (then return those).
    The last value is how many points the reply gave more than once: 0 for stored notes."""
    mapped = map_of(conn, transcript_id)
    if mapped is None:
        raise ValueError(f"transcript {transcript_id} has no map yet; map it first")
    rows = mapped[0]
    inp = lecture_input(conn, cleaner, course_id, transcript_id, week, seq)
    inp = LectureInput(
        inp.lines, inp.sections, inp.slides, tuple(course_documents(conn, course_id)), ()
    )
    if existing := notes_of(conn, transcript_id):
        return inp, rows, *existing, 0
    language = output_language_of(conn, transcript_id)  # not the config: ADR 0023
    result = llm.call(build_request(inp, rows, model, effort, language))
    logistics, points, repeats = notes_and_repeats(result.output, inp)
    with transaction(conn):
        add_notes(conn, transcript_id, result.call.served_model, logistics, points)
    return inp, rows, logistics, points, repeats
