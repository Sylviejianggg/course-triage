"""The reader's marks on a rendered map, as labels (M4), and the levels they correct.

A level symbol that differs from the model's is a correction; 📝 marks a § as examined. The
model's own levels stay stored untouched: evaluation compares them with the labels, while what
is shown (map, notes, index) follows the corrections.
"""

from collections.abc import Mapping, Sequence
from dataclasses import replace

from course_triage.models import Label, MapRow, RowMarks, Section


def to_labels(
    marks: Mapping[int, RowMarks], rows: Sequence[MapRow], sections: Sequence[Section]
) -> tuple[list[Label], list[str]]:
    """(labels, what could not be read) from the marks on one map."""
    model = {r.section: r.level for r in rows}
    graded = {s.n for s in sections if s.kind == "graded"}
    labels, problems = [], []
    for n, mark in sorted(marks.items()):
        if n not in model:
            problems.append(f"§{n} is not in this lecture")
            continue
        if mark.other:
            problems.append(
                f"§{n}: {mark.other!r} is not a mark; a render that rewrites this map drops it"
            )
        if n in graded:
            if mark.examined or mark.level not in (None, "red"):
                problems.append(f"§{n} is graded: always red, never marked; ignored")
            continue
        if mark.level is None:
            problems.append(
                f"§{n}: write exactly one of 🔴 🟡 ⚪ (or red, yellow, white) in the Level column"
            )
        elif mark.level != model[n]:
            labels.append(Label(n, "correction", level=mark.level))
        if mark.examined:
            labels.append(Label(n, "examined", assessment=mark.assessment))
    return labels, problems


def corrected(rows: Sequence[MapRow], labels: Sequence[Label]) -> list[MapRow]:
    """The map rows with the reader's corrected levels: what the map, notes and index show."""
    levels = {b.section: b.level for b in labels if b.kind == "correction" and b.level}
    return [replace(r, level=levels.get(r.section, r.level)) for r in rows]
