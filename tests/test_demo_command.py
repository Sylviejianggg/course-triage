"""`course-triage demo`: the whole pipeline offline on DEMO1000, and examples/ kept in step."""

from pathlib import Path

import pytest

from course_triage.cli import EXIT_FAILED, EXIT_OK, main, run_demo
from course_triage.demo.build import cassette_dir
from course_triage.evals.demo import score_demo
from course_triage.store import connect

EXAMPLES = Path(__file__).parents[1] / "examples"
RERECORD = "uv run course-triage demo examples --mode auto"


def files_in(folder: Path) -> dict[str, str]:
    return {
        p.name: p.read_text(encoding="utf-8")
        for p in sorted(folder.glob("*.md"))
        if p.name != "README.md"
    }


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
    for folder in ("", "DEMO1000"):  # the scorecard, then the course
        produced, expected = files_in(tmp_path / "out" / folder), files_in(EXAMPLES / folder)
        assert produced.keys() == expected.keys()
        for name, text in expected.items():
            stale = f"examples/{Path(folder, name)} is stale; run: {RERECORD}"
            assert produced[name] == text, stale


def test_every_shipped_cassette_is_used_and_no_red_is_mapped_white(tmp_path: Path) -> None:
    assert run_demo(tmp_path / "out", {}, work_dir=tmp_path / "work") == EXIT_OK
    conn = connect(tmp_path / "work" / "triage.db")
    calls = conn.execute("SELECT mode, request_hash FROM llm_call").fetchall()
    card = score_demo(conn)
    conn.close()
    # The one floor on the scorecard: the costliest error (ADR 0005). The rest show up as a
    # diff in examples/eval.md when the demo is re-recorded.
    assert card.severe_misses == 0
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
