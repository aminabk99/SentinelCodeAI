"""Original against fine-tuned, with an honest margin of error.

Reads evaluation/results/finetune, in which each model reviewed every bug and
its correct version three times, or result files from evaluation.run. The gap is how much more often a
model comments on the bug than on the correct version. Its range is a 95%
bootstrap interval over the bugs: if it includes 0, the gap could be luck.

The second table is from finetune.diagnose: given a bug and its correct version,
how often a model flags the bug more often. Ties count as half; 50% is guessing.

    python -m finetune.compare [results.json ...]
"""

import gzip
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

from reviewer import is_minor

SAVED = Path(__file__).parent.parent / "evaluation/results/finetune"
MEASURES = {
    "comment": lambda findings: any(not is_minor(f) for f in findings),
    "high or critical": lambda findings: any(f["severity"] in ("high", "critical") for f in findings),
}


def interval(values: list[float], draws: int = 4_000) -> tuple[float, float]:
    rng, n = random.Random(0), len(values)
    means = sorted(sum(rng.choices(values, k=n)) / n for _ in range(draws))
    return means[int(draws * 0.025)], means[int(draws * 0.975)]


def rates(rows: list[dict], measure) -> list[tuple[float, float]]:
    """For every bug, how often its buggy and its correct version were flagged."""
    by_bug = defaultdict(list)
    for r in rows:
        by_bug[r["id"]].append((measure(r["bug"]), measure(r["fixed"])))
    return [tuple(sum(side) / len(runs) for side in zip(*runs)) for runs in by_bug.values()]


def table(rows: list[dict]) -> str:
    groups = defaultdict(list)
    for r in rows:
        groups[r["set"], r["model"]].append(r)
    out = ["| Bugs | Counts as flagged | Model | Bug flagged | Correct version flagged | Gap | 95% range |",
           "|---|---|---|---|---|---|---|"]
    for name in dict.fromkeys(s for s, _ in groups):
        for label, measure in MEASURES.items():
            for model in (m for s, m in groups if s == name):
                pairs = rates(groups[name, model], measure)
                bug, fixed = (100 * sum(side) / len(pairs) for side in zip(*pairs))
                low, high = interval([b - f for b, f in pairs])
                out.append(f"| {name} | {label} | {'fine-tuned' if model.startswith('sentinel') else 'original'} "
                           f"| {bug:.0f}% | {fixed:.0f}% | {bug - fixed:+.0f} | {100 * low:+.0f} to {100 * high:+.0f} |")
    return "\n".join(out)


def diagnosis(results: dict) -> str:
    out = ["| Model | Bugs | Picks the buggy one | 95% range |", "|---|---|---|---|"]
    for name, cases in results.items():
        model, bugs = name.split(" | ")
        picks = []
        for case in cases.values():
            bug, fixed = (sum(case[side]) / len(case[side]) for side in ("bug", "fixed"))
            picks.append((bug > fixed) + (bug == fixed) / 2)
        low, high = interval(picks)
        out.append(f"| {model} | {bugs} | {100 * sum(picks) / len(picks):.0f}% | {100 * low:.0f}% to {100 * high:.0f}% |")
    return "\n".join(out)


def main(files: list[str]) -> None:
    if files:
        runs = [json.loads(Path(f).read_text()) for f in files]
        print(table([{"set": d["set"], "model": d["model"], "id": r["id"], "bug": r["bug"]["findings"],
                      "fixed": r["fixed"]["findings"]} for d in runs for r in d["results"]]))
        return
    with gzip.open(SAVED / "answers.jsonl.gz", "rt") as f:
        print(table([json.loads(line) for line in f]))
    print()
    print(diagnosis(json.loads((SAVED / "diagnosis.json").read_text())))


if __name__ == "__main__":
    main(sys.argv[1:])
