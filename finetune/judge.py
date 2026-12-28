"""Did a comment describe the real bug? A bigger model reads each one next to the fix.

A comment on the right line can still be about something else, so counting lines
flatters the reviewer. The judge isn't told which model wrote the comments, and
every verdict is written into the results file.

    python -m finetune.judge results/*.json --bugsinpy path/to/BugsInPy
"""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from evaluation.run import planted_cases, real_cases
from finetune.teach import TEXT, YES_NO, _object, ask
from reviewer import number_lines

PROMPT = """A change added a bug. Decide whether a reviewer's comments found it.

THE CHANGE. + is an added line, - a removed line.
{change}

THE FIX that was made later
{fix}

THE COMMENTS
{comments}

First say in one or two sentences what the real bug is, going by the fix. Then compare the comments with it.
found is true only if at least one comment describes that same defect, so that a developer who reads it would know what
goes wrong. It is false if the comments are vague ("may cause errors"), are about something else, only ask for tests,
documentation or style, only say that code was changed or removed, or get the defect backwards."""
SCHEMA = _object(real_bug=TEXT, comparison=TEXT, found=YES_NO)


def verdict(buggy: str, fixed: str, findings: list[dict]) -> dict:
    if not findings:
        return {"found": False, "comparison": "No comments."}
    comments = "\n".join(f"- line {f['line']}: {f['title']}. {f['detail']} Suggestion: {f['suggestion']}" for f in findings)
    prompt = PROMPT.format(change=number_lines(buggy), fix=number_lines(fixed), comments=comments)
    for seed in range(3):
        try:
            return ask(prompt, SCHEMA, seed)
        except ValueError:      # an answer that was cut off
            pass
    return {"found": False, "comparison": "The judge gave no usable answer."}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--bugsinpy", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    root = args.bugsinpy
    cases = {"planted": planted_cases(), "real": real_cases(root), "fresh": real_cases(root, 2, 10),
             "fresh as new code": real_cases(root, 2, 10, True)}
    diffs = {name: {c[0]: c[1:3] for c in found} for name, found in cases.items()}
    for path in args.files:
        data = json.loads(path.read_text())
        with ThreadPoolExecutor(args.workers) as pool:
            verdicts = pool.map(lambda r: verdict(*diffs[data["set"]][r["id"]], r["bug"]["findings"]), data["results"])
            for r, v in zip(data["results"], verdicts):
                r["judge"] = v
        path.write_text(json.dumps(data, indent=1, ensure_ascii=False))
        print(path.stem, sum(r["judge"]["found"] for r in data["results"]), "of", len(data["results"]),
              "| unusable verdicts:", sum("no usable" in r["judge"]["comparison"] for r in data["results"]), flush=True)


if __name__ == "__main__":
    main()
