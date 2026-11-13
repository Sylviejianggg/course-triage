"""`course-triage add`: finding downloads, proposing the lecture, and never overwriting one."""

import json
import os
from collections.abc import Iterable
from pathlib import Path

import pytest

from course_triage.cli import EXIT_CONFIG, EXIT_FAILED, EXIT_OK, run_add
from course_triage.config import Config, Course, LectureTime
from course_triage.sources.transcripts.downloads import (
    next_lecture,
    parse_lecture,
    read_inbox,
    scan_downloads,
)
from course_triage.sources.transcripts.folder_import import FolderImport

TUE = LectureTime(1, 10 * 60, 12 * 60)
THU = LectureTime(3, 10 * 60, 12 * 60)
COURSE = Course("DEMO1000", "T1", timetable=(TUE, THU))
OTHER = Course("DEMO2000", "T1", timetable=(TUE,))
NAME = "DEMO1000 Lecture-transcript"


def vtt(*texts: str) -> str:
    cues = [
        f"00:00:{i:02}.000 --> 00:00:{i + 1:02}.000\n<v Speaker 0>{text}\n"
        for i, text in enumerate(texts)
    ]
    return "WEBVTT\n\n" + "\n".join(cues)


def transcript_json(*texts: str) -> str:
    cues = [
        {"startMs": i * 1000, "endMs": (i + 1) * 1000, "content": text}
        for i, text in enumerate(texts)
    ]
    return json.dumps({"data": {"contentJSON": {"cues": cues}}})


def download(folder: Path, name: str, text: str, at: int = 1_000) -> Path:
    path = folder / name
    path.write_text(text, encoding="utf-8")
    os.utime(path, (at, at))
    return path


class Asker:
    def __init__(self, replies: Iterable[str]) -> None:
        self.replies = iter(replies)
        self.prompts: list[str] = []

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        try:
            return next(self.replies)
        except StopIteration:
            raise EOFError from None


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return Config(data_dir=tmp_path / "data", courses=(COURSE, OTHER))


@pytest.fixture
def source(tmp_path: Path) -> Path:
    folder = tmp_path / "Downloads"
    folder.mkdir()
    return folder


def inbox(config: Config, course: Course = COURSE) -> Path:
    return config.inbox_dir / course.code


def put(config: Config, name: str, text: str) -> None:
    inbox(config).mkdir(parents=True, exist_ok=True)
    (inbox(config) / name).write_text(text, encoding="utf-8")


@pytest.mark.parametrize(
    ("taken", "per_week", "expected"),
    [
        (set(), 2, (1, 1)),
        ({(7, 1)}, 2, (7, 2)),
        ({(7, 1), (7, 2)}, 2, (8, 1)),
        ({(3, 1), (7, 2), (5, 1)}, 2, (8, 1)),
        ({(7, 5)}, 0, (7, 6)),
    ],
)
def test_next_lecture_follows_the_latest(
    taken: set[tuple[int, int]], per_week: int, expected: tuple[int, int]
) -> None:
    assert next_lecture(taken, per_week) == expected


@pytest.mark.parametrize("text", ["w8", "8l1", "w8l", "w123l1", "w8 l1"])
def test_a_lecture_must_be_written_in_full(text: str) -> None:
    assert parse_lecture(text) is None


def test_scan_goes_by_download_time_not_name(source: Path) -> None:
    download(source, f"{NAME} (1).vtt", vtt("second"), at=2_000)
    download(source, f"{NAME}.vtt", vtt("third"), at=3_000)
    download(source, f"{NAME} (2).vtt", vtt("first"), at=1_000)
    found = scan_downloads(source, (COURSE,)).downloads
    assert [d.cues for d in found] == [("first",), ("second",), ("third",)]


def test_scan_reports_what_it_cannot_use(source: Path) -> None:
    download(source, "subtitles.vtt", vtt("a film"))
    download(source, f"{NAME}.vtt", "not a caption file")
    (source / f"{NAME} (1).vtt").write_bytes(b"\xff\xfe")
    (source / f"{NAME}.txt").write_text("the text version")
    scan = scan_downloads(source, (COURSE,))
    assert scan.downloads == []
    assert len(scan.skipped) == 3
    assert any("subtitles.vtt" in message for message in scan.skipped)
    assert not any(".txt" in message for message in scan.skipped)


def test_scan_does_not_look_inside_folders(source: Path) -> None:
    (source / "course-triage" / COURSE.code).mkdir(parents=True)
    download(source / "course-triage" / COURSE.code, f"{NAME}.vtt", vtt("in the inbox"))
    assert scan_downloads(source, (COURSE,)).downloads == []


