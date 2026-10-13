"""What the map and notes models are given about one lecture (ADR 0016).

- The transcript, grouped by § section, as numbered lines: the model cites evidence by line.
- **Graded sections are never sent.** Their lines are replaced by one placeholder, without
  line numbers, so nothing the lecturer said about assessed work can reach the map, the key
  points or the notes, and no evidence can point into it (red line, design §9).
- The slides for this lecture and the course documents, page by page.
- Ed: staff posts only; students' posts never get here (``store.ed.staff_threads``).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from course_triage.models import EdThread, Material, Section
from course_triage.pipelines.lines import Line

GRADED_PLACEHOLDER = "[graded task walkthrough omitted]"


def assign_lines(lines: Sequence[Line], sections: Sequence[Section]) -> dict[int, int]:
    """Line number → § number: each line belongs to the last section starting at or before it.

    Sections were cut on these lines, so their starts are line starts; going by "at or before"
    still works if the lines move a little after the ASR rules change.
    """
    if not sections:
        raise ValueError("a lecture needs sections before it can be mapped")
    result = {}
    i = 0
    for line in lines:
        while i + 1 < len(sections) and sections[i + 1].start_ms <= line.start_ms:
            i += 1
        result[line.n] = sections[i].n
    return result


@dataclass(frozen=True)
class LectureInput:
    lines: tuple[Line, ...]
    sections: tuple[Section, ...]
    slides: tuple[Material, ...]
    documents: tuple[Material, ...]
    ed: tuple[EdThread, ...]

    @property
    def section_of_line(self) -> dict[int, int]:
        return assign_lines(self.lines, self.sections)

    def visible_lines(self) -> dict[int, Line]:
        """The lines the model sees: all but those of graded sections."""
        graded = {s.n for s in self.sections if s.kind == "graded"}
        of = self.section_of_line
        return {line.n: line for line in self.lines if of[line.n] not in graded}


def render_transcript(inp: LectureInput) -> str:
    of = inp.section_of_line
    by_section: dict[int, list[Line]] = {}
    for line in inp.lines:
        by_section.setdefault(of[line.n], []).append(line)
    out = ["<transcript>"]
    for s in inp.sections:
        out.append(f"§{s.n} {s.kind}: {s.title}")
        if s.kind == "graded":
            out.append(GRADED_PLACEHOLDER)
        else:
            out.extend(f"[{line.n}] {line.text}" for line in by_section.get(s.n, []))
    out.append("</transcript>")
    return "\n".join(out)


def _pages(material: Material) -> str:
    if len(material.pages) == 1:
        return material.pages[0]
    return "\n".join(f"--- page {n} ---\n{text}" for n, text in enumerate(material.pages, 1))


def render_materials(inp: LectureInput) -> str:
    out = []
    for m in inp.slides:
        out.append(f'<slides name="{m.name}" pages="{len(m.pages)}">\n{_pages(m)}\n</slides>')
    for m in inp.documents:
        out.append(
            f'<document kind="{m.kind}" name="{m.name}" pages="{len(m.pages)}">\n'
            f"{_pages(m)}\n</document>"
        )
    return "\n\n".join(out)


def render_ed(inp: LectureInput) -> str:
    out = []
    for t in inp.ed:
        posts = "\n".join(f"staff ({p.kind}): {p.body}" for p in t.posts)
        out.append(
            f'<ed_thread id="{t.ed_id}" kind="{t.kind}" title="{t.title}">\n{posts}\n</ed_thread>'
        )
    return "\n\n".join(out)
