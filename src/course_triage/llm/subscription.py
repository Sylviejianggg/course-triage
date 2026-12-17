"""Subscription mode: the user's own AI answers the LLM requests, the program never calls one.

The user runs an official command-line AI (Claude Code, Codex, Antigravity) signed in with
their own subscription. It calls this program, never the other way round: ``prepare`` writes
each request that has no answer yet to a folder, the AI writes ``answer.json`` next to it, and
``ingest`` checks the answer exactly as a live response is checked (the pydantic schema, then
the step's own rules) before saving it as a cassette. The program never sees the
subscription's credentials.

Kept apart from the API path:

- The request is hashed without a model or effort (whoever answers picks those) and with a
  ``subscription`` marker, so it never names an API cassette, nor an API request one of these.
- Cassettes live in ``<cassettes>/subscription/``, record who answered (``agent``,
  ``agent_model``) and cost nothing; their calls are recorded as replays with provider
  ``subscription``, so they never count against the monthly budget.

Two checks only an answer from the user's AI needs (the API answers one request per call, so
it cannot mix two up):

- Every answer names its lecture (``lecture``), copied from the first line of its own
  ``prompt-01.md``. An answer written from another lecture's prompt names that lecture and is
  rejected, so two lectures' answers cannot be swapped unnoticed.
- A segment answer whose § names assessed work but is not ``graded`` is rejected, unless the
  answer lists that § in ``confirmed_not_graded`` (design §9: a § about graded work must be
  marked, so it is written only as the lecturer said it and always 🔴, ADR 0030).
"""

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anthropic
from pydantic import ValidationError

from course_triage.llm.client import CassetteMissing, LlmClient, LlmError, LlmRequest, LlmResult
from course_triage.store import transaction, utc_now
from course_triage.store.llm_calls import LlmCall, add_llm_call

SUBSCRIPTION = "subscription"  # the provider recorded for these calls, and the cassette folder
AGENTS = ("claude-code", "codex", "antigravity", "manual")  # manual: pasted by hand (§15)
ANSWER = "answer.json"
REQUEST = "request.json"
LECTURE = "lecture"  # the field every answer adds: the lecture it was written for
CONFIRMED = "confirmed_not_graded"  # segment answers: § checked and found not to be graded work
INSTRUCTIONS = "INSTRUCTIONS.md"
# A part of the prompt stays under about 8k tokens, so every agent's file reader takes it whole
# (Codex shows about 10k tokens of a command's output).
PART_CHARS = 32_000
_FOLDER = re.compile(r"^[A-Za-z0-9_.-]+-w\d+l\d+-[0-9a-f]{12}$")
_UNSAFE = re.compile(r"[^A-Za-z0-9_-]+")  # "." too: a code of ".." must not climb out
_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/@-]{0,99}$")


def params(request: LlmRequest[Any]) -> dict[str, Any]:
    """What the AI is asked: the same system prompt, prompt and output schema an API call
    sends. No model, effort or token limit: the user's AI chooses those."""
    return {
        "purpose": request.purpose,
        "system": request.system,
        "prompt": request.prompt,
        "schema": anthropic.transform_schema(request.output_type),
    }


