"""How stable a lecture's map is: the same input mapped N times, compared § by § and by time.

The author's standard (2026-11-15): over 3 runs, the level is the same in every run for at
least 90% of the lecture's time, every pair of runs agrees on at least 90% of it, and the 🔴
share of the time differs by at most 10 percentage points. "Every pair" is the strict reading
of "pairwise agreement ≥ 90%"; the mean is reported too. Whether the levels are still right
is a separate question this cannot answer: that is the DEMO evaluation (layer 3).

Only § numbers, times, levels and bases come out: titles and summaries are course content.
Comparisons are exact (fractions of milliseconds), so 90% is 90%, not 89.99999%.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from typing import Any

from course_triage.models import BASES, LEVELS, MapRow, Section

MIN_RUNS = 3
ALL_AGREE_MIN = Fraction(90, 100)
PAIR_AGREE_MIN = Fraction(90, 100)
RED_RANGE_MAX = Fraction(10, 100)
QUALITY_NOTE = (
    "Not measured here: whether the levels are still right (DEMO layer 3: severe misses "
    "still 0, levels and where-to-study no worse). Run the DEMO evaluation for that."
)
_MARK = {"red": "🔴", "yellow": "🟡", "white": "⚪"}


class StabilityInputError(ValueError):
    """The maps cannot be compared: different §, unknown levels, too few runs."""


@dataclass(frozen=True)
class Span:
    """One § and the time it covers; all a stability report needs of a section."""

    n: int
    start_ms: int
    end_ms: int

    @property
    def ms(self) -> int:
        return self.end_ms - self.start_ms


@dataclass(frozen=True)
class MapRun:
    """One run's map of the lecture: level and basis by § number."""

    name: str
    levels: Mapping[int, str]
    bases: Mapping[int, str]


@dataclass(frozen=True)
class MapRuns:
    lecture: str
    spans: tuple[Span, ...]
    runs: tuple[MapRun, ...]


def spans_of(sections: Sequence[Section]) -> tuple[Span, ...]:
    return tuple(Span(s.n, s.start_ms, s.end_ms) for s in sections)


def run_of(name: str, rows: Sequence[MapRow]) -> MapRun:
    return MapRun(name, {r.section: r.level for r in rows}, {r.section: r.basis for r in rows})


def validate(maps: MapRuns) -> None:
    """Raise StabilityInputError unless every run maps exactly the lecture's §."""
    numbers = [s.n for s in maps.spans]
    if not numbers:
        raise StabilityInputError("the lecture has no §")
    if len(set(numbers)) != len(numbers):
        raise StabilityInputError("a § number appears twice in the lecture")
    for s in maps.spans:
        if s.n < 1 or not 0 <= s.start_ms < s.end_ms:
            raise StabilityInputError(f"§{s.n}: invalid time range {s.start_ms}..{s.end_ms}")
    if len(maps.runs) < 2:
        raise StabilityInputError(f"need at least 2 maps to compare, got {len(maps.runs)}")
    names = [r.name for r in maps.runs]
    if len(set(names)) != len(names):
        raise StabilityInputError("two runs have the same name")
    expected = set(numbers)
    for run in maps.runs:
        for what, values, allowed in (
            ("level", run.levels, LEVELS),
            ("basis", run.bases, BASES),
        ):
            if set(values) != expected:
                missing = sorted(expected - set(values))
                extra = sorted(set(values) - expected)
                raise StabilityInputError(
                    f"{run.name}: {what} for § {missing} missing, for § {extra} not in the "
                    "lecture; the runs must map the same segmentation"
                )
            for n, value in values.items():
                if value not in allowed:
                    raise StabilityInputError(f"{run.name}: §{n} {what} {value!r} not in {allowed}")


@dataclass(frozen=True)
class Pair:
    a: str
    b: str
    agree_ms: int
    agree_sections: int


@dataclass(frozen=True)
class BasisGroup:
    """The § whose basis is the same in every run (``basis``), or not ("mixed")."""

    basis: str
    sections: int
    ms: int
    all_agree_ms: int


