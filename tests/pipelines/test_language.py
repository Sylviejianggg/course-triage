"""The output language in the prompts (ADR 0023): one set of rules, only the language lines change.

English must stay exactly as recorded: the demo replay (tests/test_demo_command.py) fails on any
change to an English request, since cassettes are named by its hash.
"""

import anthropic
import pytest

from course_triage.models import DEFAULT_LANGUAGE, LANGUAGES
from course_triage.pipelines import map as map_
from course_triage.pipelines import notes, segment
from course_triage.pipelines.language import CHINESE, CHINESE_TITLES
from tests.pipelines.test_map import full_input
from tests.pipelines.test_notes import map_rows

MODULES = (segment, map_, notes)


@pytest.mark.parametrize("module", MODULES)
def test_english_is_the_default(module: object) -> None:
    assert module.system_prompt() == module.system_prompt(DEFAULT_LANGUAGE) == module.SYSTEM  # type: ignore[attr-defined]


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("module", MODULES)
def test_every_language_has_a_prompt(module: object, language: str) -> None:
    system = module.system_prompt(language)  # type: ignore[attr-defined]
    assert "{" not in system and "}" not in system  # every placeholder filled


@pytest.mark.parametrize("module", MODULES)
def test_chinese_changes_only_the_language_lines(module: object) -> None:
    en = module.system_prompt("en").splitlines()  # type: ignore[attr-defined]
    zh = module.system_prompt("zh").splitlines()  # type: ignore[attr-defined]
    only_en = [line for line in en if line not in zh]
    only_zh = [line for line in zh if line not in en]
    assert only_en and all("English" in line for line in only_en)
    assert only_zh and all("Chinese" in line for line in only_zh)
    english_rules = (
        "Write in English",
        "Write everything in English",
        "English title",
        "English sentence",
    )
    assert not any(rule in "\n".join(zh) for rule in english_rules)


def test_what_the_chinese_prompts_ask_for() -> None:
    assert CHINESE in map_.system_prompt("zh")
    assert CHINESE in notes.system_prompt("zh") and CHINESE_TITLES in notes.system_prompt("zh")
    seg = segment.system_prompt("zh")
    assert "二叉搜索树" in seg and "name the assessed work and the part of it" in seg


def test_only_the_segment_title_description_changes() -> None:
    en = anthropic.transform_schema(segment.output_type("en"))
    zh = anthropic.transform_schema(segment.output_type("zh"))
    title = en["$defs"]["SectionOut"]["properties"]["title"]
    assert title["description"] == "Short English title, at most eight words"
    zh_title = zh["$defs"]["SectionOut"]["properties"]["title"]
    assert "Chinese" in zh_title["description"]
    zh_title["description"] = title["description"]
    assert zh == en
    assert segment.output_type("zh") is segment.output_type("zh")  # built once


def test_requests_carry_the_language() -> None:
    inp = full_input("w1l2")
    rows = map_rows("w1l2", inp)
    for language in LANGUAGES:
        assert map_.build_request(inp, language=language).system == map_.system_prompt(language)
        request = notes.build_request(inp, rows, language=language)
        assert request.system == notes.system_prompt(language)
    en, zh = map_.build_request(inp), map_.build_request(inp, language="zh")
    assert en.prompt == zh.prompt and en.hash() != zh.hash()  # the same lecture, asked differently


def test_a_graded_title_is_the_models_in_chinese_too() -> None:
    """ADR 0030 decision 1: no fixed title in any language; the renderers add the mark."""
    title = "第一次测验 Quiz 1"
    out = segment.output_type("zh").model_validate(
        {"sections": [{"start_line": 0, "kind": "graded", "title": title}]}
    )
    lines = [segment.Line(0, 0, 1000, "Let us go through quiz one.", range(1))]
    (section,) = segment.to_sections(out, lines)
    assert section.title == title
