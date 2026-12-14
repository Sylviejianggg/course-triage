import json
from fractions import Fraction
from pathlib import Path

import map_stability
import pytest

from course_triage.evals.stability import (
    BasisGroup,
    MapRun,
    MapRuns,
    Pair,
    Span,
    StabilityInputError,
    load,
    measure,
    render,
    save,
)

MIN = 60_000
FIXTURES = Path(__file__).parent / "stability"


def spans(*minutes: float) -> tuple[Span, ...]:
    out, t = [], 0
    for n, m in enumerate(minutes, 1):
        out.append(Span(n, t, t + round(m * MIN)))
        t += round(m * MIN)
    return tuple(out)


def run(name: str, levels: str, bases: tuple[str, ...]) -> MapRun:
    """levels as letters, one per §: r(ed), y(ellow), w(hite)."""
    full = {"r": "red", "y": "yellow", "w": "white"}
    return MapRun(
        name,
        {n: full[c] for n, c in enumerate(levels, 1)},
        dict(enumerate(bases, 1)),
    )


Q, A, N, P = "lecturer_quote", "assessment_info", "inferred", "practice_lab"

# Four §: 10, 5, 3 and 2 minutes (20 in all).
HAND = MapRuns(
    "hand",
    spans(10, 5, 3, 2),
    (
        run("A", "rryw", (Q, A, N, N)),
        run("B", "ryyw", (Q, N, N, N)),
        run("C", "rryr", (Q, A, N, P)),
    ),
)


def test_every_measure_on_a_hand_computed_example() -> None:
    """Worked by hand, minutes per § 10 / 5 / 3 / 2, total 20:

    - same level in every run: §1 (10) and §3 (3): 13/20 = 65%, 2 of 4 §
    - A vs B agree on §1, §3, §4: 10+3+2 = 15/20 = 75%; A vs C on §1, §2, §3: 18/20 = 90%;
      B vs C on §1, §3: 13/20 = 65%. Lowest 65%, mean (75+90+65)/3 = 76.7%
    - 🔴 time: A §1+§2 = 15 (75%), B §1 = 10 (50%), C §1+§2+§4 = 17 (85%): range 35 points
    - 🔴 against ⚪: only §4 (A, B white; C red), 2 minutes; pairs A vs C, B vs C: 2 cases
    - basis differs on §2 (outline / inferred) and §4 (inferred / practice): 2 §, of which
      §2 flips between inferred and the outline
    - basis the same in every run: lecturer_quote §1 (10 min, all agree), inferred §3 (3 min,
      all agree); mixed §2 + §4 (7 min, none agree)
    - verdict: fail on all three thresholds; 3 runs is enough
    """
    st = measure(HAND)
    assert st.total_ms == 20 * MIN
    assert st.all_agree == (1, 3)
    assert st.all_agree_share() == Fraction(13, 20)
    assert st.pairs == (
        Pair("A", "B", 15 * MIN, 3),
        Pair("A", "C", 18 * MIN, 3),
        Pair("B", "C", 13 * MIN, 2),
    )
    assert st.pair_shares() == (Fraction(3, 4), Fraction(9, 10), Fraction(13, 20))
    assert st.red_shares() == (Fraction(3, 4), Fraction(1, 2), Fraction(17, 20))
    assert st.red_range() == Fraction(35, 100)
    assert st.two_level == (4,)
    assert st.two_level_pairs == 2
    assert st.basis_changed == (2, 4)
    assert st.inferred_vs_outline == (2,)
    assert st.by_basis == (
        BasisGroup(Q, 1, 10 * MIN, 10 * MIN),
        BasisGroup(N, 1, 3 * MIN, 3 * MIN),
        BasisGroup("mixed", 2, 7 * MIN, 0),
    )
    assert [ok for _, ok in st.checks()] == [True, False, False, False]
    assert not st.passed()

    lines = render(st)
    assert lines[2] == "Verdict: FAIL"
    assert "Same level in every run: 2/4 §, 13.0 min of 20.0 min (65.0%)" in lines
    assert "| A vs C | 3/4 | 90.0% |" in lines
    assert "Pairs by time: lowest 65.0%, mean 76.7%" in lines
    assert "| C | 3 / 1 / 0 | 85.0% |" in lines  # rryr
    assert "🔴 share range: 35.0 points" in lines
    assert any(line.startswith("Two-level jumps") and "1 § (2.0 min), 2 (§, pair)" in line
               for line in lines)  # fmt: skip
    assert "| mixed | 2 | 7.0 min | 0.0% |" in lines
    assert "| §2 ≠ | 5.0 min | 🔴 assessment_info | 🟡 inferred | 🔴 assessment_info |" in lines


def test_the_thresholds_are_exact() -> None:
    """One minute of ten differing in one run: exactly 90% and exactly 10 points pass."""
    same = (N,) * 4
    at = MapRuns(
        "edge",
        spans(4, 3, 2, 1),
        (run("a", "rryw", same), run("b", "rryw", same), run("c", "rryr", same)),
    )
    st = measure(at)
    assert st.all_agree_share() == Fraction(9, 10)
    assert st.red_range() == Fraction(1, 10)
    assert st.passed()

    over = MapRuns("edge", spans(4, 3, 1.9, 1.1), at.runs)
    assert not measure(over).passed()


