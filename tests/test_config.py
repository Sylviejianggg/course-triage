from pathlib import Path

import pytest

from course_triage.config import (
    ConfigError,
    LectureTime,
    LlmSettings,
    load_config,
    load_env,
    parse_config,
    parse_llm,
    require_secret,
    with_provider,
)
from course_triage.llm.providers import Prices

EXAMPLE = Path(__file__).parent.parent / "config.example.toml"


def test_example_config_parses() -> None:
    config = load_config(EXAMPLE)
    assert [c.code for c in config.courses] == ["DEMO1000"]
    course = config.courses[0]
    assert course.ed is not None
    assert course.ed.course_id == 1000
    assert config.data_dir == EXAMPLE.parent / "data"
    assert config.db_path.name == "triage.db"
    assert course.timetable == (LectureTime(0, 600, 720), LectureTime(2, 840, 960))
    assert str(course.timetable[1]) == "Wed 14:00\u201316:00"
    assert config.language == "en"
    assert config.links == "obsidian"
    assert config.llm == LlmSettings()  # the [llm] example is commented out


@pytest.mark.parametrize("language", ["en", "zh"])
def test_both_output_languages_are_accepted(language: str) -> None:
    assert parse_config({"language": language}, Path("/base")).language == language


@pytest.mark.parametrize("links", ["obsidian", "github"])
def test_both_link_styles_are_accepted(links: str) -> None:
    assert parse_config({"links": links}, Path("/base")).links == links


def test_missing_config_explains_what_to_do(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"copy config\.example\.toml"):
        load_config(tmp_path / "config.local.toml")


def timetable(changes: dict[str, str]) -> dict:  # type: ignore[type-arg]
    lecture = {"day": "Wed", "start": "14:00", "end": "16:00"} | changes
    return {"courses": [{"code": "X", "term": "T1", "timetable": [lecture]}]}


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({"courses": [{"term": "T1"}]}, r"courses\[0\]\.code"),
        ({"courses": [{"code": "X", "term": "T1", "ed": {"course_id": "1"}}]}, "course_id"),
        ({"courses": [{"code": "X", "term": "T1", "ed": {"course_id": True}}]}, "course_id"),
        ({"ed": {"min_interval_s": -1}}, "min_interval_s"),
        ({"html": "yes"}, "html must be true or false"),
        ({"inbox_dir": 1}, "inbox_dir must be a path"),
        ({"language": "fr"}, "language must be one of 'en', 'zh'"),
        ({"links": "wiki"}, "links must be one of 'obsidian', 'github'"),
        (timetable({"day": "Wednesday"}), r"timetable\[0\]\.day must be one of Mon"),
        (timetable({"start": "2pm"}), r"timetable\[0\]\.start must be a 24-hour time"),
        (timetable({"end": "24:00"}), r"\.end must be a 24-hour time"),
        (timetable({"start": "16:00", "end": "14:00"}), "end must be after start"),
        ({"courses": [{"code": "X", "term": "T1", "weeks_off": 6}]}, "weeks_off must list"),
        ({"courses": [{"code": "X", "term": "T1", "weeks_off": [0]}]}, "weeks_off must list"),
        ({"courses": [{"code": "X", "term": "T1", "weeks_off": [6, 6]}]}, "weeks_off must list"),
        ({"courses": [{"code": "X", "term": "T1", "weeks_off": [True]}]}, "weeks_off must list"),
    ],
)
def test_invalid_config_is_rejected(raw: dict, message: str) -> None:  # type: ignore[type-arg]
    with pytest.raises(ConfigError, match=message):
        parse_config(raw, Path("/base"))


TWO_A_WEEK = timetable({})["courses"][0]["timetable"] * 2


@pytest.mark.parametrize(
    ("week", "seq", "number"),
    [
        (1, 1, 1),
        (1, 2, 2),
        (5, 1, 9),
        (5, 2, 10),
        (7, 1, 11),  # week 6 is off: the count runs on across it
        (10, 2, 18),
        (6, 1, None),  # a lecture in a week off: the timetable does not say which it is
        (7, 3, None),  # more lectures in the week than the timetable lists
        (0, 1, None),
    ],
)
def test_lecture_number_counts_from_the_timetable(week: int, seq: int, number: int | None) -> None:
    raw = {"courses": [{"code": "X", "term": "T1", "timetable": TWO_A_WEEK, "weeks_off": [6]}]}
    course = parse_config(raw, Path("/base")).courses[0]
    assert course.weeks_off == (6,)
    assert course.lecture_number(week, seq) == number


