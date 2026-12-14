"""`course-triage add`: finding downloads, proposing the lecture, and never overwriting one."""

import json
import os
from collections.abc import Iterable
from pathlib import Path

import pytest

from course_triage import cli
from course_triage.cli import EXIT_CONFIG, EXIT_FAILED, EXIT_OK, run_add
from course_triage.config import Config, Course, LectureTime
from course_triage.sources.transcripts import downloads
from course_triage.sources.transcripts.downloads import (
    lecture_in_name,
    next_lecture,
    parse_lecture,
    read_inbox,
    scan_downloads,
)
from course_triage.sources.transcripts.folder_import import FolderImport
from course_triage.store import connect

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


def lecture_prompts(ask: Asker) -> list[str]:
    """The prompts about which lecture a download is, without the question about generating."""
    return [p for p in ask.prompts if "Generate them now?" not in p]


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


@pytest.mark.parametrize(
    ("taken", "expected"),
    [
        ({(5, 1), (5, 2)}, (7, 1)),  # week 6 is off
        ({(5, 1)}, (5, 2)),
        ({(7, 1)}, (7, 2)),
    ],
)
def test_a_new_week_skips_the_weeks_off(
    taken: set[tuple[int, int]], expected: tuple[int, int]
) -> None:
    assert next_lecture(taken, 2, (6,)) == expected
    assert next_lecture(set(), 2, (1,)) == (2, 1)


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
    (source / "notes.txt").write_text("a file of the user's, no course in its name")
    scan = scan_downloads(source, (COURSE,))
    assert scan.downloads == []
    assert len(scan.skipped) == 3
    assert any("subtitles.vtt" in message for message in scan.skipped)
    assert not any("notes.txt" in message for message in scan.skipped)


def test_scan_does_not_look_inside_folders(source: Path) -> None:
    (source / "course-triage" / COURSE.code).mkdir(parents=True)
    download(source / "course-triage" / COURSE.code, f"{NAME}.vtt", vtt("in the inbox"))
    assert scan_downloads(source, (COURSE,)).downloads == []


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("week9.1-raw.json", (9, 1)),
        ("week10.2-transcript.vtt", (10, 2)),
        ("Week 3-2.vtt", (3, 2)),
        ("week_4_1.json", (4, 1)),
        ("DEMO1000 w7l2.vtt", (7, 2)),
        ("DEMO1000 Lecture-transcript.vtt", None),
        ("show1l1.vtt", None),  # a word that ends in w1l1
        ("week9.12345.json", None),  # a number, not a lecture
        ("week0.1.json", None),
        ("2026-11-14.vtt", None),
    ],
)
def test_the_lecture_a_name_gives(name: str, expected: tuple[int, int] | None) -> None:
    assert lecture_in_name(name) == expected


def test_echo360_json_exports_are_transcripts_too(config: Config, source: Path) -> None:
    download(source, f"{NAME}.json", transcript_json("an exported lecture"))
    ask = Asker([""])
    assert run_add(config, source, ask=ask) == EXIT_OK
    assert sorted(p.name for p in inbox(config).iterdir()) == ["w1l1.json"]  # kept as JSON
    result = FolderImport(config).fetch(COURSE)
    assert [(t.week, t.seq, t.format) for t in result.transcripts] == [(1, 1, "json")]


def test_other_json_without_a_course_code_is_left_alone(source: Path) -> None:
    """Downloads holds many JSON files; only a .vtt without a course code is worth reporting."""
    download(source, "settings.json", '{"theme": "dark"}')
    download(source, f"{NAME}.json", '{"theme": "dark"}')
    scan = scan_downloads(source, (COURSE,))
    assert scan.downloads == []
    assert len(scan.skipped) == 1 and NAME in scan.skipped[0]  # named for a course: reported


def test_a_course_given_takes_files_whatever_their_names(config: Config, source: Path) -> None:
    download(source, "week9.1-raw.json", transcript_json("ninth week"), at=2_000)
    download(source, "week2.1-raw.json", transcript_json("second week"), at=3_000)
    download(source, "lecture.vtt", vtt("no week in the name"), at=1_000)
    download(source, "DEMO2000 w1l1.vtt", vtt("the other course"))
    ask = Asker(["", "", ""])
    assert run_add(config, source, ask=ask, course_code="demo1000") == EXIT_OK
    # named files first, in lecture order; the unnamed one continues after the latest
    assert "w2l1" in ask.prompts[0] and "w9l1" in ask.prompts[1] and "w9l2" in ask.prompts[2]
    assert sorted(p.name for p in inbox(config).iterdir()) == ["w2l1.json", "w9l1.json", "w9l2.vtt"]
    assert not inbox(config, OTHER).exists()


