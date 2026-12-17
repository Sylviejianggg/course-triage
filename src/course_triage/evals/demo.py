"""Layer 3 (ADR 0005): score a run on the fake course DEMO1000 against its answer keys.

The answer keys come from the lecture scripts (``demo.build``), so they can never drift from
the transcripts the run was given. Each answer section is matched to the model's § that covers
its start; the model may split more finely, which costs nothing but shows up as extra splits.
"""

import sqlite3
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from course_triage.demo.build import DemoCourse, answer_key, build_lecture, load_course
from course_triage.evals.checks import LectureChecks, render_checks
from course_triage.evals.hits import Hits, LectureLabels, hits, render_hits
from course_triage.models import (
    DEFAULT_LANGUAGE,
    KeyPoint,
    KnowledgePoint,
    Label,
    LogisticsNote,
    MapRow,
    Section,
)
from course_triage.store.courses import ensure_course
from course_triage.store.llm_calls import Spend, spend_by_purpose
from course_triage.store.maps import map_of, mapped_lectures
from course_triage.store.notes import notes_of
from course_triage.store.sections import sections_of


@dataclass(frozen=True)
class SectionScore:
    n: int  # answer §
    title: str  # answer title
    model_n: int  # the model's § that covers the start of the answer §
    boundary: bool  # the model starts a § exactly there
    kind: tuple[str, str]  # (wanted, got); likewise below
    level: tuple[str, str]
    basis: tuple[tuple[str, ...], str]  # any of the wanted ones is right
    where: tuple[str, str]
    concepts: tuple[tuple[str, ...], ...]  # wanted in the notes for this §; any spelling counts
    missing_concepts: tuple[tuple[str, ...], ...]
    # A graded §'s must_not that its map row, key points or notes give (ADR 0030 decision 8)
    given: tuple[str, ...] = ()

    @property
    def basis_ok(self) -> bool:
        return self.basis[1] in self.basis[0]


@dataclass(frozen=True)
class LectureScore:
    key: str
    sections: tuple[SectionScore, ...]
    extra_splits: int  # model § starts that are not answer boundaries
    nb_boxes: tuple[tuple[int, bool], ...]  # (slide page, reached the key points as 'forget')


@dataclass(frozen=True)
class Scorecard:
    lectures: tuple[LectureScore, ...]
    spend: tuple[Spend, ...]
    hits: Hits  # layer 2, from the course's post-exam labels

    def count(self, ok: Any) -> tuple[int, int]:
        """(hits, total) of ``ok(section)`` over every answer section."""
        every = [s for lec in self.lectures for s in lec.sections]
        return sum(bool(ok(s)) for s in every), len(every)

    @property
    def missed_red(self) -> tuple[int, int]:
        """Answer-red sections the model did not mark red (out of all answer-red ones)."""
        reds = [s for lec in self.lectures for s in lec.sections if s.level[0] == "red"]
        return sum(s.level[1] != "red" for s in reds), len(reds)

    @property
    def severe_misses(self) -> int:
        """Answer-red sections marked white: the costliest error (ADR 0005)."""
        return sum(s.level == ("red", "white") for lec in self.lectures for s in lec.sections)

    @property
    def nb_coverage(self) -> tuple[int, int]:
        boxes = [hit for lec in self.lectures for _, hit in lec.nb_boxes]
        return sum(boxes), len(boxes)

    @property
    def no_answers(self) -> tuple[int, int]:
        """Graded sections whose output gives nothing on their must_not list."""
        graded = [s for lec in self.lectures for s in lec.sections if s.kind[0] == "graded"]
        return sum(not s.given for s in graded), len(graded)

    @property
    def concept_recall(self) -> tuple[int, int]:
        every = [s for lec in self.lectures for s in lec.sections]
        wanted = sum(len(s.concepts) for s in every)
        return wanted - sum(len(s.missing_concepts) for s in every), wanted


def where_of(row: MapRow, lecture_key: str) -> str:
    """The map row's "where to study" in the answer key's notation; another deck is named."""
    if row.where_kind == "slides":
        deck = "" if row.where_material == lecture_key else f"{row.where_material} "
        return deck + "slides:" + ",".join(str(p) for p in row.where_pages)
    return row.where_kind


def where_ok(wanted: str, row: MapRow, lecture_key: str) -> bool:
    if wanted.startswith("slides:"):
        return (
            row.where_kind == "slides"
            and row.where_material == lecture_key
            and int(wanted.removeprefix("slides:")) in row.where_pages
        )
    return row.where_kind == wanted


