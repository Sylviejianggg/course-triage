"""Cleaned caption cues → numbered sentence lines, the form every LLM step reads.

Caption cues are cut at arbitrary points ("can you hear me at" / "the back?"). The LLM steps
refer to places in the lecture by line number (a section starts at line N), so a line should be
a place a topic can start: the end of a sentence. Cues are joined until one ends a sentence.

- A line only ever ends at a cue boundary, so its start and end times are exact cue times.
  A sentence that ends mid-cue stays on the line with the next one.
- Captions without punctuation still work: a line is closed once it spans ``MAX_LINE_MS``.

The model sees ``[n] text``, one line each. Times are not shown: the program knows them from
the line number, and a model asked to write timestamps may invent them.
"""

import re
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


def to_lines(cleaned: Sequence[CleanedSegment]) -> list[Line]:
    lines: list[Line] = []
    first = 0
    for i, seg in enumerate(cleaned):
        start_ms = cleaned[first].raw.start_ms
        ends_sentence = _SENTENCE_END.search(seg.text) is not None
        if ends_sentence or seg.raw.end_ms - start_ms >= MAX_LINE_MS or i == len(cleaned) - 1:
            text = " ".join(c.text for c in cleaned[first : i + 1] if c.text)
            lines.append(Line(len(lines), start_ms, seg.raw.end_ms, text, range(first, i + 1)))
            first = i + 1
    return lines


def render(lines: Sequence[Line]) -> str:
    return "\n".join(f"[{line.n}] {line.text}" for line in lines)
