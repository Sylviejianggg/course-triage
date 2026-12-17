import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from course_triage.demo.build import answer_key, build_lecture, load_course, to_echo360_json
from course_triage.llm import LlmClient
from course_triage.models import SECTION_KINDS, Section
from course_triage.pipelines.clean import Cleaner
from course_triage.pipelines.lines import Line, render, to_lines
from course_triage.pipelines.segment import (
    MAX_TOKENS,
    PURPOSE,
    SYSTEM,
    SectionOut,
    SegmentationError,
    SegmentationOut,
    build_request,
    segment_transcript,
    system_prompt,
    to_sections,
)
from course_triage.sources.transcripts.formats import parse_echo360_json, parse_vtt
from course_triage.store import connect, transaction
from course_triage.store.courses import ensure_course, ensure_lecture
from course_triage.store.sections import output_language_of, sections_of
from course_triage.store.transcripts import add_transcript, segments_of
from tests.llm.fake_anthropic import FakeAnthropic, Reply

BUILT = {lec.key: build_lecture(lec) for lec in load_course().lectures}
CLEANER = Cleaner([], "DEMO1000")


def demo_lines(key: str) -> list[Line]:
    return to_lines(CLEANER.clean(parse_echo360_json(to_echo360_json(BUILT[key]))))


def reference(key: str) -> SegmentationOut:
    """The segmentation the answer key expects, as the model would return it."""
    line_at = {line.start_ms: line.n for line in demo_lines(key)}
    return SegmentationOut(
        sections=[
            SectionOut(start_line=line_at[s["start_ms"]], kind=s["kind"], title=s["title"])
            for s in answer_key(BUILT[key])["sections"]
        ]
    )


def out(*sections: tuple[int, str, str]) -> SegmentationOut:
    return SegmentationOut(
        sections=[SectionOut(start_line=n, kind=k, title=t) for n, k, t in sections]  # type: ignore[arg-type]
    )


LINES = demo_lines("w1l1")


@pytest.mark.parametrize("key", BUILT)
def test_the_answer_key_segmentation_gives_the_answer_key_times(key: str) -> None:
    expected = [
        (s["n"], s["start_ms"], s["end_ms"], s["kind"]) for s in answer_key(BUILT[key])["sections"]
    ]
    got = [
        (s.n, s.start_ms, s.end_ms, s.kind) for s in to_sections(reference(key), demo_lines(key))
    ]
    assert got == expected


def test_sections_cover_every_line_in_order() -> None:
    sections = to_sections(
        out((0, "chatter", "Hi"), (4, "content", "CSV"), (20, "content", "x")), LINES
    )
    assert [(s.start_ms, s.end_ms) for s in sections] == [
        (LINES[0].start_ms, LINES[3].end_ms),
        (LINES[4].start_ms, LINES[19].end_ms),
        (LINES[20].start_ms, LINES[-1].end_ms),
    ]


def test_a_graded_section_keeps_the_models_title() -> None:
    """ADR 0030 decision 1: the title says which assessed work; the program marks it."""
    sections = to_sections(
        out((0, "content", "Intro"), (5, "graded", " Assignment 1,  task 2 ")), LINES
    )
    assert (sections[1].kind, sections[1].title) == ("graded", "Assignment 1, task 2")


def test_a_graded_section_needs_a_title_too() -> None:
    with pytest.raises(SegmentationError, match="no title"):
        to_sections(out((0, "content", "Intro"), (5, "graded", " ")), LINES)


def test_titles_are_tidied() -> None:
    assert (
        to_sections(out((0, "content", "  Reading\n a  CSV ")), LINES)[0].title == "Reading a CSV"
    )


@pytest.mark.parametrize(
    ("sections", "problem"),
    [
        ((), "no sections"),
        (((1, "content", "a"),), "starts at line 1, not 0"),
        (((0, "content", "a"), (0, "content", "b")), "not increasing: 0 then 0"),
        (
            ((0, "content", "a"), (9, "content", "b"), (5, "content", "c")),
            "not increasing: 9 then 5",
        ),
        (((0, "content", "a"), (999, "content", "b")), "line 999 does not exist"),
        (((0, "content", "a"), (5, "chatter", "  ")), "at line 5 has no title"),
        # only invisible characters: a zero-width space, word joiner, byte order mark
        (((0, "content", "a"), (5, "chatter", "\u200b")), "at line 5 has no title"),
        (((0, "content", "a"), (5, "chatter", "\u2060 \ufeff\u200d")), "at line 5 has no title"),
    ],
)
def test_invalid_segmentations_are_rejected_not_repaired(
    sections: tuple[tuple[int, str, str], ...], problem: str
) -> None:
    with pytest.raises(SegmentationError, match=problem):
        to_sections(out(*sections), LINES)


def cue_lines(*times: tuple[int, int]) -> list[Line]:
    return [Line(i, s, e, f"Sentence {i}.", range(i, i + 1)) for i, (s, e) in enumerate(times)]


@pytest.mark.parametrize(
    ("lines", "sections", "problem"),
    [
        # rolling captions: each cue overlaps the next by a second
        (
            cue_lines(*((i * 2000, i * 2000 + 3000) for i in range(10))),
            ((0, "content", "a"), (5, "content", "b")),
            "§2 starts at 10000 ms, before §1 ends at 11000 ms",
        ),
        # cues out of order: the section would end before it starts
        (
            cue_lines((10000, 12000), (0, 2000)),
            ((0, "content", "a"),),
            "§1 ends at 2000 ms, before it starts at 10000 ms",
        ),
    ],
)
def test_overlapping_caption_times_are_blamed_on_the_transcript(
    lines: list[Line], sections: tuple[tuple[int, str, str], ...], problem: str
) -> None:
    """Not a ValueError that stops the whole run: this lecture fails, and asking again is no fix."""
    with pytest.raises(SegmentationError, match=problem) as raised:
        to_sections(out(*sections), lines)
    assert "record" not in str(raised.value)
    assert "caption times" in str(raised.value)