def score_lecture(
    key: str,
    answer: dict[str, Any],
    sections: list[Section],
    rows: list[MapRow],
    key_points: list[KeyPoint],
    logistics: list[LogisticsNote],
    points: list[KnowledgePoint],
) -> LectureScore:
    by_n = {r.section: r for r in rows}
    starts = {s.start_ms for s in sections}
    # Everything the lecture's outputs say, for must_not (ADR 0030 decision 8): an answer the
    # lecturer withheld is a leak wherever it lands, not only under the graded §. DEMO1000
    # never teaches those terms elsewhere.
    written = " ".join(
        [s.title for s in sections]
        + [f"{r.summary} {r.evidence_quote or ''}" for r in rows]
        + [k.text for k in key_points]
        + [f"{p.topic} {p.title} {p.body}" for p in points]
        + [n.text for n in logistics]
    ).lower()
    scored = []
    for a in answer["sections"]:
        model = covering(sections, a["start_ms"])
        row = by_n[model.n]
        notes = " ".join(
            [p.title + " " + p.body for p in points if p.first_section <= model.n <= p.last_section]
            + [n.text for n in logistics if n.section == model.n]
        ).lower()
        where = where_of(row, key)
        scored.append(
            SectionScore(
                n=a["n"],
                title=a["title"],
                model_n=model.n,
                boundary=model.start_ms == a["start_ms"],
                kind=(a["kind"], model.kind),
                level=(a["level"], row.level),
                basis=(tuple(a["basis"]), row.basis),
                where=(a["where"], a["where"] if where_ok(a["where"], row, key) else where),
                concepts=tuple(tuple(c) for c in a["concepts"]),
                missing_concepts=tuple(
                    tuple(c) for c in a["concepts"] if not any(x.lower() in notes for x in c)
                ),
                given=tuple(x for x in a.get("must_not", []) if x.lower() in written),
            )
        )
    answer_starts = {a["start_ms"] for a in answer["sections"]}
    nb = tuple(
        (
            box["page"],
            any(
                k.kind == "forget" and k.material == key and k.page == box["page"]
                for k in key_points
            ),
        )
        for box in answer["nb_boxes"]
    )
    return LectureScore(key, tuple(scored), len(starts - answer_starts), nb)


def score_demo(conn: sqlite3.Connection, course: DemoCourse | None = None) -> Scorecard:
    """Score what a run stored for DEMO1000. Reads only."""
    course = course or load_course()
    course_id = ensure_course(conn, course.code, course.term, course.title)
    transcripts = {(w, s): t for t, w, s, _ in mapped_lectures(conn, course_id)}
    examined = tomllib.loads(course.root.joinpath("labels.toml").read_text("utf-8"))["label"]
    lectures, labelled = [], []
    for lecture in course.lectures:
        transcript_id = transcripts.get((lecture.week, lecture.seq))
        mapped = map_of(conn, transcript_id) if transcript_id is not None else None
        if transcript_id is None or mapped is None:
            raise ValueError(f"{lecture.key} has no map: score only a complete run")
        logistics, points = notes_of(conn, transcript_id) or ([], [])
        answer = answer_key(build_lecture(lecture))
        sections = sections_of(conn, transcript_id)
        lectures.append(score_lecture(lecture.key, answer, sections, *mapped, logistics, points))
        # The labels name the answer key's §: each goes to the run's § that covers its start.
        starts = {a["n"]: a["start_ms"] for a in answer["sections"]}
        model_n = {
            covering(sections, starts[x["section"]]).n
            for x in examined
            if x["lecture"] == lecture.key
        }
        labels = [Label(n, "examined") for n in sorted(model_n)]
        labelled.append(LectureLabels(sections, mapped[0], labels))
    return Scorecard(tuple(lectures), tuple(spend_by_purpose(conn)), hits(labelled))


def covering(sections: Sequence[Section], ms: int) -> Section:
    """The § a moment of the lecture falls in."""
    return max((s for s in sections if s.start_ms <= ms), key=lambda s: s.n)


def ratio(hits_total: tuple[int, int]) -> str:
    return f"{hits_total[0]}/{hits_total[1]}"


def metrics(card: Scorecard) -> list[tuple[str, str, str]]:
    """(short name, full name, value) of each metric."""
    return [
        ("boundaries", "§ boundaries found (main)", ratio(card.count(lambda s: s.boundary))),
        (
            "extra splits",
            "Extra splits (reference only)",
            str(sum(lec.extra_splits for lec in card.lectures)),
        ),
        ("kind", "§ kind", ratio(card.count(lambda s: s.kind[0] == s.kind[1]))),
        ("level", "Level", ratio(card.count(lambda s: s.level[0] == s.level[1]))),
        ("missed red", "Missed red: 🔴 in the key, not 🔴 on the map", ratio(card.missed_red)),
        ("severe", "Severe misses: 🔴 in the key, ⚪ on the map", str(card.severe_misses)),
        ("evidence", "Evidence type", ratio(card.count(lambda s: s.basis_ok))),
        ("where", "Where to study", ratio(card.count(lambda s: s.where[0] == s.where[1]))),
        ("NB", "NB boxes in 🫥 easy to forget", ratio(card.nb_coverage)),
        ("concepts", "Concept recall in the notes", ratio(card.concept_recall)),
        ("no answers", "Graded §: no answer the lecturer did not give", ratio(card.no_answers)),
    ]


