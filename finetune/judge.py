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

BUG = """A change added a bug, and a later fix removed it.

THE CHANGE. + is an added line, - a removed line.
{change}

THE FIX
{fix}

Going by the fix, say in one or two sentences what the bug is: what goes wrong, and because of which code."""
BUG_SCHEMA = _object(real_bug=TEXT)

FOUND = """A code change has this bug:
{bug}

A reviewer who didn't know that left these comments on the change:
{comments}

Does a comment describe this bug, so that a developer who reads it would know what goes wrong and why? Be strict. These
don't count: a comment about something else in the same code, one that is vague ("may cause unexpected behavior"), one
that only says code was changed, removed or is redundant, and one that gets the problem backwards.

First compare each comment with the bug in one sentence. Then give the number of the comment that describes it, or 0."""


def verdict(buggy: str, fixed: str, findings: list[dict]) -> dict:
    """The judge settles what the bug is before it sees any comment, or the comments talk it into agreeing."""
    if not findings:
        return {"found": False, "comparison": "No comments."}
    comments = "\n".join(f"{n}. (line {f['line']}) {f['title']}. {f['detail']} Suggestion: {f['suggestion']}"
                         for n, f in enumerate(findings, 1))
    schema = _object(comparison=TEXT, number={"type": "integer", "enum": list(range(len(findings) + 1))})
    for seed in range(3):
        try:
            bug = ask(BUG.format(change=number_lines(buggy), fix=number_lines(fixed)), BUG_SCHEMA, seed)["real_bug"]
            a = ask(FOUND.format(bug=bug, comments=comments), schema, seed)
            return {"found": a["number"] > 0, "real_bug": bug, "comparison": a["comparison"]}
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
