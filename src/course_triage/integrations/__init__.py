"""The skills that start subscription mode in each AI's own command line (ADR 0028).

They ship in the package so an installed course-triage can print them. Saving one where the AI
looks for skills is the user's step: course-triage never changes another tool's settings.
"""

from importlib.resources import files

SKILL = "SKILL.md"

# agent -> the folder that AI reads the user's own skills from
SKILL_HOMES = {
    "claude-code": "~/.claude/skills/course-triage",
    "codex": "~/.agents/skills/course-triage",
    "antigravity": "~/.gemini/config/skills/course-triage",
}


def skill_text(agent: str) -> str:
    """The ``SKILL.md`` for ``agent``, as shipped."""
    return (files(__package__) / agent / SKILL).read_text(encoding="utf-8")