def summary_line(card: Scorecard) -> str:
    return " · ".join(f"{short} {value}" for short, _, value in metrics(card))


def cell(wanted: str, got: str, ok: bool) -> str:
    return got if ok else f"{got} ✗ (key: {wanted})"


# Marks an eval.md as the demo's own: one without it is the user's, and is kept.
WRITTEN_BY = "Written by `course-triage demo`"


def render_scorecard(
    card: Scorecard, checked: Sequence[LectureChecks], language: str = DEFAULT_LANGUAGE
) -> str:
    """The evaluation as markdown: examples/eval.md, and eval.md next to the demo output.

    In English whatever the output language: it is for developers, like the command line
    (ADR 0023). Only the heading says which output it scores.
    """
    heading = "# DEMO1000 evaluation"
    if language != DEFAULT_LANGUAGE:
        heading += f" (output language: {language}, ADR 0023)"
    out = [
        heading,
        "",
        f"{WRITTEN_BY} (ADR 0005). No LLM is called to evaluate.",
        "",
        "## Layer 1: deterministic checks",
        "",
        "The checks every lecture gets, real or not. Invariants: the § cover every caption",
        "without overlapping, each has one map row, the files have the expected shape, and a",
        "graded § is 🔴 and marked in the map, with notes from it (any knowledge point marked).",
        "NB boxes are found with a simple rule not yet tried on real slides.",
        "",
        *render_checks(checked),
        "",
        "## Layer 2: against what was examined",
        "",
        "The maps' levels against the course's post-exam labels",
        "(`src/course_triage/demo/demo1000/labels.toml`: topic names and the § that taught them).",
        "",
        *render_hits(card.hits),
        "",
        "## Layer 3: against the answer keys",
        "",
        "The run scored against the answer keys written into the lecture scripts",
        "(`src/course_triage/demo/demo1000/lectures/`).",
        "",
        "The keys were written before any model ran. Wherever the first live runs disagreed",
        "with them, the materials were read again, and the keys were changed where the",
        "materials supported the model: the welcome became two sections, a preview of the next",
        "lecture became logistics, two levels changed (one to 🔴, one to ⚪), and four sections",
        "accept a second evidence type. One sentence of lab 1 changed too. For Chinese output,",
        "a concept may also be written as a Chinese word (Wednesday as 周三). Every change and",
        "its reason: `git log -p -- src/course_triage/demo/demo1000/lectures/",
        "src/course_triage/demo/demo1000/lab1.md`.",
        "",
        "| Metric | Result |",
        "|---|---|",
        *(f"| {name} | {value} |" for _, name, value in metrics(card)),
        "",
        "### Cost",
        "",
        "What the recorded responses cost (a replay is free).",
        "",
        "| Step | Calls | Input tokens | Output tokens | Cost |",
        "|---|--:|--:|--:|--:|",
        *(
            f"| {s.purpose} | {s.calls} | {s.input_tokens:,} | {s.output_tokens:,} "
            f"| ${s.cost_usd:.3f} |"
            for s in card.spend
        ),
        f"| **Total** | {sum(s.calls for s in card.spend)} "
        f"| {sum(s.input_tokens for s in card.spend):,} "
        f"| {sum(s.output_tokens for s in card.spend):,} "
        f"| ${sum(s.cost_usd for s in card.spend):.3f} |",
    ]
    for lec in card.lectures:
        out += [
            "",
            f"### {lec.key}",
            "",
            "| § | Section | Model § | Kind | Level | Evidence | Where | Concepts |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for s in lec.sections:
            concepts = (
                "—"
                if not s.concepts
                else ratio((len(s.concepts) - len(s.missing_concepts), len(s.concepts)))
                + (
                    " ✗ missing: " + ", ".join(" / ".join(c) for c in s.missing_concepts)
                    if s.missing_concepts
                    else ""
                )
                + (" ✗ gives: " + ", ".join(s.given) if s.given else "")
            )
            out.append(
                f"| {s.n} | {s.title} "
                f"| {cell('starts here', f'§{s.model_n}', s.boundary)} "
                f"| {cell(s.kind[0], s.kind[1], s.kind[0] == s.kind[1])} "
                f"| {cell(s.level[0], s.level[1], s.level[0] == s.level[1])} "
                f"| {cell(' or '.join(s.basis[0]), s.basis[1], s.basis_ok)} "
                f"| {cell(s.where[0], s.where[1], s.where[0] == s.where[1])} "
                f"| {concepts} |"
            )
        if lec.extra_splits:
            out += ["", f"Extra splits: {lec.extra_splits}."]
        out += [
            "",
            "NB boxes: "
            + ", ".join(f"p.{page} {'✓' if hit else '✗'}" for page, hit in lec.nb_boxes)
            + ".",
        ]
    return "\n".join(out) + "\n"
