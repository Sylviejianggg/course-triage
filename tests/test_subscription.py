"""Subscription mode: ``prepare`` exports requests, the user's AI answers, ``ingest`` checks.

The user's AI is played by scripts/answers_from_cassettes.py, which answers with the outputs of
the package's API cassettes: offline, free, and the result must equal examples/.
"""

import importlib.util
import json
import re
import shutil
import sqlite3
from pathlib import Path
from types import ModuleType

import pytest

from course_triage.cli import EXIT_CONFIG, EXIT_FAILED, EXIT_OK, main
from course_triage.demo.build import cassette_dir as demo_cassette_dir
from course_triage.llm.client import LlmRequest
from course_triage.llm.subscription import (
    SUBSCRIPTION,
    SubscriptionClient,
    folder_name,
    params,
    request_folders,
    request_hash,
    split_prompt,
)
from course_triage.pipelines.map import system_prompt as map_system_prompt
from course_triage.pipelines.segment import system_prompt

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
AGENT = ["--agent", "codex", "--model", "gpt-test"]


def load_script() -> ModuleType:
    path = ROOT / "scripts" / "answers_from_cassettes.py"
    spec = importlib.util.spec_from_file_location("answers_from_cassettes", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ANSWERS = load_script()


def prepare(work: Path, step: str, language: str = "en") -> int:
    return main(["prepare", step, "--demo", str(work), "--language", language])


def ingest(work: Path, step: str, *agent: str) -> int:
    return main(["ingest", step, "--demo", str(work), *(agent or AGENT)])


def answer(work: Path, step: str, language: str = "en") -> list[Path]:
    answered, unmatched = ANSWERS.write_answers(
        work / SUBSCRIPTION / step, demo_cassette_dir(language)
    )
    assert not unmatched
    return list(answered)


def folders(work: Path, step: str) -> list[Path]:
    return sorted(p for p in (work / SUBSCRIPTION / step).iterdir() if p.is_dir())


def subscription_cassettes(work: Path) -> list[Path]:
    return sorted((work / "cassettes" / SUBSCRIPTION).glob("*.json"))


def answer_all(work: Path, language: str = "en") -> None:
    for step in ("segment", "map", "notes"):
        assert prepare(work, step, language) == EXIT_OK
        answer(work, step, language)
        assert ingest(work, step) == EXIT_OK


def without_trial_and_cost(text: str) -> str:
    text = re.sub(r"\A> Trial:.*\n\n", "", text)
    return re.sub(r"### Cost\n.*?(?=### )", "", text, flags=re.DOTALL)


# ---------------------------------------------------------------------- commands exist


@pytest.mark.parametrize("command", ["prepare", "ingest"])
def test_help_exits_zero(command: str) -> None:
    with pytest.raises(SystemExit) as exc:
        main([command, "--help"])
    assert exc.value.code == 0


# ---------------------------------------------------------------------- export


def test_demo_folder_keeps_its_language(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    capsys.readouterr()
    assert prepare(work, "segment", "zh") == EXIT_CONFIG
    err = capsys.readouterr().err
    assert "was made for language 'en', not 'zh'" in err and "leave out --language" in err
    assert "zh" not in (work / "config.toml").read_text()
    assert prepare(work, "segment") == EXIT_OK  # the same language again is fine


def test_later_prepare_without_language_keeps_the_folders(tmp_path: Path) -> None:
    work = tmp_path / "work"
    assert main(["prepare", "segment", "--demo", str(work), "--language", "zh"]) == EXIT_OK
    answer(work, "segment", "zh")
    assert ingest(work, "segment") == EXIT_OK
    # No --language: the folder's own (zh), as the skills say to run it.
    assert main(["prepare", "map", "--demo", str(work)]) == EXIT_OK
    system = (folders(work, "map")[0] / "system.md").read_text()
    assert system == map_system_prompt("zh").rstrip("\n") + "\n"


def test_prepare_exports_system_prompt_schema_and_hash(tmp_path: Path) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    exported = folders(work, "segment")
    assert [f.name[:-13] for f in exported] == ["DEMO1000-w1l1", "DEMO1000-w1l2"]
    for folder in exported:
        meta = json.loads((folder / "request.json").read_text())
        assert re.fullmatch(r"[0-9a-f]{64}", meta["request_hash"])
        assert folder.name.endswith(meta["request_hash"][:12])
        assert meta["step"] == "segment" and meta["write"] == "answer.json"
        assert meta["read"][0] == "system.md" and meta["read"][-1] == "schema.json"
        assert (folder / "system.md").read_text() == system_prompt("en").rstrip("\n") + "\n"
        prompt = (folder / "prompt-01.md").read_text()
        assert "<transcript>" in prompt and prompt.endswith("[end of part 1 of 1]\n")
        schema = json.loads((folder / "schema.json").read_text())
        assert schema["type"] == "object" and "sections" in schema["properties"]
        assert not (folder / "answer.json").exists()
    instructions = (work / SUBSCRIPTION / "segment" / "INSTRUCTIONS.md").read_text()
    assert f"course-triage ingest segment --demo {work.resolve()}" in instructions
    assert "answer.json" in instructions and "schema.json" in instructions
    # The answer keys stay in the package: the user's AI works in this folder.
    assert not list(work.rglob("labels.toml")) and not list(work.rglob("lectures"))
    assert not (work / "cassettes").exists()


def test_long_prompt_is_split_between_lines_and_loses_nothing() -> None:
    prompt = "".join(f"line {i} " + "x" * 50 + "\n" for i in range(2000))
    parts = split_prompt(prompt, limit=10_000)
    assert len(parts) > 1
    assert all(len(p) <= 10_000 for p in parts)
    assert all(p.endswith("\n") for p in parts)
    assert "".join(parts) == prompt


def test_prepare_map_before_segment_says_which_step_first(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert prepare(tmp_path / "work", "map") == EXIT_FAILED
    assert "2 lecture(s) still need segment" in capsys.readouterr().err


def test_prepare_again_skips_answered_lectures(tmp_path: Path) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    answer(work, "segment")
    assert ingest(work, "segment") == EXIT_OK
    assert prepare(work, "segment") == EXIT_OK
    assert folders(work, "segment") == []  # answered requests are removed
    assert not (work / SUBSCRIPTION / "segment" / "INSTRUCTIONS.md").exists()


# ---------------------------------------------------------------------- accepted answers


def test_accepted_answer_becomes_a_subscription_cassette(tmp_path: Path) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    answer(work, "segment")
    assert ingest(work, "segment") == EXIT_OK

    written = subscription_cassettes(work)
    assert len(written) == 2
    assert not list((work / "cassettes").glob("*.json"))  # never where API cassettes go
    for path in written:
        saved = json.loads(path.read_text())
        assert saved["provider"] == SUBSCRIPTION
        assert "model" not in saved["request"]  # whoever answers picks the model
        response = saved["response"]
        assert response["agent"] == "codex" and response["agent_model"] == "gpt-test"
        assert response["served_model"] == "codex/gpt-test"
        assert response["cost_usd"] == 0 and response["usage"] == []
    conn = sqlite3.connect(work / "triage.db")
    rows = conn.execute(
        "SELECT provider, served_model, mode, cost_usd, input_tokens FROM llm_call"
    ).fetchall()
    conn.close()
    assert rows == [(SUBSCRIPTION, "codex/gpt-test", "replay", 0.0, 0)] * 2


# ---------------------------------------------------------------------- rejected answers


def rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], text: str, step: str = "segment"
) -> str:
    """Ingest with the first answer replaced by ``text``; return stderr."""
    work = tmp_path / "work"
    assert prepare(work, step) == EXIT_OK
    first = answer(work, step)[0]
    (first / "answer.json").write_text(text)
    capsys.readouterr()
    assert ingest(work, step) == EXIT_FAILED
    err = capsys.readouterr().err
    assert f"segment/{first.name}: " in err  # which request
    assert "Fix the answer.json files named above, then run again" in err
    assert len(subscription_cassettes(work)) == 1  # only the other, valid answer
    return err


def test_bad_json_is_rejected(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    err = rejected(tmp_path, capsys, '{"sections": [')
    assert "answer.json is not valid JSON: Expecting value at line 1, column 15" in err


def test_code_fence_is_rejected_with_a_hint(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    err = rejected(tmp_path, capsys, '```json\n{"sections": []}\n```\n')
    assert "without a markdown code fence" in err


def test_answer_that_is_not_an_object_is_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert "must be one JSON object" in rejected(tmp_path, capsys, "[]")


def test_schema_mismatch_names_the_field(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sections = [{"start_line": "zero", "kind": "content", "title": "x"}]
    text = json.dumps({"lecture": "DEMO1000-w1l1", "sections": sections})
    err = rejected(tmp_path, capsys, text)
    assert "answer.json does not match schema.json: sections[0].start_line: " in err
    assert '(got "zero")' in err


def test_step_rule_breach_is_rejected_without_api_advice(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sections = [{"start_line": 5, "kind": "content", "title": "Late"}]
    text = json.dumps({"lecture": "DEMO1000-w1l1", "sections": sections})
    err = rejected(tmp_path, capsys, text)
    assert "invalid segmentation: the first section starts at line 5, not 0" in err
    assert "mode 'record'" not in err and "cassette" not in err


def test_answer_that_is_not_utf8_is_rejected_by_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    first = answer(work, "segment")[0]
    (first / "answer.json").write_bytes('{"sections": []}'.encode("utf-16"))
    assert ingest(work, "segment") == EXIT_FAILED
    err = capsys.readouterr().err
    assert f"segment/{first.name}: answer.json cannot be read as UTF-8 text" in err
    assert len(subscription_cassettes(work)) == 1


def test_course_codes_with_spaces_or_slashes_still_make_findable_folders(
    tmp_path: Path,
) -> None:
    for code in ("COMP 1100", "../../etc", "数学 2"):
        name = folder_name(f"{code}-w1l2", "ab" * 32)
        assert "/" not in name and ".." not in name
        (tmp_path / name).mkdir()
        assert request_folders(tmp_path) == [tmp_path / name]
        (tmp_path / name).rmdir()


def test_edited_request_file_is_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    first = answer(work, "segment")[0]
    meta = json.loads((first / "request.json").read_text())
    meta["request_hash"] = "f" * 64
    (first / "request.json").write_text(json.dumps(meta))
    assert ingest(work, "segment") == EXIT_FAILED
    assert f"segment/{first.name}: request.json is missing or was changed" in (
        capsys.readouterr().err
    )
    assert len(subscription_cassettes(work)) == 1


def test_answer_with_no_pending_request_is_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    first = answer(work, "segment")[0]
    # A request folder whose hash no lecture asks for (the request changed since prepare).
    stray = first.with_name(first.name[:-12] + "0" * 12)
    stray.mkdir()
    (stray / "answer.json").write_text((first / "answer.json").read_text())
    stray_meta = {"request_hash": "0" * 64, "lecture": "DEMO1000-w1l1"}
    (stray / "request.json").write_text(json.dumps(stray_meta))
    assert ingest(work, "segment") == EXIT_FAILED
    err = capsys.readouterr().err
    assert f"segment/{stray.name}: no pending request has this hash" in err
    assert len(subscription_cassettes(work)) == 2  # the real answers are still kept


def test_missing_answer_keeps_ingest_failing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    second = answer(work, "segment")[1]
    (second / "answer.json").unlink()
    assert ingest(work, "segment") == EXIT_FAILED
    assert "1 lecture(s) have no answer yet: DEMO1000 w1l2" in capsys.readouterr().err
    assert len(subscription_cassettes(work)) == 1


def test_prepare_again_says_which_unused_answers_it_removed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    first = answer(work, "segment")[0]
    assert ingest(work, "segment") == EXIT_OK
    # Two folders whose request is no longer asked for (it changed since): one answered, one not.
    answered, empty = (first.with_name(first.name[:-12] + c * 12) for c in "01")
    for stray, c in ((answered, "0"), (empty, "1")):
        stray.mkdir()
        (stray / "request.json").write_text(json.dumps({"request_hash": c * 64}))
    (answered / "answer.json").write_text((first / "answer.json").read_text())
    capsys.readouterr()
    assert prepare(work, "segment") == EXIT_OK
    err = capsys.readouterr().err
    assert f"segment/{answered.name}: removed with an answer.json that was never ingested" in err
    assert empty.name not in err  # nothing was lost there
    assert first.name not in err  # ingested: its answer is kept as a cassette
    assert folders(work, "segment") == []


@pytest.mark.parametrize(
    ("given", "named"),
    [
        (["--model", "x"], "--model does not apply"),
        (["--effort", "high"], "--effort does not apply"),
        (["--model", "x", "--effort", "high"], "--model and --effort do not apply"),
    ],
)
def test_subscription_replay_refuses_model_and_effort(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], given: list[str], named: str
) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    config = ["--config", str(work / "config.toml")]
    for step in ("segment", "map", "notes"):
        capsys.readouterr()
        assert main([step, *config, "--provider", SUBSCRIPTION, *given]) == EXIT_CONFIG
        assert named in capsys.readouterr().err


@pytest.mark.parametrize("command", ["prepare", "ingest"])
def test_one_lectures_unexpected_error_does_not_stop_the_others(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    command: str,
) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    answer(work, "segment")
    call = SubscriptionClient.call

    def failing(self: SubscriptionClient, request: LlmRequest[object]) -> object:
        if self.lecture.endswith("w1l1"):
            raise ValueError("boom")
        return call(self, request)

    monkeypatch.setattr(SubscriptionClient, "call", failing)
    capsys.readouterr()
    code = prepare(work, "segment") if command == "prepare" else ingest(work, "segment")
    assert code == EXIT_FAILED
    out, err = capsys.readouterr()
    assert "segment/DEMO1000 w1l1: unexpected error (ValueError: boom)" in err
    if command == "prepare":  # w1l2 is still written out for the AI
        assert "1 request(s) written" in out
        assert (work / SUBSCRIPTION / "segment" / "INSTRUCTIONS.md").is_file()
    else:  # w1l2's answer is still accepted
        assert "DEMO1000 w1l2:" in out and len(subscription_cassettes(work)) == 1


def test_ingest_before_prepare(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert ingest(tmp_path / "work", "segment") == EXIT_CONFIG
    assert "run `course-triage prepare segment --demo" in capsys.readouterr().err


def test_ingest_refuses_a_model_name_that_is_not_one(tmp_path: Path) -> None:
    assert prepare(tmp_path / "work", "segment") == EXIT_OK
    bad = ["--agent", "codex", "--model", "gpt 6; rm -rf"]
    assert ingest(tmp_path / "work", "segment", *bad) == EXIT_CONFIG


def test_subscription_answers_are_never_recorded_live(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    config = ["--config", str(work / "config.toml")]
    code = main(["segment", *config, "--provider", SUBSCRIPTION, "--mode", "record"])
    assert code == EXIT_CONFIG
    assert "only replayed" in capsys.readouterr().err


# ---------------------------------------------------------------------- the API path


def test_subscription_and_api_hashes_never_meet() -> None:
    from course_triage.pipelines.segment import SegmentationOut

    request = LlmRequest("segment", "claude-sonnet-5-5", "system", "prompt", SegmentationOut)
    assert request_hash(params(request)) != request.hash()
    other_model = LlmRequest("segment", "any-other-model", "system", "prompt", SegmentationOut)
    assert request_hash(params(other_model)) == request_hash(params(request))


def test_api_replay_does_not_read_subscription_cassettes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    answer(work, "segment")
    assert ingest(work, "segment", *AGENT) == EXIT_OK
    # A fresh database next to the same cassettes: the API path finds none of them.
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    shutil.copytree(work / "cassettes", fresh / "cassettes")
    shutil.copy(work / "config.toml", fresh / "config.toml")
    (fresh / "inbox").symlink_to(work / "inbox")
    config = ["--config", str(fresh / "config.toml")]
    assert main(["sync", *config]) == EXIT_OK
    capsys.readouterr()
    assert main(["segment", *config, "--mode", "replay"]) == EXIT_FAILED
    assert capsys.readouterr().err.count("no cassette for this segment request") == 2
    assert main(["segment", *config, "--provider", SUBSCRIPTION]) == EXIT_OK


# ---------------------------------------------------------------------- end to end


def test_offline_end_to_end_equals_examples(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    package = sorted(p.name for p in demo_cassette_dir("en").rglob("*"))
    work = tmp_path / "work"
    answer_all(work)
    out = tmp_path / "out"
    config = ["--config", str(work / "config.toml")]
    assert main(["demo", str(out), "--provider", SUBSCRIPTION, *config]) == EXIT_OK

    report = (out / "eval.md").read_text()
    assert report.startswith(
        "> Trial: subscription (answered by the user's AI); segment codex/gpt-test; "
        "map codex/gpt-test; notes codex/gpt-test.\n"
    )
    expected = (EXAMPLES / "eval.md").read_text()
    assert without_trial_and_cost(report) == without_trial_and_cost(expected)
    for path in sorted((EXAMPLES / "DEMO1000").rglob("*.md")):
        mine = out / "DEMO1000" / path.relative_to(EXAMPLES / "DEMO1000")
        assert mine.read_text() == path.read_text(), path.name
    assert sorted(p.name for p in demo_cassette_dir("en").rglob("*")) == package
    conn = sqlite3.connect(work / "triage.db")
    costs = conn.execute("SELECT DISTINCT provider, cost_usd FROM llm_call").fetchall()
    conn.close()
    assert costs == [(SUBSCRIPTION, 0.0)]


def test_chinese_end_to_end_takes_the_language_from_the_folder(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    work = tmp_path / "work"
    answer_all(work, "zh")
    config = ["--config", str(work / "config.toml")]
    # No --language: the folder's config.toml says zh.
    assert main(["demo", str(tmp_path / "out"), "--provider", SUBSCRIPTION, *config]) == EXIT_OK
    report = (tmp_path / "out" / "eval.md").read_text()
    expected = (EXAMPLES / "zh" / "eval.md").read_text()
    assert without_trial_and_cost(report) == without_trial_and_cost(expected)
    for path in sorted((EXAMPLES / "zh" / "DEMO1000").rglob("*.md")):
        mine = tmp_path / "out" / "DEMO1000" / path.relative_to(EXAMPLES / "zh" / "DEMO1000")
        assert mine.read_text() == path.read_text(), path.name


def test_demo_refuses_a_language_the_answers_are_not_in(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    config = ["--config", str(work / "config.toml")]
    out = str(tmp_path / "out")
    code = main(["demo", out, "--provider", SUBSCRIPTION, "--language", "zh", *config])
    assert code == EXIT_CONFIG
    assert "the answers in this folder are in 'en'" in capsys.readouterr().err


# ---------------------------------------------------------------------- mixed-up lectures


def test_first_prompt_part_names_the_lecture(tmp_path: Path) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    for folder in folders(work, "segment"):
        lecture = json.loads((folder / "request.json").read_text())["lecture"]
        assert (folder / "prompt-01.md").read_text().startswith(f"[lecture: {lecture}]\n")
        schema = json.loads((folder / "schema.json").read_text())
        assert "lecture" in schema["required"] and "confirmed_not_graded" in schema["properties"]


def test_swapped_answers_are_rejected_naming_both_lectures(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    first, second = answer(work, "segment")
    one, two = (first / "answer.json").read_text(), (second / "answer.json").read_text()
    (first / "answer.json").write_text(two)
    (second / "answer.json").write_text(one)
    capsys.readouterr()
    assert ingest(work, "segment") == EXIT_FAILED
    err = capsys.readouterr().err
    assert (
        f"segment/{first.name}: this answer is for lecture 'DEMO1000-w1l2' "
        "but this folder is lecture 'DEMO1000-w1l1'"
    ) in err
    assert (
        f"segment/{second.name}: this answer is for lecture 'DEMO1000-w1l1' "
        "but this folder is lecture 'DEMO1000-w1l2'"
    ) in err
    assert subscription_cassettes(work) == []


def test_answer_without_its_lecture_is_rejected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    first = answer(work, "segment")[0]
    output = json.loads((first / "answer.json").read_text())
    del output["lecture"]
    (first / "answer.json").write_text(json.dumps(output))
    assert ingest(work, "segment") == EXIT_FAILED
    assert f"segment/{first.name}: answer.json has no `lecture` field" in capsys.readouterr().err
    assert len(subscription_cassettes(work)) == 1


# ---------------------------------------------------------------------- graded work


def ungraded_w1l2(work: Path) -> tuple[Path, dict[str, object], int]:
    """w1l2's answer with its graded § turned into content, as Codex once wrote it."""
    second = answer(work, "segment")[1]
    output = json.loads((second / "answer.json").read_text())
    graded = [i for i, s in enumerate(output["sections"]) if s["kind"] == "graded"]
    assert len(graded) == 1
    output["sections"][graded[0]]["kind"] = "content"
    (second / "answer.json").write_text(json.dumps(output))
    return second, output, graded[0] + 1


def test_graded_work_left_ungraded_is_rejected_until_fixed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    second, output, n = ungraded_w1l2(work)
    capsys.readouterr()
    assert ingest(work, "segment") == EXIT_FAILED
    err = capsys.readouterr().err
    assert f"segment/{second.name}: §{n} name assessed work" in err
    assert 'set its kind to "graded"' in err and "confirmed_not_graded" in err
    assert len(subscription_cassettes(work)) == 1  # w1l1 only
    output["sections"][n - 1]["kind"] = "graded"  # type: ignore[index]
    (second / "answer.json").write_text(json.dumps(output))
    assert ingest(work, "segment") == EXIT_OK
    assert len(subscription_cassettes(work)) == 2


@pytest.mark.parametrize("value", [["2"], 2, [True], "2"])
def test_confirmed_not_graded_of_the_wrong_shape_is_rejected_as_such(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], value: object
) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    second, output, _ = ungraded_w1l2(work)
    output["confirmed_not_graded"] = value
    (second / "answer.json").write_text(json.dumps(output))
    capsys.readouterr()
    assert ingest(work, "segment") == EXIT_FAILED
    err = capsys.readouterr().err
    assert f"segment/{second.name}: `confirmed_not_graded` must be a list of section numbers" in err
    assert "name assessed work" not in err  # not told to add what it already added


def test_confirmed_not_graded_is_accepted_and_kept_in_the_cassette(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    work = tmp_path / "work"
    assert prepare(work, "segment") == EXIT_OK
    second, output, n = ungraded_w1l2(work)
    output["confirmed_not_graded"] = [n]
    (second / "answer.json").write_text(json.dumps(output))
    capsys.readouterr()
    assert ingest(work, "segment") == EXIT_OK
    assert f"§{n} confirmed not graded" in capsys.readouterr().out
    saved = [json.loads(p.read_text()) for p in subscription_cassettes(work)]
    assert [s["response"].get("confirmed_not_graded") for s in saved].count([n]) == 1