def test_request() -> None:
    request = build_request(LINES)
    assert request.purpose == PURPOSE
    assert request.max_tokens == MAX_TOKENS
    assert render(LINES) in request.prompt
    assert f"numbered 0 to {len(LINES) - 1}" in request.prompt
    for kind in SECTION_KINDS:
        assert f"  - {kind}:" in SYSTEM
    assert "name the assessed work and the part of it" in SYSTEM
    assert "write exactly" not in SYSTEM  # no fixed title (ADR 0030)


# ------------------------------------------------------------------ end to end, fake API


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(tmp_path / "triage.db")
    yield conn
    conn.close()


def store_demo(conn: sqlite3.Connection, key: str) -> int:
    lecture = BUILT[key].lecture
    with transaction(conn):
        course_id = ensure_course(conn, "DEMO1000", "T1")
        lecture_id = ensure_lecture(conn, course_id, lecture.week, lecture.seq)
        transcript_id = add_transcript(
            conn,
            lecture_id,
            "folder_import",
            "json",
            "0" * 63 + str(lecture.seq),
            parse_echo360_json(to_echo360_json(BUILT[key])),
        )
    assert transcript_id is not None
    return transcript_id


def test_rolling_captions_stored_earlier_now_segment_cleanly(conn: sqlite3.Connection) -> None:
    """Each cue ends a second after the next starts, and the lecture failed every run when a
    section boundary fell between two of them. Read back, each cue ends where the next
    begins, so the same stored transcript now segments; nothing needs importing again."""
    stamp = "00:{:02}.000 --> 00:{:02}.000\nSentence {}."
    vtt = "WEBVTT\n\n" + "\n\n".join(stamp.format(i * 2, i * 2 + 3, i) for i in range(10))
    with transaction(conn):
        lecture_id = ensure_lecture(conn, ensure_course(conn, "DEMO1000", "T1"), 1, 1)
        transcript_id = add_transcript(
            conn, lecture_id, "folder_import", "vtt", "0" * 64, parse_vtt(vtt)
        )
    assert transcript_id is not None
    lines = to_lines(CLEANER.clean(segments_of(conn, transcript_id)))
    sections = to_sections(out((0, "content", "a"), (5, "content", "b")), lines)
    assert [(s.start_ms, s.end_ms) for s in sections] == [(0, 10000), (10000, 21000)]


def test_segment_a_stored_transcript_once(conn: sqlite3.Connection, tmp_path: Path) -> None:
    transcript_id = store_demo(conn, "w1l2")
    fake = FakeAnthropic([Reply(json.dumps(reference("w1l2").model_dump()))])
    llm = LlmClient(
        conn, mode="auto", cassette_dir=tmp_path / "cassettes", anthropic_client=fake.client()
    )

    sections = segment_transcript(conn, llm, CLEANER, transcript_id)

    expected = [
        Section(s["n"], s["start_ms"], s["end_ms"], s["kind"], s["title"])
        for s in answer_key(BUILT["w1l2"])["sections"]
    ]
    assert sections == expected
    assert sections_of(conn, transcript_id) == expected
    assert fake.body()["system"] == SYSTEM
    assert output_language_of(conn, transcript_id) == "en"
    assert [r["purpose"] for r in conn.execute("SELECT purpose FROM llm_call")] == [PURPOSE]

    # Already segmented: no request, no cost record.
    assert segment_transcript(conn, llm, CLEANER, transcript_id) == expected
    assert len(fake.requests) == 1
    assert conn.execute("SELECT count(*) FROM llm_call").fetchone()[0] == 1


def test_the_language_is_asked_for_and_stored(conn: sqlite3.Connection, tmp_path: Path) -> None:
    transcript_id = store_demo(conn, "w1l2")
    fake = FakeAnthropic([Reply(json.dumps(reference("w1l2").model_dump()))])
    llm = LlmClient(
        conn, mode="auto", cassette_dir=tmp_path / "cassettes", anthropic_client=fake.client()
    )
    segment_transcript(conn, llm, CLEANER, transcript_id, language="zh")
    assert fake.body()["system"] == system_prompt("zh")
    assert output_language_of(conn, transcript_id) == "zh"  # map and notes follow it


def test_an_invalid_segmentation_stores_nothing(conn: sqlite3.Connection, tmp_path: Path) -> None:
    transcript_id = store_demo(conn, "w1l1")
    bad = out((3, "content", "starts late"))
    fake = FakeAnthropic([Reply(json.dumps(bad.model_dump()))])
    llm = LlmClient(
        conn, mode="auto", cassette_dir=tmp_path / "cassettes", anthropic_client=fake.client()
    )
    with pytest.raises(SegmentationError):
        segment_transcript(conn, llm, CLEANER, transcript_id)
    assert sections_of(conn, transcript_id) == []
    assert conn.execute("SELECT count(*) FROM output_language").fetchone()[0] == 0
    # The call was billed, so it is recorded all the same.
    assert conn.execute("SELECT count(*) FROM llm_call").fetchone()[0] == 1