def test_a_lecture_named_twice_is_kept_as_json(config: Config, source: Path) -> None:
    """The import prefers JSON when it has both (it carries confidences), so add keeps that one."""
    download(source, "week9.1-raw.vtt", vtt("same words"), at=1_000)
    download(source, "week9.1-raw.json", transcript_json("same words"), at=2_000)
    ask = Asker([""])
    run_add(config, source, ask=ask, course_code=COURSE.code)
    assert len(lecture_prompts(ask)) == 1
    assert sorted(p.name for p in inbox(config).iterdir()) == ["w9l1.json"]


def test_a_file_naming_another_course_is_reported(source: Path) -> None:
    download(source, "DEMO2000 w1l1.vtt", vtt("the other course"))
    scan = scan_downloads(source, (COURSE, OTHER), COURSE)
    assert scan.downloads == []
    assert scan.skipped == ["DEMO2000 w1l1.vtt: its name is another course's (DEMO2000)"]


def test_a_lecture_named_but_taken_falls_back_to_the_next(config: Config, source: Path) -> None:
    put(config, "w9l1.json", transcript_json("the real ninth week"))
    download(source, "week9.1-raw.json", transcript_json("something else"))
    ask = Asker([""])
    run_add(config, source, ask=ask, course_code=COURSE.code)
    assert "w9l2" in ask.prompts[0]


