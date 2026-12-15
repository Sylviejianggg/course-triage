"""`course-triage skill AGENT`: print a shipped skill and where it goes; write nothing."""

from pathlib import Path

import pytest

from course_triage.cli import EXIT_OK, main
from course_triage.integrations import SKILL_HOMES
from course_triage.llm.subscription import AGENTS

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "course_triage"


def test_every_agent_but_manual_has_a_skill() -> None:
    assert set(SKILL_HOMES) == set(AGENTS) - {"manual"}


@pytest.mark.parametrize("agent", sorted(SKILL_HOMES))
def test_prints_the_shipped_skill_and_where_it_goes(
    agent: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(tmp_path)
    assert main(["skill", agent]) == EXIT_OK
    out, err = capsys.readouterr()
    # stdout is the skill itself, so `course-triage skill AGENT > SKILL.md` saves it whole.
    assert out == (PACKAGE / "integrations" / agent / "SKILL.md").read_text(encoding="utf-8")
    assert out.startswith("---\nname: course-triage\n")
    assert f"Save the text above as {SKILL_HOMES[agent]}/SKILL.md" in err
    assert f"mkdir -p {SKILL_HOMES[agent]} && course-triage skill {agent} >" in err
    # Only printed: nothing written in the home folder or where it ran.
    assert list(home.iterdir()) == []
    assert sorted(p.name for p in tmp_path.iterdir()) == ["home"]


def test_unknown_agent_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["skill", "manual"])
    assert exc.value.code == 2


def test_help_exits_zero() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["skill", "--help"])
    assert exc.value.code == 0
