"""Route A of the subscription mode: the AI calls course-triage, course-triage never calls the AI.

The user's own claude / codex / agy runs ``prepare`` and ``ingest``. The providers' terms forbid
a third-party program driving a subscription on the user's behalf, so course-triage must never
start one of those command lines itself, not even "for convenience" inside ``run`` or the
launchd job. This test reads every module under ``src/`` and fails on any process start it has
not reviewed: a new program has to be added to REVIEWED_LAUNCHES in a reviewed change. The
launchd job, which launchd starts rather than src/, is checked by building it.

It is a static scan, so it cannot see through ``exec`` of a string, ``ctypes`` or a launch
hidden behind several assignments; it catches the ordinary ways a launch gets added.
"""

import ast
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from course_triage.config import Config, Course
from course_triage.schedule import agent

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
AI_CLI = re.compile(r"\b(claude|codex|agy|gemini)\b", re.IGNORECASE)

# (module under src/, program): every process course-triage starts.
REVIEWED_LAUNCHES = {
    ("course_triage/notify.py", "osascript"),  # a notification after an unattended run
    ("course_triage/schedule.py", "launchctl"),  # loads and unloads the launchd job
}
# Callables that hand their list to launchctl (schedule.run_launchctl and the injected
# ``launchctl: Launchctl`` parameter): no AI command line may ride along in their arguments.
WRAPPERS = {"run_launchctl", "launchctl"}
# Libraries whose job is to start an AI command line for you.
BANNED_MODULES = {"claude_agent_sdk", "claude_code_sdk"}

_SUBPROCESS = {"run", "Popen", "call", "check_call", "check_output", "getoutput", "getstatusoutput"}
_ASYNCIO = {"create_subprocess_exec", "create_subprocess_shell"}
LAUNCHERS: dict[str, set[str]] = {
    "subprocess": _SUBPROCESS,
    "os": {"system", "popen", "posix_spawn", "posix_spawnp", "startfile", "fork", "forkpty"},
    "pty": {"spawn", "fork"},
    "asyncio": _ASYNCIO,
    "asyncio.subprocess": _ASYNCIO,
    "anyio": {"run_process", "open_process"},  # installed already, through httpx
}
LOOP_LAUNCHERS = {"subprocess_exec", "subprocess_shell"}  # asyncio event-loop methods
_PROGRAM_KEYWORDS = ("args", "file", "path", "program", "cmd", "command")


def is_launcher(module: str, name: str) -> bool:
    if module == "os" and name.startswith(("exec", "spawn")):  # execvp, spawnlp, ...
        return True
    return name in LAUNCHERS.get(module, set())


@dataclass
class Scan:
    launches: set[tuple[str, str]] = field(default_factory=set)  # (where, program)
    problems: list[str] = field(default_factory=list)


