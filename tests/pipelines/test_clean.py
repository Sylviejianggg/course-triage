from importlib.resources import files
from pathlib import Path

import pytest

from course_triage.demo.build import answer_key, build_lecture, load_course, to_echo360_json
from course_triage.models import Segment
from course_triage.pipelines.clean import Cleaner, Rule, load_rules, parse_rules
from course_triage.sources.transcripts.formats import parse_echo360_json

DEMO_RULES = parse_rules(
    files("course_triage.demo").joinpath("demo1000", "asr_corrections.toml").read_text("utf-8")
)
BUILT = {lec.key: build_lecture(lec) for lec in load_course().lectures}


def seg(text: str, confidence: float | None = 0.95) -> Segment:
    return Segment(0, 1000, text, confidence)


def cleaned_text(rules: list[Rule], text: str, course: str = "DEMO1000") -> str:
    return Cleaner(rules, course).clean_one(seg(text)).text


@pytest.mark.parametrize("key", BUILT)
def test_every_planted_trap_is_fixed_or_flagged(key: str) -> None:
    built = BUILT[key]
    cleaned = Cleaner(DEMO_RULES, "DEMO1000").clean(parse_echo360_json(to_echo360_json(built)))
    by_start = {c.raw.start_ms: c for c in cleaned}
    for trap in answer_key(built)["traps"]:
        c = by_start[trap["start_ms"]]
        fixed = trap["meant"] in c.text and trap["heard"] not in c.text
        assert fixed or c.suspicious, trap


def test_without_rules_confidence_misses_real_word_traps() -> None:
    """Why hint rules exist: the recogniser is sure about 'lock', 'naan' and 'group buy'."""
    cleaner = Cleaner([], "DEMO1000")
    missed = {
        trap["heard"]
        for built in BUILT.values()
        for trap in answer_key(built)["traps"]
        if not next(
            c
            for c in cleaner.clean(parse_echo360_json(to_echo360_json(built)))
            if c.raw.start_ms == trap["start_ms"]
        ).suspicious
    }
    assert missed == {"lock", "naan", "group buy"}


def test_hint_marks_suspicious_but_does_not_replace() -> None:
    c = Cleaner(DEMO_RULES, "DEMO1000").clean_one(seg("Use lock, not a loop."))
    assert c.text == "Use lock, not a loop."
    assert [r.meant for r in c.hints] == ["loc"]
    assert c.suspicious and not c.low_confidence


def test_low_confidence_alone_is_suspicious() -> None:
    cleaner = Cleaner([], "DEMO1000")
    assert cleaner.clean_one(seg("anything", 0.69)).suspicious
    assert not cleaner.clean_one(seg("anything", 0.70)).suspicious
    assert not cleaner.clean_one(seg("anything", None)).suspicious


def test_replace_is_whole_word_and_case_insensitive() -> None:
    rules = [Rule("group buy", "groupby", "replace")]
    assert cleaned_text(rules, "Then Group  Buy the column.") == "Then groupby the column."
    assert cleaned_text(rules, "a regroup buyer") == "a regroup buyer"


def test_hints_are_whole_word() -> None:
    cleaner = Cleaner([Rule("lock", "loc", "hint")], "DEMO1000")
    assert not cleaner.clean_one(seg("unlock the block, or locks")).hints


def test_longest_rule_wins_and_output_is_not_matched_again() -> None:
    rules = [
        Rule("lock", "loc", "replace"),
        Rule("I lock", "iloc", "replace"),
        Rule("iloc", "WRONG", "replace"),
    ]
    assert cleaned_text(rules, "I lock and lock") == "iloc and loc"


def test_symbol_rules_match_next_to_letters() -> None:
    assert cleaned_text([Rule("> > >", ">>>", "replace")], "type > > >print") == "type >>>print"


def test_course_scope() -> None:
    rules = [Rule("group buy", "groupby", "replace", ("DEMO1000",))]
    assert cleaned_text(rules, "group buy", "DEMO1000") == "groupby"
    assert cleaned_text(rules, "group buy", "OTHER") == "group buy"


@pytest.mark.parametrize(
    ("toml", "message"),
    [
        ('[[rule]]\nheard = "a"\nmeant = "b"\nmode = "fix"', "mode must be one of"),
        ('[[rule]]\nheard = " "\nmeant = "b"\nmode = "hint"', "heard must be"),
        ('[[rule]]\nheard = "a"\nmeant = "b"\nmode = "hint"\nmean = "c"', "unknown keys"),
        ('[[rules]]\nheard = "a"', "unknown top-level keys"),
        ('[[rule]]\nheard = "a"\nmeant = "b"\nmode = "hint"\ncourses = "X"', "list of course"),
        (
            '[[rule]]\nheard = "A b"\nmeant = "x"\nmode = "replace"\n'
            '[[rule]]\nheard = "a  B"\nmeant = "y"\nmode = "replace"',
            "conflicting replace rules",
        ),
    ],
)
def test_invalid_rules(toml: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_rules(toml)


def test_same_words_in_different_courses_is_not_a_conflict() -> None:
    rules = parse_rules(
        '[[rule]]\nheard = "a"\nmeant = "x"\nmode = "replace"\ncourses = ["C1"]\n'
        '[[rule]]\nheard = "a"\nmeant = "y"\nmode = "replace"\ncourses = ["C2"]'
    )
    assert cleaned_text(rules, "a", "C1") == "x"
    assert cleaned_text(rules, "a", "C2") == "y"


def test_rules_file_is_optional(tmp_path: Path) -> None:
    assert load_rules(tmp_path / "asr_corrections.toml") == []
    bad = tmp_path / "asr_corrections.toml"
    bad.write_text("not = [toml")
    with pytest.raises(ValueError, match=r"asr_corrections\.toml"):
        load_rules(bad)
