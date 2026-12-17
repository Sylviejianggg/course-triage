"""`course-triage cheatsheet` (ADR 0022 decisions 1, 5, 6): the HTML file and the command."""

import inspect
import re
import shutil
import sqlite3
from html import escape
from pathlib import Path

import pytest

from course_triage import cli, schedule
from course_triage.cli import (
    CHEATSHEET_REMINDER,
    EXIT_CONFIG,
    EXIT_FAILED,
    EXIT_OK,
    main,
    run_cheatsheet,
    run_demo,
)
from course_triage.config import Config, Course
from course_triage.models import Label, SheetPoint
from course_triage.renderers.cheatsheet import build_sheet, render_sheet, sheet_name
from course_triage.renderers.strings import EN, ZH
from course_triage.store import connect, transaction
from course_triage.store.labels import replace_labels
from tests.renderers.test_cheatsheet import add_graded_point

DEMO = Course("DEMO1000", "T1")


@pytest.fixture(scope="module")
def demo_work(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp = tmp_path_factory.mktemp("demo")
    assert run_demo(tmp / "out", {}, work_dir=tmp / "work") == EXIT_OK
    return tmp / "work"


@pytest.fixture
def config(demo_work: Path, tmp_path: Path) -> Config:
    # A copy per test: tests that change the database must not affect the others.
    data = tmp_path / "data"
    data.mkdir()
    shutil.copy(demo_work / "triage.db", data / "triage.db")
    return Config(data_dir=data, courses=(DEMO,), output=tmp_path / "vault")


def demo_texts(config: Config, where: str) -> set[str]:
    """📌 texts of the demo store; ``level`` in ``where`` is the corrected one (ADR 0018)."""
    conn = sqlite3.connect(config.db_path)
    try:
        return {
            r[0]
            for r in conn.execute(
                "SELECT text FROM (SELECT k.text, s.kind, COALESCE(c.level, m.level) AS level "
                "FROM key_point AS k "
                "JOIN map_row AS m ON m.transcript_id = k.transcript_id AND m.section = k.section "
                "JOIN section AS s ON s.transcript_id = k.transcript_id AND s.n = k.section "
                "LEFT JOIN label AS c ON c.transcript_id = k.transcript_id "
                "AND c.section = k.section AND c.kind = 'correction') "
                f"WHERE {where}"
            )
        }
    finally:
        conn.close()


def test_writes_a_self_contained_a4_landscape_sheet(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_cheatsheet(config, "DEMO1000", (1, 1), 2) == EXIT_OK
    out = config.output_dir / "DEMO1000" / "cheatsheet-w1-w1.html"
    page = out.read_text(encoding="utf-8")

    assert re.search(r"@page\{size:A4 landscape;", page)
    assert "column-count:" in page and "column-rule:" in page
    assert "<script" not in page and "<link" not in page
    assert "http://" not in page and "https://" not in page
    body = page.split("<body>", 1)[1]
    assert body.lstrip().startswith(f'<p class="note">{EN.cheatsheet_note}</p>')
    assert "§" not in body
    assert not re.search(r"\bpp?\.\s*\d", body)
    assert "<h2>w1l1</h2>" in body and "<h2>w1l2</h2>" in body

    reds = demo_texts(config, "level = 'red' AND kind NOT IN ('logistics', 'graded')")
    whites = demo_texts(config, "level = 'white'")
    logistics = demo_texts(config, "kind = 'logistics'")
    graded = demo_texts(config, "kind = 'graded'")  # none yet; ADR 0030 allows them
    assert reds and logistics
    assert all(escape(t) in body for t in reds)
    assert not any(escape(t) in body for t in whites | logistics | graded)

    printed = capsys.readouterr().out
    assert printed.startswith(CHEATSHEET_REMINDER)
    assert "Layout: 7pt, 4 columns, 10mm margins" in printed
    assert str(out) in printed


def test_a_section_corrected_to_white_leaves_the_sheet(config: Config) -> None:
    conn = connect(config.db_path)
    tid, section, text = conn.execute(
        "SELECT k.transcript_id, k.section, k.text FROM key_point AS k "
        "JOIN map_row AS m ON m.transcript_id = k.transcript_id AND m.section = k.section "
        "WHERE m.level = 'red' ORDER BY k.transcript_id, k.idx"
    ).fetchone()
    with transaction(conn):
        replace_labels(conn, tid, [Label(section, "correction", level="white")])
    conn.close()
    assert run_cheatsheet(config, "DEMO1000", (1, 1), 2) == EXIT_OK
    page = (config.output_dir / "DEMO1000" / sheet_name(1, 1)).read_text(encoding="utf-8")
    assert escape(text) not in page


def test_the_reminder_names_what_to_check() -> None:
    for words in ("allows a cheat sheet", "pages", "both sides", "handwritten or printed"):
        assert words in CHEATSHEET_REMINDER


def test_every_run_rewrites_the_whole_file(config: Config) -> None:
    assert run_cheatsheet(config, "DEMO1000", (1, 1), 2) == EXIT_OK
    out = config.output_dir / "DEMO1000" / sheet_name(1, 1)
    first = out.read_text(encoding="utf-8")
    out.write_text("edited by hand\n" + first, encoding="utf-8")
    assert run_cheatsheet(config, "DEMO1000", (1, 1), 2) == EXIT_OK
    assert out.read_text(encoding="utf-8") == first
    assert not list(out.parent.glob("*.tmp"))


def test_text_is_escaped() -> None:
    point = SheetPoint(1, 1, 0, "formula", "a < b && <script>x</script>", 1, "content", "red")
    page = render_sheet(build_sheet([point], 2), "C&D", 1, 2)
    assert "<script" not in page
    assert "a &lt; b &amp;&amp; &lt;script&gt;" in page
    assert "<title>C&amp;D · Cheat sheet, weeks 1-2</title>" in page


def test_chinese_fixed_text() -> None:
    point = SheetPoint(1, 1, 0, "formula", "x", 1, "content", "red")
    page = render_sheet(build_sheet([point], 2), "C", 1, 2, "zh")
    assert f'<p class="note">{ZH.cheatsheet_note}</p>' in page
    assert '<html lang="zh-Hans">' in page and "PingFang SC" in page


def test_reds_that_do_not_fit_stop_with_how_much_and_what_to_do(
    config: Config,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    many = [SheetPoint(1, 1, i, "formula", "x" * 400, 1, "content", "red") for i in range(400)]
    monkeypatch.setattr(cli, "sheet_points", lambda *_: many)
    assert run_cheatsheet(config, "DEMO1000", (1, 1), 1) == EXIT_FAILED
    err = capsys.readouterr().err
    assert re.search(r"about \d+ too many \(\d+% over\)", err)
    assert "--weeks" in err and "--pages 2" in err
    assert not (config.output_dir / "DEMO1000" / sheet_name(1, 1)).exists()


def test_yellows_left_out_and_points_without_a_level_are_reported(
    config: Config,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    points = [
        SheetPoint(1, 1, 0, "formula", "no §", None, None, None),
        *(SheetPoint(1, 2, i, "formula", "y" * 2000, 1, "content", "yellow") for i in range(60)),
    ]
    monkeypatch.setattr(cli, "sheet_points", lambda *_: points)
    assert run_cheatsheet(config, "DEMO1000", (1, 1), 1) == EXIT_OK
    printed = capsys.readouterr().out
    assert "No § to take a level from (counted as 🟡, 🫥 left off): on the sheet w1l1 #1" in printed
    assert re.search(r"🟡 left out for room: w1l2 \d+", printed)


def test_graded_points_are_left_off_and_reported(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    conn = connect(config.db_path)
    add_graded_point(conn, "Lecturer: drop the duplicate rows before you count")
    conn.close()
    assert run_cheatsheet(config, "DEMO1000", (1, 1), 2) == EXIT_OK
    page = (config.output_dir / "DEMO1000" / sheet_name(1, 1)).read_text(encoding="utf-8")
    assert "drop the duplicate rows" not in page
    assert "📌 from graded sections, left off: w1l2 1" in capsys.readouterr().out


def run_main(argv: list[str], config: Config, monkeypatch: pytest.MonkeyPatch) -> int:
    monkeypatch.setattr(cli, "load_config", lambda _: config)
    try:
        return main(argv)
    except SystemExit as exc:  # argparse rejects bad arguments this way
        return int(exc.code or 0)


def test_unknown_course(
    config: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_main(["cheatsheet", "NOPE1000", "--weeks", "1-2"], config, monkeypatch) == (
        EXIT_CONFIG
    )
    err = capsys.readouterr().err
    assert "'NOPE1000' is not in the config" in err and "DEMO1000" in err
    assert "Traceback" not in err


@pytest.mark.parametrize(
    ("weeks", "words"),
    [("5-1", "write the earlier week first, 1-5"), ("abc", "is not a week range")],
)
def test_bad_weeks(
    weeks: str,
    words: str,
    config: Config,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = run_main(["cheatsheet", "DEMO1000", "--weeks", weeks], config, monkeypatch)
    err = capsys.readouterr().err
    assert code != EXIT_OK
    assert "--weeks" in err and words in err
    assert "Traceback" not in err


@pytest.mark.parametrize("pages", ["0", "two"])
def test_bad_pages(
    pages: str,
    config: Config,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    argv = ["cheatsheet", "DEMO1000", "--weeks", "1", "--pages", pages]
    assert run_main(argv, config, monkeypatch) != EXIT_OK
    err = capsys.readouterr().err
    assert "--pages" in err and "use 1 or more" in err


def test_weeks_without_maps(
    config: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["cheatsheet", "DEMO1000", "--weeks", "3-4"]
    assert run_main(argv, config, monkeypatch) == EXIT_FAILED
    err = capsys.readouterr().err
    assert "No lecture maps for DEMO1000 in weeks 3-4; weeks with maps: 1." in err
    assert "Traceback" not in err


def test_no_database_yet(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = Config(data_dir=tmp_path, courses=(DEMO,))
    assert run_cheatsheet(config, "DEMO1000", (1, 1), 2) == EXIT_FAILED
    assert "No database yet" in capsys.readouterr().err


def test_an_output_folder_that_cannot_be_written(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    config.output_dir.mkdir()
    (config.output_dir / "DEMO1000").write_text("a file, not a folder", encoding="utf-8")
    assert run_cheatsheet(config, "DEMO1000", (1, 1), 2) == EXIT_FAILED
    err = capsys.readouterr().err
    assert "Cannot write the cheat sheet to" in err and "cheatsheet-w1-w1.html" in err


def test_help_shows_course_weeks_and_pages(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["cheatsheet", "--help"])
    shown = capsys.readouterr().out
    assert "COURSE" in shown and "--weeks" in shown and "(default: 2)" in shown


def test_never_scheduled_run_or_demoed() -> None:
    assert "cheatsheet" not in inspect.getsource(schedule)
    for fn in (cli.run_all, cli.run_demo):
        assert "cheatsheet" not in inspect.getsource(fn)


def test_a_level_corrected_on_the_map_counts_before_the_next_render(config: Config) -> None:
    """ADR 0022, decision 3: the cheat sheet reads the marks on the maps first, as render does,
    so a correction counts even when the reader has not rendered since."""
    assert cli.run_render(config) == EXIT_OK
    file = config.output_dir / "DEMO1000" / "w1l1-map.md"
    text = file.read_text(encoding="utf-8")
    row = re.compile(r"^(\| §5 \|[^|]*\|[^|]*\|) 🟡 \|", re.MULTILINE)
    edited, count = row.subn(r"\1 white |", text)
    assert count == 1
    assert "df.head()" in text  # it is on the map, under 🟡
    file.write_text(edited, encoding="utf-8")  # not rendered since
    assert run_cheatsheet(config, "DEMO1000", (1, 1), 2) == EXIT_OK
    page = (config.output_dir / "DEMO1000" / "cheatsheet-w1-w1.html").read_text(encoding="utf-8")
    assert escape("df.head()") not in page
    assert any(escape(t) in page for t in demo_texts(config, "level = 'red'"))


def test_points_without_a_level_say_which_are_on_the_sheet(
    config: Config,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    points = [
        SheetPoint(1, 1, 0, "formula", "a slide formula", None, None, None),
        SheetPoint(1, 1, 1, "forget", "an NB aside", None, None, None),
    ]
    monkeypatch.setattr(cli, "sheet_points", lambda *_: points)
    assert run_cheatsheet(config, "DEMO1000", (1, 1), 1) == EXIT_OK
    printed = capsys.readouterr().out
    assert "on the sheet w1l1 #1; not on it w1l1 #2" in printed


def test_the_course_code_is_matched_ignoring_case(config: Config) -> None:
    assert run_cheatsheet(config, "demo1000", (1, 1), 2) == EXIT_OK
    assert (config.output_dir / "DEMO1000" / sheet_name(1, 1)).is_file()


def test_a_lecture_without_a_map_is_said_not_left_out_silently(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    """A student would not know a lecture of these weeks never made it onto the sheet."""
    conn = sqlite3.connect(config.db_path)
    with conn:
        conn.execute("DELETE FROM key_point WHERE transcript_id = 2")
        conn.execute("DELETE FROM map_row WHERE transcript_id = 2")
        conn.execute("DELETE FROM lecture_map WHERE transcript_id = 2")
    conn.close()
    assert run_cheatsheet(config, "DEMO1000", (1, 9), 2) == EXIT_OK
    err = capsys.readouterr().err
    assert "Not on the sheet (no map yet): w1l2. `course-triage status` shows why." in err


def test_one_week_is_titled_as_one_week() -> None:
    point = SheetPoint(1, 1, 0, "formula", "x", 1, "content", "red")
    assert "<title>C · Cheat sheet, week 3</title>" in render_sheet(
        build_sheet([point], 2), "C", 3, 3
    )
    zh = render_sheet(build_sheet([point], 2), "C", 3, 3, "zh")
    assert f"<title>{ZH.cheatsheet_title_week.format(course='C', week=3)}</title>" in zh
    assert "第 3 周" in zh


@pytest.mark.parametrize("weeks", ["1 - 5", "1 -5", " 1- 5 ", "1 \u2013 5"])
def test_spaces_around_the_dash_are_fine(weeks: str) -> None:
    assert cli.week_range(weeks) == (1, 5)