def test_two_runs_never_pass() -> None:
    same = (N, N)
    st = measure(MapRuns("two", spans(1, 1), (run("a", "ry", same), run("b", "ry", same))))
    assert st.all_agree_share() == 1
    assert st.checks()[0] == ("at least 3 runs (got 2)", False)
    assert not st.passed()


def test_every_pair_must_agree_not_just_the_mean() -> None:
    """Pairs 100%, 85%, 85%: the mean (90%) would pass, the lowest pair does not."""
    same = (N, N)
    st = measure(
        MapRuns(
            "pairs",
            spans(17, 3),
            (run("a", "ry", same), run("b", "ry", same), run("c", "rr", same)),
        )
    )
    assert st.pair_shares() == (1, Fraction(17, 20), Fraction(17, 20))
    shares = st.pair_shares()
    assert sum(shares, Fraction(0)) / 3 == Fraction(9, 10)
    assert min(shares) < Fraction(9, 10)
    assert st.checks()[2][1] is False


@pytest.mark.parametrize(
    ("runs", "message"),
    [
        ((run("a", "rr", (N, N)), run("b", "r", (N,))), "missing"),
        ((run("a", "rr", (N, N)), run("b", "rrr", (N, N, N))), "not in the lecture"),
        ((run("a", "rr", (N, N)),), "at least 2 maps"),
        ((run("a", "rr", (N, N)), run("a", "rr", (N, N))), "same name"),
        ((run("a", "rr", (N, N)), run("b", "rr", (N, "guess"))), "not in"),
    ],
)
def test_maps_that_cannot_be_compared(runs: tuple[MapRun, ...], message: str) -> None:
    with pytest.raises(StabilityInputError, match=message):
        measure(MapRuns("bad", spans(1, 1), runs))


def test_a_level_that_is_not_a_level() -> None:
    bad = MapRun("b", {1: "red", 2: "orange"}, {1: N, 2: N})
    with pytest.raises(StabilityInputError, match="'orange'"):
        measure(MapRuns("bad", spans(1, 1), (run("a", "rr", (N, N)), bad)))


def test_a_file_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "runs.json"
    save(HAND, path)
    assert load(path) == HAND
    text = path.read_text(encoding="utf-8")
    assert set(json.loads(text)) == {"lecture", "sections", "runs"}


