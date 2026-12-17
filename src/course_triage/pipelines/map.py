"""The lecture map: a priority for every §, and 📌 key points (design §6; ADR 0004, 0011, 0016).

The model returns one row per section and a list of key points. The program then checks what
it can, the same way segmentation does:

- **Structure** (raises ``MapError``): every § has exactly one row, no row names a § that does
  not exist. A broken structure is not repaired.
- **References** (recorded as ``problems``, never raised): the evidence quote is on the cited
  line and that line is in the row's §; slide names and pages exist; a basis that needs a
  source names a document, the lecture's slides (they can hold an exercise, a past exam
  question or assessment details) or an Ed thread the model was given. One wrong reference
  does not throw the map away: it is flagged, shown with ⚠️, and counted by the evaluation
  (design §7).
- **Graded sections** are written as the lecturer taught them (ADR 0030): the model writes
  the row's summary, where to study it and its evidence, checked as any other; the program sets
  the level to 🔴 and the basis to the assessment, as the rule is "always red" and the database
  insists. Key points may cite a graded §; the cheat sheet leaves them off (``cheatsheet``).
"""

import re
import sqlite3
from collections.abc import Sequence
from difflib import SequenceMatcher
from typing import Literal

from pydantic import BaseModel, Field

from course_triage.llm import LlmClient, LlmError, LlmRequest
from course_triage.llm.models import Effort
from course_triage.models import (
    DEFAULT_LANGUAGE,
    KeyPoint,
    MapRow,
    Material,
    is_blank,
)
from course_triage.pipelines.clean import Cleaner
from course_triage.pipelines.language import CHINESE
from course_triage.pipelines.lines import to_lines
from course_triage.pipelines.map_inputs import (
    LectureInput,
    render_ed,
    render_materials,
    render_transcript,
)
from course_triage.store import transaction
from course_triage.store.ed import staff_threads
from course_triage.store.maps import add_map, map_of
from course_triage.store.materials import course_documents, lecture_slides
from course_triage.store.sections import output_language_of, sections_of
from course_triage.store.transcripts import segments_of

PURPOSE = "map"
DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_EFFORT: Effort | None = None  # the model's default
MAX_TOKENS = 64_000
QUOTE_MATCH = 0.9  # share of the quote's characters found, in order, on the cited line
SOURCED_BASES = {
    "assessment_info": "outline",
    "past_exam": "past_exam",
    "practice_lab": "practice",
    "ed_staff": "ed",
}

_SYSTEM = """\
You make a lecture map for a university student: for every section of one lecture, how likely \
it is to be examined, why you think so, and where to study it. The map is a prediction that \
helps the student decide what to study first. It never tells them to skip anything.

You are given the lecture transcript (speech recognition, so expect misheard words), grouped \
into numbered sections (§) of numbered lines; the slides for this lecture; course documents \
(outline, past exams, practice and lab tasks); and posts written by the course staff on the \
Ed discussion board.

{graded_rule} A graded section's row is always red, with assessment_info as its basis.

For every section, write one row:
- section: the § number.
- level:
  - red: likely to be examined; study it first. When unsure, choose red.
  - yellow: know the idea; go deeper if there is time.
  - white: low priority; may still be examined, study it last. Use white for chatter.
- basis, the strongest reason for the level:
  - lecturer_quote: the lecturer says it matters, will be examined, or is a common mistake.
  - assessment_info: the course outline or an assessment description covers it.
  - past_exam: a past exam asks about it.
  - practice_lab: a practice or lab task uses it.
  - ed_staff: a staff post on Ed says it matters.
  - inferred: your own judgement, with none of the above.
- basis_source: for assessment_info, past_exam and practice_lab, the name of the document; \
for ed_staff, "ed:" and the thread id (for example "ed:501"); otherwise null.
- summary: {summary_sentence} saying what the section teaches, specific enough to study \
from (name the function, rule or definition). For logistics, state the facts (dates, \
weights, rules).
- where, the best place to study it:
  - slides: give the slides name and the page numbers that cover it.
  - this_row: said only in class and not in the slides; the summary must then hold the \
whole point.
  - transcript: only the recording does it justice (a long worked example, a demonstration).
  - none: nothing to study (chatter).
- evidence: one line number from this section and a short exact quote from that line (at \
most 15 words) that supports the summary or the level.

Then write key points, what to review before an exam:
- formula: formulas, theorems, definitions and rules to be able to use. Cite the slides page.
- mistake: a common mistake, written as "wrong → right".
- forget: conditions and edge cases that are easy to forget (negative numbers, zero, empty, \
endpoints, "always", "undefined", "even if", directions). Every NB or Note box on the slides \
must become a forget key point.
Each key point cites where it comes from: a slides name and page, or a § number, or both. \
A key point from a graded section always cites that section's § number.

{language_rule}
"""

