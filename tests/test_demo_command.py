"""`course-triage demo`: the whole pipeline offline on DEMO1000, and examples/ kept in step."""

import sqlite3
from pathlib import Path

import pytest

from course_triage.cli import EXIT_FAILED, EXIT_OK, main, run_demo
from course_triage.demo.build import cassette_dir

EXAMPLES = Path(__file__).parents[1] / "examples" / "DEMO1000"
RERECORD = "uv run course-triage demo examples --mode auto"


def files_in(folder: Path) -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(folder.glob("*.md"))}


def test_demo_reproduces_the_examples(tmp_path: Path) -> None:
    # No config file and no API key: replay needs neither.
    code = main(
        [
            "--config",
            str(tmp_path / "missing.toml"),
            "--env",
            str(tmp_path / "missing.env"),
            "demo",
            str(tmp_path / "out"),
        ]
    )
    assert code == EXIT_OK, f"a cassette is missing: prompts changed? re-record with: {RERECORD}"
    produced, expected = files_in(tmp_path / "out" / "DEMO1000"), files_in(EXAMPLES)
    assert produced.keys() == expected.keys()
    for name, text in expected.items():
        assert produced[name] == text, f"examples/DEMO1000/{name} is stale; run: {RERECORD}"


def test_every_shipped_cassette_is_used(tmp_path: Path) -> None:
    assert run_demo(tmp_path / "out", {}, work_dir=tmp_path / "work") == EXIT_OK
    conn = sqlite3.connect(tmp_path / "work" / "triage.db")
    calls = conn.execute("SELECT mode, request_hash FROM llm_call").fetchall()
    conn.close()
    assert {mode for mode, _ in calls} == {"replay"}
    shipped = {p.stem for p in cassette_dir().glob("*.json")}
    assert {h for _, h in calls} == shipped, "delete the cassettes the demo no longer uses"


def test_a_missing_cassette_fails_the_demo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("course_triage.cli.demo_cassette_dir", lambda: tmp_path / "empty")
    assert run_demo(tmp_path / "out", {}) == EXIT_FAILED
    assert "no cassette" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()