def test_a_named_lecture_the_timetable_has_no_room_for_is_not_proposed(
    config: Config, source: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    week_off = Course("DEMO1000", "T1", timetable=(TUE, THU), weeks_off=(6,))
    config = Config(data_dir=config.data_dir, courses=(week_off,))
    download(source, "week6.1-raw.json", transcript_json("flexibility week"), at=1_000)
    download(source, "week3.3-raw.json", transcript_json("third of two"), at=2_000)
    ask = Asker(["", ""])
    run_add(config, source, ask=ask, course_code=COURSE.code)
    assert "w1l1" in ask.prompts[0] and "w1l2" in ask.prompts[1]
    assert capsys.readouterr().out.count("(not a lecture in the timetable)") == 2


def test_a_taken_named_lecture_is_pointed_out(
    config: Config, source: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    put(config, "w9l1.json", transcript_json("the real ninth week"))
    download(source, "week9.1-raw.json", transcript_json("something else"))
    run_add(config, source, ask=Asker(["s"]), course_code=COURSE.code)
    assert "its name says w9l1 (already in the inbox)" in capsys.readouterr().out


def test_dotfiles_are_not_transcripts(source: Path) -> None:
    (source / "._week1.1-raw.json").write_bytes(b"\x00\x05\x16\x07")
    scan = scan_downloads(source, (COURSE,), COURSE)
    assert scan.downloads == [] and scan.skipped == []


def test_an_unknown_course_is_refused(
    config: Config, source: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    download(source, "week1.1.vtt", vtt("a lecture"))
    assert run_add(config, source, ask=Asker([]), course_code="COMP0000") == EXIT_CONFIG
    assert "DEMO1000, DEMO2000" in capsys.readouterr().err
    assert not inbox(config).exists()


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
    assert len(lecture_prompts(ask)) == 1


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


def test_a_missing_folder_is_reported(
    config: Config, source: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_add(config, source / "nowhere", ask=Asker([])) == EXIT_FAILED
    assert "--from" in capsys.readouterr().err  # where to point it instead


def test_a_folder_macos_will_not_let_it_read_is_explained(
    config: Config, source: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    download(source, f"{NAME}.vtt", vtt("a lecture"))
    source.chmod(0)
    try:
        assert run_add(config, source, ask=Asker([])) == EXIT_FAILED
    finally:
        source.chmod(0o700)
    err = capsys.readouterr().err
    assert f"Cannot read {source}" in err
    assert "Files and Folders" in err
    assert not inbox(config).exists()


# After saving: import, then ask before spending (ADR 0021 revision, 2026-11-14).


@pytest.fixture
def llm_steps(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Stand-ins for the steps that call the API; each records its name and mode."""
    called: list[str] = []
    for name in ("run_segment", "run_map", "run_notes"):

        def step(config: Config, env: dict[str, str], *, name: str = name, **kw: object) -> int:
            called.append(f"{name}:{kw['mode']}")
            return EXIT_OK

        monkeypatch.setattr(cli, name, step)
    return called


def test_yes_generates_the_maps_and_notes(
    config: Config, source: Path, llm_steps: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    download(source, f"{NAME}.vtt", vtt("a lecture"))
    ask = Asker(["", "y"])
    assert run_add(config, source, ask=ask) == EXIT_OK
    question = ask.prompts[-1]
    assert question.startswith("1 lecture needs maps and notes.")
    words = " ".join(question.split())
    assert "to Anthropic's Claude API (api.anthropic.com), using your key" in words
    assert "$0.50-0.60" in words and question.endswith("\nGenerate them now? [y/N] ")
    assert llm_steps == ["run_segment:auto", "run_map:auto", "run_notes:auto"]
    assert "Transcripts DEMO1000" in capsys.readouterr().out  # imported first
    conn = connect(config.db_path)
    syncs = conn.execute("SELECT count(*) FROM run WHERE command = 'sync'").fetchone()[0]
    conn.close()
    assert syncs == 1  # the steps after the question do not sync again


def test_a_failed_source_does_not_cancel_the_yes(
    config: Config, source: Path, llm_steps: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another source failing (say, Ed) still imports the transcripts, so a yes still generates."""
    real_sync = cli.run_sync

    def sync_with_a_failure(config: Config, env: dict[str, str]) -> int:
        real_sync(config, env)
        return EXIT_FAILED

    monkeypatch.setattr(cli, "run_sync", sync_with_a_failure)
    download(source, f"{NAME}.vtt", vtt("a lecture"))
    assert run_add(config, source, ask=Asker(["", "y"])) == EXIT_FAILED
    assert llm_steps == ["run_segment:auto", "run_map:auto", "run_notes:auto"]


@pytest.mark.parametrize("reply", ["", "n", "no", "yes please"])
def test_anything_but_yes_only_renders(
    config: Config,
    source: Path,
    llm_steps: list[str],
    capsys: pytest.CaptureFixture[str],
    reply: str,
) -> None:
    download(source, f"{NAME}.vtt", vtt("a lecture"))
    assert run_add(config, source, ask=Asker(["", reply])) == EXIT_OK
    assert llm_steps == []
    assert 'Run "course-triage run" when you want them.' in capsys.readouterr().out


def test_the_end_of_input_is_a_no(config: Config, source: Path, llm_steps: list[str]) -> None:
    download(source, f"{NAME}.vtt", vtt("a lecture"))
    ask = Asker([""])  # nothing left to answer the question with
    assert run_add(config, source, ask=ask) == EXIT_OK
    assert "Generate them now?" in ask.prompts[-1] and llm_steps == []


def test_lectures_waiting_from_before_are_counted(
    config: Config, source: Path, llm_steps: list[str]
) -> None:
    put(config, "w7l1.json", transcript_json("saved earlier, never run"))
    download(source, f"{NAME}.vtt", vtt("a new lecture"))
    ask = Asker(["", "n"])
    run_add(config, source, ask=ask)
    assert ask.prompts[-1].startswith("2 lectures need maps and notes.")


def test_counting_what_needs_generating_writes_nothing(config: Config) -> None:
    """Writes happen in a transaction (CLAUDE.md); a count is not one, so it only reads."""
    config.db_path.parent.mkdir(parents=True)
    connect(config.db_path).close()
    assert cli.needs_generating(config) == 0
    conn = connect(config.db_path)
    courses = conn.execute("SELECT count(*) FROM course").fetchone()[0]
    conn.close()
    assert courses == 0


def test_nothing_saved_means_no_sync_and_no_question(
    config: Config, source: Path, llm_steps: list[str]
) -> None:
    download(source, f"{NAME}.vtt", vtt("a lecture"))
    ask = Asker(["s"])  # skipped
    assert run_add(config, source, ask=ask) == EXIT_OK
    assert lecture_prompts(ask) == ask.prompts
    assert not config.db_path.exists()


# ------------------------------------------------------------------ edge cases of add


def test_the_longest_course_code_in_a_name_wins(tmp_path: Path, source: Path) -> None:
    short, long = Course("COMP1234", "T1", timetable=(TUE,)), Course("COMP12345", "T1")
    download(source, "COMP12345 Lecture-transcript.vtt", vtt("the longer code's lecture"))
    assert scan_downloads(source, (short, long)).downloads[0].course == long
    assert scan_downloads(source, (long, short)).downloads[0].course == long


def test_an_inbox_that_cannot_be_written_is_said_not_a_traceback(
    config: Config, source: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    download(source, f"{NAME}.vtt", vtt("first"), at=1_000)
    download(source, f"{NAME} (1).vtt", vtt("second"), at=2_000)
    inbox(config).mkdir(parents=True)
    inbox(config).chmod(0o500)
    ask = Asker(["", ""])
    try:
        assert run_add(config, source, ask=ask) == EXIT_FAILED
    finally:
        inbox(config).chmod(0o700)
    assert len(ask.prompts) == 1  # the next save would fail the same way
    captured = capsys.readouterr()
    assert f"Cannot save {COURSE.code}/w1l1.vtt" in captured.err
    assert "0 added to the inbox" in captured.out


def test_an_interrupted_copy_leaves_no_half_lecture(
    config: Config, source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A half-copied file would import as a shorter lecture, without a word."""
    download(source, f"{NAME}.vtt", vtt("one", "two", "three", "four"))

    def half_copy(src: Path, dst: Path) -> None:
        Path(dst).write_text(Path(src).read_text(encoding="utf-8")[:60], encoding="utf-8")
        raise KeyboardInterrupt

    monkeypatch.setattr(downloads.shutil, "copyfile", half_copy)
    assert run_add(config, source, ask=Asker([""])) == EXIT_OK
    assert list(inbox(config).iterdir()) == []


def test_a_dangling_link_in_the_inbox_is_replaced_not_written_through(
    tmp_path: Path, config: Config, source: Path
) -> None:
    outside = tmp_path / "elsewhere" / "target.vtt"
    outside.parent.mkdir()
    inbox(config).mkdir(parents=True)
    (inbox(config) / "w1l1.vtt").symlink_to(outside)
    download(source, f"{NAME}.vtt", vtt("lecture words"))
    run_add(config, source, ask=Asker([""]))
    assert not outside.exists()
    saved = inbox(config) / "w1l1.vtt"
    assert not saved.is_symlink() and "lecture words" in saved.read_text(encoding="utf-8")


def test_stopping_does_not_offer_to_generate(
    config: Config, source: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Ctrl-C or Ctrl-D means stop: not a sync that may go on to Ed."""
    download(source, f"{NAME}.vtt", vtt("first"), at=1_000)
    download(source, f"{NAME} (1).vtt", vtt("second"), at=2_000)
    ask = Asker([""])  # EOF at the second question
    assert run_add(config, source, ask=ask) == EXIT_OK
    assert lecture_prompts(ask) == ask.prompts
    assert "Run `course-triage sync` when ready" in capsys.readouterr().out


def test_other_caption_formats_with_a_course_code_are_pointed_out(source: Path) -> None:
    """0 added and not a word would leave the user guessing. Only names with a
    course code: a downloads folder is full of other files."""
    download(source, f"{NAME}.srt", "1\n00:00:00,000 --> 00:00:01,000\nhello\n")
    download(source, f"{NAME}.txt", "hello")
    download(source, f"{COURSE.code} slides.pdf", "not a caption file")
    download(source, "film.srt", "1\n00:00:00,000 --> 00:00:01,000\nhello\n")
    skipped = scan_downloads(source, (COURSE,)).skipped
    assert sorted(skipped) == [
        f"{NAME}.srt: only .vtt and Echo360 .json transcripts are read",
        f"{NAME}.txt: only .vtt and Echo360 .json transcripts are read",
    ]


def test_a_download_gone_before_its_copy_is_skipped_and_the_rest_go_on(
    config: Config, source: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Moved or deleted while add was asking: the inbox is fine, so the others are still
    offered."""
    first = download(source, f"{NAME}.vtt", vtt("first"), at=1_000)
    download(source, f"{NAME} (1).vtt", vtt("second"), at=2_000)

    def answer(prompt: str) -> str:
        if "w1l1" in prompt:
            first.unlink(missing_ok=True)
        return "" if "Generate them now?" not in prompt else "n"

    assert run_add(config, source, ask=answer) == EXIT_OK
    assert [p.name for p in inbox(config).iterdir()] == ["w1l1.vtt"]  # the second download
    err = capsys.readouterr().err
    assert f"Cannot read {NAME}.vtt" in err
    assert "Cannot save" not in err