# What the map and the notes may write about a graded § (ADR 0030 decision 2): only what the
# lecturer said. The program cannot tell a paraphrase from a hint the lecturer never gave; what
# it checks is that the evidence is on a line of the §, and DEMO1000's must_not (decision 8).
GRADED_RULE = (
    "Sections marked graded are the lecturer talking about assessed work that students still "
    "have to submit. Write them up like the others, but only what the lecturer said: "
    "requirements, hints, reminders and deadlines. Do not complete or solve the task, and add "
    "no steps, code or answers the lecturer did not give. Where the lecturer says they will "
    "not tell, say so and stop."
)

# The lines about the output language (ADR 0023); English as it always was.
_LANGUAGE = {
    "en": {
        "summary_sentence": "one English sentence",
        "language_rule": "Write everything in English. Keep code, identifiers and quoted words "
        "exactly as given.",
    },
    "zh": {"summary_sentence": "one sentence in Simplified Chinese", "language_rule": CHINESE},
}


def system_prompt(language: str = DEFAULT_LANGUAGE) -> str:
    return _SYSTEM.format(graded_rule=GRADED_RULE, **_LANGUAGE[language])


SYSTEM = system_prompt()


class Evidence(BaseModel):
    line: int = Field(description="A line number from this section")
    quote: str = Field(description="Short exact quote from that line, at most 15 words")


class Where(BaseModel):
    kind: Literal["slides", "this_row", "transcript", "none"]
    material: str | None = Field(description="Slides name, for kind slides; otherwise null")
    pages: list[int] = Field(description="Page numbers, for kind slides; otherwise empty")


class RowOut(BaseModel):
    section: int
    level: Literal["red", "yellow", "white"]
    basis: Literal[
        "lecturer_quote", "assessment_info", "past_exam", "practice_lab", "ed_staff", "inferred"
    ]
    basis_source: str | None
    summary: str
    where: Where
    evidence: Evidence


class KeyPointOut(BaseModel):
    kind: Literal["formula", "mistake", "forget"]
    text: str
    section: int | None = Field(description="§ number it comes from, or null")
    material: str | None = Field(description="Slides or document name, or null")
    page: int | None = Field(description="Page in that material, or null")


class MapOut(BaseModel):
    rows: list[RowOut] = Field(description="One row per section, in order")
    key_points: list[KeyPointOut]


class MapError(LlmError):
    pass


def build_request(
    inp: LectureInput,
    model: str = DEFAULT_MODEL,
    effort: Effort | None = DEFAULT_EFFORT,
    language: str = DEFAULT_LANGUAGE,
) -> LlmRequest[MapOut]:
    parts = []
    if materials := render_materials(inp):
        parts.append(materials)
    if ed := render_ed(inp):
        parts.append(ed)
    parts.append(render_transcript(inp))
    parts.append("Write the map and the key points for this lecture.")
    return LlmRequest(
        purpose=PURPOSE,
        model=model,
        system=system_prompt(language),
        prompt="\n\n".join(parts),
        output_type=MapOut,
        max_tokens=MAX_TOKENS,
        effort=effort,
    )


