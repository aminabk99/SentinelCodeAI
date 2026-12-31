"""Turn real bug fixes into training diffs.

The source is SWE-rebench-V2 (https://huggingface.co/datasets/nebius/SWE-rebench-V2,
CC BY 4.0): merged pull requests from open-source projects, each with the issue
it closed. Undoing a fix gives a change that adds a real bug.

Every bug is used twice, as the change that adds it and as the change that fixes
it, and the two are always kept together. A model that learned "code about dates
is suspicious" instead of the bug itself would get one of the two wrong.

Undoing a fix also has a giveaway: the good code is visible as removed lines, and
"put back what was removed" is always right. So the teacher only gets to see the
code as if it were new, with nothing removed, and has to explain the bug itself.
Two thirds of the training examples look like that too; the rest are edits.
"""

import hashlib
import re
from collections import Counter

from evaluation.real_bugs import reverse
from guards import map_added_lines
from reviewer import skip_files

DATASET = "nebius/SWE-rebench-V2"

# The projects in BugsInPy, which the reviewer is tested on, and close relatives.
TEST_PROJECTS = {"ansible", "ansible-base", "black", "cookiecutter", "fastapi", "httpie", "cli", "keras", "tf-keras",
                 "luigi", "matplotlib", "pandas", "pandas-stubs", "geopandas", "pysnooper", "sanic", "scrapy", "spacy",
                 "thefuck", "tornado", "tqdm", "youtube-dl", "yt-dlp", "youtube-dlc"}
TEST_OWNERS = {"ansible", "ansible-collections", "ansible-community", "psf", "httpie", "keras-team", "spotify",
               "matplotlib", "pandas-dev", "cool-rr", "sanic-org", "huge-success", "scrapy", "explosion", "nvbn",
               "tornadoweb", "tqdm", "ytdl-org", "yt-dlp", "cookiecutter", "fastapi", "tiangolo"}

PER_REPO = 6            # so that no project dominates
MAX_CHANGED = 40        # the same limit as the test
MAX_DIFF_CHARS = 5_000
NOT_CODE = re.compile(r"\.(md|rst|txt|json|ya?ml|toml|cfg|ini|lock|svg|csv|html?|css|snap|po|adoc|ipynb)$|(^|/)(CHANGE\w*|NEWS|docs?)(/|$)", re.I)
TEST_FILE = re.compile(r"(^|/)(tests?|__tests__|spec|testing|testdata|fixtures?)/|(^|/)test_|_test\.|\.(test|spec)\.|Tests?\.\w+$", re.I)
COMMENT = re.compile(r"\s*(#|//|/?\*|--\s|%|\"\"\"|''')")


def is_test_project(repo: str) -> bool:
    owner, _, name = repo.lower().partition("/")
    return owner in TEST_OWNERS or name in TEST_PROJECTS


def split_of(repo: str) -> str:
    """"dev" for one project in ten, and always the same ones. A project is never in both."""
    return "dev" if int(hashlib.sha256(repo.lower().encode()).hexdigest(), 16) % 10 == 0 else "train"


def _paths(patch: str) -> list[tuple[str, str]]:
    files = [f for f in re.split(r"(?m)^(?=diff --git )", patch) if f.startswith("diff --git ")]
    return [(f.split("\n", 1)[0].split(" b/")[-1], f) for f in files]


def _code_lines(diff: str, mark: str) -> list[str]:
    return [l[1:] for l in diff.splitlines()
            if l.startswith(mark) and not l.startswith(mark * 3) and l[1:].strip() and not COMMENT.match(l[1:])]


def code_only(patch: str) -> str | None:
    """The one code file a patch changes, or None if the patch is no use here."""
    files = [f for p, f in _paths(patch) if not NOT_CODE.search(p) and not TEST_FILE.search(p)]
    if len(files) != 1 or len(files[0]) > MAX_DIFF_CHARS:
        return None
    diff = files[0].rstrip("\n") + "\n"
    head = diff.split("\n@@ ")[0]
    if re.search(r"(?m)^(rename |copy |new file|deleted file|GIT binary|Binary files)", head) or "\n@@ " not in diff:
        return None
    changed = [l for l in diff.splitlines() if l[:1] in ("+", "-") and not l.startswith(("+++ ", "--- "))]
    # Undone, the fix must leave code to comment on, which is what it removed.
    if len(changed) > MAX_CHANGED or not _code_lines(diff, "-") or skip_files(diff)[0] != diff:
        return None
    return diff


def as_new_code(diff: str) -> str:
    """The same code as if all of it were being added, so the diff gives no hint."""
    out = []
    for hunk in re.split(r"(?m)^(?=@@ )", diff):
        if not (m := re.match(r"@@ -\S+ \+(\d+)(?:,\d+)? @@[^\n]*\n", hunk)):
            out.append(hunk)
            continue
        new = ["+" + l[1:] for l in hunk[m.end():].rstrip("\n").split("\n") if l[:1] not in ("-", "\\")]
        out.append("\n".join([f"@@ -{m[1]},0 +{m[1]},{len(new)} @@", *new]) + "\n")
    return "".join(out)


def pairs(rows) -> list[dict]:
    """One dict per usable bug. buggy and fixed are written as new code, *_edit as edits."""
    taken, out = Counter(), []
    for row in rows:
        repo = row["repo"]
        if is_test_project(repo) or taken[repo] >= PER_REPO or not (fix := code_only(row["patch"] or "")):
            continue
        buggy, fixed = as_new_code(reverse(fix)), as_new_code(fix)
        if not any(map_added_lines(buggy).values()):
            continue
        taken[repo] += 1
        out.append({"id": row["instance_id"], "repo": repo, "split": split_of(repo), "language": row.get("language"),
                    "license": row.get("license"), "buggy": buggy, "fixed": fixed,
                    "buggy_edit": reverse(fix), "fixed_edit": fix,
                    "issue": (row.get("problem_statement") or "")[:3000]})
    return out


def is_bug_fix(row) -> bool:
    """The dataset's own label, where there is one. The teacher checks again later."""
    meta = (row.get("meta") or {}).get("llm_metadata") or {}
    kinds = meta.get("pr_categories") or []
    return not kinds or any("bug" in str(k).lower() for k in kinds)


def load() -> list[dict]:
    from datasets import load_dataset
    wanted = ["instance_id", "repo", "patch", "problem_statement", "language", "license", "meta"]
    rows = load_dataset(DATASET, split="train").select_columns(wanted)
    print(f"{len(rows)} pull requests", Counter(rows["language"]).most_common())
    fixes = rows.filter(is_bug_fix).shuffle(seed=0)
    found = pairs(fixes)
    print(f"{len(fixes)} bug fixes, {len(found)} usable", Counter(p["split"] for p in found),
          Counter(p["language"] for p in found).most_common())
    return found


if __name__ == "__main__":
    import json
    from datasets import load_dataset
    first = load_dataset(DATASET, split="train", streaming=True).take(3)
    for row in first:
        print(json.dumps({k: str(v)[:700] for k, v in row.items()}, indent=1))
    found = load()
    for p in found[:4]:
        print("=" * 80, p["id"], p["buggy"], sep="\n")
