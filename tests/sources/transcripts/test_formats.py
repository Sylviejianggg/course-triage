import re

import pytest

from course_triage.demo.build import (
    NEEDS_WORK_BELOW,
    build_lecture,
    load_course,
    to_echo360_json,
    to_vtt,
)
from course_triage.sources.transcripts.formats import parse_echo360_json, parse_vtt

BUILT = {lec.key: build_lecture(lec) for lec in load_course().lectures}


@pytest.mark.parametrize("key", BUILT)
def test_json_matches_the_generated_cues(key: str) -> None:
    built = BUILT[key]
    segments = parse_echo360_json(to_echo360_json(built))
    assert [(s.start_ms, s.end_ms, s.text) for s in segments] == [
        (c.start_ms, c.end_ms, c.text) for c in built.cues
    ]
    # Echo360's 0-100 average becomes 0-1.
    assert [s.confidence for s in segments] == [c.confidence / 100 for c in built.cues]


@pytest.mark.parametrize("key", BUILT)
def test_vtt_and_json_agree(key: str) -> None:
    built = BUILT[key]
    from_json = parse_echo360_json(to_echo360_json(built))
    from_vtt = parse_vtt(to_vtt(built))
    assert [(s.start_ms, s.end_ms, s.text) for s in from_vtt] == [
        (s.start_ms, s.end_ms, s.text) for s in from_json
    ]
    # VTT confidence is the unrounded mean of the word confidences in NOTE CONF.
    for seg, cue in zip(from_vtt, built.cues, strict=True):
        assert seg.confidence == pytest.approx(
            sum(cue.word_confidence) / len(cue.word_confidence) / 100
        )


def test_confidence_flags_unsure_traps_but_not_real_word_traps() -> None:
    """The point of keeping confidence: low ones go to the LLM, but 'lock' slips through."""
    segments = parse_echo360_json(to_echo360_json(BUILT["w1l1"]))
    threshold = NEEDS_WORK_BELOW / 100
    i_lock = [s for s in segments if "I lock" in s.text]  # iloc, recogniser unsure
    lock = [s for s in segments if re.search(r"(?<!I )\block\b", s.text)]  # loc, sure
    assert i_lock and lock
    assert all(s.confidence is not None and s.confidence < threshold for s in i_lock)
    assert all(s.confidence is not None and s.confidence >= threshold for s in lock)


def test_plain_vtt_from_elsewhere() -> None:
    text = (
        "﻿WEBVTT\r\nKind: captions\r\n\r\n"
        "NOTE a comment\r\n\r\n"
        "1\r\n00:01.000 --> 00:02.500 align:start\r\n<v Lecturer>Tom &amp; Jerry</v>\r\n\r\n"
        "01:00:00.000 --> 01:00:01.000\r\nfirst line\r\nsecond <b>line</b>\r\n"
    )
    segments = parse_vtt(text)
    assert [(s.start_ms, s.end_ms, s.text, s.confidence) for s in segments] == [
        (1000, 2500, "Tom & Jerry", None),
        (3_600_000, 3_601_000, "first line second line", None),
    ]


def test_a_blank_line_with_spaces_still_ends_a_cue() -> None:
    """Some editors leave spaces on the empty line: the next cue's timing must not become
    text of this one."""
    text = "WEBVTT\n \n00:01.000 --> 00:02.000\nfirst\n \t\n00:02.000 --> 00:03.000\nsecond\n"
    assert [s.text for s in parse_vtt(text)] == ["first", "second"]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "00:01.000 --> 00:02.000\nno header",
        "WEBVTT\n\nsecret words without timing",
        "WEBVTT\n\n00:01.000 --> 00:02.000\nhi\n\nNOTE CONF not json",
        "WEBVTT\n\n00:02.000 --> 00:01.000\nbackwards",
    ],
)
def test_bad_vtt(text: str) -> None:
    with pytest.raises(ValueError) as exc:
        parse_vtt(text)
    # Errors end up in the run table and the terminal: never transcript content.
    assert "secret" not in str(exc.value)


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        '{"cues": []}',
        '{"data": {"contentJSON": {"cues": [{"startMs": 0, "endMs": 1}]}}}',
        '{"data": {"contentJSON": {"cues": [{"startMs": 5, "endMs": 1, "content": "x"}]}}}',
    ],
)
def test_bad_json(text: str) -> None:
    with pytest.raises(ValueError):
        parse_echo360_json(text)
