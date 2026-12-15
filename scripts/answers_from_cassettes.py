"""Answer DEMO1000's exported requests with the package's recorded responses (subscription mode).

An offline stand-in for the user's AI: for each request folder `prepare` wrote, it finds the
shipped API cassette with the same system prompt and prompt, and writes that cassette's output
as `answer.json`. `ingest` then checks it as it checks any answer. No LLM call, no network.

    uv run course-triage prepare segment --demo WORK
    uv run python scripts/answers_from_cassettes.py WORK segment
    uv run course-triage ingest segment --demo WORK --agent manual --model recorded-api-output
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from course_triage.demo.build import cassette_dir
from course_triage.models import DEFAULT_LANGUAGE, LANGUAGES

END_MARK = "[end of part "
LECTURE_MARK = "[lecture: "  # the line heading prompt-01.md; not part of the prompt


def _squeezed(text: str) -> str:
    """Text without whitespace: the export trims the newlines where it cuts a prompt."""
    return "".join(text.split())


def exported_prompt(folder: Path) -> str:
    """The prompt as the AI reads it, without the end-of-part lines."""
    meta = json.loads((folder / "request.json").read_text(encoding="utf-8"))
    parts = [name for name in meta["read"] if name.startswith("prompt-")]
    text = ""
    for name in parts:
        lines = (folder / name).read_text(encoding="utf-8").splitlines()
        kept = (line for line in lines if not line.startswith((END_MARK, LECTURE_MARK)))
        text += "\n".join(kept) + "\n"
    return text


def recorded(cassettes: Path) -> dict[tuple[str, str], Any]:
    """(system prompt, squeezed prompt) -> recorded output, for every Claude cassette."""
    found = {}
    for path in sorted(cassettes.glob("*.json")):
        saved = json.loads(path.read_text(encoding="utf-8"))
        request = saved["request"]
        key = (request["system"].rstrip("\n"), _squeezed(request["messages"][0]["content"]))
        found[key] = saved["response"]["output"]
    return found


def write_answers(step_dir: Path, cassettes: Path) -> tuple[list[Path], list[Path]]:
    """Write answer.json in every request folder of ``step_dir`` that a cassette answers;
    return the folders answered and those no cassette matched."""
    outputs = recorded(cassettes)
    answered, unmatched = [], []
    for folder in sorted(p for p in step_dir.iterdir() if (p / "request.json").is_file()):
        system = (folder / "system.md").read_text(encoding="utf-8").rstrip("\n")
        key = (system, _squeezed(exported_prompt(folder)))
        if key not in outputs:
            unmatched.append(folder)
            continue
        meta = json.loads((folder / "request.json").read_text(encoding="utf-8"))
        output = {**outputs[key], "lecture": meta["lecture"]}  # as the AI copies it from prompt-01
        text = json.dumps(output, ensure_ascii=False, indent=2) + "\n"
        (folder / "answer.json").write_text(text, encoding="utf-8")
        answered.append(folder)
    return answered, unmatched


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("work", type=Path, help="the folder given to `prepare --demo`")
    parser.add_argument("step", choices=("segment", "map", "notes"))
    parser.add_argument("--language", choices=LANGUAGES, default=DEFAULT_LANGUAGE)
    args = parser.parse_args()
    step_dir = args.work / "subscription" / args.step
    if not step_dir.is_dir():
        print(f"no requests in {step_dir}: run `prepare {args.step}` first", file=sys.stderr)
        return 1
    answered, unmatched = write_answers(step_dir, cassette_dir(args.language))
    print(f"{len(answered)} answer.json written, {len(unmatched)} without a recorded response")
    for folder in unmatched:
        print(f"  no recorded response for {folder.name}", file=sys.stderr)
    return 1 if unmatched else 0


if __name__ == "__main__":
    sys.exit(main())
