"""Original against fine-tuned, with an honest margin of error.

Each model reviews every bug several times, because the same model gives
different answers on different runs. The range is a 95% bootstrap interval over
the bugs: if it includes 0, the difference could be luck.

    python -m finetune.compare results/*.json
"""

import json
import random
import sys
from collections import defaultdict
from pathlib import Path

MEASURES = {
    "Described the bug": lambda r: r["judge"]["found"],
    "Described it and failed the check (fail-on: high)": lambda r: r["judge"]["found"] and r["blocked"],
    "Correct version wrongly failed (fail-on: high)": lambda r: r["false_alarm"],
    "Correct version got a comment": lambda r: r["commented_on_fixed"],
    "Not reviewed": lambda r: not (r["bug"]["complete"] and r["fixed"]["complete"]),
}


def interval(differences: list[float], draws: int = 5_000) -> tuple[float, float]:
    rng, n = random.Random(0), len(differences)
    means = sorted(sum(rng.choices(differences, k=n)) / n for _ in range(draws))
    return means[int(draws * 0.025)], means[int(draws * 0.975)]


def table(paths: list[str]) -> str:
    runs = defaultdict(lambda: defaultdict(list))       # set -> model -> runs
    for path in paths:
        data = json.loads(Path(path).read_text())
        runs[data["set"]][data["model"]].append({r["id"]: r for r in data["results"]})
    out = []
    for name, models in runs.items():
        tuned = next(m for m in models if m.startswith("sentinel"))
        base = next(m for m in models if m != tuned)
        ids = list(models[base][0])
        out += [f"### {name}: {len(ids)} bugs, {len(models[base])} runs of each model", "",
                "| | Original | Fine-tuned | Difference | 95% range |", "|---|---|---|---|---|"]
        for label, measure in MEASURES.items():
            rate = {m: [sum(bool(measure(run[i])) for run in models[m]) / len(models[m]) for i in ids] for m in (base, tuned)}
            change = [t - b for b, t in zip(rate[base], rate[tuned])]
            low, high = interval(change)
            mean = lambda xs: 100 * sum(xs) / len(xs)
            out.append(f"| {label} | {mean(rate[base]):.0f}% | {mean(rate[tuned]):.0f}% | {mean(change):+.0f} "
                       f"| {100 * low:+.0f} to {100 * high:+.0f} |")
        out.append("")
    return "\n".join(out)


if __name__ == "__main__":
    print(table(sys.argv[1:]))
