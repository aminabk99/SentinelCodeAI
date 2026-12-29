"""Write the reviews the model should learn to give.

A bigger open model (the teacher, qwen3-coder:30b) gets what a reviewer never
has: the real fix and the bug report. With the answer in hand it explains the
bug the way a reviewer should have.

Many real bugs can't be seen in the change alone, and training on those would
only teach the small model to guess. Asked directly, a teacher who knows the
answer finds nearly every bug obvious. So it first gets three guesses without
the answer, and a bug it doesn't guess is thrown away.

Real pull requests hold few security holes, so the teacher also writes small
examples for common weaknesses, each with a safe version.

    python -m finetune.teach --out data --hours 5

Needs a running Ollama that has the teacher.
"""

import argparse
import difflib
import json
import os
import random
import re
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from evaluation.planted import CASES
from finetune import bugs
from guards import map_added_lines
from reviewer import OLLAMA_URL, SEVERITIES, SYSTEM_PROMPT, number_lines, user_prompt

TEACHER = os.getenv("TEACHER", "qwen3-coder:30b")
KINDS = ("bug", "security", "performance")
TEXT, YES_NO = {"type": "string"}, {"type": "boolean"}
FINDING = {
    "severity": {"type": "string", "enum": list(SEVERITIES)},
    "category": {"type": "string", "enum": list(KINDS)},
    "title": TEXT, "detail": TEXT, "suggestion": TEXT, "summary": TEXT,
}
SEVERITY_GUIDE = """severity: critical = exploitable security hole or data loss; high = a real bug that will misbehave in normal
use; medium = goes wrong only in unusual cases, or a notable slowdown; low = barely matters."""


def _object(**fields) -> dict:
    return {"type": "object", "properties": fields, "required": list(fields)}


EXPLAIN = """A pull request adds a bug to a project. You know the answer: below is the change, the later fix, and the bug report.
Write the comment that a sharp reviewer would have left on the change.

THE CHANGE. Each line is "NUMBER MARK| code". + is an added line, - a removed line, blank is context.
{change}

THE LATER FIX (the reviewer never sees this)
{fix}

THE BUG REPORT (the reviewer never sees this)
{issue}

Answer with one JSON object:
- reasoning: compare the change with the fix. What exactly goes wrong, for which input or in which situation?
- is_bug: true if the change makes the program do something wrong. False if the fix is really a new feature, an API or
  wording change, a refactoring or a version bump.
- line: the NUMBER of the added (+) line where the bug is.
- {severity_guide}
- category: performance only if the sole harm is that it is slow; security only if someone could abuse it; otherwise bug.
- title: the problem in under 12 words.
- detail: one to three sentences: what goes wrong, and when. Name the actual variables and functions.
- suggestion: the concrete change to make.
- summary: one or two sentences: what the change does, and that it has this problem.
- fixed_summary: one sentence that says what the code in THE LATER FIX does, starting with "This change". Describe it as an
  ordinary change: no "fix", "correct", "restore" or "now".

In title, detail, suggestion and summary, write as a reviewer who has seen only THE CHANGE. Never mention a fix, an
issue, a bug report, a test or a user who reported something."""

EXPLAIN_SCHEMA = _object(reasoning=TEXT, is_bug=YES_NO, line={"type": "integer"}, **FINDING,
                         fixed_summary=TEXT)

GUESS = """Here is a change from a pull request. Each line is "NUMBER MARK| code". + is an added line, - a removed line,
blank is context.
{change}

Suppose it contains a bug. Give your three best guesses, most likely first. Each is one sentence that names the line and
says exactly what goes wrong."""

GUESS_SCHEMA = _object(guesses={"type": "array", "items": TEXT, "minItems": 3, "maxItems": 3})

MATCH = """The real bug in a piece of code: {bug}

Three guesses:
{guesses}

Which guess describes that same defect, with the same cause? Answer with its number, or 0 if none does. A guess about the
same line but another problem doesn't count."""

