import sqlite3
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from course_triage.config import Config, Course
from course_triage.demo.build import write_course
from course_triage.sources.transcripts import API_VERSION, load_sources
from course_triage.sources.transcripts.folder_import import FolderImport
from course_triage.sources.transcripts.sync import sync_transcripts
from course_triage.store import connect
from course_triage.store.courses import ensure_course
from course_triage.store.transcripts import latest_transcript, segments_of

COURSE = Course("DEMO1000", "T1")


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("demo")
    write_course(out)
    return out / "transcripts"


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return Config(data_dir=tmp_path / "data", courses=(COURSE,))


def put(config: Config, demo: Path, src: str, name: str | None = None) -> Path:
    folder = config.inbox_dir / COURSE.code
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / (name or src)
    dest.write_bytes((demo / src).read_bytes())
    return dest


def test_no_inbox_folder_is_not_an_error(config: Config) -> None:
    result = FolderImport(config).fetch(COURSE)
    assert result.transcripts == [] and result.skipped == []


def test_file_name_gives_the_lecture(config: Config, demo: Path) -> None:
    put(config, demo, "w1l1.json")
    put(config, demo, "w1l2.vtt", "W3L2.VTT")
    result = FolderImport(config).fetch(COURSE)
    assert [(t.week, t.seq, t.format) for t in result.transcripts] == [
        (1, 1, "json"),
        (3, 2, "vtt"),
    ]
    assert result.skipped == []


def test_json_wins_over_vtt(config: Config, demo: Path) -> None:
    put(config, demo, "w1l1.json")
    put(config, demo, "w1l1.vtt")
    result = FolderImport(config).fetch(COURSE)
    assert [t.format for t in result.transcripts] == ["json"]
    assert result.skipped == ["DEMO1000/w1l1.vtt: using the JSON for this lecture"]


def test_two_names_for_one_lecture_are_reported(config: Config, demo: Path) -> None:
    put(config, demo, "w1l2.vtt", "w01l01.vtt")
    put(config, demo, "w1l1.vtt")
    result = FolderImport(config).fetch(COURSE)
    assert [(t.week, t.seq, t.format) for t in result.transcripts] == [(1, 1, "vtt")]
    assert result.skipped == ["DEMO1000/w01l01.vtt: w1l1.vtt is also week 1 lecture 1; using it"]


def test_problems_are_reported_not_fatal(config: Config, demo: Path) -> None:
    put(config, demo, "w1l1.json")
    put(config, demo, "w1l2.json", "lecture-final.json")
    put(config, demo, "w1l2.json", "w21l1.json")
    (config.inbox_dir / COURSE.code / "w2l1.vtt").write_text("not a caption file")
    (config.inbox_dir / COURSE.code / ".DS_Store").write_bytes(b"\0")
    result = FolderImport(config).fetch(COURSE)
    assert [(t.week, t.seq) for t in result.transcripts] == [(1, 1)]
    assert result.skipped == [
        "DEMO1000/lecture-final.json: name is not w<week>l<seq>.json|vtt;"
        " rename it like w3l2.vtt (week 3, lecture 2)",
        "DEMO1000/w2l1.vtt: not a WebVTT file (no WEBVTT header)",
        "DEMO1000/w21l1.json: week 21 lecture 1 is out of range",
    ]


@pytest.fixture
def conn(config: Config) -> Iterator[sqlite3.Connection]:
    config.data_dir.mkdir(parents=True)
    conn = connect(config.db_path)
    yield conn
    conn.close()


def test_import_is_idempotent(conn: sqlite3.Connection, config: Config, demo: Path) -> None:
    put(config, demo, "w1l1.json")
    course_id = ensure_course(conn, COURSE.code, COURSE.term)
    source = FolderImport(config)

    first = sync_transcripts(conn, source, course_id, COURSE)
    second = sync_transcripts(conn, source, course_id, COURSE)
    assert (first.new, first.existing) == (1, 0)
    assert (second.new, second.existing) == (0, 1)

    lecture_id = conn.execute("SELECT id FROM lecture WHERE week = 1 AND seq = 1").fetchone()[0]
    transcript = latest_transcript(conn, lecture_id)
    assert transcript is not None
    assert (transcript.source, transcript.format) == ("folder_import", "json")
    segments = segments_of(conn, transcript.id)
    assert segments == list(FolderImport(config).fetch(COURSE).transcripts[0].segments)
    assert all(s.confidence is not None for s in segments)


def test_a_corrected_export_becomes_the_latest(
    conn: sqlite3.Connection, config: Config, demo: Path
) -> None:
    course_id = ensure_course(conn, COURSE.code, COURSE.term)
    source = FolderImport(config)
    put(config, demo, "w1l1.vtt")
    sync_transcripts(conn, source, course_id, COURSE)
    put(config, demo, "w1l1.json")  # the user exports the JSON later
    assert sync_transcripts(conn, source, course_id, COURSE).new == 1
    lecture_id = conn.execute("SELECT id FROM lecture").fetchone()[0]
    latest = latest_transcript(conn, lecture_id)
    assert latest is not None and latest.format == "json"


def test_folder_import_is_registered(config: Config) -> None:
    assert [s.name for s in load_sources(config)] == ["folder_import"]


def test_plugin_for_another_api_version_is_refused(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    class OldSource:
        name = "old"
        api_version = API_VERSION + 1

        def __init__(self, config: Config) -> None:
            pass

    fake_ep = SimpleNamespace(name="old", load=lambda: OldSource)
    monkeypatch.setattr("course_triage.sources.transcripts.entry_points", lambda group: [fake_ep])
    with pytest.raises(RuntimeError, match="'old' implements API v2"):
        load_sources(config)