def _normalise(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def quote_on_line(quote: str, line: str) -> bool:
    q, said = _normalise(quote), _normalise(line)
    if not q:
        return False
    if q in said:
        return True
    blocks = SequenceMatcher(None, q, said, autojunk=False).get_matching_blocks()
    matched = sum(b.size for b in blocks)
    return matched / len(q) >= QUOTE_MATCH


def material_problems(
    name: str | None, pages: Sequence[int], materials: dict[str, Material], what: str
) -> list[str]:
    if name is None:
        return [f"{what}: no material named"]
    material = materials.get(name)
    if material is None:
        return [f"{what}: no material {name!r} was given"]
    if not pages:
        return [f"{what}: no page given for {name!r}"]
    return [
        f"{what}: {name!r} has no page {p} (1..{len(material.pages)})"
        for p in pages
        if not 1 <= p <= len(material.pages)
    ]


def to_map(out: MapOut, inp: LectureInput) -> tuple[list[MapRow], list[KeyPoint]]:
    sections = {s.n: s for s in inp.sections}
    graded = {n for n, s in sections.items() if s.kind == "graded"}
    expected = list(sections)
    rows_by_section: dict[int, RowOut] = {}
    problems = []
    for r in out.rows:
        if r.section not in sections:
            problems.append(f"§{r.section} does not exist")
        elif r.section in rows_by_section:
            problems.append(f"two rows for §{r.section}")
        else:
            rows_by_section[r.section] = r
            if is_blank(r.summary):  # the database refuses an empty one
                problems.append(f"§{r.section} has no summary")
    if missing := [n for n in expected if n not in rows_by_section]:
        problems.append("no row for " + ", ".join(f"§{n}" for n in missing))
    if problems:
        raise MapError(
            "invalid map: " + "; ".join(problems) + ". The response is in the cassette; "
            "run again with mode 'record' to ask the model again"
        )

    visible = inp.line_by_n()
    of = inp.section_of_line
    slides = {m.name: m for m in inp.slides}
    all_materials = slides | {m.name: m for m in inp.documents}
    sources = {
        "outline": {m.name for m in inp.documents if m.kind == "outline"} | slides.keys(),
        "past_exam": {m.name for m in inp.documents if m.kind == "past_exam"} | slides.keys(),
        "practice": {m.name for m in inp.documents if m.kind == "practice"} | slides.keys(),
        "ed": {f"ed:{t.ed_id}" for t in inp.ed},
    }

    rows = []
    for n in sections:
        r = rows_by_section[n]
        found: list[str] = []
        line = visible.get(r.evidence.line)
        if line is None:
            found.append(f"evidence: line {r.evidence.line} is not in the transcript sent")
        else:
            if of[line.n] != n:
                found.append(f"evidence: line {line.n} is in §{of[line.n]}, not §{n}")
            if not quote_on_line(r.evidence.quote, line.text):
                found.append(f"evidence: the quote is not on line {line.n}")
        level, basis, basis_source = r.level, r.basis, r.basis_source
        if n in graded:
            # ADR 0030 decision 3: always red, the assessment as the basis; set here, with no
            # source to check (the database insists on all three).
            level, basis, basis_source = "red", "assessment_info", None
        elif basis in SOURCED_BASES:
            if basis_source not in sources[SOURCED_BASES[basis]]:
                found.append(f"basis: {basis} source {basis_source!r} was not given")
        else:
            basis_source = None
        where = r.where
        material, pages = None, tuple(where.pages)
        if where.kind == "slides":
            material = where.material
            found += material_problems(material, pages, slides, "where")
        else:
            pages = ()
        rows.append(
            MapRow(
                section=n,
                level=level,
                basis=basis,
                basis_source=basis_source,
                summary=" ".join(r.summary.split()),
                where_kind=where.kind,
                where_material=material,
                where_pages=pages,
                evidence_quote=r.evidence.quote,
                evidence_ms=line.start_ms if line is not None else None,
                problems=tuple(found),
            )
        )

    key_points = []
    for k in out.key_points:
        found = []
        if k.section is None and k.material is None:
            found.append("source: neither a § nor a material")
        if k.section is not None and k.section not in sections:
            found.append(f"source: §{k.section} does not exist")
        if k.material is not None:
            cited = [k.page] if k.page is not None else []
            found += material_problems(k.material, cited, all_materials, "source")
        elif k.page is not None and k.page < 1:
            found.append(f"source: no page {k.page}")
        elif k.page is not None:
            # Nothing to check the page against, and the map cannot show it on its own.
            found.append(f"source: page {k.page} given without a material")
        # A page is kept only with its material and from 1 (the database refuses a page below
        # 1); otherwise the flag above says what was cited.
        page = k.page if k.material is not None and k.page is not None and k.page >= 1 else None
        if is_blank(k.text):
            continue
        key_points.append(
            KeyPoint(
                kind=k.kind,
                text=" ".join(k.text.split()),
                section=k.section,
                material=k.material,
                page=page,
                problems=tuple(found),
            )
        )
    return rows, key_points


def lecture_input(
    conn: sqlite3.Connection,
    cleaner: Cleaner,
    course_id: int,
    transcript_id: int,
    week: int,
    seq: int,
) -> LectureInput:
    sections = sections_of(conn, transcript_id)
    if not sections:
        raise ValueError(f"transcript {transcript_id} has no sections yet; segment it first")
    return LectureInput(
        lines=tuple(
            to_lines(
                cleaner.clean(segments_of(conn, transcript_id)), [s.start_ms for s in sections]
            )
        ),
        sections=tuple(sections),
        slides=tuple(lecture_slides(conn, course_id, week, seq)),
        documents=tuple(course_documents(conn, course_id)),
        ed=tuple(staff_threads(conn, course_id)),
    )


def map_transcript(
    conn: sqlite3.Connection,
    llm: LlmClient,
    cleaner: Cleaner,
    course_id: int,
    transcript_id: int,
    week: int,
    seq: int,
    model: str = DEFAULT_MODEL,
    effort: Effort | None = DEFAULT_EFFORT,
) -> tuple[list[MapRow], list[KeyPoint]]:
    """Map one segmented transcript, unless it already has a map (then return that)."""
    if existing := map_of(conn, transcript_id):
        return existing
    inp = lecture_input(conn, cleaner, course_id, transcript_id, week, seq)
    language = output_language_of(conn, transcript_id)  # not the config: ADR 0023
    result = llm.call(build_request(inp, model, effort, language))
    rows, key_points = to_map(result.output, inp)
    with transaction(conn):
        add_map(conn, transcript_id, result.call.served_model, rows, key_points)
    return rows, key_points
