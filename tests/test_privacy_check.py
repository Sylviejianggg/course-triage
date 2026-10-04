from pathlib import Path

import pytest
from privacy_check import (
    IGNORE_MARKER,
    Finding,
    check_files,
    check_path,
    check_text,
    load_denylist,
    main,
    mask,
)

# Fake values that look real on purpose; the markers keep this file committable.
FAKE_ZID = "z1234567"  # privacy-check: ignore
OTHER_FAKE_ZID = "Z7654321"  # privacy-check: ignore
FAKE_UUID = "3f2b8c1a-9d4e-4f6a-8b7c-1e2d3c4b5a69"  # privacy-check: ignore


def rules(findings: list[Finding]) -> list[str]:
    return [f.rule for f in findings]


@pytest.mark.parametrize(
    "path",
    [
        "data/raw/lecture1.json",
        "private/notes.md",
        "evals/reference/week2.md",
        "docs/00-handover.md",
        "config.local.toml",
        "notes/lecture.vtt",
        "slides/Week1.PDF",
        "lab.ipynb",
    ],
)
def test_blocked_paths(path: str) -> None:
    assert rules(check_path(path)) in (["blocked-path"], ["blocked-file-type"])


@pytest.mark.parametrize(
    "path",
    ["src/course_triage/cli.py", "tests/fixtures/demo1000/lecture1.vtt", "docs/01-design.md"],
)
def test_allowed_paths(path: str) -> None:
    assert check_path(path) == []


def test_student_id_is_caught() -> None:
    assert rules(check_text("a.md", f"my id is {FAKE_ZID.upper()} ok", [])) == ["student-id"]


def test_home_path_is_caught() -> None:
    home = "/" + "Users/alice/code"
    assert rules(check_text("a.md", f"see {home}", [])) == ["home-path"]


def test_placeholder_home_path_is_allowed() -> None:
    assert check_text("a.md", "e.g. /Users/<you>/code", []) == []


def test_real_looking_uuid_is_caught() -> None:
    text = f"section = {FAKE_UUID}"
    assert rules(check_text("a.toml", text, [])) == ["uuid"]


def test_fake_uuid_is_allowed() -> None:
    assert check_text("a.toml", "section = 00000000-0000-4000-8000-000000000001", []) == []


def test_denylist_matches_content_and_path_case_insensitively() -> None:
    findings = check_text("notes/SECRET-course.md", "the Secret course", ["secret"])
    assert rules(findings) == ["denylist", "denylist"]
    assert [f.line for f in findings] == [0, 1]


def test_denylist_matches_whole_tokens_only() -> None:
    assert check_text("uv.lock", 'hash = "sha256:ab12345cd"', ["12345"]) == []
    assert rules(check_text("a.toml", "course_id = 12345", ["12345"])) == ["denylist"]


def test_ignore_marker_skips_line() -> None:
    text = f"id {FAKE_ZID}  # {IGNORE_MARKER}\nid {OTHER_FAKE_ZID}"
    findings = check_text("a.py", text, [])
    assert [(f.rule, f.line) for f in findings] == [("student-id", 2)]


def test_mask_never_echoes_full_match() -> None:
    assert mask(FAKE_ZID) == "z1****67"
    assert mask("12345") == "*****"


def test_load_denylist_skips_comments_and_blanks(tmp_path: Path) -> None:
    denylist = tmp_path / "denylist.txt"
    denylist.write_text("# comment\n\n  course-42  \n", encoding="utf-8")
    assert load_denylist(denylist) == ["course-42"]
    assert load_denylist(tmp_path / "missing.txt") == []


def test_binary_files_are_not_scanned(tmp_path: Path) -> None:
    binary = tmp_path / "blob.bin"
    binary.write_bytes(b"\0" + FAKE_ZID.encode())
    assert check_files([str(binary)], []) == []


def test_main_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    clean = tmp_path / "clean.md"
    clean.write_text("nothing here", encoding="utf-8")
    dirty = tmp_path / "dirty.md"
    dirty.write_text(FAKE_ZID, encoding="utf-8")

    assert main([str(clean)]) == 0
    assert main([str(dirty)]) == 1
    out = capsys.readouterr().out
    assert FAKE_ZID not in out
    assert "z1****67" in out