def test_a_file_with_two_rows_for_one_section(tmp_path: Path) -> None:
    path = tmp_path / "runs.json"
    save(HAND, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["runs"][0]["rows"].append(data["runs"][0]["rows"][0])
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(StabilityInputError, match="two rows"):
        load(path)


@pytest.mark.parametrize("content", ["not json", "[]", '{"sections": [], "runs": []}'])
def test_a_broken_file_is_reported(tmp_path: Path, content: str) -> None:
    path = tmp_path / "runs.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(StabilityInputError):
        load(path)
    assert map_stability.main(["report", str(path)]) == map_stability.EXIT_INPUT


def test_the_consistent_fake_maps_pass(capsys: pytest.CaptureFixture[str]) -> None:
    code = map_stability.main(["report", str(FIXTURES / "consistent.json")])
    out = capsys.readouterr().out
    assert code == map_stability.EXIT_PASS
    assert "Verdict: PASS" in out
    assert "Same level in every run: 24/25 §, 110.0 min of 114.0 min (96.5%)" in out


def test_the_inconsistent_fake_maps_fail(capsys: pytest.CaptureFixture[str]) -> None:
    """Reverse check: a run that shifts the whole map, as on 2026-11-15, must not pass."""
    code = map_stability.main(["report", str(FIXTURES / "inconsistent.json")])
    out = capsys.readouterr().out
    assert code == map_stability.EXIT_FAIL
    assert "Verdict: FAIL" in out
    assert "- FAIL: same level in every run for ≥ 90.0% of the time (got 56.1%)" in out
    assert "- FAIL: every pair of runs agrees on ≥ 90.0% of the time (lowest 56.1%)" in out
    assert "- FAIL: 🔴 share of the time differs by ≤ 10.0 points (got 36.8 points)" in out
    assert "| lecturer_quote | 3 | 14.0 min | 100.0% |" in out


def test_repeat_maps_the_demo_from_the_recordings(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Replay gives the same map each run, so it passes; the stored map is left alone (it
    exists already, and the runs still happen)."""
    saved = tmp_path / "w1l2.json"
    argv = ["repeat", "--demo", "--lecture", "w1l2", "--runs", "3", "--mode", "replay"]
    code = map_stability.main([*argv, "--save", str(saved), "--env", str(tmp_path / ".env")])
    out = capsys.readouterr().out
    assert code == map_stability.EXIT_PASS
    assert "every run replays the same recording" in out  # a pass that measures nothing
    # The demo's own build is one line, not nine about another lecture.
    assert "Built DEMO1000 from the shipped recordings (no API calls)." in out
    assert "Materials DEMO1000" not in out and "Layer 3:" not in out
    assert "Spent:" not in out  # nothing live
    assert out.count("DEMO1000 w1l2: 8 rows (not stored)") == 3
    assert "Same level in every run: 8/8 §" in out
    maps = load(saved)
    assert [r.name for r in maps.runs] == ["run1", "run2", "run3"]
    assert maps.lecture == "DEMO1000 w1l2"


@pytest.mark.parametrize("mode", ["auto", "record"])
def test_live_runs_never_share_a_cassette_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """auto replays what is already recorded: if every run used the config's folder, runs 2..N
    would replay run 1 and the report would pass by construction. Each live run gets an empty
    folder of its own unless --cassettes names one."""
    seen: list[Path | None] = []

    def fake_repeat(*args: object, cassettes: Path | None, **kwargs: object) -> None:
        seen.append(cassettes)
        return None

    monkeypatch.setattr(map_stability, "repeat", fake_repeat)
    argv = ["repeat", "--demo", "--lecture", "w1l2", "--mode", mode]
    assert map_stability.main([*argv, "--env", str(tmp_path / ".env")]) == 2
    assert map_stability.main(["repeat", "--demo", "--lecture", "w1l2", "--mode", "replay",
                               "--env", str(tmp_path / ".env")]) == 2  # fmt: skip
    live, replay = seen
    assert live is not None and live.name == "live"
    assert replay is None


def test_repeat_on_a_lecture_that_is_not_there(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["repeat", "--demo", "--lecture", "w9l1", "--runs", "2", "--mode", "replay"]
    assert map_stability.main([*argv, "--env", str(tmp_path / ".env")]) == 2
    assert "w9l1 is not segmented" in capsys.readouterr().err


def test_a_lecture_name_must_look_like_one() -> None:
    assert map_stability.parse_lecture("w3l2") == (3, 2)
    assert map_stability.parse_lecture("W12L1") == (12, 1)
    with pytest.raises(Exception, match="w<week>l<n>"):
        map_stability.parse_lecture("lecture 3")


def test_replay_of_a_course_needs_a_recording_per_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """One cassette folder replays one answer N times: it would pass by construction."""
    argv = ["repeat", "--lecture", "w3l2", "--mode", "replay", "--env", str(tmp_path / ".env")]
    assert map_stability.main([*argv, "--config", str(tmp_path / "none.toml")]) == 2
    assert "--cassettes" in capsys.readouterr().err


def test_a_save_path_that_cannot_be_written_stops_before_anything_is_spent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def must_not_run(*args: object, **kwargs: object) -> None:
        raise AssertionError("mapped before checking --save")

    monkeypatch.setattr(map_stability, "repeat", must_not_run)
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("x")
    argv = ["repeat", "--demo", "--lecture", "w1l2", "--mode", "record"]
    save_to = blocker / "w1l2.json"
    code = map_stability.main([*argv, "--save", str(save_to), "--env", str(tmp_path / ".env")])
    assert code == map_stability.EXIT_INPUT
    assert "--save" in capsys.readouterr().err


def test_the_report_is_printed_even_when_saving_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def disk_full(*args: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(map_stability, "save", disk_full)
    argv = ["repeat", "--demo", "--lecture", "w1l2", "--runs", "2", "--mode", "replay"]
    saved = tmp_path / "w1l2.json"
    code = map_stability.main([*argv, "--save", str(saved), "--env", str(tmp_path / ".env")])
    captured = capsys.readouterr()
    assert code == map_stability.EXIT_INPUT
    assert "Same level in every run" in captured.out
    assert "No space left on device" in captured.err


def test_live_runs_add_up_their_spend_and_say_status_does_not_see_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Three runs each print their own cost; the total, and the tokens, come once at the end.
    --demo works on a temporary database, so `status` never counts this spend."""
    import json as json_module
    from functools import partial

    from tests.llm.fake_anthropic import FakeAnthropic, Reply
    from tests.pipelines.test_map import full_input
    from tests.pipelines.test_map import reference as reference_map

    answer = json_module.dumps(reference_map("w1l2", full_input("w1l2")).model_dump())
    fake = FakeAnthropic([Reply(answer, input_tokens=4000, output_tokens=1000)] * 3)
    monkeypatch.setattr(
        map_stability,
        "run_llm_command",
        partial(map_stability.run_llm_command, anthropic_client=fake.client()),
    )
    argv = ["repeat", "--demo", "--lecture", "w1l2", "--runs", "3", "--mode", "record"]
    argv += ["--cassettes", str(tmp_path / "rec"), "--env", str(tmp_path / ".env")]
    map_stability.main(argv)
    out = capsys.readouterr().out
    assert out.count("LLM: 1 live calls, $0.0180") == 3
    assert (
        "Spent: 3 live calls, 12000 input and 3000 output tokens"
        " (0 read from the cache, 0 written to it), $0.0540, on claude-sonnet-5-5." in out
    )
    assert "--demo uses a temporary database: `course-triage status` does not count this." in out