def _constant(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _ai_mentions(nodes: list[ast.AST]) -> list[str]:
    """Every AI command line named in a string constant under these nodes (f-strings too)."""
    texts = (_constant(n) for node in nodes for n in ast.walk(node))
    return [match.group(0) for text in texts if text for match in AI_CLI.finditer(text)]


def _program(call: ast.Call) -> str | None:
    """The program a launch starts, when the source spells it out; None otherwise."""
    first = call.args[0] if call.args else None
    if first is None:
        first = next((k.value for k in call.keywords if k.arg in _PROGRAM_KEYWORDS), None)
    if isinstance(first, ast.List | ast.Tuple) and first.elts:
        first = first.elts[0]
    text = _constant(first)
    if text is None or not text.split():
        return None
    return Path(text.split()[0]).name  # "/opt/homebrew/bin/claude -p" -> "claude"


def scan(source: str, where: str, *, reviewed: bool = False) -> Scan:
    """``reviewed``: a module with a reviewed launch, where no string at all may name an AI."""
    tree = ast.parse(source, filename=where)
    modules: dict[str, str] = {}  # local name -> launcher module
    functions: dict[str, str] = {}  # local name -> "module.function"
    result = Scan()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in BANNED_MODULES:
                    result.problems.append(f"{where}:{node.lineno}: imports {alias.name}")
                if alias.asname and alias.name in LAUNCHERS:
                    modules[alias.asname] = alias.name
                elif not alias.asname and alias.name.split(".")[0] in LAUNCHERS:
                    modules[alias.name.split(".")[0]] = alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".")[0] in BANNED_MODULES:
                result.problems.append(f"{where}:{node.lineno}: imports from {node.module}")
            for alias in node.names:
                local = alias.asname or alias.name
                if node.module in LAUNCHERS and alias.name == "*":
                    result.problems.append(f"{where}:{node.lineno}: import * from {node.module}")
                elif node.module in LAUNCHERS and is_launcher(node.module, alias.name):
                    functions[local] = f"{node.module}.{alias.name}"
                elif f"{node.module}.{alias.name}" in LAUNCHERS:  # from asyncio import subprocess
                    modules[local] = f"{node.module}.{alias.name}"

    def module_of(receiver: ast.expr) -> str | None:
        """The launcher module a dotted name like ``asp`` or ``asyncio.subprocess`` means."""
        root, _, rest = ast.unparse(receiver).partition(".")
        if root not in modules:
            return None
        full = f"{modules[root]}.{rest}" if rest else modules[root]
        return full if full in LAUNCHERS else None

    def launcher(node: ast.AST) -> str | None:
        if isinstance(node, ast.Attribute):
            if node.attr in LOOP_LAUNCHERS:
                return f"loop.{node.attr}"
            module = module_of(node.value)
            if module and is_launcher(module, node.attr):
                return f"{module}.{node.attr}"
        if isinstance(node, ast.Name):
            return functions.get(node.id)
        return None

    called: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        at = f"{where}:{node.lineno}"
        arguments: list[ast.AST] = [*node.args, *(k.value for k in node.keywords)]
        name = launcher(node.func)
        if name:
            called.add(id(node.func))
            program = None if name.startswith("loop.") else _program(node)
            if program is None:
                result.problems.append(f"{at}: {name} starts a program that is not a literal")
            else:
                result.launches.add((where, program))
            if any(k.arg == "executable" for k in node.keywords):
                result.problems.append(f"{at}: {name} replaces the program with executable=")
            for mention in _ai_mentions(arguments):
                result.problems.append(f"{at}: {name} mentions {mention!r}")
            continue
        func = node.func
        func_name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
        if func_name in WRAPPERS:
            for mention in _ai_mentions(arguments):
                result.problems.append(f"{at}: {func_name} mentions {mention!r}")
        first = _constant(node.args[0]) if node.args else None
        named = first and (first in LAUNCHERS or first.split(".")[0] in BANNED_MODULES)
        if func_name in ("__import__", "import_module") and named:
            result.problems.append(f"{at}: imports {first} by name")
        if func_name == "getattr" and len(node.args) >= 2:
            module, attribute = module_of(node.args[0]), _constant(node.args[1])
            if module and (attribute is None or is_launcher(module, attribute)):
                result.problems.append(f"{at}: getattr reaches into {module}")
    for node in ast.walk(tree):
        name = launcher(node)
        if name and id(node) not in called:
            result.problems.append(f"{where}:{getattr(node, 'lineno', '?')}: {name} not called")
    if reviewed:
        for mention in _ai_mentions([tree]):
            result.problems.append(f"{where}: names {mention!r} next to a reviewed launch")
    return result


def scan_src() -> Scan:
    files = sorted(SRC.rglob("*.py"))
    assert len(files) > 20, f"found only {len(files)} modules under {SRC}"
    reviewed = {where for where, _ in REVIEWED_LAUNCHES}
    total = Scan()
    for path in files:
        where = path.relative_to(SRC).as_posix()
        one = scan(path.read_text(encoding="utf-8"), where, reviewed=where in reviewed)
        total.launches |= one.launches
        total.problems += one.problems
    return total


def test_src_never_starts_an_ai_cli() -> None:
    result = scan_src()
    assert result.problems == []
    assert {launch for launch in result.launches if AI_CLI.search(launch[1])} == set()


def test_src_starts_only_reviewed_programs() -> None:
    assert scan_src().launches == REVIEWED_LAUNCHES


def test_the_wrappers_still_exist() -> None:
    """WRAPPERS is matched by name: a rename would quietly switch that check off."""
    source = (SRC / "course_triage" / "schedule.py").read_text(encoding="utf-8")
    assert "def run_launchctl(" in source
    assert "launchctl: Launchctl" in source


