import pytest

from course_triage.demo.build import answer_key, build_lecture, load_course, to_echo360_json
from course_triage.models import Segment
from course_triage.pipelines.clean import CleanedSegment, Cleaner, Rule
from course_triage.pipelines.lines import MAX_LINE_MS, render, to_lines
from course_triage.sources.transcripts.formats import parse_echo360_json

BUILT = {lec.key: build_lecture(lec) for lec in load_course().lectures}


def cues(*texts: str, ms: int = 3000) -> list[CleanedSegment]:
    """Back-to-back cues of ``ms`` each."""
    return Cleaner([], "X").clean(
        Segment(i * ms, (i + 1) * ms, text, 0.95) for i, text in enumerate(texts)
    )


def test_cues_are_joined_until_a_sentence_ends() -> None:
    lines = to_lines(cues("Can you hear me at", "the back?", "Great. Welcome to", "the course."))
    assert [line.text for line in lines] == [
        "Can you hear me at the back?",
        "Great. Welcome to the course.",  # "Great." ends mid-cue: the line runs on
    ]
    assert [(line.n, line.start_ms, line.end_ms) for line in lines] == [
        (0, 0, 6000),
        (1, 6000, 12000),
    ]
    assert [line.segments for line in lines] == [range(0, 2), range(2, 4)]


@pytest.mark.parametrize("ending", ["done.", "right?", "wow!", 'he said "stop."', "(see p.4.)"])
def test_sentence_endings(ending: str) -> None:
    assert len(to_lines(cues(ending, "next"))) == 2


def test_no_sentence_end_inside_a_word() -> None:
    assert len(to_lines(cues("call df.head", "and then look"))) == 1


def test_unpunctuated_captions_are_capped() -> None:
    lines = to_lines(cues(*["and so on"] * 25, ms=3000))  # 75 s, no full stop anywhere
    assert [line.end_ms - line.start_ms for line in lines] == [MAX_LINE_MS, MAX_LINE_MS, 15_000]


def test_a_trailing_unfinished_sentence_is_kept() -> None:
    assert [line.text for line in to_lines(cues("The end.", "and one more"))] == [
        "The end.",
        "and one more",
    ]


def test_lines_carry_cleaned_text() -> None:
    cleaned = Cleaner([Rule("read CSV", "read_csv", "replace")], "X").clean(
        [Segment(0, 1000, "Call read CSV.", 0.9)]
    )
    assert to_lines(cleaned)[0].text == "Call read_csv."


def test_render() -> None:
    assert render(to_lines(cues("One.", "Two."))) == "[0] One.\n[1] Two."


@pytest.mark.parametrize("key", BUILT)
def test_every_demo_section_starts_on_a_line(key: str) -> None:
    """Otherwise a correct segmentation of DEMO1000 could not even be expressed."""
    built = BUILT[key]
    lines = to_lines(Cleaner([], "DEMO1000").clean(parse_echo360_json(to_echo360_json(built))))
    starts = {line.start_ms for line in lines}
    for section in answer_key(built)["sections"]:
        assert section["start_ms"] in starts, section["title"]


def test_a_line_ends_where_a_section_starts() -> None:
    lines = to_lines(cues("so that is it and", "now the next topic.", "More."), [0, 3000])
    assert [line.text for line in lines] == ["so that is it and", "now the next topic.", "More."]
    assert [line.segments for line in lines] == [range(0, 1), range(1, 2), range(2, 3)]


@pytest.mark.parametrize("key", BUILT)
def test_section_starts_do_not_move_the_demo_lines(key: str) -> None:
    """DEMO sections start on lines already, so the cassettes' prompts are unchanged."""
    built = BUILT[key]
    cleaned = Cleaner([], "DEMO1000").clean(parse_echo360_json(to_echo360_json(built)))
    starts = [s["start_ms"] for s in answer_key(built)["sections"]]
    assert to_lines(cleaned, starts) == to_lines(cleaned)
