import json
import shutil
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from course_triage import __version__
from course_triage.cli import (
    EXIT_CONFIG,
    EXIT_FAILED,
    EXIT_LOGIN_EXPIRED,
    EXIT_OK,
    EXIT_OUT_OF_CREDIT,
    build_parser,
    main,
    run_map,
    run_notes,
    run_render,
    run_segment,
    run_sync,
)
from course_triage.config import (
    DEFAULT_CONFIG,
    DEFAULT_ENV,
    Config,
    Course,
    EdCourse,
    LlmSettings,
    parse_llm,
)
from course_triage.demo.build import cassette_dir, write_course, write_inbox
from course_triage.models import Segment
from course_triage.pipelines.index import knowledge_index
from course_triage.sources.ed import api as ed_api
from course_triage.store import connect, transaction
from course_triage.store.transcripts import add_transcript
from tests.llm.fake_anthropic import FakeAnthropic, Reply
from tests.llm.fake_openai import Completion, FakeOpenAI
from tests.pipelines.test_map import edit as edit_map
from tests.pipelines.test_map import full_input
from tests.pipelines.test_map import reference as reference_map
from tests.pipelines.test_notes import reference as reference_notes
from tests.pipelines.test_segment import reference
from tests.sources.ed.fake_ed import COURSE_ID, FakeEd, doc

TOKEN = {"ED_API_TOKEN": "fake-token"}


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_no_args_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == EXIT_OK
    assert "usage: course-triage" in capsys.readouterr().out


def test_sync_without_config_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--config", str(tmp_path / "missing.toml"), "sync"]) == EXIT_CONFIG
    assert "config.example.toml" in capsys.readouterr().err


def test_config_and_env_may_follow_the_command(tmp_path: Path) -> None:
    # `course-triage doctor --config X --env Y` used to stop at "unrecognized arguments".
    parser = build_parser()
    args = parser.parse_args(["doctor", "--config", "x.toml", "--env", "y.env"])
    assert (args.config, args.env) == (Path("x.toml"), Path("y.env"))
    args = parser.parse_args(["--config", "x.toml", "--env", "y.env", "doctor"])
    assert (args.config, args.env) == (Path("x.toml"), Path("y.env"))
    args = parser.parse_args(["--config", "x.toml", "render", "--config", "z.toml"])
    assert args.config == Path("z.toml")
    args = parser.parse_args(["render"])
    assert (args.config, args.env) == (DEFAULT_CONFIG, DEFAULT_ENV)


def test_every_command_reads_a_config_given_after_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = str(tmp_path / "missing.toml")
    assert main(["render", "--config", missing]) == EXIT_CONFIG
    assert missing in capsys.readouterr().err


BROKEN_CONFIGS = {
    "toml-syntax": '[[courses]]\ncode = "X\nterm = "T1"\n',
    "ed-not-a-table": 'ed = 1\n[[courses]]\ncode = "X"\nterm = "T1"\n',
    "timetable-string": '[[courses]]\ncode = "X"\nterm = "T1"\ntimetable = "Mon 14:00"\n',
    "missing-term": '[[courses]]\ncode = "X"\n',
    "repeated-code": '[[courses]]\ncode = "X"\nterm = "T1"\n' * 2,
    "misspelled-key": 'output-dir = "x"\n[[courses]]\ncode = "X"\nterm = "T1"\n',
}


@pytest.mark.parametrize("command", ["status", "render", "doctor"])
@pytest.mark.parametrize(
    ("name", "where", "fix"),
    [
        ("toml-syntax", "line 2", "missing quote"),
        ("ed-not-a-table", "ed must be", "[ed] table"),
        ("timetable-string", "courses[0].timetable", "[[courses.timetable]] tables"),
        ("missing-term", "courses[0].term is missing", "config.example.toml"),
        ("repeated-code", "courses[1].code 'X' repeats", "its own code"),
        ("misspelled-key", "output-dir (did you mean output_dir?)", "fix the spelling"),
    ],
)
def test_a_broken_config_is_explained_without_a_traceback(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    command: str,
    name: str,
    where: str,
    fix: str,
) -> None:
    path = tmp_path / "config.local.toml"
    path.write_text(BROKEN_CONFIGS[name], encoding="utf-8")
    code = main([command, "--config", str(path), "--env", str(tmp_path / ".env")])
    captured = capsys.readouterr()
    shown = captured.out + captured.err
    assert code == EXIT_CONFIG
    assert str(path) in shown
    assert where in shown
    assert fix in shown
    assert "Traceback" not in shown


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return Config(
        data_dir=tmp_path / "data",
        courses=(Course("DEMO1000", "T1", ed=EdCourse(COURSE_ID)),),
        ed_min_interval_s=0,
    )


def runs(config: Config) -> list[tuple[str, str | None]]:
    conn = sqlite3.connect(config.db_path)
    rows = conn.execute("SELECT status, error FROM run ORDER BY id").fetchall()
    conn.close()
    return rows