MATCH_SCHEMA = _object(match={"type": "integer", "enum": [0, 1, 2, 3]})

WRITE = """Write one realistic piece of {language} code from {setting}, in two versions that differ only where needed.
The unsafe version has this weakness: {weakness}. The safe version does the same job without it.

Rules: 10 to 30 lines each, complete functions with their imports, natural names, and no comments that hint at the
weakness or at safety. The safe version must really be safe and correct.

Answer with one JSON object:
- path: a believable file path
- unsafe: the code of the unsafe version
- safe: the code of the safe version
- bad_line: the exact line of the unsafe version where the weakness is
- {severity_guide}
- category: performance only if the sole harm is that it is slow; security only if someone could abuse it; otherwise bug.
- title: the problem in under 12 words.
- detail: one to three sentences: what an attacker or an unlucky user can cause, and how. Name the actual variables.
- suggestion: the concrete change to make.
- summary: one or two sentences: what the code does, and that it has this problem.
- safe_summary: one sentence that says what the code does, starting with "This change". Don't mention safety.
In detail, suggestion and summary, never mention that there are two versions."""

WRITE_SCHEMA = _object(path=TEXT, unsafe=TEXT, safe=TEXT, bad_line=TEXT, **FINDING, safe_summary=TEXT)

# From the CWE Top 25 and the OWASP Top 10, plus mistakes that are as common.
WEAKNESSES = [
    "SQL injection", "NoSQL injection", "OS command injection", "code injection through eval or a template",
    "path traversal", "cross-site scripting", "server-side request forgery", "open redirect",
    "unsafe deserialization", "XML external entities", "a password or API key written in the code",
    "a missing authorization check", "a user can read another user's record by changing an id",
    "a weak hash for passwords", "a predictable random token", "TLS certificate checks turned off",
    "a secret or personal data written to the log", "unrestricted file upload", "mass assignment of request fields",
    "a race condition between a check and its use", "a resource that is never closed on an error",
    "an error that is caught and silently ignored", "a query inside a loop where one query would do",
    "a regular expression that can take exponential time",
]
LANGUAGES = ["Python", "JavaScript", "TypeScript", "Java", "Go", "PHP", "C#", "Ruby"]
SETTINGS = ["an online shop", "a hospital booking system", "a chat server", "a file sharing service", "a build tool",
            "a school portal", "a payment service", "a monitoring agent", "a game backend", "a blog engine",
            "a warehouse system", "a travel site"]

LEAK = re.compile(r"\b(the|this|later|actual|proposed) (fix|patch|bug report)\b|\bbug report|\bissue #?\d|\bfixed version"
                  r"|\b(un)?safe version|\bupstream\b|\b(was|were|been|as) reported\b|\breviewer\b", re.I)


def ask(prompt: str, schema: dict, seed: int = 0) -> dict:
    r = requests.post(f"{OLLAMA_URL}/api/generate", timeout=900, json={
        "model": TEACHER, "prompt": prompt, "stream": False, "format": schema,
        "options": {"temperature": 0.3 if schema is EXPLAIN_SCHEMA else 0.9, "seed": seed,
                    "num_ctx": 8192, "num_predict": 1800}})
    r.raise_for_status()
    return json.loads(r.json()["response"])


ASIDE = re.compile(r",? (similar to|matching|like|as|to match)\b[^.,;]*\bthe (later )?fix\b[^.;]*")     # "..., as done in the fix"


def _good_text(a: dict) -> bool:
    words = " ".join(a[k] for k in ("title", "detail", "suggestion", "summary"))
    return not LEAK.search(words) and all(len(a[k].strip()) > 8 for k in ("title", "detail", "suggestion")) \
        and len(a["title"]) < 110 and len(words) < 1500


def _review(summary: str, findings: list[dict]) -> dict:
    return {"summary": summary.strip(), "findings": findings}