def request_hash(request_params: dict[str, Any]) -> str:
    canonical = json.dumps(
        {"provider": SUBSCRIPTION, "request": request_params}, sort_keys=True, ensure_ascii=False
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def model_problem(model: str) -> str | None:
    """Why ``model`` cannot name the model that answered, or None."""
    if _MODEL.match(model):
        return None
    return f"{model!r} is not a model name (letters, digits and . _ - : / @, up to 100)"


class AnswerRejected(LlmError):
    """An answer that is not valid JSON or does not fit the schema. Nothing was saved."""


class RequestExported(CassetteMissing):
    """No answer yet: the request was written out for the user's AI."""


@dataclass(frozen=True)
class Answer:
    folder: Path
    output: Any  # the parsed JSON


@dataclass
class Accepted:
    """An answer the schema accepted; saved only once the step's own checks pass too."""

    folder: Path
    path: Path
    cassette: dict[str, Any]


@dataclass(frozen=True)
class Answerer:
    agent: str
    model: str

    @property
    def served_model(self) -> str:
        return f"{self.agent}/{self.model}"


@dataclass
class Exported:
    folder: Path
    request_hash: str


class SubscriptionClient(LlmClient):
    """``LlmClient`` for subscription mode: replays its own cassettes, never calls anything.

    Without a cassette, a request is written to ``export_dir`` (``prepare``) or answered from
    ``answers`` (``ingest``), else ``CassetteMissing``. ``lecture`` names the folder of the
    next export; the caller sets it before each lecture.
    """

    def __init__(
        self,
        conn: Any,
        *,
        cassette_dir: Path,
        run_id: int | None = None,
        export_dir: Path | None = None,
        answers: dict[str, Answer] | None = None,
        answerer: Answerer | None = None,
    ) -> None:
        super().__init__(conn, mode="replay", cassette_dir=cassette_dir, run_id=run_id)
        self.provider = SUBSCRIPTION
        self.export_dir = export_dir
        self.answers = answers or {}
        self.answerer = answerer
        self.lecture = "lecture"
        self.accepted: list[Accepted] = []
        self.exported: list[Exported] = []
        self.used: set[str] = set()  # hashes of the answers asked for
        self.answering: Path | None = None  # the folder of the answer last asked for
        self.confirmed: list[int] = []  # the answer last used: § it says are not graded

    def cassette_path(self, request_hash: str) -> Path:
        return self.cassette_dir / SUBSCRIPTION / f"{request_hash}.json"

    def call[T: Any](self, request: LlmRequest[T]) -> LlmResult[T]:
        request_params = params(request)
        digest = request_hash(request_params)
        path = self.cassette_path(digest)
        if path.is_file():
            saved = json.loads(path.read_text(encoding="utf-8"))
            output = request.output_type.model_validate(saved["response"]["output"])
            self.confirmed = list(saved["response"].get(CONFIRMED, []))
            return LlmResult(output, self._record_answer(request, digest, saved["response"]))
        if digest in self.answers:
            self.used.add(digest)
            self.answering = self.answers[digest].folder
            return self._ingest(request, request_params, digest, path)
        if self.export_dir is not None:
            folder = export_request(self.export_dir, self.lecture, digest, request_params, request)
            self.exported.append(Exported(folder, digest))
            raise RequestExported(f"no answer yet: written to {folder}")
        raise CassetteMissing(
            f"no subscription answer for this {request.purpose} request ({digest[:12]}); "
            f"run `course-triage prepare {request.purpose}`, answer it, then `ingest`"
        )

    def _ingest[T: Any](
        self, request: LlmRequest[T], request_params: dict[str, Any], request_hash: str, path: Path
    ) -> LlmResult[T]:
        assert self.answerer is not None, "ingest needs to know who answered"
        answer = self.answers[request_hash]
        try:
            output = request.output_type.model_validate(answer.output)
        except ValidationError as exc:
            raise AnswerRejected(schema_errors(exc)) from None
        self.confirmed = confirmed_not_graded(answer.output)
        response: dict[str, Any] = {
            "output": output.model_dump(mode="json"),
            "served_model": self.answerer.served_model,
            "stop_reason": "answered",
            "usage": [],
            "cost_usd": 0.0,
            "agent": self.answerer.agent,
            "agent_model": self.answerer.model,
            "ingested_at": utc_now(),
        }
        if self.confirmed:
            response[CONFIRMED] = self.confirmed
        cassette = {"provider": SUBSCRIPTION, "request": request_params, "response": response}
        self.accepted.append(Accepted(answer.folder, path, cassette))
        return LlmResult(output, self._record_answer(request, request_hash, response))

    def _record_answer(
        self, request: LlmRequest[Any], request_hash: str, response: dict[str, Any]
    ) -> LlmCall:
        """A replay that cost nothing: an answer is never live spend."""
        call = LlmCall(
            run_id=self.run_id,
            purpose=request.purpose,
            requested_model=response.get("agent_model") or SUBSCRIPTION,
            served_model=response["served_model"],
            mode="replay",
            request_hash=request_hash,
            stop_reason=response["stop_reason"],
            input_tokens=0,
            output_tokens=0,
            cache_read_tokens=0,
            cache_write_tokens=0,
            cost_usd=0.0,
            started_at=utc_now(),
            duration_ms=0,
            provider=SUBSCRIPTION,
        )
        with transaction(self.conn):
            add_llm_call(self.conn, call)
        return call

    def save_accepted(self) -> list[Path]:
        """Write the cassettes of the answers accepted since the last call; return them."""
        written = []
        for item in self.accepted:
            write_json(item.path, item.cassette)
            written.append(item.path)
        self.accepted.clear()
        return written

    def drop_accepted(self) -> None:
        self.accepted.clear()


# ---------------------------------------------------------------------- exported requests


def split_prompt(prompt: str, limit: int = PART_CHARS) -> list[str]:
    """The prompt in parts of at most ``limit`` characters, cut between lines where it can."""
    parts: list[str] = []
    current = ""
    for line in prompt.splitlines(keepends=True):
        while len(line) > limit:  # one line longer than a part: cut it
            if current:
                parts.append(current)
                current = ""
            parts.append(line[:limit])
            line = line[limit:]
        if len(current) + len(line) > limit:
            parts.append(current)
            current = ""
        current += line
    if current or not parts:
        parts.append(current)
    return parts


def folder_name(lecture: str, request_hash: str) -> str:
    """``COMP1100-w3l2-<hash12>``; a course code's spaces, slashes and other letters become ``_``
    so the folder stays inside the step folder and ``ingest`` finds it again."""
    return f"{_UNSAFE.sub('_', lecture)}-{request_hash[:12]}"


def export_request(
    step_dir: Path,
    lecture: str,
    request_hash: str,
    request_params: dict[str, Any],
    request: LlmRequest[Any],
) -> Path:
    """Write one request for the AI to read; keep an answer already written there."""
    folder = step_dir / folder_name(lecture, request_hash)
    folder.mkdir(parents=True, exist_ok=True)
    parts = split_prompt(request.prompt)
    names = [f"prompt-{i:02}.md" for i in range(1, len(parts) + 1)]
    write_text(folder / "system.md", request.system.rstrip("\n") + "\n")
    for i, (name, part) in enumerate(zip(names, parts, strict=True), start=1):
        end = f"[end of part {i} of {len(parts)}]"
        # The lecture's name heads the first part (not the prompt itself, which stays the API's):
        # the answer copies it from what it read, so an answer written from another lecture's
        # prompt names that other lecture.
        head = f"[{LECTURE}: {lecture}]\n\n" if i == 1 else ""
        write_text(folder / name, head + part.rstrip("\n") + f"\n\n{end}\n")
    write_json(folder / "schema.json", answer_schema(request_params["schema"], request.purpose))
    write_json(
        folder / REQUEST,
        {
            "request_hash": request_hash,
            "step": request.purpose,
            "lecture": lecture,
            "read": ["system.md", *names, "schema.json"],
            "write": ANSWER,
        },
    )
    return folder


def answer_schema(schema: dict[str, Any], step: str) -> dict[str, Any]:
    """The API's output schema plus what only an answer from the user's AI carries."""
    extended: dict[str, Any] = json.loads(json.dumps(schema))
    properties = extended.setdefault("properties", {})
    properties[LECTURE] = {
        "type": "string",
        "description": f"The lecture this answer is for: copy it from the first line of "
        f"prompt-01.md (`[{LECTURE}: ...]`), from the prompt you answered",
    }
    required = extended.setdefault("required", [])
    required.append(LECTURE)
    if step == "segment":
        properties[CONFIRMED] = {
            "type": "array",
            "items": {"type": "integer"},
            "description": "Only if `ingest` asks: numbers (1 = the first section) of sections "
            "you checked again and found are not graded work",
        }
    return extended


def confirmed_not_graded(output: dict[str, Any]) -> list[int]:
    """The § numbers an answer confirms are not graded work; a wrong shape is rejected, not
    dropped, or the AI would be told again to add what it already added."""
    value = output.get(CONFIRMED, [])
    if not isinstance(value, list) or not all(type(n) is int for n in value):
        raise AnswerRejected(
            f"`{CONFIRMED}` must be a list of section numbers (1 = the first section), "
            f"such as [2], not {json.dumps(value, ensure_ascii=False)}"
        )
    return sorted(set(value))


def lecture_problem(output: dict[str, Any], lecture: str) -> str | None:
    """Why an answer cannot be this lecture's, or None."""
    named = output.get(LECTURE)
    if named is None:
        return (
            f'{ANSWER} has no `{LECTURE}` field: add `"{LECTURE}": "..."`, copied from the '
            f"first line of this folder's prompt-01.md"
        )
    if named != lecture:
        return (
            f"this answer is for lecture {named!r} but this folder is lecture {lecture!r}: "
            f"answers were mixed up between lectures. Read this folder's prompt files again and "
            f"rewrite {ANSWER} from them"
        )
    return None


def request_folders(step_dir: Path) -> list[Path]:
    """The request folders ``prepare`` wrote for a step (others are left alone)."""
    if not step_dir.is_dir():
        return []
    return sorted(p for p in step_dir.iterdir() if p.is_dir() and _FOLDER.match(p.name) is not None)


def remove_stale(step_dir: Path, keep: set[Path], cassette_dir: Path) -> list[Path]:
    """Remove request folders no longer asked for (answered, or the request changed).

    Return those that held an ``answer.json`` never ingested: its request changed, so the
    answer cannot be used, and the user should hear that it is gone.
    """
    discarded = []
    for folder in request_folders(step_dir):
        if folder in keep:
            continue
        if (folder / ANSWER).is_file() and not _ingested(folder, cassette_dir):
            discarded.append(folder)
        shutil.rmtree(folder)
    return discarded


def _ingested(folder: Path, cassette_dir: Path) -> bool:
    """Whether the request of ``folder`` already has its subscription cassette."""
    try:
        digest = json.loads((folder / REQUEST).read_text(encoding="utf-8"))["request_hash"]
    except (OSError, UnicodeDecodeError, ValueError, KeyError, TypeError):
        return False
    return isinstance(digest, str) and (cassette_dir / SUBSCRIPTION / f"{digest}.json").is_file()


@dataclass
class ReadAnswers:
    answers: dict[str, Answer] = field(default_factory=dict)
    problems: dict[Path, str] = field(default_factory=dict)  # folder -> why it was rejected
    unanswered: list[Path] = field(default_factory=list)


def read_answers(step_dir: Path) -> ReadAnswers:
    """Every ``answer.json`` under a step's request folders, parsed but not yet checked."""
    found = ReadAnswers()
    for folder in request_folders(step_dir):
        answer_path = folder / ANSWER
        if not answer_path.is_file():
            found.unanswered.append(folder)
            continue
        try:
            meta = json.loads((folder / REQUEST).read_text(encoding="utf-8"))
            request_hash = meta["request_hash"]
            lecture = meta["lecture"]
            if not isinstance(request_hash, str) or not request_hash.startswith(folder.name[-12:]):
                raise ValueError("request_hash does not match the folder")
            if not isinstance(lecture, str):
                raise ValueError("no lecture")
        except (OSError, ValueError, KeyError, TypeError):
            found.problems[folder] = (
                f"{REQUEST} is missing or was changed; do not edit it. "
                "Run `prepare` again to write the request afresh"
            )
            continue
        try:
            text = answer_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            found.problems[folder] = f"{ANSWER} cannot be read as UTF-8 text: {exc}"
            continue
        try:
            output = json.loads(text)
        except json.JSONDecodeError as exc:
            hint = (
                " It starts with ```: write the JSON alone, without a markdown code fence."
                if text.lstrip().startswith("```")
                else ""
            )
            found.problems[folder] = (
                f"{ANSWER} is not valid JSON: {exc.msg} at line {exc.lineno}, "
                f"column {exc.colno}.{hint}"
            )
            continue
        if not isinstance(output, dict):
            found.problems[folder] = (
                f"{ANSWER} must be one JSON object (see schema.json), not a {type(output).__name__}"
            )
            continue
        if problem := lecture_problem(output, lecture):
            found.problems[folder] = problem
            continue
        found.answers[request_hash] = Answer(folder, output)
    return found


def schema_errors(exc: ValidationError, limit: int = 20) -> str:
    """Pydantic's errors as the fields to fix: ``sections[2].kind: ... (got 'x')``."""
    lines = []
    for error in exc.errors()[:limit]:
        where = ""
        for part in error["loc"]:
            where += f"[{part}]" if isinstance(part, int) else (f".{part}" if where else part)
        got = error.get("input")
        shown = json.dumps(got, ensure_ascii=False) if got is not None else "nothing"
        if len(shown) > 80:
            shown = shown[:77] + "..."
        lines.append(f"{where or '(top level)'}: {error['msg']} (got {shown})")
    more = len(exc.errors()) - limit
    if more > 0:
        lines.append(f"... and {more} more")
    return f"{ANSWER} does not match schema.json: " + "; ".join(lines)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_json(path: Path, data: Any) -> None:
    write_text(path, json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