@dataclass(frozen=True)
class Stability:
    lecture: str
    spans: tuple[Span, ...]
    runs: tuple[MapRun, ...]
    total_ms: int
    all_agree: tuple[int, ...]  # § with the same level in every run
    all_agree_ms: int
    pairs: tuple[Pair, ...]
    red_ms: tuple[int, ...]  # per run
    two_level: tuple[int, ...]  # § that are 🔴 in one run and ⚪ in another
    two_level_pairs: int  # (§, pair of runs) with 🔴 against ⚪
    basis_changed: tuple[int, ...]  # § whose basis is not the same in every run
    inferred_vs_outline: tuple[int, ...]  # § inferred in one run, the outline in another
    by_basis: tuple[BasisGroup, ...]

    def all_agree_share(self) -> Fraction:
        return Fraction(self.all_agree_ms, self.total_ms)

    def pair_shares(self) -> tuple[Fraction, ...]:
        return tuple(Fraction(p.agree_ms, self.total_ms) for p in self.pairs)

    def red_shares(self) -> tuple[Fraction, ...]:
        return tuple(Fraction(r, self.total_ms) for r in self.red_ms)

    def red_range(self) -> Fraction:
        shares = self.red_shares()
        return max(shares) - min(shares)

    def checks(self) -> list[tuple[str, bool]]:
        """Each criterion of the standard, with whether it holds."""
        lowest = min(self.pair_shares())
        return [
            (f"at least {MIN_RUNS} runs (got {len(self.runs)})", len(self.runs) >= MIN_RUNS),
            (
                f"same level in every run for ≥ {_pct(ALL_AGREE_MIN)} of the time "
                f"(got {_pct(self.all_agree_share())})",
                self.all_agree_share() >= ALL_AGREE_MIN,
            ),
            (
                f"every pair of runs agrees on ≥ {_pct(PAIR_AGREE_MIN)} of the time "
                f"(lowest {_pct(lowest)})",
                lowest >= PAIR_AGREE_MIN,
            ),
            (
                f"🔴 share of the time differs by ≤ {_points(RED_RANGE_MAX)} "
                f"(got {_points(self.red_range())})",
                self.red_range() <= RED_RANGE_MAX,
            ),
        ]

    def passed(self) -> bool:
        return all(ok for _, ok in self.checks())


def measure(maps: MapRuns) -> Stability:
    validate(maps)
    spans, runs = maps.spans, maps.runs
    total = sum(s.ms for s in spans)

    def levels(n: int) -> set[str]:
        return {r.levels[n] for r in runs}

    def bases(n: int) -> set[str]:
        return {r.bases[n] for r in runs}

    agree = tuple(s.n for s in spans if len(levels(s.n)) == 1)
    pairs = tuple(
        Pair(
            a.name,
            b.name,
            sum(s.ms for s in spans if a.levels[s.n] == b.levels[s.n]),
            sum(a.levels[s.n] == b.levels[s.n] for s in spans),
        )
        for a, b in combinations(runs, 2)
    )
    groups: dict[str, list[Span]] = {}
    for s in spans:
        found = bases(s.n)
        groups.setdefault(found.pop() if len(found) == 1 else "mixed", []).append(s)
    order = [*BASES, "mixed"]
    return Stability(
        lecture=maps.lecture,
        spans=spans,
        runs=runs,
        total_ms=total,
        all_agree=agree,
        all_agree_ms=sum(s.ms for s in spans if s.n in agree),
        pairs=pairs,
        red_ms=tuple(sum(s.ms for s in spans if r.levels[s.n] == "red") for r in runs),
        two_level=tuple(s.n for s in spans if {"red", "white"} <= levels(s.n)),
        two_level_pairs=sum(
            {a.levels[s.n], b.levels[s.n]} == {"red", "white"}
            for s in spans
            for a, b in combinations(runs, 2)
        ),
        basis_changed=tuple(s.n for s in spans if len(bases(s.n)) > 1),
        inferred_vs_outline=tuple(
            s.n for s in spans if {"inferred", "assessment_info"} <= bases(s.n)
        ),
        by_basis=tuple(
            BasisGroup(
                basis,
                len(groups[basis]),
                sum(s.ms for s in groups[basis]),
                sum(s.ms for s in groups[basis] if s.n in agree),
            )
            for basis in order
            if basis in groups
        ),
    )


def _pct(x: Fraction) -> str:
    return f"{float(x) * 100:.1f}%"


def _points(x: Fraction) -> str:
    return f"{float(x) * 100:.1f} points"


def _min(ms: int) -> str:
    return f"{ms / 60_000:.1f} min"


def _numbers(ns: Sequence[int]) -> str:
    return ", ".join(f"§{n}" for n in ns) if ns else "none"


