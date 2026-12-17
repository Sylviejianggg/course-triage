import string
from dataclasses import fields
from typing import get_args

import pytest

from course_triage.models import GRADED_TITLE, LANGUAGES
from course_triage.pipelines.map import KeyPointOut, RowOut
from course_triage.renderers.strings import EN, STRINGS, Strings

# The parameters each template is filled with; every other field is plain text.
TEMPLATES = {
    "lecture_heading": {"course", "week", "seq"},
    "titled_heading": {"name", "title"},
    "map_title": {"heading"},
    "notes_title": {"heading"},
    "study_in_notes": {"href"},
    "where_recording": {"n"},
    "triage_link": {"href"},
    "graded_note": {"title", "time", "n"},
    "basis_with_source": {"name", "source"},
    "cite": {"x"},
    "slides_meta": {"pages"},
    "related_meta": {"names"},
    "review_key_points": {"href"},
    "index_title": {"course"},
    "index_lecture": {"week", "seq"},
    "index_lecture_number": {"week", "seq", "n"},
    "unverified_logistics": {"n", "problem"},
    "uncovered": {"sections"},
    "uncovered_red": {"sections"},
    "cheatsheet_title": {"course", "first", "last"},
    "cheatsheet_title_week": {"course", "week"},
    "logistics_at": {"time", "sections", "link"},
    "topic_continued": {"n"},
    "continued_from": {"link"},
    "continued_in": {"link"},
}


MAY_BE_EMPTY = {"html_fonts"}


def test_every_language_has_fixed_text() -> None:
    assert set(STRINGS) == set(LANGUAGES)


def test_english_graded_title_is_the_stored_one() -> None:
    # The schema only accepts this title for a graded § (migration 003); English shows it as is.
    assert EN.graded_title == GRADED_TITLE


@pytest.mark.parametrize("language", LANGUAGES)
def test_names_cover_every_basis_and_key_point_kind(language: str) -> None:
    s = STRINGS[language]
    assert set(s.basis_name) == set(get_args(RowOut.model_fields["basis"].annotation))
    assert list(s.key_point_heading) == list(get_args(KeyPointOut.model_fields["kind"].annotation))


@pytest.mark.parametrize("language", LANGUAGES)
def test_templates_take_only_their_parameters(language: str) -> None:
    s = STRINGS[language]
    for f in fields(Strings):
        value = getattr(s, f.name)
        if not isinstance(value, str):
            continue
        names = {name for _, name, _, _ in string.Formatter().parse(value) if name is not None}
        assert names == TEMPLATES.get(f.name, set()), f.name
        assert value.strip() or f.name in MAY_BE_EMPTY, f.name


@pytest.mark.parametrize("language", LANGUAGES)
def test_tables_have_seven_columns(language: str) -> None:
    s = STRINGS[language]
    assert s.map_header.count("|") == 8
    assert s.index_header.count("|") == 8
    assert s.map_header.startswith("| § |")


def test_the_index_note_claims_only_the_lectures_that_have_notes() -> None:
    # The index is built from stored notes: a lecture without notes has no entries in it.
    assert (
        "> Every knowledge point of the lectures that have notes, by topic A to Z, and within a"
        " topic in the order taught." in EN.index_note
    )
    assert "> 已有笔记的讲次里的全部知识点" in STRINGS["zh"].index_note
