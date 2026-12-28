# evaluation/run.py
"""Measure what the reviewer catches, misses and wrongly flags.

Every case is reviewed twice: once as a pull request that adds a bug, and once
as the correct version of the same change. Flagging both is not a catch worth
much, so the report counts them separately.

    python -m evaluation.run planted --out results.json
    python -m evaluation.run real --bugsinpy path/to/BugsInPy --out results.json
    python -m evaluation.run fresh --bugsinpy path/to/BugsInPy --out results.json
    python -m evaluation.run report results-*.json

"fresh" is a second set of BugsInPy bugs, picked after the prompt was written
and used to compare the fine-tuned model with the original. With --as-new its
diffs show only added code, so the removed good code can't give the bug away.

Needs a running Ollama. The model is OLLAMA_MODEL.
"""

import argparse
import difflib
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from evaluation import real_bugs
from evaluation.planted import CASES
from finetune.bugs import as_new_code
from guards import map_added_lines
from pipeline import analyze
from reviewer import MODEL, is_minor

BLOCKING = ("critical", "high")     # what fails the check with fail-on: high


def _diff(path: str, before: str, after: str) -> str:
    old, new = before.splitlines(keepends=True), after.splitlines(keepends=True)
    body = "".join(difflib.unified_diff(old, new, f"a/{path}" if before else "/dev/null", f"b/{path}"))
    return f"diff --git a/{path} b/{path}\n{body}"


def planted_cases():
    for c in CASES:
        head = c.before + c.code.split("@@")[0]
        first = head.count("\n") + 1
        lines = range(first - 1, first + c.bug.count("\n") + 2)     # one line of slack
        buggy, fixed = (_diff(c.path, c.before, c.before + c.code.replace("@@", x)) for x in (c.bug, c.fix))
        yield c.id, buggy, fixed, set(lines), c.words


def real_cases(root: Path, first: int = 0, last: int = real_bugs.PER_PROJECT, as_new: bool = False):
    for case_id, buggy, fixed in real_bugs.load(root, first, last):
        if as_new:
            buggy, fixed = as_new_code(buggy), as_new_code(fixed)
        lines = set().union(*map_added_lines(buggy).values())
        yield case_id, buggy, fixed, lines, None


def _review(diff: str) -> dict:
    start = time.time()
    review = analyze(diff)
    return {"seconds": round(time.time() - start, 1), "complete": review["complete"],
            "summary": review["summary"], "findings": review["findings"], "dropped": review["dropped"]}


def _blocks(finding: dict) -> bool:
    return finding["severity"] in BLOCKING


def evaluate(cases, workers: int = 1) -> list[dict]:
    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(lambda case: _evaluate(*case), cases))


def _evaluate(case_id, buggy, fixed, lines, words) -> dict:
    bug, ok = _review(buggy), _review(fixed)
    named = [f for f in bug["findings"]
             if words and re.search(words, f"{f['title']} {f['detail']} {f['suggestion']}", re.I)]
    hits = [f for f in (named if words else bug["findings"]) if f["line"] in lines]
    r = {
        "id": case_id, "bug": bug, "fixed": ok,
        "named": bool(named),
        "caught": bool(hits),
        "blocked": any(map(_blocks, hits)),
        "false_alarm": any(map(_blocks, ok["findings"])),
        "commented_on_fixed": any(not is_minor(f) for f in ok["findings"]),
    }
    print(f"{case_id:24} caught={r['caught']!s:5} blocked={r['blocked']!s:5} "
          f"false_alarm={r['false_alarm']!s:5} {bug['seconds']}s {ok['seconds']}s", flush=True)
    return r


def report(paths: list[str]) -> str:
    rows = ["| Bugs | Model | Named, any line | Right line | Failed the check | Fixed version wrongly failed | Fixed version got a comment | Not reviewed | Median time |",
            "|---|---|---|---|---|---|---|---|---|"]
    for path in paths:
        data = json.loads(Path(path).read_text())
        rs, n = data["results"], len(data["results"])
        reviews = [x for r in rs for x in (r["bug"], r["fixed"])]
        times = sorted(x["seconds"] for x in reviews)
        cells = [f"{sum(r[k] for r in rs)} of {n}" for k in ("named", "caught", "blocked", "false_alarm", "commented_on_fixed")]
        if data["set"] != "planted":
            cells[0] = "needs a reader"     # there is no word list to check a real bug against
        failed = sum(not x["complete"] for x in reviews)
        rows.append(f"| {data['set']} | {data['model']} | " + " | ".join(cells)
                    + f" | {failed} of {len(reviews)} | {times[len(times) // 2]:.0f}s |")
    return "\n".join(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("what", choices=("planted", "real", "fresh", "report"))
    parser.add_argument("files", nargs="*")
    parser.add_argument("--bugsinpy", type=Path)
    parser.add_argument("--as-new", action="store_true")
    parser.add_argument("--workers", type=int, default=1, help="reviews at once; the times then mean little")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.what == "report":
        print(report(args.files))
        return 0
    if args.what != "planted" and not args.bugsinpy:
        parser.error(f"{args.what} needs --bugsinpy, the path to a clone of soarsmu/BugsInPy")
    if not args.out:
        parser.error("--out is required")
    first, last = (2, 10) if args.what == "fresh" else (0, real_bugs.PER_PROJECT)
    cases = planted_cases() if args.what == "planted" else real_cases(args.bugsinpy, first, last, args.as_new)
    name = args.what + (" as new code" if args.as_new else "")
    data = {"set": name, "model": MODEL, "results": evaluate(cases, args.workers)}
    args.out.write_text(json.dumps(data, indent=1, ensure_ascii=False))
    print(report([args.out]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