def test_no_timetable_gives_no_lecture_number() -> None:
    course = parse_config({"courses": [{"code": "X", "term": "T1"}]}, Path("/base")).courses[0]
    assert course.lecture_number(1, 1) is None


def test_course_without_ed_is_allowed() -> None:
    config = parse_config({"courses": [{"code": "X", "term": "T1"}]}, Path("/base"))
    assert config.courses[0].ed is None


def test_load_env_reads_file_and_environment_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text('# comment\nED_API_TOKEN="from-file"\nOTHER=x\n', encoding="utf-8")
    monkeypatch.delenv("ED_API_TOKEN", raising=False)
    assert load_env(env_file) == {"ED_API_TOKEN": "from-file", "OTHER": "x"}
    monkeypatch.setenv("ED_API_TOKEN", "from-env")
    assert load_env(env_file)["ED_API_TOKEN"] == "from-env"


def test_require_secret() -> None:
    assert require_secret({"ED_API_TOKEN": "t"}, "ED_API_TOKEN") == "t"
    with pytest.raises(ConfigError, match=r"ED_API_TOKEN is not set"):
        require_secret({"ED_API_TOKEN": ""}, "ED_API_TOKEN")


def test_inbox_dir_defaults_to_the_data_dir_and_may_be_elsewhere() -> None:
    base = Path("/base")
    assert parse_config({}, base).inbox_dir == base / "data" / "inbox"
    assert parse_config({"inbox_dir": "drop"}, base).inbox_dir == base / "drop"
    downloads = parse_config({"inbox_dir": "~/Downloads/course-triage"}, base).inbox_dir
    assert downloads == Path.home() / "Downloads" / "course-triage"


# ------------------------------------------------------------------ [llm] (ADR 0025)


def test_no_llm_table_is_claude_as_before() -> None:
    llm = parse_config({}, Path("/base")).llm
    assert llm == LlmSettings()
    assert (llm.provider, llm.key_env, llm.base_url, llm.structured) == (
        "anthropic",
        "ANTHROPIC_API_KEY",
        None,
        None,
    )
    assert llm.models == {}


def test_claude_with_other_models() -> None:
    llm = parse_llm({"models": {"map": "claude-haiku-5-5"}})
    assert llm == LlmSettings(models={"map": "claude-haiku-5-5"})


def test_a_preset_fills_in_its_fields() -> None:
    llm = parse_llm({"provider": "deepseek", "models": {"segment": "deepseek-v4-pro"}})
    assert llm == LlmSettings(
        provider="deepseek",
        models={"segment": "deepseek-v4-pro"},
        base_url="https://api.deepseek.com",
        key_env="DEEPSEEK_API_KEY",
        structured="json_object",
    )


def test_a_model_on_this_machine_needs_no_key() -> None:
    llm = parse_llm({"provider": "ollama", "prices": {"input": 0, "output": 0}})
    assert llm.key_env is None
    assert llm.base_url == "http://localhost:11434/v1"
    assert llm.prices == Prices(0.0, 0.0, 0.0)


def test_any_compatible_api_by_hand() -> None:
    llm = parse_llm(
        {
            "provider": "custom",
            "base_url": "https://llm.example.com/v1/",
            "api_key_env": "EXAMPLE_KEY",
            "structured": "json_schema",
            "prices": {"input": 0.5, "cached_input": 0.05, "output": 2},
        }
    )
    assert llm.base_url == "https://llm.example.com/v1"  # one form, for cassette folders
    assert (llm.key_env, llm.structured) == ("EXAMPLE_KEY", "json_schema")
    assert llm.prices == Prices(0.5, 0.05, 2.0)


def test_custom_reads_llm_api_key_and_asks_only_for_the_schema_in_the_prompt() -> None:
    llm = parse_llm({"provider": "custom", "base_url": "https://llm.example.com/v1"})
    assert (llm.key_env, llm.structured, llm.prices) == ("LLM_API_KEY", "prompt", None)