def _finding(path: str, line: int, a: dict) -> dict:
    return {"file": path, "line": line, **{k: a[k].strip() for k in ("severity", "category", "title", "detail", "suggestion")}}


def can_be_seen(change: str, a: dict) -> bool:
    """Does the teacher find the bug when it isn't told the answer?"""
    guesses = ask(GUESS.format(change=number_lines(change)), GUESS_SCHEMA)["guesses"]
    listed = "\n".join(f"{n}. {g}" for n, g in enumerate(guesses, 1))
    return ask(MATCH.format(bug=f"{a['title']}. {a['detail']}", guesses=listed), MATCH_SCHEMA)["match"] > 0


def explain(pair: dict) -> dict:
    """Add the two reviews to a real pair, or say why it was dropped."""
    a = ask(EXPLAIN.format(change=number_lines(pair["buggy"]), fix=number_lines(pair["fixed_edit"]),
                           issue=pair["issue"], severity_guide=SEVERITY_GUIDE), EXPLAIN_SCHEMA)
    a["suggestion"] = ASIDE.sub("", a["suggestion"])
    (path, lines), = map_added_lines(pair["buggy"]).items()
    dropped = ("not a bug" if not a["is_bug"] else "wrong line" if a["line"] not in lines else
               "bad text" if not _good_text(a) else None if can_be_seen(pair["buggy"], a) else "can't be seen")
    edit = zlib.crc32(pair["id"].encode()) % 3 == 0 and a["line"] in map_added_lines(pair["buggy_edit"])[path]
    old, new = pair.pop("buggy_edit"), pair.pop("fixed_edit")
    if edit:
        pair = {**pair, "buggy": old, "fixed": new}
    return {**pair, "style": "edit" if edit else "new", "dropped": dropped, "reasoning": a["reasoning"],
            "buggy_review": _review(a["summary"], [_finding(path, a["line"], a)]),
            "fixed_review": _review(a["fixed_summary"], [])}


def _new_file(path: str, code: str) -> str:
    body = "".join(difflib.unified_diff([], code.rstrip("\n").splitlines(keepends=True), "/dev/null", f"b/{path}"))
    return f"diff --git a/{path} b/{path}\n{body}\n"


def _like_the_test(code: str) -> bool:
    """True if a written example comes close to one of the planted test cases."""
    ours = {l.strip() for l in code.splitlines() if len(l.strip()) > 12}
    return any(len(ours & {l.strip() for x in (c.bug, c.fix) for l in c.code.replace("@@", x).splitlines()}) >= 2
               for c in CASES)


def write(job: tuple) -> dict:
    """One made-up security example, or the reason it was dropped."""
    i, weakness, language, setting = job
    a = ask(WRITE.format(weakness=weakness, language=language, setting=setting, severity_guide=SEVERITY_GUIDE),
            WRITE_SCHEMA, seed=i)
    path = re.sub(r"[^\w./-]", "", a["path"]).lstrip("/") or "app"
    hits = [n for n, l in enumerate(a["unsafe"].splitlines(), 1) if l.strip() and l.strip() == a["bad_line"].strip()]
    dropped = ("wrong line" if len(hits) != 1 else "bad text" if not _good_text(a) else
               "not a program" if len(a["unsafe"].strip().splitlines()) < 5 or bugs.NOT_CODE.search(path) else
               "same code" if a["unsafe"].strip() == a["safe"].strip() else
               "like the test" if _like_the_test(a["unsafe"] + "\n" + a["safe"]) else None)
    return {"id": f"written-{i}", "repo": "written", "split": "train", "language": language, "style": "written",
            "weakness": weakness, "dropped": dropped,
            "buggy": _new_file(path, a["unsafe"]), "fixed": _new_file(path, a["safe"]),
            "buggy_review": _review(a["summary"], [_finding(path, (hits or [0])[0], a)]),
            "fixed_review": _review(a["safe_summary"], [])}


