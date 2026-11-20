import json
import re
import tomllib
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from course_triage.demo.build import (
    NEEDS_WORK_BELOW,
    BuiltLecture,
    Lecture,
    answer_key,
    build_lecture,
    load_course,
    to_echo360_json,
    to_vtt,
    validate,
    write_course,
)

COURSE = load_course()
BUILT = {lec.key: build_lecture(lec) for lec in COURSE.lectures}


def cues_json(built: BuiltLecture) -> list[dict[str, Any]]:
    cues: list[dict[str, Any]] = json.loads(to_echo360_json(built))["data"]["contentJSON"]["cues"]
    return cues


def transcript(built: BuiltLecture) -> str:
    return " ".join(c.text for c in built.cues)


def test_course_loads() -> None:
    assert (COURSE.code, COURSE.term) == ("DEMO1000", "T1")
    assert [lec.key for lec in COURSE.lectures] == ["w1l1", "w1l2"]


def test_build_is_deterministic(tmp_path: Path) -> None:
    a = write_course(tmp_path / "a")
    b = write_course(tmp_path / "b")
    assert [p.relative_to(tmp_path / "a") for p in a] == [p.relative_to(tmp_path / "b") for p in b]
    for pa, pb in zip(a, b, strict=True):
        assert pa.read_bytes() == pb.read_bytes(), pa.name


@pytest.mark.parametrize("key", BUILT)
def test_echo360_json_shape(key: str) -> None:
    for cue in cues_json(BUILT[key]):
        assert set(cue) == {"startMs", "endMs", "speaker", "content", "confidence"}
        assert re.fullmatch(r"Speaker [12]", cue["speaker"])
        conf = cue["confidence"]
        assert all(0 <= v <= 100 for v in conf["raw"])
        assert conf["average"] == round(sum(conf["raw"]) / len(conf["raw"]))
        assert conf["needsWork"] == (conf["average"] < NEEDS_WORK_BELOW)


@pytest.mark.parametrize("key", BUILT)
def test_cues_are_ordered_and_sections_tile_the_lecture(key: str) -> None:
    built = BUILT[key]
    for a, b in zip(built.cues, built.cues[1:], strict=False):
        assert a.start_ms < a.end_ms <= b.start_ms
    for (_, end), (start, _) in zip(built.spans, built.spans[1:], strict=False):
        assert end < start
    starts = {c.start_ms for c in built.cues}
    assert all(start in starts for start, _ in built.spans)
    assert built.spans[-1][1] == built.cues[-1].end_ms


@pytest.mark.parametrize("key", BUILT)
def test_vtt_matches_json(key: str) -> None:
    built = BUILT[key]
    vtt = to_vtt(built)
    assert vtt.startswith("WEBVTT\n\n")
    timings = re.findall(r"^(\d\d:\d\d:\d\d\.\d{3}) --> (\d\d:\d\d:\d\d\.\d{3})$", vtt, re.M)
    assert len(timings) == len(built.cues) == vtt.count("\nNOTE CONF ")
    assert timings[0][0] == "00:00:03.000"  # LEAD_IN_MS


@pytest.mark.parametrize("key", BUILT)
def test_transcript_contains_what_was_heard_not_what_was_meant(key: str) -> None:
    built = BUILT[key]
    text = transcript(built)
    assert built.traps
    for trap in built.traps:
        assert trap.heard.split()[0] in text
        assert not re.search(rf"(?<![\w.]){re.escape(trap.meant)}(?![\w(])", text), trap.meant


def test_low_confidence_traps_are_flagged_and_real_word_traps_are_not() -> None:
    by_start = {(k, c.start_ms): c for k, b in BUILT.items() for c in b.cues}
    flagged = {
        (k, t.meant, t.confidence): by_start[(k, t.start_ms)].confidence < NEEDS_WORK_BELOW
        for k, b in BUILT.items()
        for t in b.traps
    }
    assert all(is_flagged for (_, _, conf), is_flagged in flagged.items() if conf < 70)
    confident = {meant for (_, meant, conf), is_flagged in flagged.items() if conf >= 90}
    assert confident == {"loc", "NaN", "groupby"}
    assert not any(is_flagged for (_, _, conf), is_flagged in flagged.items() if conf >= 90)


def test_answer_key_contains_the_planted_signals() -> None:
    keys = {k: answer_key(b) for k, b in BUILT.items()}
    on_final = [
        (k, s["n"]) for k, key in keys.items() for s in key["sections"] if "final" in s["key_quote"]
    ]
    assert on_final == [("w1l1", 9), ("w1l2", 4)]
    assert all(keys[k]["sections"][n - 1]["level"] == "red" for k, n in on_final)
    graded = [
        (k, s["n"]) for k, key in keys.items() for s in key["sections"] if s["kind"] == "graded"
    ]
    assert graded == [("w1l2", 6)]
    chatter = [
        (k, s["n"]) for k, key in keys.items() for s in key["sections"] if s["kind"] == "chatter"
    ]
    assert chatter == [("w1l1", 1), ("w1l2", 1), ("w1l2", 7)]  # the planted chit-chat
    assert keys["w1l1"]["sections"][8]["where"] == "this_row"  # said only in class
    assert [b["page"] for b in keys["w1l1"]["nb_boxes"]] == [4, 5]
    assert [b["page"] for b in keys["w1l2"]["nb_boxes"]] == [2, 4, 5]


def test_labels_point_at_existing_red_sections() -> None:
    root = COURSE.root
    labels = tomllib.loads(root.joinpath("labels.toml").read_text("utf-8"))["label"]
    sections = {lec.key: lec.sections for lec in COURSE.lectures}
    for label in labels:
        section = sections[label["lecture"]][label["section"] - 1]
        assert section.level == "red", label["topic"]


def lecture_with(**changes: Any) -> Lecture:
    lecture = COURSE.lectures[0]
    section = replace(lecture.sections[0], **changes)
    return replace(lecture, sections=(section, *lecture.sections[1:]))


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"level": "orange"}, "level"),
        ({"basis": ("vibes",)}, "basis"),
        ({"basis": ()}, "each evidence type once"),
        ({"basis": ("inferred", "inferred")}, "each evidence type once"),
        ({"where": "slides:99"}, "page 99 does not exist"),
        ({"where": "somewhere"}, "where"),
        ({"key_quote": "never said"}, "key_quote"),
        ({"lines": ("a {broken|trap",)}, "malformed"),
        ({"lines": ()}, "no lines"),
        ({"concepts": (("slides", "slides"),)}, "each spelling once"),
        ({"concepts": ((),)}, "each spelling once"),
        ({"concepts": (("slides", ""),)}, "each spelling once"),
    ],
)
def test_validation_rejects_broken_scripts(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        validate(lecture_with(**changes))
