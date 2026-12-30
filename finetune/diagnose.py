"""Can a model tell a bug from its fix at all?

A model that comments on everything "catches" every bug, and one that never
comments raises no false alarm. What matters is the gap: how much more often it
speaks up on the buggy version than on the correct one. Each model answers every
case several times with more randomness than usual, so that "sometimes flags it"
counts for something.

    python -m finetune.diagnose --bugsinpy path --out out.json MODEL:RUNS[:think] ...

With :think the model writes down what the code does before it decides.
"""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from evaluation.run import planted_cases, real_cases
from guards import filter_findings
from reviewer import OLLAMA_URL, RESPONSE_SCHEMA, SYSTEM_PROMPT, is_minor, normalize_review, parse_json, user_prompt

THINK = """

Before the summary, add a first field "analysis" to the JSON object. In it, go through the added code step by step: what
each part does, for which inputs it could go wrong, and whether it really does. Then report only what you confirmed."""
THINK_SCHEMA = {**RESPONSE_SCHEMA, "required": ["analysis", *RESPONSE_SCHEMA["required"]],
                "properties": {"analysis": {"type": "string"}, **RESPONSE_SCHEMA["properties"]}}


def flags(model: str, diff: str, think: bool, seed: int) -> dict:
    r = requests.post(f"{OLLAMA_URL}/api/generate", timeout=900, json={
        "model": model, "system": SYSTEM_PROMPT + (THINK if think else ""), "prompt": user_prompt(diff), "stream": False,
        "format": THINK_SCHEMA if think else RESPONSE_SCHEMA,
        "options": {"temperature": 0.8, "seed": seed, "num_predict": 2000, "num_ctx": 8192}})
    r.raise_for_status()
    try:
        findings = filter_findings(normalize_review(parse_json(r.json()["response"]))["findings"], diff)[0]
    except ValueError:
        return {"flagged": False, "failed": True}
    return {"flagged": any(not is_minor(f) for f in findings), "findings": findings}


def summary(cases: dict) -> str:
    rate = lambda side: [sum(x["flagged"] for x in c[side]) / len(c[side]) for c in cases.values()]
    bug, fixed = rate("bug"), rate("fixed")
    # The chance that the buggy version of a pair gets flagged more often than its own fix; a tie is half.
    order = sum((b > f) + (b == f) / 2 for b, f in zip(bug, fixed)) / len(bug)
    return f"flags {100 * sum(bug) / len(bug):.0f}% of bugs, {100 * sum(fixed) / len(fixed):.0f}% of fixes, picks the buggy one {100 * order:.0f}%"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("models", nargs="+")
    parser.add_argument("--bugsinpy", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    sets = {"planted": list(planted_cases()), "fresh as new code": list(real_cases(args.bugsinpy, 2, 10, True))}
    out = {}
    for spec in args.models:
        think = spec.endswith(":think")
        model, runs = spec.removesuffix(":think").rsplit(":", 1)
        for name, cases in sets.items():
            jobs = [(c[0], side, diff, seed) for seed in range(int(runs)) for c in cases for side, diff in (("bug", c[1]), ("fixed", c[2]))]
            with ThreadPoolExecutor(6) as pool:
                answers = pool.map(lambda j: flags(model, j[2], think, j[3]), jobs)
            result = {c[0]: {"bug": [], "fixed": []} for c in cases}
            for (case, side, _, _), answer in zip(jobs, answers):
                result[case][side].append(answer)
            out[f"{spec} | {name}"] = result
            print(f"RESULT {spec} | {name}: {summary(result)}", flush=True)
            args.out.write_text(json.dumps(out))


if __name__ == "__main__":
    main()