def render(st: Stability) -> list[str]:
    """Markdown lines: the verdict first, then each measure and the § table."""
    names = [r.name for r in st.runs]
    out = [
        f"# Map stability: {st.lecture}, {len(st.runs)} runs",
        "",
        f"Verdict: {'PASS' if st.passed() else 'FAIL'}",
        "",
        *(f"- {'pass' if ok else 'FAIL'}: {text}" for text, ok in st.checks()),
        "",
        QUALITY_NOTE,
        "",
        "## Agreement",
        "",
        f"Same level in every run: {len(st.all_agree)}/{len(st.spans)} §, "
        f"{_min(st.all_agree_ms)} of {_min(st.total_ms)} ({_pct(st.all_agree_share())})",
        "",
        "| Pair | Same level (§) | Same level (time) |",
        "|---|--:|--:|",
        *(
            f"| {p.a} vs {p.b} | {p.agree_sections}/{len(st.spans)} | {_pct(share)} |"
            for p, share in zip(st.pairs, st.pair_shares(), strict=True)
        ),
        "",
        f"Pairs by time: lowest {_pct(min(st.pair_shares()))}, "
        f"mean {_pct(sum(st.pair_shares(), Fraction(0)) / len(st.pairs))}",
        "",
        "## Levels per run",
        "",
        "| Run | 🔴 / 🟡 / ⚪ (§) | 🔴 share of the time |",
        "|---|--:|--:|",
        *(
            f"| {r.name} | "
            + " / ".join(str(sum(v == lv for v in r.levels.values())) for lv in LEVELS)
            + f" | {_pct(share)} |"
            for r, share in zip(st.runs, st.red_shares(), strict=True)
        ),
        "",
        f"🔴 share range: {_points(st.red_range())}",
        f"Two-level jumps (🔴 in one run, ⚪ in another): {len(st.two_level)} § "
        f"({_min(sum(s.ms for s in st.spans if s.n in st.two_level))}), "
        f"{st.two_level_pairs} (§, pair) cases: {_numbers(st.two_level)}",
        "",
        "## Basis",
        "",
        f"Basis not the same in every run: {len(st.basis_changed)} § "
        f"({_numbers(st.basis_changed)})",
        f"Inferred in one run, outline (assessment_info) in another: "
        f"{len(st.inferred_vs_outline)} § ({_numbers(st.inferred_vs_outline)})",
        "",
        "| Basis in every run | § | Time | Same level (time) |",
        "|---|--:|--:|--:|",
        *(
            f"| {g.basis} | {g.sections} | {_min(g.ms)} | {_pct(Fraction(g.all_agree_ms, g.ms))} |"
            for g in st.by_basis
        ),
        "",
        "## By §",
        "",
        "| § | Time | " + " | ".join(names) + " |",
        "|---|--:|" + "---|" * len(names),
        *(
            f"| §{s.n}{'' if s.n in st.all_agree else ' ≠'} | {_min(s.ms)} | "
            + " | ".join(f"{_MARK[r.levels[s.n]]} {r.bases[s.n]}" for r in st.runs)
            + " |"
            for s in st.spans
        ),
    ]
    return out


# ---------------------------------------------------------------------------- files


def to_json(maps: MapRuns) -> dict[str, Any]:
    """What a stability file holds: no titles, summaries or quotes."""
    return {
        "lecture": maps.lecture,
        "sections": [{"n": s.n, "start_ms": s.start_ms, "end_ms": s.end_ms} for s in maps.spans],
        "runs": [
            {
                "name": r.name,
                "rows": [
                    {"section": s.n, "level": r.levels[s.n], "basis": r.bases[s.n]}
                    for s in maps.spans
                    if s.n in r.levels
                ],
            }
            for r in maps.runs
        ],
    }


def from_json(data: Any) -> MapRuns:
    """Read a stability file; StabilityInputError says what is wrong with it."""
    try:
        spans = tuple(
            Span(int(s["n"]), int(s["start_ms"]), int(s["end_ms"])) for s in data["sections"]
        )
        runs = []
        for i, r in enumerate(data["runs"], 1):
            rows = r["rows"]
            numbers = [int(row["section"]) for row in rows]
            if len(set(numbers)) != len(numbers):
                raise StabilityInputError(f"run {i}: a § has two rows")
            runs.append(
                MapRun(
                    str(r.get("name") or f"run{i}"),
                    {int(row["section"]): str(row["level"]) for row in rows},
                    {int(row["section"]): str(row["basis"]) for row in rows},
                )
            )
        maps = MapRuns(str(data.get("lecture", "")), spans, tuple(runs))
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        if isinstance(exc, StabilityInputError):
            raise
        raise StabilityInputError(f"not a stability file ({type(exc).__name__}: {exc})") from exc
    validate(maps)
    return maps


def load(path: Path) -> MapRuns:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise StabilityInputError(f"cannot read {path}: {exc}") from exc
    return from_json(data)


def save(maps: MapRuns, path: Path) -> None:
    path.write_text(json.dumps(to_json(maps), indent=1) + "\n", encoding="utf-8")
