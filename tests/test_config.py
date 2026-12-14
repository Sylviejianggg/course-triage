import re
from pathlib import Path
from typing import Any

import pytest

from course_triage.config import (
    _SETTINGS,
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


def test_a_config_path_that_is_a_folder_says_so(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"is a folder: give the config file") as caught:
        load_config(tmp_path)
    assert "copy config.example.toml" not in str(caught.value)


def test_a_toml_syntax_error_names_the_file_line_and_fix(tmp_path: Path) -> None:
    path = tmp_path / "config.local.toml"
    path.write_text('[[courses]]\ncode = "X\nterm = "T1"\n', encoding="utf-8")
    with pytest.raises(ConfigError) as caught:
        load_config(path)
    message = str(caught.value)
    assert str(path) in message
    assert "line 2" in message
    assert "missing quote" in message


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
        # Design §9: a minimum interval between Ed requests. 0 sent them back to back.
        ({"ed": {"min_interval_s": 0}}, r"ed\.min_interval_s must be at least 0\.5 seconds"),
        ({"ed": {"min_interval_s": 0.49}}, r"ed\.min_interval_s must be at least 0\.5 seconds"),
        ({"ed": {"min_interval_s": "1"}}, "min_interval_s"),
        ({"ed": {"min_interval_s": float("nan")}}, "min_interval_s"),
        ({"ed": {"min_interval_s": float("inf")}}, "min_interval_s"),
        ({"ed": {"min_interval_s": -1}}, r"ed\.min_interval_s must be at least 0\.5 seconds"),
        ({"ed": {"min_interval_s": True}}, "min_interval_s"),  # a bool is an int in Python
        ({"html": "yes"}, "html must be true or false"),
        ({"inbox_dir": 1}, "inbox_dir must be a path"),
        ({"language": "fr"}, "language must be one of 'en', 'zh'"),
        ({"links": "wiki"}, "links must be one of 'obsidian', 'github'"),
        ({"monthly_budget_usd": 0}, "monthly_budget_usd must be a positive number"),
        ({"monthly_budget_usd": -5}, "monthly_budget_usd must be a positive number"),
        ({"monthly_budget_usd": "60"}, "monthly_budget_usd must be a positive number"),
        ({"monthly_budget_usd": True}, "monthly_budget_usd must be a positive number"),
        ({"monthly_budget_usd": float("inf")}, "monthly_budget_usd must be a positive number"),
        ({"monthly_budget_usd": float("nan")}, "monthly_budget_usd must be a positive number"),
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


def test_the_monthly_budget_defaults_to_30_and_may_be_changed() -> None:
    assert parse_config({}, Path("/base")).monthly_budget_usd == 30.0
    assert parse_config({"monthly_budget_usd": 60}, Path("/base")).monthly_budget_usd == 60.0
    assert parse_config({"monthly_budget_usd": 12.5}, Path("/base")).monthly_budget_usd == 12.5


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


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        # These used to crash with AttributeError or TypeError tracebacks.
        ({"courses": "ABC1000"}, r"courses must be written as \[\[courses\]\] tables"),
        ({"courses": ["ABC1000"]}, r"courses must be written as \[\[courses\]\] tables"),
        (
            {"courses": [{"code": "X", "term": "T1", "timetable": "Mon 14:00"}]},
            r"courses\[0\]\.timetable must be written as \[\[courses\.timetable\]\] tables",
        ),
        (
            {"courses": [{"code": "X", "term": "T1", "ed": 1000}]},
            r"courses\[0\]\.ed must be a \[courses\.ed\] table",
        ),
        ({"ed": 1}, r"ed must be a \[ed\] table"),
        ({"data_dir": 5}, r'data_dir must be a path in quotes, e\.g\. data_dir = "data"'),
        # A missing key used to read "must be a str", as if it had the wrong type.
        ({"courses": [{"term": "T1"}]}, r"courses\[0\]\.code is missing; it is required"),
        ({"courses": [{"code": 1, "term": "T1"}]}, r"courses\[0\]\.code must be text in quotes"),
        (
            {"courses": [{"code": "X", "term": "T1", "ed": {"course_id": "1"}}]},
            r"courses\[0\]\.ed\.course_id must be a whole number, without quotes",
        ),
    ],
)
def test_a_wrong_shape_says_where_and_how_to_write_it(raw: dict, message: str) -> None:  # type: ignore[type-arg]
    with pytest.raises(ConfigError, match=message):
        parse_config(raw, Path("/base"))