def test_no_cache_price_counts_cached_tokens_at_the_input_price() -> None:
    llm = parse_llm({"provider": "kimi", "prices": {"input": 1.5, "output": 6}})
    assert llm.prices == Prices(1.5, 1.5, 6.0)


def test_a_preset_can_be_changed() -> None:
    llm = parse_llm({"provider": "qwen-intl", "base_url": "https://ws.example.com/v1"})
    assert (llm.key_env, llm.structured) == ("DASHSCOPE_API_KEY", "json_object")


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("deepseek", "llm must be a table"),
        ({"provder": "deepseek"}, r"llm\.provder is not a setting"),
        ({"provider": "claude"}, "llm.provider must be one of 'anthropic', 'openai'"),
        ({"models": "deepseek-v4-pro"}, "llm.models must be a table"),
        ({"models": {"clean": "m"}}, r"llm\.models\.clean: the steps are segment, map, notes"),
        ({"models": {"map": ""}}, r"llm\.models\.map must be a model id"),
        ({"base_url": "https://x.example.com/v1"}, "only for OpenAI-compatible providers"),
        ({"prices": {"input": 1, "output": 2}}, "only for OpenAI-compatible providers"),
        ({"provider": "qwen"}, "llm.base_url is required for provider 'qwen'"),
        ({"provider": "custom"}, "llm.base_url is required for provider 'custom'"),
        ({"provider": "custom", "base_url": 1}, "llm.base_url must be an address"),
        ({"provider": "custom", "base_url": "http://llm.example.com"}, "must use https"),
        ({"provider": "openai", "api_key_env": "my key"}, "llm.api_key_env must be"),
        ({"provider": "openai", "structured": "strict"}, "llm.structured must be one of"),
        ({"provider": "openai", "prices": 3}, "llm.prices must be a table"),
        ({"provider": "openai", "prices": {"output": 2}}, r"llm\.prices\.input must be"),
        ({"provider": "openai", "prices": {"input": -1, "output": 2}}, "non-negative"),
        ({"provider": "openai", "prices": {"input": True, "output": 2}}, "non-negative"),
        ({"provider": "openai", "prices": {"input": 1, "out": 2}}, r"llm\.prices\.out: use"),
    ],
)
def test_invalid_llm_settings_are_rejected(raw: object, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        parse_config({"llm": raw}, Path("/base"))


def test_provider_on_the_command_line_takes_its_preset_only() -> None:
    configured = parse_llm(
        {"provider": "custom", "base_url": "https://llm.example.com/v1", "models": {"map": "m"}}
    )
    assert with_provider(configured, None) is configured
    assert with_provider(configured, "custom") is configured
    other = with_provider(configured, "deepseek")
    assert other == parse_llm({"provider": "deepseek"})  # the configured models were for custom
    assert with_provider(configured, "anthropic") == LlmSettings()
    with pytest.raises(ConfigError, match=r"llm\.base_url is required for provider 'qwen'"):
        with_provider(configured, "qwen")


def test_an_exported_key_wins_for_every_provider_and_a_configured_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("DEEPSEEK_API_KEY=file\nEXAMPLE_KEY=file\n", encoding="utf-8")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "exported")
    monkeypatch.setenv("EXAMPLE_KEY", "exported")
    env = load_env(env_file)
    assert (env["DEEPSEEK_API_KEY"], env["EXAMPLE_KEY"]) == ("exported", "file")
    assert load_env(env_file, extra=["EXAMPLE_KEY"])["EXAMPLE_KEY"] == "exported"


def test_a_model_on_this_machine_costs_nothing_unless_the_config_says() -> None:
    assert parse_llm({"provider": "ollama"}).prices == Prices(0.0, 0.0, 0.0)
    assert parse_llm({"provider": "lmstudio"}).prices == Prices(0.0, 0.0, 0.0)
    assert parse_llm({"provider": "deepseek"}).prices is None
    priced = parse_llm({"provider": "ollama", "prices": {"input": 0.1, "output": 0.2}})
    assert priced.prices == Prices(0.1, 0.1, 0.2)
