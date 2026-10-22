from course_triage.evals.checks import LectureChecks
from course_triage.evals.compare import LectureRun, Run, compare, red_share
from course_triage.models import Section
from course_triage.store.llm_calls import Spend

MIN = 60_000
SECTIONS = (
    Section(1, 0, 10 * MIN, "content", "Reading files"),
    Section(2, 10 * MIN, 15 * MIN, "content", "Missing values"),
    Section(3, 15 * MIN, 20 * MIN, "logistics", "Lab times"),
)


def checks(failures: tuple[str, ...] = ()) -> LectureChecks:
    return LectureChecks("w1l1", failures, 0, (3, 3), (4, 4), (2, 2), (1, 1), (0, 0))


def lecture(levels: dict[int, str], sections: tuple[Section, ...] = SECTIONS) -> LectureRun:
    return LectureRun(sections, levels, 5, checks())


def run(name: str, levels: dict[int, str], cost: float = 0.2) -> Run:
    spend = (Spend("segment", 1, 1000, 100, 0.01), Spend("map", 1, 4000, 1000, cost))
    return Run(name, {"w1l1": lecture(levels)}, spend)


HIGH = {1: "red", 2: "red", 3: "white"}


def test_red_share_is_by_time() -> None:
    assert red_share(SECTIONS, HIGH) == 0.75
    assert red_share(SECTIONS, {1: "yellow", 2: "red", 3: "white"}) == 0.25
    assert red_share((), {}) == 0.0


def test_a_dropped_red_is_named_with_its_minutes() -> None:
    lines = compare(run("high", HIGH), run("medium", {1: "yellow", 2: "red", 3: "yellow"}, 0.1))
    assert "| map | 4,000 | 1,000 | 0.200 | 4,000 | 1,000 | 0.100 |" in lines
    assert "| Total | 5,000 | 1,100 | 0.210 | 5,000 | 1,100 | 0.110 |" in lines
    assert "| 🔴 / 🟡 / ⚪ | 2 / 0 / 1 | 1 / 2 / 0 |" in lines
    assert "| 🔴 share of the time | 75% | 25% |" in lines
    assert "Same level: 1/3" in lines
    assert "Differ: §1 🔴→🟡, §3 ⚪→🟡" in lines
    assert "🔴 in high, not in medium: 1 § (10.0 min)" in lines


def test_the_same_levels() -> None:
    lines = compare(run("a", HIGH), run("b", HIGH))
    assert "Same level: 3/3" in lines
    assert "🔴 in a, not in b: 0 §" in lines
    assert not any(line.startswith("Differ") for line in lines)


def test_levels_are_not_compared_across_different_splits() -> None:
    other = (Section(1, 0, 12 * MIN, "content", "Reading files"), *SECTIONS[1:])
    b = Run("b", {"w1l1": lecture(HIGH, other)}, ())
    lines = compare(run("a", HIGH), b)
    assert "The two runs split the lecture differently: levels not compared by §." in lines
    assert not any(line.startswith("Same level") for line in lines)
    assert "| map | 4,000 | 1,000 | 0.200 | 0 | 0 | 0.000 |" in lines  # b made no calls


def test_lectures_in_one_run_only_are_listed() -> None:
    b = Run("b", {"w1l2": lecture(HIGH)}, ())
    lines = compare(run("a", HIGH), b)
    assert lines[-1] == "Mapped in one run only: w1l1, w1l2"


def test_only_numbers_come_out() -> None:
    text = "\n".join(compare(run("a", HIGH), run("b", {1: "white", 2: "red", 3: "white"})))
    assert not any(s.title in text for s in SECTIONS)
