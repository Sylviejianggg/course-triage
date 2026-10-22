"""Compare two runs over the same lectures: another model, effort or prompt (design §10).

A run is a data directory with its own database, rendered (``render``) so that the layer 1
checks can read its files. Only numbers and § numbers come out: titles and summaries are
course content. The map levels compared are the model's own, never the reader's corrections.

The question a cheaper setting must answer is whether it drops 🔴: a § the baseline marks red
that the other run does not is listed with its minutes.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from course_triage.config import Config
from course_triage.evals.checks import LectureChecks, check_course
from course_triage.models import LEVELS, Section
from course_triage.renderers.obsidian import LEVEL_MARK, Lecture
from course_triage.store import connect
from course_triage.store.courses import ensure_course
from course_triage.store.llm_calls import Spend, spend_by_purpose
from course_triage.store.maps import map_of, mapped_lectures
from course_triage.store.notes import notes_of
from course_triage.store.sections import sections_of


@dataclass(frozen=True)
class LectureRun:
    sections: tuple[Section, ...]
    levels: dict[int, str]  # § -> level, as the model gave it
    points: int  # knowledge points in the notes
    checks: LectureChecks


@dataclass(frozen=True)
class Run:
    name: str
    lectures: dict[str, LectureRun]  # by lecture key, e.g. w1l2
    spend: tuple[Spend, ...]  # every call recorded in the data directory


def load_run(name: str, config: Config) -> Run:
    conn = connect(config.db_path)
    try:
        lectures = {}
        for course in config.courses:
            checks = {
                c.key: c for c in check_course(conn, course.code, course.term, config.output_dir)
            }
            course_id = ensure_course(conn, course.code, course.term, course.title)
            for transcript_id, week, seq, title in mapped_lectures(conn, course_id):
                key = Lecture(course.code, week, seq, title).key
                mapped = map_of(conn, transcript_id)
                assert mapped is not None
                _, points = notes_of(conn, transcript_id) or ([], [])
                lectures[key] = LectureRun(
                    tuple(sections_of(conn, transcript_id)),
                    {r.section: r.level for r in mapped[0]},
                    len(points),
                    checks[key],
                )
        return Run(name, lectures, tuple(spend_by_purpose(conn)))
    finally:
        conn.close()


def red_share(sections: Sequence[Section], levels: dict[int, str]) -> float:
    """Share of the lecture's time in 🔴 §."""
    total = sum(s.end_ms - s.start_ms for s in sections)
    red = sum(s.end_ms - s.start_ms for s in sections if levels.get(s.n) == "red")
    return red / total if total else 0.0


def _ratio(pair: tuple[int, int]) -> str:
    return f"{pair[0]}/{pair[1]}"


def _minutes(ms: int) -> str:
    return f"{ms / 60_000:.1f} min"


def compare_spend(a: Run, b: Run) -> list[str]:
    by_a = {s.purpose: s for s in a.spend}
    by_b = {s.purpose: s for s in b.spend}
    purposes = [*by_a, *(p for p in by_b if p not in by_a)]
    none = Spend("", 0, 0, 0, 0.0)
    out = [
        f"| Step | {a.name} in | {a.name} out | {a.name} $ | {b.name} in | {b.name} out "
        f"| {b.name} $ |",
        "|---|--:|--:|--:|--:|--:|--:|",
    ]

    def cells(s: Spend) -> str:
        return f"{s.input_tokens:,} | {s.output_tokens:,} | {s.cost_usd:.3f}"

    for p in purposes:
        out.append(f"| {p} | {cells(by_a.get(p, none))} | {cells(by_b.get(p, none))} |")

    def total(spend: Sequence[Spend]) -> Spend:
        return Spend(
            "",
            sum(s.calls for s in spend),
            sum(s.input_tokens for s in spend),
            sum(s.output_tokens for s in spend),
            sum(s.cost_usd for s in spend),
        )

    out.append(f"| Total | {cells(total(a.spend))} | {cells(total(b.spend))} |")
    return out


def compare_lecture(key: str, a: LectureRun, b: LectureRun, names: tuple[str, str]) -> list[str]:
    def counts(r: LectureRun) -> str:
        return " / ".join(str(sum(lv == level for lv in r.levels.values())) for level in LEVELS)

    def invariants(c: LectureChecks) -> str:
        return f"✗ {len(c.failures)}" if c.failures else "✓"

    rows = [
        ("🔴 / 🟡 / ⚪", counts(a), counts(b)),
        (
            "🔴 share of the time",
            f"{red_share(a.sections, a.levels):.0%}",
            f"{red_share(b.sections, b.levels):.0%}",
        ),
        ("Knowledge points", str(a.points), str(b.points)),
        ("Invariants", invariants(a.checks), invariants(b.checks)),
        ("Evidence verified", _ratio(a.checks.evidence), _ratio(b.checks.evidence)),
        ("References resolved", _ratio(a.checks.references), _ratio(b.checks.references)),
        (
            "Content § in the notes",
            _ratio(a.checks.content_covered),
            _ratio(b.checks.content_covered),
        ),
        ("🔴 § in the notes", _ratio(a.checks.red_covered), _ratio(b.checks.red_covered)),
    ]
    out = [f"## {key}", "", f"| | {names[0]} | {names[1]} |", "|---|--:|--:|"]
    out += [f"| {label} | {x} | {y} |" for label, x, y in rows]
    out.append("")
    if [(s.n, s.start_ms, s.end_ms) for s in a.sections] != [
        (s.n, s.start_ms, s.end_ms) for s in b.sections
    ]:
        return [*out, "The two runs split the lecture differently: levels not compared by §."]

    differ = [s for s in a.sections if a.levels.get(s.n) != b.levels.get(s.n)]
    dropped = [s for s in differ if a.levels.get(s.n) == "red"]
    out.append(f"Same level: {len(a.sections) - len(differ)}/{len(a.sections)}")
    if differ:
        out.append(
            "Differ: "
            + ", ".join(
                f"§{s.n} {LEVEL_MARK[a.levels[s.n]]}→{LEVEL_MARK[b.levels[s.n]]}" for s in differ
            )
        )
    out.append(
        f"🔴 in {names[0]}, not in {names[1]}: {len(dropped)} §"
        + (f" ({_minutes(sum(s.end_ms - s.start_ms for s in dropped))})" if dropped else "")
    )
    return out


def compare(a: Run, b: Run) -> list[str]:
    """Markdown lines: cost per step, then each lecture both runs mapped."""
    out = ["# Cost", "", *compare_spend(a, b)]
    for key in a.lectures:
        if key in b.lectures:
            out += ["", *compare_lecture(key, a.lectures[key], b.lectures[key], (a.name, b.name))]
    if only := sorted(set(a.lectures) ^ set(b.lectures)):
        out += ["", "Mapped in one run only: " + ", ".join(only)]
    return out