@pytest.mark.parametrize(
    ("codes", "message"),
    [
        (["", "B"], r"courses\[0\]\.code is empty; write the course code"),
        (["A", "  "], r"courses\[1\]\.code is empty"),
        (["A", "B", "A"], r"courses\[2\]\.code 'A' repeats courses\[0\]; give each"),
        (["abc1000", "ABC1000"], r"courses\[1\]\.code 'ABC1000' repeats courses\[0\]"),
    ],
)
def test_empty_or_repeated_course_codes_are_rejected(codes: list[str], message: str) -> None:
    raw = {"courses": [{"code": code, "term": "T1"} for code in codes]}
    with pytest.raises(ConfigError, match=message):
        parse_config(raw, Path("/base"))


@pytest.mark.parametrize("code", ["../x", "a/b", "a\\b", "..", ".hidden", "x/.."])
def test_a_course_code_cannot_name_another_folder(code: str) -> None:
    """The code is a folder name in the inbox and the output: "../x" would write outside them."""
    raw = {"courses": [{"code": code, "term": "T1"}]}
    with pytest.raises(ConfigError, match=r"courses\[0\]\.code .* names a folder"):
        parse_config(raw, Path("/base"))


@pytest.mark.parametrize("code", ["ABC1000", "数据结构", "ABC 1000", "a.b", "C++"])
def test_a_course_code_may_be_any_other_name(code: str) -> None:
    raw = {"courses": [{"code": code, "term": "T1"}]}
    assert parse_config(raw, Path("/base")).courses[0].code == code


@pytest.mark.parametrize(
    "base",
    [
        "http://edstem.org/api",
        "https://ed.invalid/api",
        "https://edstem.org.evil.test/api",
        "https://edstem.org/api/lessons/1",
        "https://edstem.org/api?x=1",
        "https://user@edstem.org/api",
        "https://edstem.org:8443/api",
        "edstem.org/api",
        "",
    ],
)
def test_the_ed_api_base_must_be_ed_itself(base: str) -> None:
    """Only the host is on the allowlist, checked at request time; a longer path would put the
    allowed paths under another endpoint. Say it when the config is read."""
    with pytest.raises(ConfigError, match=re.escape("ed.api_base must be https://edstem.org/api")):
        parse_config({"ed": {"api_base": base}}, Path("/base"))


def test_a_regional_ed_address_is_said_to_be_off_the_allowlist() -> None:
    """Ed's other regions answer at their own hosts (eu.edstem.org/api, us.edstem.org/api),
    which were never on the allowlist: say so, rather than only "must be"."""
    with pytest.raises(ConfigError, match=re.escape("eu.edstem.org is not on the allowlist")):
        parse_config({"ed": {"api_base": "https://eu.edstem.org/api"}}, Path("/base"))


@pytest.mark.parametrize("base", ["https://edstem.org/api", "https://edstem.org/api/"])
def test_the_ed_api_base_may_end_with_a_slash(base: str) -> None:
    assert parse_config({"ed": {"api_base": base}}, Path("/base")).ed_api_base == base


def test_different_course_codes_are_fine() -> None:
    raw = {"courses": [{"code": code, "term": "T1"} for code in ("A", "B")]}
    assert [c.code for c in parse_config(raw, Path("/base")).courses] == ["A", "B"]


