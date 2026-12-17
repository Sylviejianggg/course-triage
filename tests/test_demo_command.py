"""`course-triage demo`: the whole pipeline offline on DEMO1000, and examples/ kept in step.

Each output language has its own cassettes and examples (ADR 0023): English in examples/,
Chinese in examples/zh/.
"""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from course_triage.cli import EXIT_CONFIG, EXIT_FAILED, EXIT_OK, DemoTrial, main, run_demo
from course_triage.config import parse_llm
from course_triage.demo.build import cassette_dir, load_course
from course_triage.evals.checks import LectureChecks, check_course
from course_triage.evals.demo import score_demo
from course_triage.models import LANGUAGES
from course_triage.store import connect
from course_triage.store.courses import ensure_course
from course_triage.store.maps import mapped_lectures
from course_triage.store.sections import output_language_of
from tests.llm.fake_openai import Completion, FakeOpenAI

EXAMPLES = Path(__file__).parents[1] / "examples"
# Where each language's examples live, and the command that re-records them.
EXAMPLES_OF = {"en": EXAMPLES, "zh": EXAMPLES / "zh"}
RERECORD = {
    "en": "uv run course-triage demo examples --mode auto",
    "zh": "uv run course-triage demo examples/zh --language zh --mode auto",
}


def test_every_language_has_examples() -> None:
    assert EXAMPLES_OF.keys() == RERECORD.keys() == set(LANGUAGES)


def files_in(folder: Path) -> dict[str, str]:
    return {
        p.name: p.read_text(encoding="utf-8")
        for p in sorted(folder.glob("*.md"))
        if p.name != "README.md"
    }


@pytest.mark.parametrize("language", LANGUAGES)
def test_demo_reproduces_the_examples(tmp_path: Path, language: str) -> None:
    # No config file and no API key: replay needs neither.
    code = main(
        [
            "--config",
            str(tmp_path / "missing.toml"),
            "--env",
            str(tmp_path / "missing.env"),
            "demo",
            str(tmp_path / "out"),
            "--language",
            language,
        ]
    )
    rerecord = RERECORD[language]
    assert code == EXIT_OK, f"a cassette is missing: prompts changed? re-record with: {rerecord}"
    examples = EXAMPLES_OF[language]
    for folder in ("", "DEMO1000"):  # the scorecard, then the course
        produced, expected = files_in(tmp_path / "out" / folder), files_in(examples / folder)
        assert produced.keys() == expected.keys()
        for name, text in expected.items():
            where = (examples / folder / name).relative_to(EXAMPLES.parent)
            assert produced[name] == text, f"{where} is stale; run: {rerecord}"


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_shipped_cassette_is_used_and_no_red_is_mapped_white(
    tmp_path: Path, language: str
) -> None:
    work = tmp_path / "work"
    assert run_demo(tmp_path / "out", {}, language=language, work_dir=work) == EXIT_OK
    conn = connect(work / "triage.db")
    calls = conn.execute("SELECT mode, request_hash FROM llm_call").fetchall()
    card = score_demo(conn)
    course = load_course()
    course_id = ensure_course(conn, course.code, course.term, course.title)
    stored = {output_language_of(conn, t) for t, *_ in mapped_lectures(conn, course_id)}
    conn.close()
    # The floors on the scorecard: the costliest error (ADR 0005), and the red line: nothing
    # the lecturer did not give about graded work (ADR 0030 decision 8). The rest show up as
    # a diff in examples/eval.md when the demo is re-recorded.
    assert card.severe_misses == 0
    clean, graded = card.no_answers
    assert graded > 0 and clean == graded
    assert {mode for mode, _ in calls} == {"replay"}
    shipped = {p.stem for p in cassette_dir(language).glob("*.json")}
    assert {h for _, h in calls} == shipped, "delete the cassettes the demo no longer uses"
    # Segmentation fixed every lecture's language, which the later steps read (ADR 0023).
    assert stored == {language}


def test_each_language_has_its_own_cassettes() -> None:
    folders = {cassette_dir(language) for language in LANGUAGES}
    assert len(folders) == len(LANGUAGES)
    with pytest.raises(ValueError, match="no demo"):
        cassette_dir("fr")


def test_a_missing_cassette_fails_the_demo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("course_triage.cli.demo_cassette_dir", lambda language: tmp_path / "empty")
    assert run_demo(tmp_path / "out", {}) == EXIT_FAILED
    err = capsys.readouterr().err
    assert "no cassette" in err
    # Recording into the package is for the developer: point the user at a trial instead.
    assert "--provider and --model" in err and "your data folder" in err
    assert not (tmp_path / "out").exists()


