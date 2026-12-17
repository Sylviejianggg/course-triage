"""Cleaned caption cues → numbered sentence lines, the form every LLM step reads.

Caption cues are cut at arbitrary points ("can you hear me at" / "the back?"). The LLM steps
refer to places in the lecture by line number (a section starts at line N), so a line should be
a place a topic can start: the end of a sentence. Cues are joined until one ends a sentence.

- A line only ever ends at a cue boundary, so its start and end times are exact cue times.
  A sentence that ends mid-cue stays on the line with the next one.
- Captions without punctuation still work: a line is closed once it spans ``MAX_LINE_MS``.
- Once a lecture has sections, a line also ends where a section starts, so no line holds cues
  of two sections. Sections are cut at cue times, which never change; sentence ends can change
  when the ASR rules do. Without this, a rule that drops the full stop before a section would
  join that section's first words onto a line of the one before, and evidence quoted for one §
  would sit on a line of another.

The model sees ``[n] text``, one line each. Times are not shown: the program knows them from
the line number, and a model asked to write timestamps may invent them.
"""

import re
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass

from course_triage.pipelines.clean import CleanedSegment

MAX_LINE_MS = 30_000
_SENTENCE_END = re.compile(r"[.?!][\"')\]]*$")


@dataclass(frozen=True)
class Line:
    n: int  # 0-based, consecutive
    start_ms: int
    end_ms: int
    text: str
    segments: range  # indexes into the cleaned segment list this line was built from


def to_lines(cleaned: Sequence[CleanedSegment], section_starts: Sequence[int] = ()) -> list[Line]:
    """``section_starts``: start times of the lecture's sections, if it has any."""
    starts = sorted(section_starts)
    lines: list[Line] = []
    first = 0
    for i, seg in enumerate(cleaned):
        start_ms = cleaned[first].raw.start_ms
        ends_sentence = _SENTENCE_END.search(seg.text) is not None
        if (
            ends_sentence
            or seg.raw.end_ms - start_ms >= MAX_LINE_MS
            or i == len(cleaned) - 1
            or _section_starts_between(starts, start_ms, cleaned[i + 1].raw.start_ms)
        ):
            text = " ".join(c.text for c in cleaned[first : i + 1] if c.text)
            lines.append(Line(len(lines), start_ms, seg.raw.end_ms, text, range(first, i + 1)))
            first = i + 1
    return lines


def _section_starts_between(starts: Sequence[int], line_start: int, next_start: int) -> bool:
    """Whether the next cue is in a later section than the line's first cue."""
    i = bisect_right(starts, line_start)  # the first section starting after the line does
    return i < len(starts) and starts[i] <= next_start


def render(lines: Sequence[Line]) -> str:
    return "\n".join(f"[{line.n}] {line.text}" for line in lines)
