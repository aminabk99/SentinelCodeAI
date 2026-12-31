# evaluation/real_bugs.py
"""Real bugs from open-source Python projects, taken from the BugsInPy dataset.

BugsInPy (https://github.com/soarsmu/BugsInPy) stores the commit that fixed each
bug. Undoing that fix gives a change that puts the real bug back, which is what
the reviewer is shown.

The bugs are chosen by rule, not by hand: from each project, the first
PER_PROJECT bugs (by number) whose fix touches one file, changes at most
MAX_CHANGED lines, and leaves at least one line for a comment when undone.
A bug whose fix only adds lines can't be used, because a reviewer that comments on
added lines has nothing to comment on.
"""

import re
from pathlib import Path

PER_PROJECT = 2
MAX_CHANGED = 40


def reverse(patch: str) -> str:
    """The diff that undoes `patch`."""
    out, added, removed = [], [], []

    def flush():
        out.extend(removed + added)
        added.clear()
        removed.clear()

    path = ""
    for line in patch.splitlines():
        if line.startswith("diff --git "):
            flush()
            path = line.split(" b/")[-1]
            out.append(line)
        elif m := re.match(r"@@ -(\S+) \+(\S+) @@(.*)", line):
            flush()
            out.append(f"@@ -{m[2]} +{m[1]} @@{m[3]}")
        elif line.startswith("--- "):
            out.append(f"--- a/{path}")
        elif line.startswith("+++ "):
            out.append(f"+++ b/{path}")
        elif line.startswith("+"):
            removed.append("-" + line[1:])
        elif line.startswith("-"):
            added.append("+" + line[1:])
        else:
            flush()
            out.append(line)
    flush()
    return "\n".join(out) + "\n"


def _usable(patch: str) -> bool:
    body = [l for l in patch.splitlines() if l[:1] in "+-" and not l.startswith(("+++", "---"))]
    code = [l for l in body if l.startswith("-") and l[1:].strip() and not l[1:].strip().startswith("#")]
    return patch.count("diff --git ") == 1 and len(body) <= MAX_CHANGED and bool(code)


def load(root: Path, first: int = 0, last: int = PER_PROJECT):
    """Yield (id, diff that adds the bug, diff that fixes it).

    first and last pick other bugs by the same rule: 2 and 10 give each
    project's third to tenth usable bug.
    """
    for project in sorted((root / "projects").iterdir(), key=lambda p: p.name.lower()):
        taken = 0
        for bug in sorted((project / "bugs").glob("[0-9]*"), key=lambda p: int(p.name)):
            patch = (bug / "bug_patch.txt").read_text(encoding="utf-8", errors="replace")
            if taken < last and _usable(patch):
                taken += 1
                if taken > first:
                    yield f"{project.name}-{bug.name}", reverse(patch), patch