def test_sync_end_to_end(config: Config, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_sync(config, TOKEN, ed_transport=FakeEd().transport) == EXIT_OK
    assert "Ed DEMO1000: 3 new, 0 updated, 0 unchanged" in capsys.readouterr().out
    assert run_sync(config, TOKEN, ed_transport=FakeEd().transport) == EXIT_OK
    assert "0 new, 0 updated, 3 unchanged" in capsys.readouterr().out
    assert runs(config) == [("succeeded", None), ("succeeded", None)]
    assert (config.data_dir / "anon.salt").is_file()


def test_expired_token_is_its_own_exit_code(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    code = run_sync(config, {"ED_API_TOKEN": "revoked"}, ed_transport=FakeEd().transport)
    assert code == EXIT_LOGIN_EXPIRED
    assert "Update ED_API_TOKEN" in capsys.readouterr().err
    [(status, error)] = runs(config)
    assert status == "login_expired"
    assert error is not None
    assert "revoked" not in error


def test_an_inbox_failure_does_not_hide_an_expired_token(
    config: Config, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # The inbox is imported after an Ed failure; its own error must not replace Ed's, or the
    # user hears "sync failed" instead of "update the token".
    def inbox_broken(*args: object) -> None:
        raise OSError("inbox not readable")

    monkeypatch.setattr("course_triage.cli.sync_transcript_sources", inbox_broken)
    code = run_sync(config, {"ED_API_TOKEN": "revoked"}, ed_transport=FakeEd().transport)
    assert code == EXIT_LOGIN_EXPIRED
    err = capsys.readouterr().err
    assert "Update ED_API_TOKEN" in err
    assert "inbox not readable" in err  # still said, not swallowed
    assert runs(config)[0][0] == "login_expired"


def test_a_names_file_that_cannot_be_saved_does_not_hide_an_expired_token(
    config: Config, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def disk_full(*args: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("course_triage.cli.save_people", disk_full)
    code = run_sync(config, {"ED_API_TOKEN": "revoked"}, ed_transport=FakeEd().transport)
    assert code == EXIT_LOGIN_EXPIRED
    err = capsys.readouterr().err
    assert "Update ED_API_TOKEN" in err
    assert "No space left on device" in err


def test_a_deleted_thread_is_said_and_does_not_fail_the_sync(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeEd()

    def deleted_502(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/threads/502":
            return httpx.Response(404)
        return fake.handle(request)

    assert run_sync(config, TOKEN, ed_transport=httpx.MockTransport(deleted_502)) == EXIT_OK
    out = capsys.readouterr().out
    assert (
        "Ed DEMO1000: 2 new, 0 updated, 0 unchanged, 1 skipped (deleted or private on Ed?)" in out
    )
    assert runs(config) == [("succeeded", None)]


def test_one_ed_course_failing_does_not_stop_the_others(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    # Ed answers 404 for a course id it does not know: that course fails, the next one syncs.
    two = replace(
        config,
        courses=(Course("AAA1000", "T1", ed=EdCourse(999)), *config.courses),
    )
    assert run_sync(two, TOKEN, ed_transport=FakeEd().transport) == EXIT_FAILED
    captured = capsys.readouterr()
    assert "Ed DEMO1000: 3 new, 0 updated, 0 unchanged" in captured.out
    assert "Ed AAA1000: GET https://edstem.org/api/courses/999/threads -> 404" in captured.err
    [(status, error)] = runs(two)
    assert status == "failed"
    assert error is not None and "AAA1000" in error and "-> 404" in error
    assert "DEMO1000" not in error


def test_a_request_the_allowlist_blocks_stops_the_sync_at_once(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A red-line guard tripping is not a network hiccup: no request for the next course.
    fake = FakeEd()
    two = replace(config, courses=(*config.courses, Course("BBB2000", "T1", ed=EdCourse(2000))))
    monkeypatch.setattr(ed_api, "ALLOWED_PATHS", ())
    assert run_sync(two, TOKEN, ed_transport=fake.transport) == EXIT_FAILED
    assert fake.requests == []
    [(status, error)] = runs(two)
    assert status == "failed"
    assert error is not None and "ForbiddenRequest" in error and "BBB2000" not in error


def test_missing_token_is_a_config_error(config: Config) -> None:
    assert run_sync(config, {}, ed_transport=FakeEd().transport) == EXIT_CONFIG
    assert runs(config)[0][0] == "failed"


def test_a_full_sync_says_what_it_deleted(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_sync(config, TOKEN, ed_transport=FakeEd().transport) == EXIT_OK
    fake = FakeEd()
    del fake.threads[502]
    assert run_sync(config, TOKEN, ed_transport=fake.transport, full=True) == EXIT_OK
    out = capsys.readouterr().out
    assert "1 deleted (gone from Ed; maps made earlier may still mention it)" in out


def test_a_full_sync_with_an_empty_list_says_it_kept_the_threads(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_sync(config, TOKEN, ed_transport=FakeEd().transport) == EXIT_OK
    assert run_sync(config, TOKEN, ed_transport=FakeEd({}).transport, full=True) == EXIT_OK
    err = capsys.readouterr().err
    assert "Ed DEMO1000: the thread list came back empty; no stored thread was deleted" in err


def test_a_full_sync_says_when_it_held_deletions_back(
    config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    base = FakeEd().threads[501]
    threads = {i: {**base, "id": i} for i in range(1, 21)}
    assert run_sync(config, TOKEN, ed_transport=FakeEd(threads).transport) == EXIT_OK
    few = FakeEd({i: t for i, t in threads.items() if i <= 2})
    assert run_sync(config, TOKEN, ed_transport=few.transport, full=True) == EXIT_OK
    err = capsys.readouterr().err
    assert "18 threads are gone or hidden on Ed, more than a tenth of those stored" in err
    assert "sync --full --allow-many-deletions" in err
    assert (
        run_sync(config, TOKEN, ed_transport=few.transport, full=True, allow_many_deletions=True)
        == EXIT_OK
    )
    assert "18 deleted" in capsys.readouterr().out


def test_server_errors_fail_the_run(config: Config) -> None:
    fake = FakeEd()
    fake.status = 404
    assert run_sync(config, TOKEN, ed_transport=fake.transport) == EXIT_FAILED
    assert runs(config)[0][0] == "failed"


def test_too_many_threads_fail_the_run_without_a_traceback(
    config: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ed_api, "PAGE_SIZE", 1)
    monkeypatch.setattr(ed_api, "MAX_THREADS", 2)  # the fake course has 3 threads
    assert run_sync(config, TOKEN, ed_transport=FakeEd().transport) == EXIT_FAILED
    assert "more than 2 threads" in capsys.readouterr().err
    [(status, error)] = runs(config)
    assert status == "failed"
    assert error is not None and "more than 2 threads" in error


def test_names_learnt_before_a_failure_are_kept(config: Config) -> None:
    # Threads stored before the failure are not fetched again, so their authors' names would
    # never be learnt, and a later thread that only mentions one of them would keep the name.
    fake = FakeEd(users_per_thread=True)

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/threads/501":
            return httpx.Response(500)
        return fake.handle(request)

    assert run_sync(config, TOKEN, ed_transport=httpx.MockTransport(handle)) == EXIT_FAILED
    fake.threads[504] = {
        **fake.threads[503],
        "id": 504,
        "title": "Revision notes",
        "content": doc("Grace Hopper shared her notes last week."),  # privacy-check: ignore
        "answers": [],
        "comments": [],
    }
    assert run_sync(config, TOKEN, ed_transport=fake.transport) == EXIT_OK
    conn = sqlite3.connect(config.db_path)
    [(body,)] = conn.execute(
        "SELECT p.body FROM ed_post p JOIN ed_thread t ON p.thread_id = t.id"
        " WHERE t.ed_id = 504 AND p.kind = 'body'"
    ).fetchall()
    conn.close()
    assert "Grace" not in body  # privacy-check: ignore


def test_sync_imports_transcripts_from_the_inbox(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = Config(data_dir=tmp_path / "data", courses=(Course("DEMO1000", "T1"),))
    write_course(tmp_path / "demo")
    inbox = config.inbox_dir / "DEMO1000"
    inbox.mkdir(parents=True)
    for name in ("w1l1.json", "w1l2.vtt"):
        (inbox / name).write_bytes((tmp_path / "demo" / "transcripts" / name).read_bytes())
    (inbox / "notes.txt").write_text("x")

    # No Ed course configured, so no token is needed.
    assert run_sync(config, {}) == EXIT_OK
    out, err = capsys.readouterr()
    assert "Transcripts DEMO1000 (folder_import): 2 new, 0 already imported" in out
    assert "skipped DEMO1000/notes.txt" in err
    assert run_sync(config, {}) == EXIT_OK
    assert "0 new, 2 already imported" in capsys.readouterr().out


# ------------------------------------------------------------------ segment


@pytest.fixture
def demo_config(tmp_path: Path) -> Config:
    """DEMO1000 with both lectures, their slides and the course documents imported."""
    config = Config(data_dir=tmp_path / "data", courses=(Course("DEMO1000", "T1"),))
    demo = tmp_path / "demo"
    write_course(demo)
    inbox = config.inbox_dir / "DEMO1000"
    copies = {
        "w1l1.json": "transcripts/w1l1.json",
        "w1l2.json": "transcripts/w1l2.json",
        "slides/w1l1.md": "slides/w1l1.md",
        "slides/w1l2.md": "slides/w1l2.md",
        "docs/outline/outline.md": "outline.md",
        "docs/past_exams/past_exam.md": "past_exam.md",
        "docs/practice/lab1.md": "lab1.md",
        "docs/practice/lab2.md": "lab2.md",
    }
    for dest, src in copies.items():
        (inbox / dest).parent.mkdir(parents=True, exist_ok=True)
        (inbox / dest).write_bytes((demo / src).read_bytes())
    assert run_sync(config, {}) == EXIT_OK
    return config


def test_sync_says_when_there_is_no_inbox(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    shutil.rmtree(demo_config.inbox_dir)
    assert run_sync(demo_config, {}) == EXIT_OK
    assert f"no inbox at {demo_config.inbox_dir}" in capsys.readouterr().err


def test_sync_reports_an_inbox_folder_no_course_owns(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    (demo_config.inbox_dir / "DEMO9999").mkdir()
    (demo_config.inbox_dir / ".hidden").mkdir()
    (demo_config.inbox_dir / "notes.txt").write_text("not a course")
    assert run_sync(demo_config, {}) == EXIT_OK
    err = capsys.readouterr().err
    assert err.count("skipped") == 1
    assert "skipped DEMO9999/: no course with this code in the config" in err
    assert "rename the folder to a course code, or add the course to [[courses]]" in err


def test_an_inbox_folder_may_differ_from_its_code_in_case(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    lower = replace(demo_config, courses=(Course("demo1000", "T1"),))  # macOS: the same folder
    assert run_sync(lower, {}) == EXIT_OK
    assert "skipped" not in capsys.readouterr().err


def test_sync_imports_materials(demo_config: Config, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_sync(demo_config, {}) == EXIT_OK
    assert "Materials DEMO1000: 0 new, 6 already imported" in capsys.readouterr().out


def test_segment_end_to_end(demo_config: Config, capsys: pytest.CaptureFixture[str]) -> None:
    capsys.readouterr()
    fake = FakeAnthropic([Reply(json.dumps(reference(k).model_dump())) for k in ("w1l1", "w1l2")])
    assert run_segment(demo_config, {}, mode="auto", anthropic_client=fake.client()) == EXIT_OK
    out = capsys.readouterr().out
    assert "DEMO1000 w1l1: 9 sections (6 content, 2 logistics, 1 chatter, 0 graded)" in out
    assert "DEMO1000 w1l2: 9 sections (5 content, 1 logistics, 2 chatter, 1 graded)" in out
    assert "LLM: 2 live calls" in out

    # Nothing new: no requests, not even replays.
    assert run_segment(demo_config, {}, mode="replay") == EXIT_OK
    assert capsys.readouterr().out == ""
    assert len(fake.requests) == 2
    assert runs(demo_config)[1:] == [("succeeded", None), ("succeeded", None)]


def test_one_failing_lecture_does_not_stop_the_others(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_segment(demo_config, {}, mode="replay") == EXIT_FAILED
    err = capsys.readouterr().err
    assert "DEMO1000 w1l1: no cassette" in err
    assert "DEMO1000 w1l2: no cassette" in err
    assert runs(demo_config)[-1] == ("failed", "failed: DEMO1000 w1l1, DEMO1000 w1l2")


def test_segment_without_an_api_key(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_segment(demo_config, {}, mode="auto") == EXIT_FAILED
    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().err


def test_segment_with_an_unknown_model(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run_segment(demo_config, {}, mode="replay", model="gpt-5") == EXIT_CONFIG
    assert "unknown model 'gpt-5'" in capsys.readouterr().err


def test_the_config_names_the_model_and_the_command_line_wins(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    """ADR 0025: --model, else [llm] models.<step>, else Claude's default."""
    config = replace(demo_config, llm=LlmSettings(models={"segment": "gpt-5"}))
    assert run_segment(config, {}, mode="replay") == EXIT_CONFIG
    assert "unknown model 'gpt-5'" in capsys.readouterr().err

    fake = FakeAnthropic([Reply(json.dumps(reference(k).model_dump())) for k in ("w1l1", "w1l2")])
    code = run_segment(
        config, {}, mode="auto", model="claude-haiku-5-5", anthropic_client=fake.client()
    )
    assert code == EXIT_OK
    assert [fake.body(i)["model"] for i in (0, 1)] == ["claude-haiku-5-5"] * 2
    conn = sqlite3.connect(config.db_path)
    providers = conn.execute("SELECT DISTINCT provider FROM llm_call").fetchall()
    conn.close()
    assert providers == [("anthropic",)]


def test_another_provider_needs_a_model_and_its_prices(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    config = replace(demo_config, llm=parse_llm({"provider": "deepseek"}))
    assert run_segment(config, {}, mode="replay") == EXIT_CONFIG
    err = capsys.readouterr().err
    assert "provider 'deepseek' has no tested default model" in err
    assert "set [llm] models.segment in the config, or pass --model" in err

    assert run_map(config, {}, mode="replay", model="deepseek-v4-pro") == EXIT_CONFIG
    assert "no prices for 'deepseek-v4-pro' on 'deepseek'" in capsys.readouterr().err
    assert run_notes(demo_config, {}, mode="replay", provider="kimi", model="m") == EXIT_CONFIG
    assert "no prices for 'm' on 'kimi'" in capsys.readouterr().err
    assert runs(demo_config) == [("succeeded", None)]  # only the fixture's sync: no LLM run


def test_a_step_on_another_provider(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    """ADR 0025: the step runs as on Claude; the provider is recorded, the run says it is
    experimental, and the cassettes are kept apart."""
    llm = parse_llm(
        {
            "provider": "deepseek",
            "models": {"segment": "deepseek-v4-pro"},
            "prices": {"input": 0.5, "output": 2.0},
        }
    )
    config = replace(demo_config, llm=llm)
    fake = FakeOpenAI([Completion(json.dumps(reference(k).model_dump())) for k in ("w1l1", "w1l2")])
    env = {"DEEPSEEK_API_KEY": "fake"}
    assert run_segment(config, env, mode="auto", openai_client=fake.client()) == EXIT_OK
    out, err = capsys.readouterr()
    assert "Experimental: deepseek-v4-pro on deepseek has not passed the DEMO evaluation" in err
    assert "LLM: 2 live calls" in out
    assert [fake.body(i)["model"] for i in (0, 1)] == ["deepseek-v4-pro"] * 2
    assert fake.body()["response_format"] == {"type": "json_object"}
    conn = sqlite3.connect(config.db_path)
    rows = conn.execute("SELECT provider, cost_usd FROM llm_call").fetchall()
    conn.close()
    assert [p for p, _ in rows] == ["deepseek"] * 2 and all(c > 0 for _, c in rows)
    assert len(list((config.cassette_dir / "deepseek").glob("*.json"))) == 2


def test_a_spent_free_tier_fails_the_run_and_saves_nothing(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    """A free tier that runs out mid-run (429 on every call) leaves no half map: each lecture
    says which provider refused it and what to do, and the run is recorded as failed."""
    llm = parse_llm(
        {
            "provider": "deepseek",
            "models": {"segment": "deepseek-v4-pro", "map": "deepseek-v4-pro"},
            "prices": {"input": 0.5, "output": 2.0},
        }
    )
    config = replace(demo_config, llm=llm)
    env = {"DEEPSEEK_API_KEY": "fake"}
    fake = FakeOpenAI([Completion(json.dumps(reference(k).model_dump())) for k in ("w1l1", "w1l2")])
    assert run_segment(config, env, mode="auto", openai_client=fake.client()) == EXIT_OK
    capsys.readouterr()

    limited = FakeOpenAI([Completion("Rate limit reached", status=429)] * 2)
    assert run_map(config, env, mode="auto", openai_client=limited.client()) == EXIT_FAILED
    err = capsys.readouterr().err
    for lecture in ("w1l1", "w1l2"):
        assert f"DEMO1000 {lecture}: map: deepseek (https://api.deepseek.com) API error 429" in err
    assert err.count("wait a minute and run again") == 2
    assert runs(config)[-1] == ("failed", "failed: DEMO1000 w1l1, DEMO1000 w1l2")
    conn = sqlite3.connect(config.db_path)
    maps = conn.execute("SELECT count(*) FROM lecture_map").fetchone()[0]
    billed = conn.execute("SELECT count(*) FROM llm_call WHERE purpose = 'map'").fetchone()[0]
    conn.close()
    assert (maps, billed) == (0, 0)


def test_provider_on_the_command_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config_file = tmp_path / "config.toml"
    config_file.write_text('data_dir = "data"\n', encoding="utf-8")
    argv = ["--config", str(config_file), "--env", str(tmp_path / ".env")]
    assert main([*argv, "segment", "--provider", "kimi"]) == EXIT_CONFIG
    assert "provider 'kimi' has no tested default model" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main([*argv, "segment", "--provider", "claude"])
    assert "invalid choice: 'claude'" in capsys.readouterr().err


def test_a_rejected_key_stops_the_run(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeAnthropic(
        [Reply("invalid x-api-key", status=401, error_type="authentication_error")]
    )
    code = run_segment(demo_config, {}, mode="auto", anthropic_client=fake.client())
    assert code == EXIT_LOGIN_EXPIRED
    assert "put a new key in .env" in capsys.readouterr().err
    assert len(fake.requests) == 1  # the second lecture was not tried
    assert runs(demo_config)[-1][0] == "login_expired"


# ------------------------------------------------------------------ map


def segmented(config: Config) -> None:
    fake = FakeAnthropic([Reply(json.dumps(reference(k).model_dump())) for k in ("w1l1", "w1l2")])
    assert run_segment(config, {}, mode="auto", anthropic_client=fake.client()) == EXIT_OK


def test_map_end_to_end(demo_config: Config, capsys: pytest.CaptureFixture[str]) -> None:
    # Nothing to map before segmentation.
    assert run_map(demo_config, {}, mode="replay") == EXIT_OK
    segmented(demo_config)
    capsys.readouterr()

    replies = [
        Reply(json.dumps(reference_map(k, full_input(k)).model_dump())) for k in ("w1l1", "w1l2")
    ]
    fake = FakeAnthropic(replies)
    assert run_map(demo_config, {}, mode="auto", anthropic_client=fake.client()) == EXIT_OK
    out = capsys.readouterr().out
    assert (
        "DEMO1000 w1l1: 9 rows (4 red, 2 yellow, 3 white), 3 key points, "
        "0 with unverified references" in out
    )
    assert (
        "DEMO1000 w1l2: 9 rows (6 red, 1 yellow, 2 white), 4 key points, "
        "0 with unverified references" in out
    )
    assert "LLM: 2 live calls" in out

    prompt = fake.body(0)["messages"][0]["content"]
    for part in ('<slides name="w1l1"', '<document kind="practice" name="lab1"', "<transcript>"):
        assert part in prompt
    assert "w1l2" not in prompt.split("<transcript>")[0]  # the other lecture's slides stay out
    assert "bike hire" in fake.body(1)["messages"][0]["content"]  # graded lines too (ADR 0030)
    assert "effort" not in fake.body(0)["output_config"]  # the model's default

    # Already mapped: nothing to do.
    assert run_map(demo_config, {}, mode="replay") == EXIT_OK
    assert capsys.readouterr().out == ""
    assert len(fake.requests) == 2


def test_effort_reaches_the_request(demo_config: Config) -> None:
    segmented(demo_config)
    replies = [
        Reply(json.dumps(reference_map(k, full_input(k)).model_dump())) for k in ("w1l1", "w1l2")
    ]
    fake = FakeAnthropic(replies)
    code = run_map(demo_config, {}, mode="auto", effort="medium", anthropic_client=fake.client())
    assert code == EXIT_OK
    assert [fake.body(i)["output_config"]["effort"] for i in (0, 1)] == ["medium", "medium"]

    replies = [
        Reply(json.dumps(reference_notes(k, full_input(k)).model_dump())) for k in ("w1l1", "w1l2")
    ]
    fake = FakeAnthropic(replies)
    code = run_notes(demo_config, {}, mode="auto", effort="low", anthropic_client=fake.client())
    assert code == EXIT_OK
    assert fake.body(0)["output_config"]["effort"] == "low"


# ------------------------------------------------------------------ notes and index


def mapped(config: Config, red: tuple[int, ...] = ()) -> None:
    """Map both lectures as the answer key does; the ``red`` § of w1l1 red on the map."""
    segmented(config)
    outs = [reference_map(k, full_input(k)) for k in ("w1l1", "w1l2")]
    for n in red:
        outs[0] = edit_map(outs[0], n, level="red")
    replies = [Reply(json.dumps(o.model_dump())) for o in outs]
    assert run_map(config, {}, mode="auto", anthropic_client=FakeAnthropic(replies).client()) == 0


def test_notes_say_in_the_terminal_when_a_point_was_given_twice(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    """Shown once, with no ⚠️: the point is fine, the reply was not. That is for the user."""
    mapped(demo_config)
    capsys.readouterr()
    outs = [reference_notes(k, full_input(k)) for k in ("w1l1", "w1l2")]
    repeated = outs[0].model_copy(update={"topics": [*outs[0].topics, outs[0].topics[0]]})
    replies = [Reply(json.dumps(o.model_dump())) for o in (repeated, outs[1])]
    fake = FakeAnthropic(replies)
    assert run_notes(demo_config, {}, mode="auto", anthropic_client=fake.client()) == EXIT_OK
    out = capsys.readouterr().out
    assert (
        "DEMO1000 w1l1: 6 points in 6 topics, 2 logistics, every content § covered, "
        "0 with unverified references, 1 knowledge point given more than once, shown once" in out
    )
    assert "given more than once" not in out.split("DEMO1000 w1l2")[1]


def test_notes_that_leave_sections_out_say_so_at_the_end_of_the_file(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    """Not a failure (a new reply costs money): the lecture keeps its notes, and the file says
    which sections have none, so the reader is not left to find out."""
    mapped(demo_config)
    outs = [reference_notes(k, full_input(k)) for k in ("w1l1", "w1l2")]
    short = outs[0].model_copy(update={"topics": outs[0].topics[:1]})  # only §4
    replies = [Reply(json.dumps(o.model_dump())) for o in (short, outs[1])]
    fake = FakeAnthropic(replies)
    assert run_notes(demo_config, {}, mode="auto", anthropic_client=fake.client()) == EXIT_OK
    assert "no point for content §5, §6, §7, §8, §9 (red: §6, §7, §9)" in capsys.readouterr().out
    assert run_render(demo_config) == EXIT_OK
    out_dir = demo_config.output_dir / "DEMO1000"
    line = "No notes for these sections: §5\u2013§9 (🔴 §6\u2013§7, §9)."
    assert line in (out_dir / "w1l1-notes.md").read_text()
    assert "No notes for" not in (out_dir / "w1l2-notes.md").read_text()


@pytest.mark.parametrize(
    ("red", "said"),
    [
        # §3 is logistics, and the notes have a logistics line from it
        ((3,), "2 logistics, every content § covered, 0 with"),
        # §1 is chatter: nothing in the notes comes from it
        ((1, 3), "2 logistics, every content § covered, no notes for red §1, 0 with"),
    ],
)
def test_notes_say_which_red_sections_have_no_notes(
    demo_config: Config, capsys: pytest.CaptureFixture[str], red: tuple[int, ...], said: str
) -> None:
    """Not only red content §: the summary says what the layer-1 check counts."""
    mapped(demo_config, red)
    capsys.readouterr()
    replies = [
        Reply(json.dumps(reference_notes(k, full_input(k)).model_dump())) for k in ("w1l1", "w1l2")
    ]
    fake = FakeAnthropic(replies)
    assert run_notes(demo_config, {}, mode="auto", anthropic_client=fake.client()) == EXIT_OK
    assert f"DEMO1000 w1l1: 6 points in 6 topics, {said}" in capsys.readouterr().out


def test_notes_end_to_end(demo_config: Config, capsys: pytest.CaptureFixture[str]) -> None:
    mapped(demo_config)
    capsys.readouterr()
    replies = [
        Reply(json.dumps(reference_notes(k, full_input(k)).model_dump())) for k in ("w1l1", "w1l2")
    ]
    fake = FakeAnthropic(replies)
    assert run_notes(demo_config, {}, mode="auto", anthropic_client=fake.client()) == EXIT_OK
    out = capsys.readouterr().out
    assert (
        "DEMO1000 w1l1: 6 points in 6 topics, 2 logistics, every content § covered, "
        "0 with unverified references" in out
    )
    assert (
        "DEMO1000 w1l2: 6 points in 6 topics, 1 logistics, every content § covered, "
        "0 with unverified references" in out
    )
    prompt = fake.body(0)["messages"][0]["content"]
    assert "<map>" in prompt and "<course_documents>" in prompt
    assert run_notes(demo_config, {}, mode="replay") == EXIT_OK  # nothing left to do
    assert len(fake.requests) == 2

    conn = connect(demo_config.db_path)
    index = knowledge_index(conn, 1)
    conn.close()
    assert len(index) == 12
    csv = next(e for e in index if e.title == "Reading a CSV file")
    assert (csv.week, csv.seq, csv.first_section, csv.level) == (1, 1, 4, "red")
    assert (csv.slides, csv.pages, csv.related, csv.verified) == ("w1l1", (2,), ("lab1",), True)
    excel = next(e for e in index if e.title == "Question: Excel files")
    assert excel.level == "white"  # from the map, not from the notes

    # ADR 0030 decision 10: a point whose § range takes in a graded § is marked as graded.
    assert [e.title for e in index if e.graded] == ["Assignment 1"]  # the note on §6
    conn = connect(demo_config.db_path)
    tid, graded = conn.execute(
        "SELECT transcript_id, n FROM section WHERE kind = 'graded'"
    ).fetchone()
    title = conn.execute(
        "SELECT title FROM knowledge_point WHERE transcript_id = ? AND first_section < ? "
        "ORDER BY idx LIMIT 1",
        (tid, graded),
    ).fetchone()[0]
    with transaction(conn):
        conn.execute(
            "UPDATE knowledge_point SET last_section = ? WHERE transcript_id = ? AND title = ?",
            (graded, tid, title),
        )
    index = knowledge_index(conn, 1)
    conn.close()
    assert sorted(e.title for e in index if e.graded) == sorted(["Assignment 1", title])


def test_render_end_to_end(demo_config: Config, capsys: pytest.CaptureFixture[str]) -> None:
    mapped(demo_config)
    replies = [
        Reply(json.dumps(reference_notes(k, full_input(k)).model_dump())) for k in ("w1l1", "w1l2")
    ]
    assert (
        run_notes(demo_config, {}, mode="auto", anthropic_client=FakeAnthropic(replies).client())
        == 0
    )
    capsys.readouterr()

    assert run_render(demo_config) == EXIT_OK
    assert "Rendered DEMO1000 to " in capsys.readouterr().out
    out_dir = demo_config.output_dir / "DEMO1000"
    assert sorted(p.name for p in out_dir.iterdir()) == [
        "index.md",
        "w1l1-map.md",
        "w1l1-notes.md",
        "w1l2-map.md",
        "w1l2-notes.md",
    ]
    assert run_render(demo_config) == EXIT_OK
    assert ": 5 unchanged" in capsys.readouterr().out

    edited = out_dir / "w1l1-map.md"
    edited.write_text(edited.read_text().replace("🔴", "🟡", 1))  # a reader's correction
    assert run_render(demo_config) == EXIT_OK
    out, err = capsys.readouterr()
    assert ": 4 unchanged, 1 kept: edited by you" in out
    assert "kept: edited by you DEMO1000/w1l1-map.md" in err


def test_render_with_html(demo_config: Config, capsys: pytest.CaptureFixture[str]) -> None:
    config = replace(demo_config, html=True)
    mapped(config)
    capsys.readouterr()
    assert run_render(config) == EXIT_OK  # no notes yet: map pages only, no index
    assert "; 2 HTML pages in html/" in capsys.readouterr().out
    html_dir = config.output_dir / "DEMO1000" / "html"
    assert sorted(p.name for p in html_dir.iterdir()) == ["w1l1.html", "w1l2.html"]
    assert '<section id="notes">' not in (html_dir / "w1l1.html").read_text()

    replies = [
        Reply(json.dumps(reference_notes(k, full_input(k)).model_dump())) for k in ("w1l1", "w1l2")
    ]
    assert run_notes(config, {}, mode="auto", anthropic_client=FakeAnthropic(replies).client()) == 0
    assert run_render(config) == EXIT_OK
    assert "; 3 HTML pages in html/" in capsys.readouterr().out
    assert sorted(p.name for p in html_dir.iterdir()) == ["index.html", "w1l1.html", "w1l2.html"]
    page = (html_dir / "w1l1.html").read_text()
    assert '<section id="notes">' in page and 'href="index.html"' in page


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (402, {"error": {"message": "Insufficient Balance"}}),  # DeepSeek, OpenRouter
        (429, {"error": {"code": "1113", "message": "余额不足或无可用资源包,请充值。"}}),  # GLM
        (403, {"error": {"code": "Arrearage", "message": "Access denied."}}),  # Alibaba
    ],
    ids=["402", "glm-1113", "qwen-arrearage"],
)
def test_out_of_credit_stops_the_step_after_one_request(
    demo_config: Config, capsys: pytest.CaptureFixture[str], status: int, body: dict[str, object]
) -> None:
    """An empty balance does not come back in seconds: asking again for every lecture only
    repeats the same error. A plain 429 still does."""
    llm = parse_llm(
        {
            "provider": "deepseek",
            "models": {"segment": "deepseek-v4-pro"},
            "prices": {"input": 0.5, "output": 2.0},
        }
    )
    config = replace(demo_config, llm=llm)
    broke = FakeOpenAI([Completion(None, status=status, error_body=body)] * 2)
    code = run_segment(
        config, {"DEEPSEEK_API_KEY": "fake"}, mode="auto", openai_client=broke.client()
    )
    assert code == EXIT_OUT_OF_CREDIT
    assert len(broke.requests) == 1  # w1l2 is not asked
    err = capsys.readouterr().err
    assert "Stopped:" in err and "out of credit" in err
    assert runs(config)[-1][0] == "failed"


def test_claude_out_of_credit_stops_the_step_after_one_request(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeAnthropic(
        [
            Reply(
                "Your credit balance is too low to access the Anthropic API.",
                status=400,
                error_type="invalid_request_error",
            )
        ]
        * 2
    )
    assert (
        run_segment(
            demo_config, {"ANTHROPIC_API_KEY": "fake"}, mode="auto", anthropic_client=fake.client()
        )
        == EXIT_OUT_OF_CREDIT
    )
    assert len(fake.requests) == 1
    assert "out of credit" in capsys.readouterr().err


def test_render_says_which_lectures_are_not_in_the_index_yet(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The index says nothing about a lecture it leaves out: render does."""
    config = Config(
        data_dir=tmp_path / "data",
        courses=(Course("DEMO1000", "T1"),),
        output=tmp_path / "out",
        cassettes=cassette_dir(),
    )
    write_inbox(config.inbox_dir / "DEMO1000")
    assert run_sync(config, {}) == EXIT_OK
    assert run_segment(config, {}, mode="replay") == EXIT_OK
    capsys.readouterr()
    assert run_render(config) == EXIT_OK
    said = (
        "DEMO1000: not in the index yet: w1l1 (no map), w1l2 (no map). See `course-triage status`."
    )
    assert said in capsys.readouterr().out
    assert run_map(config, {}, mode="replay") == EXIT_OK
    capsys.readouterr()
    assert run_render(config) == EXIT_OK
    out = capsys.readouterr().out
    assert "DEMO1000: not in the index yet: w1l1 (no notes), w1l2 (no notes)." in out
    assert run_notes(config, {}, mode="replay") == EXIT_OK
    capsys.readouterr()
    assert run_render(config) == EXIT_OK
    assert "not in the index yet" not in capsys.readouterr().out


def import_again(config: Config, week: int, seq: int, content_hash: str) -> None:
    """A newer transcript of lecture w<week>l<seq>, as a corrected re-export would add."""
    with closing(connect(config.db_path)) as conn, transaction(conn):
        (lecture_id,) = conn.execute(
            "SELECT id FROM lecture WHERE week = ? AND seq = ?", (week, seq)
        ).fetchone()
        add_transcript(
            conn, lecture_id, "folder_import", "json", content_hash, [Segment(0, 9, "x")]
        )


def test_render_says_which_files_are_left_from_earlier_captions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Captions imported again: every step works on the newest ones, so the files made from
    the earlier ones are neither updated nor listed. Render says so and leaves them alone."""
    config = Config(
        data_dir=tmp_path / "data",
        courses=(Course("DEMO1000", "T1"),),
        output=tmp_path / "out",
        cassettes=cassette_dir(),
        html=True,
    )
    write_inbox(config.inbox_dir / "DEMO1000")
    assert run_sync(config, {}) == EXIT_OK
    for step in (run_segment, run_map, run_notes):
        assert step(config, {}, mode="replay") == EXIT_OK
    assert run_render(config) == EXIT_OK
    assert "earlier captions" not in capsys.readouterr().out
    folder = config.output_dir / "DEMO1000"
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}

    import_again(config, 1, 2, "b" * 64)
    assert run_render(config) == EXIT_OK
    out = capsys.readouterr().out
    said = (
        "DEMO1000: these files are from earlier captions and were left as they were:"
        " w1l2-map.md, w1l2-notes.md, html/w1l2.html."
    )
    assert said in out
    assert "w1l1" not in out
    for path, old in before.items():
        if "w1l2" in path.name:
            assert path.read_bytes() == old

    # Every lecture imported again: no index is made, so the old one is left as well.
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    import_again(config, 1, 1, "c" * 64)
    assert run_render(config) == EXIT_OK
    out = capsys.readouterr().out
    said = (
        "DEMO1000: these files are from earlier captions and were left as they were:"
        " w1l1-map.md, w1l1-notes.md, html/w1l1.html, w1l2-map.md, w1l2-notes.md,"
        " html/w1l2.html, index.md, html/index.html."
    )
    assert said in out
    assert {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()} == before


def test_render_does_not_name_a_file_the_reader_wrote(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A folder note of the reader's own, named index.md, was not made from any captions."""
    config = Config(
        data_dir=tmp_path / "data",
        courses=(Course("DEMO1000", "T1"),),
        output=tmp_path / "out",
        cassettes=cassette_dir(),
    )
    write_inbox(config.inbox_dir / "DEMO1000")
    assert run_sync(config, {}) == EXIT_OK
    assert run_segment(config, {}, mode="replay") == EXIT_OK
    own = config.output_dir / "DEMO1000" / "index.md"
    own.parent.mkdir(parents=True)
    own.write_text("# My notes on this course\n", encoding="utf-8")
    capsys.readouterr()
    assert run_render(config) == EXIT_OK  # no notes yet: no index is made
    assert "earlier captions" not in capsys.readouterr().out
    assert own.read_text(encoding="utf-8") == "# My notes on this course\n"


def test_max_effort_is_refused_on_other_providers(
    demo_config: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    """OpenAI-compatible services take reasoning_effort up to "xhigh" (Gemini, OpenRouter):
    "max" would fail on every lecture after the run started."""
    llm = parse_llm({"provider": "deepseek", "prices": {"input": 1.0, "output": 2.0}})
    config = replace(demo_config, llm=llm)
    code = run_map(config, {}, mode="replay", model="deepseek-v4-pro", effort="max")
    assert code == EXIT_CONFIG
    err = capsys.readouterr().err
    assert "effort 'max' is only for Anthropic models" in err
    assert "low, medium, high or xhigh" in err
