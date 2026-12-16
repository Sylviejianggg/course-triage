"""Layer 2 (ADR 0005): the maps' predictions against the user's labels (ADR 0018). No LLM.

Errors cost unevenly: an examined § the map did not mark red costs most (a miss), and one it
marked white costs most of all (a severe miss); marking too much red only costs time. So
misses are paired with the share of lecture time the maps let the user put off (🟡 and ⚪),
which keeps "everything red" from looking good. Both are measured on the same lectures: those
with a mark, 📝 or a correction (the user's own judgement of the levels, counted below).

Two figures help read the misses. Chance: the misses expected had the map put 🔴 on the same
share of its content § at random, since a map with much red misses little by any means. By
basis: what the map gave as its reason for each content §, so a weak basis shows.

Always the model's own levels: the user's corrections are labels too, counted on their own,
since they are the user's judgement rather than what was examined.
"""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass

from course_triage.models import BASES, Label, MapRow, Section
from course_triage.store.courses import ensure_course
from course_triage.store.labels import labels_of
from course_triage.store.maps import map_of, mapped_lectures
from course_triage.store.sections import sections_of


@dataclass(frozen=True)
class LectureLabels:
    sections: Sequence[Section]
    rows: Sequence[MapRow]  # as the model made them
    labels: Sequence[Label]


@dataclass(frozen=True)
class BasisHits:
    """The content § the map gave one basis."""

    basis: str
    sections: int
    red: int
    examined: int
    missed: int  # examined, not red


@dataclass(frozen=True)
class Hits:
    lectures: int
    examined: int  # § marked 📝
    missed: int  # of those, not red on the map
    severe: int  # of those, white on the map
    put_off_ms: int  # lecture time the maps marked 🟡 or ⚪, in the lectures with a mark
    total_ms: int  # lecture time of the lectures with a mark
    corrections: int
    raised_to_red: int  # the user's judgement: a miss
    raised_from_white: int  # of those, from white
    lowered_from_red: int  # too much red: costs only time
    by_basis: tuple[BasisHits, ...]  # content § only, in the order of BASES

    @property
    def by_chance(self) -> float | None:
        """Misses expected had the same share of content § been marked red at random."""
        sections = sum(b.sections for b in self.by_basis)
        if not sections:
            return None
        return self.examined * (1 - sum(b.red for b in self.by_basis) / sections)


def hits(lectures: Sequence[LectureLabels]) -> Hits:
    examined = missed = severe = put_off = total = 0
    corrections = raised = from_white = lowered = 0
    basis: dict[str, list[int]] = {b: [0, 0, 0, 0] for b in BASES}
    for lecture in lectures:
        model = {r.section: r.level for r in lecture.rows}
        reason = {r.section: r.basis for r in lecture.rows}
        content = set()
        for s in lecture.sections:
            # Time only on the lectures with a mark, where the misses are measured: an
            # unmarked lecture all ⚪ would make a marked one all 🔴 look balanced.
            if lecture.labels:
                total += s.end_ms - s.start_ms
                if model.get(s.n) in ("yellow", "white"):
                    put_off += s.end_ms - s.start_ms
            if s.kind == "content" and s.n in model:
                content.add(s.n)
                counts = basis[reason[s.n]]
                counts[0] += 1
                counts[1] += model[s.n] == "red"
        for b in lecture.labels:
            was = model.get(b.section)
            if b.kind == "examined":
                examined += 1
                missed += was != "red"
                severe += was == "white"
                if b.section in content:
                    counts = basis[reason[b.section]]
                    counts[2] += 1
                    counts[3] += was != "red"
            else:
                corrections += 1
                raised += b.level == "red"
                from_white += b.level == "red" and was == "white"
                lowered += was == "red"
    return Hits(
        len(lectures),
        examined,
        missed,
        severe,
        put_off,
        total,
        corrections,
        raised,
        from_white,
        lowered,
        tuple(BasisHits(b, *c) for b, c in basis.items() if c[0]),
    )


def _share(part: int, whole: int) -> str:
    return f"{part}/{whole}" + (f" ({part / whole:.0%})" if whole else "")


def render_hits(h: Hits) -> list[str]:
    """Markdown lines: the layer-2 table, then the content § by basis."""
    time = f"{h.put_off_ms / h.total_ms:.0%}" if h.total_ms else "—"
    sections = sum(b.sections for b in h.by_basis)
    red = sum(b.red for b in h.by_basis)
    chance = (
        f"| … by chance: 🔴 on {red / sections:.0%} of content §, at random "
        f"| {h.by_chance:.1f}/{h.examined} |"
        if h.by_chance is not None
        else "| … by chance: 🔴 at random | — |"
    )
    lines = [
        "| Metric | Result |",
        "|---|---|",
        f"| **Missed**: examined §, not 🔴 on the map (main) | {_share(h.missed, h.examined)} |",
        chance,
        f"| Severe misses: examined §, ⚪ on the map | {_share(h.severe, h.examined)} |",
        f"| **Time put off**: lecture time marked 🟡 or ⚪ | {time} |",
        f"| Your corrections | {h.corrections} |",
    ] + (
        [
            f"| … raised to 🔴 (from ⚪) | {h.raised_to_red} ({h.raised_from_white}) |",
            f"| … lowered from 🔴 | {h.lowered_from_red} |",
        ]
        if h.corrections
        else []
    )
    if not h.by_basis:
        return lines
    return [
        *lines,
        "",
        "| Content § by basis | § | 🔴 | Examined | Missed |",
        "|---|---|---|---|---|",
        *(
            f"| {b.basis} | {b.sections} | {_share(b.red, b.sections)} | {b.examined} "
            f"| {b.missed} |"
            for b in h.by_basis
        ),
    ]


def course_labels(conn: sqlite3.Connection, code: str, term: str) -> list[LectureLabels]:
    """Every mapped lecture of a course, with the model's levels and the stored labels."""
    course_id = ensure_course(conn, code, term)
    lectures = []
    for transcript_id, _, _, _ in mapped_lectures(conn, course_id):
        mapped = map_of(conn, transcript_id)
        assert mapped is not None
        lectures.append(
            LectureLabels(
                sections_of(conn, transcript_id), mapped[0], labels_of(conn, transcript_id)
            )
        )
    return lectures
