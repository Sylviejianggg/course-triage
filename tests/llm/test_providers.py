"""The provider presets (ADR 0025): each one must be usable as written."""

import re
from pathlib import Path

import pytest

from course_triage.config import SECRET_NAMES, load_env
from course_triage.llm.providers import (
    ANTHROPIC,
    CUSTOM,
    KEY_NAMES,
    PRESETS,
    PROVIDERS,
    STRUCTURED,
    base_url_problem,
)


@pytest.mark.parametrize("name", PRESETS)
def test_every_preset_is_usable(name: str) -> None:
    preset = PRESETS[name]
    if preset.base_url is not None:
        assert base_url_problem(preset.base_url) is None
        assert not preset.base_url.endswith("/")
    if preset.key_env is not None:
        assert re.fullmatch(r"[A-Z_][A-Z0-9_]*", preset.key_env)
    assert preset.structured in STRUCTURED


def test_claude_is_not_a_preset_but_a_provider() -> None:
    assert ANTHROPIC not in PRESETS
    assert PROVIDERS[0] == ANTHROPIC
    assert "ANTHROPIC_API_KEY" not in KEY_NAMES  # the config module adds it


def test_only_models_on_this_machine_go_without_a_key() -> None:
    keyless = {name for name, p in PRESETS.items() if p.key_env is None}
    assert keyless == {"ollama", "lmstudio", "llamacpp"}
    assert all(PRESETS[name].base_url.startswith("http://localhost") for name in keyless)  # type: ignore[union-attr]


@pytest.mark.parametrize(
    "url",
    [
        "https://api.example.com/v1",
        "http://localhost:11434/v1",
        "http://127.0.0.1:1234/v1",
        "http://[::1]:8080/v1",
    ],
)
def test_https_or_this_machine(url: str) -> None:
    assert base_url_problem(url) is None


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("http://api.example.com/v1", "must use https"),
        ("http://192.168.1.5:11434/v1", "must use https"),
        ("ftp://api.example.com", "must use https"),
        ("api.example.com/v1", "not a full address"),
        ("https://", "not a full address"),
    ],
)
def test_other_addresses_are_refused(url: str, message: str) -> None:
    problem = base_url_problem(url)
    assert problem is not None and message in problem


def test_config_example_lists_every_preset() -> None:
    """The comment users read to pick a provider names every preset and nothing else."""
    example = Path(__file__).parents[2] / "config.example.toml"
    text = example.read_text(encoding="utf-8")
    listing = re.search(r"^# Presets: (.*?);", text, re.MULTILINE | re.DOTALL)
    assert listing is not None
    named = re.split(r",\s*(?:#\s*)?", listing.group(1).strip())
    assert named == [name for name in PRESETS if name != CUSTOM]


def test_env_example_lists_every_key_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in SECRET_NAMES:
        monkeypatch.delenv(name, raising=False)  # an exported key would override the file
    example = Path(__file__).parents[2] / ".env.example"
    lines = example.read_text(encoding="utf-8").splitlines()
    for name in KEY_NAMES:
        assert f"# {name}=" in lines, name
    assert all(value == "" for value in load_env(example).values())