def test_opening_is_short_and_minutes_come_from_the_last_cue(source: Path) -> None:
    download(source, f"{NAME}.vtt", vtt(*["words " * 40] * 90))
    found = scan_downloads(source, (COURSE,)).downloads[0]
    assert len(found.opening) <= 80
    assert found.minutes == round(90 / 60)


def test_enter_accepts_and_the_import_reads_the_result(config: Config, source: Path) -> None:
    put(config, "w7l1.json", transcript_json("already here"))
    original = download(source, f"{NAME}.vtt", vtt("new lecture"))
    ask = Asker([""])
    assert run_add(config, source, ask=ask) == EXIT_OK
    assert "w7l2" in ask.prompts[0]
    assert original.exists()  # copied: the user's file stays
    result = FolderImport(config).fetch(COURSE)
    assert [(t.week, t.seq, t.format) for t in result.transcripts] == [
        (7, 1, "json"),
        (7, 2, "vtt"),
    ]


def test_each_accepted_lecture_moves_the_next_proposal_on(config: Config, source: Path) -> None:
    put(config, "w7l2.vtt", vtt("already here"))
    download(source, f"{NAME}.vtt", vtt("older"), at=1_000)
    download(source, f"{NAME} (1).vtt", vtt("newer"), at=2_000)
    ask = Asker(["", ""])
    run_add(config, source, ask=ask)
    assert "w8l1" in ask.prompts[0] and "w8l2" in ask.prompts[1]
    assert read_inbox(inbox(config)).cues[("older",)] == (8, 1)
    assert read_inbox(inbox(config)).cues[("newer",)] == (8, 2)


def test_the_user_can_correct_the_lecture(config: Config, source: Path) -> None:
    put(config, "w5l2.vtt", vtt("before the break"))
    download(source, f"{NAME}.vtt", vtt("after the break"))
    run_add(config, source, ask=Asker(["W7L1"]))
    assert (inbox(config) / "w7l1.vtt").exists()


def test_a_lecture_already_in_the_inbox_is_never_overwritten(config: Config, source: Path) -> None:
    put(config, "w7l1.json", transcript_json("the first lecture"))
    download(source, f"{NAME}.vtt", vtt("a different lecture"))
    ask = Asker(["w7l1", "nonsense", "s"])
    assert run_add(config, source, ask=ask) == EXIT_OK
    assert len(ask.prompts) == 3
    assert sorted(p.name for p in inbox(config).iterdir()) == ["w7l1.json"]


def test_same_lecture_in_another_format_is_not_new(config: Config, source: Path) -> None:
    put(config, "w7l1.json", transcript_json("same words", "as the export"))
    download(source, f"{NAME}.vtt", vtt("same words", "as the export"))
    ask = Asker([])
    assert run_add(config, source, ask=ask) == EXIT_OK
    assert ask.prompts == []


def test_running_it_again_asks_nothing(config: Config, source: Path) -> None:
    download(source, f"{NAME}.vtt", vtt("a lecture"))
    run_add(config, source, ask=Asker([""]))
    ask = Asker([])
    run_add(config, source, ask=ask)
    assert ask.prompts == []


def test_two_downloads_of_one_lecture_are_asked_once(config: Config, source: Path) -> None:
    download(source, f"{NAME}.vtt", vtt("a lecture"), at=1_000)
    download(source, f"{NAME} (1).vtt", vtt("a lecture"), at=2_000)
    ask = Asker([""])
    run_add(config, source, ask=ask)
    assert len(ask.prompts) == 1


def test_courses_keep_their_own_numbering(config: Config, source: Path) -> None:
    put(config, "w7l1.vtt", vtt("the first course"))
    download(source, f"{NAME}.vtt", vtt("the first course again"), at=1_000)
    download(source, "DEMO2000 Lecture-transcript.vtt", vtt("the second course"), at=2_000)
    ask = Asker(["", ""])
    run_add(config, source, ask=ask)
    assert "w7l2" in ask.prompts[0] and "w1l1" in ask.prompts[1]
    assert (inbox(config, OTHER) / "w1l1.vtt").exists()


def test_stopping_keeps_what_was_saved(config: Config, source: Path) -> None:
    download(source, f"{NAME}.vtt", vtt("first"), at=1_000)
    download(source, f"{NAME} (1).vtt", vtt("second"), at=2_000)
    assert run_add(config, source, ask=Asker([""])) == EXIT_OK  # EOF at the second question
    assert sorted(p.name for p in inbox(config).iterdir()) == ["w1l1.vtt"]


def test_nothing_is_saved_without_a_terminal(config: Config, source: Path) -> None:
    download(source, f"{NAME}.vtt", vtt("a lecture"))
    assert run_add(config, source, ask=None) == EXIT_CONFIG
    assert not inbox(config).exists()


def test_a_missing_folder_is_reported(config: Config, source: Path) -> None:
    assert run_add(config, source / "nowhere", ask=Asker([])) == EXIT_FAILED
