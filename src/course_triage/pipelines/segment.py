"""§ segmentation: split a lecture into topic sections, each with a kind (ADR 0011, 0015).

The model reads the transcript as numbered sentence lines (``pipelines.lines``) and returns,
for each section, only the line it starts on, a kind and a title. Everything else is derived
here, so the guarantees do not depend on the model:

- Sections cover the lecture end to end with no overlap: each ends where the next one starts.
- Times come from the lines, never from the model, which could invent them.
- A ``graded`` section's title is always ``GRADED_TITLE`` (red line, design §9): the model's
  title is thrown away, since describing the task could hint at how to do it.

An output that breaks the rules (first section not at line 0, start lines not increasing, a
line that does not exist) raises ``SegmentationError``. Nothing is repaired: a silent fix would
hide what went wrong. The response is already in the cassette, so asking again needs mode
'record'.
"""

import sqlite3
from collections.abc import Sequence
from itertools import pairwise
from typing import Literal

from pydantic import BaseModel, Field

from course_triage.llm import LlmClient, LlmError, LlmRequest
from course_triage.llm.models import Effort
from course_triage.models import GRADED_TITLE, Section
from course_triage.pipelines.clean import Cleaner
from course_triage.pipelines.lines import Line, render, to_lines
from course_triage.store import transaction
from course_triage.store.sections import add_sections, sections_of
from course_triage.store.transcripts import segments_of

PURPOSE = "segment"
DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_EFFORT: Effort | None = None  # the model's default
MAX_TOKENS = 32_000  # adaptive thinking counts towards it; the sections themselves are short

SYSTEM = f"""\
You split university lecture transcripts into sections by topic.

The transcript comes as numbered lines, one sentence each. It was produced by speech \
recognition, so expect misheard words; follow the meaning, not the exact wording.

Start a new section whenever the lecturer moves on to a new topic, example, exercise or \
activity. Split by topic, not by time: a section can be short or long. As a guide, a two-hour \
lecture usually has 25 to 40 sections. Every line belongs to exactly one section; sections \
follow the order of the lecture.

For each section, give:
- start_line: the number of its first line. The first section starts at line 0.
- kind, one of:
  - content: teaching. Concepts, definitions, examples, code, demonstrations, worked \
practice problems, and answers to students' questions about the material.
  - logistics: running the course. Assessment, deadlines, exam format, marks, labs and \
tutorials, announcements.
  - chatter: nothing to learn. Greetings, small talk, setting up, off-topic stories, and \
short recaps of earlier lectures that add nothing new.
  - graded: the lecturer explains or works through assessed work that students still have \
to submit (a graded quiz, assignment or project). Only the time of such a section is kept.
- title: a short English title for the topic, at most eight words. For a graded section, \
write exactly "{GRADED_TITLE}" and do not describe the task.

When unsure between content and another kind, choose content: leaving out teaching costs \
students more than keeping some chatter. When unsure whether a walkthrough is of assessed \
work, choose graded.
"""


class SectionOut(BaseModel):
    start_line: int = Field(description="Number of the section's first line")
    kind: Literal["content", "logistics", "chatter", "graded"]
    title: str = Field(description="Short English title, at most eight words")


class SegmentationOut(BaseModel):
    sections: list[SectionOut] = Field(description="All sections, in lecture order")


class SegmentationError(LlmError):
    pass


def build_request(
    lines: Sequence[Line], model: str = DEFAULT_MODEL, effort: Effort | None = DEFAULT_EFFORT
) -> LlmRequest[SegmentationOut]:
    prompt = (
        f"The transcript has {len(lines)} lines, numbered 0 to {len(lines) - 1}.\n\n"
        f"<transcript>\n{render(lines)}\n</transcript>\n\n"
        "Split it into sections."
    )
    return LlmRequest(
        purpose=PURPOSE,
        model=model,
        system=SYSTEM,
        prompt=prompt,
        output_type=SegmentationOut,
        max_tokens=MAX_TOKENS,
        effort=effort,
    )


def to_sections(out: SegmentationOut, lines: Sequence[Line]) -> list[Section]:
    """Check the model's sections and turn them into time ranges."""
    proposed = out.sections
    problems = []
    if not proposed:
        problems.append("no sections")
    elif proposed[0].start_line != 0:
        problems.append(f"the first section starts at line {proposed[0].start_line}, not 0")
    for prev, cur in pairwise(proposed):
        if cur.start_line <= prev.start_line:
            problems.append(f"start lines not increasing: {prev.start_line} then {cur.start_line}")
    for s in proposed:
        if not 0 <= s.start_line < len(lines):
            problems.append(f"line {s.start_line} does not exist (0..{len(lines) - 1})")
        if s.kind != "graded" and not s.title.strip():
            problems.append(f"the section at line {s.start_line} has no title")
    if problems:
        raise SegmentationError(
            "invalid segmentation: " + "; ".join(problems) + ". The response is in the "
            "cassette; run again with mode 'record' to ask the model again"
        )

    sections = []
    for i, s in enumerate(proposed):
        end_line = proposed[i + 1].start_line - 1 if i + 1 < len(proposed) else len(lines) - 1
        sections.append(
            Section(
                n=i + 1,
                start_ms=lines[s.start_line].start_ms,
                end_ms=lines[end_line].end_ms,
                kind=s.kind,
                title=GRADED_TITLE if s.kind == "graded" else " ".join(s.title.split()),
            )
        )
    return sections


def segment(
    llm: LlmClient,
    lines: Sequence[Line],
    model: str = DEFAULT_MODEL,
    effort: Effort | None = DEFAULT_EFFORT,
) -> list[Section]:
    if not lines:
        raise ValueError("cannot segment an empty transcript")
    return to_sections(llm.call(build_request(lines, model, effort)).output, lines)


def segment_transcript(
    conn: sqlite3.Connection,
    llm: LlmClient,
    cleaner: Cleaner,
    transcript_id: int,
    model: str = DEFAULT_MODEL,
    effort: Effort | None = DEFAULT_EFFORT,
) -> list[Section]:
    """Segment one stored transcript, unless it already has sections (then return those)."""
    if existing := sections_of(conn, transcript_id):
        return existing
    lines = to_lines(cleaner.clean(segments_of(conn, transcript_id)))
    sections = segment(llm, lines, model, effort)
    with transaction(conn):
        add_sections(conn, transcript_id, sections)
    return sections