def test_an_eval_md_the_demo_did_not_write_is_kept(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The out folder may be an Obsidian vault with its own eval.md."""
    out = tmp_path / "vault"
    out.mkdir()
    (out / "eval.md").write_text("# my own notes\n", encoding="utf-8")
    assert run_demo(out, {}) == EXIT_FAILED
    assert (out / "eval.md").read_text(encoding="utf-8") == "# my own notes\n"
    # Said before any step: a trial would otherwise pay for maps it gets no scorecard for.
    assert sorted(p.name for p in out.iterdir()) == ["eval.md"]
    err = capsys.readouterr().err
    assert "Kept" in err and "not written by `course-triage demo`" in err
    (out / "eval.md").unlink()
    assert run_demo(out, {}) == EXIT_OK
    assert run_demo(out, {}) == EXIT_OK  # its own eval.md is rewritten


def test_the_model_option_says_it_runs_a_trial(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["demo", "--help"])
    help_text = " ".join(capsys.readouterr().out.split())
    assert "needs the config" in help_text


def test_a_broken_invariant_fails_the_demo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(*args: Any) -> list[LectureChecks]:
        """The real checks, with one invariant of w1l1 broken."""
        first, *rest = check_course(*args)
        return [replace(first, failures=("map file: missing",)), *rest]

    monkeypatch.setattr("course_triage.cli.check_course", broken)
    assert run_demo(tmp_path / "out", {}) == EXIT_FAILED
    assert "Check failed: w1l1: map file: missing" in capsys.readouterr().err


def claude_answers() -> dict[str, str]:
    """What Claude answered each shipped request, by its user prompt."""
    answers = {}
    for path in cassette_dir().glob("*.json"):
        saved = json.loads(path.read_text(encoding="utf-8"))
        prompt = saved["request"]["messages"][0]["content"]
        answers[prompt] = json.dumps(saved["response"]["output"])
    return answers


def test_a_trial_on_another_provider(tmp_path: Path) -> None:
    """ADR 0025: the demo on an OpenAI-compatible provider. Answering what Claude answered,
    it writes examples/ exactly: the adapter changes nothing but the transport. Its
    cassettes go to the user's folder, and the scorecard says what ran."""
    answers = claude_answers()

    def answer(body: dict[str, Any]) -> Completion:
        return Completion(answers[body["messages"][1]["content"]], prompt_tokens=2000)

    llm = parse_llm(
        {
            "provider": "deepseek",
            "models": {"segment": "deepseek-v4-pro", "map": "deepseek-v4-pro"},
            "prices": {"input": 0.5, "output": 2.0},
        }
    )
    trial = DemoTrial(llm, "deepseek-v4-flash", tmp_path / "cassettes")
    assert trial.models_used() == dict.fromkeys(("segment", "map", "notes"), "deepseek-v4-flash")
    llm = parse_llm(
        {
            "provider": "deepseek",
            "models": {"segment": "deepseek-v4-pro", "map": "deepseek-v4-pro", "notes": "v4"},
            "prices": {"input": 0.5, "output": 2.0},
        }
    )
    trial = DemoTrial(llm, None, tmp_path / "cassettes")
    shipped = sorted(cassette_dir().glob("*.json"))
    fake = FakeOpenAI(answer=answer)
    out = tmp_path / "out"
    code = run_demo(out, {}, mode="record", trial=trial, openai_client=fake.client())
    assert code == EXIT_OK
    assert len(fake.requests) == len(shipped) == 6
    assert sorted(cassette_dir().glob("*.json")) == shipped  # the package is untouched
    assert len(list((tmp_path / "cassettes" / "deepseek").glob("*.json"))) == 6
    produced, expected = files_in(out / "DEMO1000"), files_in(EXAMPLES / "DEMO1000")
    assert produced == expected
    scorecard = (out / "eval.md").read_text(encoding="utf-8")
    first = "> Trial: deepseek; segment deepseek-v4-pro, map deepseek-v4-pro, notes v4."
    assert scorecard.startswith(first + "\n")


def test_a_trial_reads_the_config(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["--config", str(tmp_path / "missing.toml"), "--env", str(tmp_path / ".env")]
    assert main([*argv, "demo", str(tmp_path / "out"), "--provider", "ollama"]) == EXIT_CONFIG
    assert "missing.toml" in capsys.readouterr().err
