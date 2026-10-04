from pathlib import Path

import pytest

from course_triage.config import (
    ConfigError,
    load_config,
    load_env,
    parse_config,
    require_secret,
)

EXAMPLE = Path(__file__).parent.parent / "config.example.toml"


def test_example_config_parses() -> None:
    config = load_config(EXAMPLE)
    assert [c.code for c in config.courses] == ["DEMO1000"]
    course = config.courses[0]
    assert course.ed is not None
    assert course.ed.course_id == 1000
    assert config.data_dir == EXAMPLE.parent / "data"
    assert config.db_path.name == "triage.db"


def test_missing_config_explains_what_to_do(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"copy config\.example\.toml"):
        load_config(tmp_path / "config.local.toml")


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({"courses": [{"term": "T1"}]}, r"courses\[0\]\.code"),
        ({"courses": [{"code": "X", "term": "T1", "ed": {"course_id": "1"}}]}, "course_id"),
        ({"courses": [{"code": "X", "term": "T1", "ed": {"course_id": True}}]}, "course_id"),
        ({"ed": {"min_interval_s": -1}}, "min_interval_s"),
    ],
)
def test_invalid_config_is_rejected(raw: dict, message: str) -> None:  # type: ignore[type-arg]
    with pytest.raises(ConfigError, match=message):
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


def test_require_secret() -> None:
    assert require_secret({"ED_API_TOKEN": "t"}, "ED_API_TOKEN") == "t"
    with pytest.raises(ConfigError, match=r"ED_API_TOKEN is not set"):
        require_secret({"ED_API_TOKEN": ""}, "ED_API_TOKEN")