def writing_jobs(per_weakness: int) -> list[tuple]:
    rng = random.Random(0)
    return [(i, w, rng.choice(LANGUAGES), rng.choice(SETTINGS))
            for i, w in enumerate(w for w in WEAKNESSES for _ in range(per_weakness))]


def chat(diff: str, review: dict) -> dict:
    return {"messages": [{"role": "system", "content": SYSTEM_PROMPT},
                         {"role": "user", "content": user_prompt(diff)},
                         {"role": "assistant", "content": json.dumps(review, ensure_ascii=False)}]}


def _merge(sides: list[tuple[str, dict]]) -> dict:
    """Several changes as one pull request, so that "one bug or none" isn't what gets learned."""
    paths = [p for diff, _ in sides for p in map_added_lines(diff)]
    if len(set(paths)) < len(paths):
        return chat(*sides[0])
    return chat("".join(d for d, _ in sides), _review(" ".join(r["summary"] for _, r in sides),
                                                      [f for _, r in sides for f in r["findings"]]))


def examples(pairs: list[dict], merged: float = 0.2) -> list[dict]:
    """Training conversations: the buggy and the fixed side of every pair."""
    rng = random.Random(0)
    sides = [(p[k], p[f"{k}_review"]) for p in pairs for k in ("buggy", "fixed")]
    rng.shuffle(sides)
    out = []
    while sides:
        n = rng.choice((2, 3)) if rng.random() < merged else 1
        taken, sides = sides[:n], sides[n:]
        while len(taken) > 1 and sum(len(d) for d, _ in taken) > 7_000:
            sides.insert(0, taken.pop())
        out.append(_merge(taken) if len(taken) > 1 else chat(*taken[0]))
    return out


def run(function, jobs: list, deadline: float, log, workers: int) -> list[dict]:
    done, start = [], time.time()

    def one(job):
        if time.time() > deadline:
            return None
        try:
            return function(job)
        except Exception as e:      # one bad answer must not end a run of hours
            return {"dropped": f"error: {type(e).__name__}"}

    with ThreadPoolExecutor(workers) as pool:
        for result in pool.map(one, jobs):
            if result is None:
                continue
            done.append(result)
            log.write(json.dumps(result, ensure_ascii=False) + "\n")
            log.flush()
            if len(done) % 50 == 0:
                kept = sum(not r["dropped"] for r in done)
                print(f"{function.__name__}: {len(done)} of {len(jobs)}, kept {kept}, {time.time() - start:.0f}s", flush=True)
    return done


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--hours", type=float, default=5)
    parser.add_argument("--limit", type=int, help="use only this many real pairs")
    parser.add_argument("--written", type=int, default=15, help="examples per weakness")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--dev", type=int, default=150, help="real pairs to try for the dev set")
    parser.add_argument("--keep-all", action="store_true", help="for the tiny test run, whose teacher is hopeless")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + args.hours * 3600

    real = bugs.load()
    dev = [p for p in real if p["split"] == "dev"][:args.dev]   # first, so that a run cut short still has it all
    real = dev + [p for p in real if p["split"] == "train"]
    with open(args.out / "all.jsonl", "w") as log:
        done = run(write, writing_jobs(args.written), deadline, log, args.workers)
        done += run(explain, real[:args.limit], deadline, log, args.workers)

    reasons = {}
    for r in done:
        key = f"{r.get('style', '?')}: {r['dropped'] or 'kept'}"
        reasons[key] = reasons.get(key, 0) + 1
    kept = [r for r in done if not r["dropped"] or args.keep_all and "buggy_review" in r]
    train, dev = ([r for r in kept if r["split"] == s] for s in ("train", "dev"))
    rows = examples(train)
    (args.out / "train.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    (args.out / "dev.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in dev))
    print(json.dumps({"outcomes": dict(sorted(reasons.items())), "train pairs": len(train),
                      "train examples": len(rows), "dev pairs": len(dev)}, indent=1))


if __name__ == "__main__":
    main()