def test_no_dependency_starts_an_ai_cli() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    requirements = [*project["project"]["dependencies"]]
    requirements += [r for group in project["dependency-groups"].values() for r in group]
    names = {re.split(r"[<>=!~\[; ]", r, maxsplit=1)[0].replace("-", "_") for r in requirements}
    assert names & BANNED_MODULES == set()


def test_the_launchd_job_runs_course_triage_only(tmp_path: Path) -> None:
    config = Config(data_dir=tmp_path / "data", courses=(Course("DEMO1000", "T1"),))
    for llm in (True, False):
        arguments = agent(config, Path("config.toml"), Path(".env"), llm=llm)["ProgramArguments"]
        assert arguments[:3] == [sys.executable, "-m", "course_triage"]
        # Only each argument's last part: the checkout's own folder may say "claude"
        # (a Claude Code worktree under .claude/worktrees/, a temporary folder).
        assert [a for a in arguments if AI_CLI.search(Path(a).name)] == []


@pytest.mark.parametrize(
    "source",
    [
        'import subprocess\nsubprocess.run(["claude", "-p", "x"])',
        'from subprocess import Popen as P\nP(["codex", "exec", "x"])',
        'import subprocess\nsubprocess.run("/opt/homebrew/bin/claude -p x", shell=True)',
        'import os\nos.system("agy -p x")',
        'import os\nos.execvp("gemini", ["gemini", "-p", "x"])',
        'import pty\npty.spawn(["claude"])',
        'import asyncio\nasyncio.create_subprocess_exec("codex", "exec")',
        'from asyncio.subprocess import create_subprocess_shell\ncreate_subprocess_shell("agy")',
        'import asyncio.subprocess\nasyncio.subprocess.create_subprocess_exec("claude")',
        'from asyncio import subprocess as asp\nasp.create_subprocess_exec("claude")',
        'import asyncio\nasyncio.get_running_loop().subprocess_exec(P, "claude")',
        'import anyio\nanyio.run_process(["claude", "-p", "x"])',
        'from anyio import open_process\nopen_process(["codex"])',
        'import subprocess as sp\ncommand = ["claude"]\nsp.run(command)',
        'import subprocess\nsubprocess.run([AI, "-p", "x"])',
        'import subprocess\nrun = subprocess.run\nrun(["claude"])',
        'import os\ngetattr(os, "system")("claude")',
        'import subprocess\ngetattr(subprocess, name)(["claude"])',
        'import importlib\nimportlib.import_module("subprocess")',
        "from subprocess import *",
        "from claude_agent_sdk import query\nquery(prompt='x')",
        "import claude_code_sdk",
        'import subprocess\nsubprocess.run(["osascript", "-e", \'do shell script "claude -p x"\'])',
        'import subprocess\nsubprocess.run(args=["launchctl", "list"], env={"P": "codex"})',
        'import subprocess\nsubprocess.run(["launchctl", "list"], executable=BIN)',
        'run_launchctl(["submit", "-l", "x", "--", "claude", "-p", "x"])',
        'launchctl(["submit", "-l", "x", "--", "codex", "exec", "x"])',
    ],
)
def test_the_scan_catches_a_hidden_ai_cli(source: str) -> None:
    result = scan(source, "x.py")
    assert result.problems, source


def test_a_reviewed_module_may_not_name_an_ai_anywhere() -> None:
    source = (
        "import subprocess\n"
        "script = 'do shell script \"claude -p x\"'\n"
        'subprocess.run(["osascript", "-e", script])\n'
    )
    assert scan(source, "x.py").problems == []  # elsewhere a new pair fails the reviewed list
    assert scan(source, "x.py", reviewed=True).problems


def test_the_scan_passes_the_reviewed_launches() -> None:
    source = (
        "import subprocess\n"
        'subprocess.run(["osascript", "-e", script], check=False, timeout=10)\n'
        'subprocess.run(["launchctl", *arguments], capture_output=True).returncode\n'
        'launchctl(["bootout", f"{_domain()}/{LABEL}"])\n'
    )
    result = scan(source, "x.py", reviewed=True)
    assert result.problems == []
    assert result.launches == {("x.py", "osascript"), ("x.py", "launchctl")}