def test_a_config_error_names_the_file(tmp_path: Path) -> None:
    path = tmp_path / "config.local.toml"
    path.write_text('html = "yes"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match=rf"^{path}: html must be true or false$"):
        load_config(path)


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (
            {"output-dir": "x"},
            "output-dir (did you mean output_dir?) is not a setting; fix the spelling or remove it",
        ),
        ({"ed": {"api_bse": "x"}}, "ed.api_bse (did you mean api_base?) is not a setting"),
        (
            {"courses": [{"code": "X", "term": "T1", "ed": {"course_id": 1, "id": 2}}]},
            "courses[0].ed.id is not a setting",
        ),
    ],
)
def test_a_misspelled_key_is_an_error_that_names_it(raw: dict[str, object], message: str) -> None:
    # Ignored silently before, so the setting the user meant kept its default.
    with pytest.raises(ConfigError, match=re.escape(message)):
        parse_config(raw, Path("/base"))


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


def test_a_shell_style_export_line_is_read_too(tmp_path: Path) -> None:
    """``export NAME=value`` is how a shell file sets a variable; people copy it into .env."""
    env_file = tmp_path / ".env"
    env_file.write_text("export ED_API_TOKEN=from-file\nexport  OTHER = x\n", encoding="utf-8")
    assert load_env(env_file, environ={}) == {"ED_API_TOKEN": "from-file", "OTHER": "x"}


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
    assert parse_llm({"provider": "llamacpp"}).prices == Prices(0.0, 0.0, 0.0)
    assert parse_llm({"provider": "deepseek"}).prices is None
    priced = parse_llm({"provider": "ollama", "prices": {"input": 0.1, "output": 0.2}})
    assert priced.prices == Prices(0.1, 0.1, 0.2)


class Reads(dict[str, Any]):
    """A table that records every key the code looks up in it."""

    def __init__(self, seen: set[str], kind: str, items: dict[str, Any]) -> None:
        super().__init__(items)
        self.seen, self.kind = seen, kind

    def _saw(self, key: object) -> None:
        self.seen.add(f"{self.kind}:{key}")

    def get(self, key: str, default: Any = None) -> Any:
        self._saw(key)
        return super().get(key, default)

    def __getitem__(self, key: str) -> Any:
        self._saw(key)
        return super().__getitem__(key)

    def __contains__(self, key: object) -> bool:
        self._saw(key)
        return super().__contains__(key)


def test_every_key_parse_config_reads_is_a_known_setting(tmp_path: Path) -> None:
    """_SETTINGS is a second list of the keys parse_config reads; a key added to one and not
    the other would be refused in every command as misspelled (or let a misspelling through)."""
    seen: set[str] = set()
    slot = Reads(seen, "courses.timetable", {"day": "Mon", "start": "09:00", "end": "11:00"})
    course = Reads(
        seen,
        "courses",
        {
            "code": "X",
            "term": "T1",
            "title": "t",
            "ed": Reads(seen, "courses.ed", {"course_id": 1}),
            "timetable": [slot],
        },
    )
    raw = Reads(
        seen,
        "",
        {
            "data_dir": "data",
            "output_dir": "out",
            "inbox_dir": "in",
            "html": True,
            "language": "en",
            "links": "github",
            "monthly_budget_usd": 60,
            "ed": Reads(seen, "ed", {"api_base": "https://edstem.org/api/", "min_interval_s": 1}),
            "courses": [course],
        },
    )
    parse_config(raw, tmp_path)
    known = {f"{kind}:{key}" for kind, keys in _SETTINGS.items() for key in keys}
    assert seen - known == set()  # read, but would be refused as misspelled
    assert known - seen - {":llm"} == set()  # accepted, but never read ([llm] has its own list)


@pytest.mark.parametrize("seconds", [0.5, 1, 2.5])
def test_an_ed_interval_at_or_above_the_floor_is_accepted(tmp_path: Path, seconds: float) -> None:
    config = parse_config({"ed": {"min_interval_s": seconds}}, tmp_path)
    assert config.ed_min_interval_s == seconds
