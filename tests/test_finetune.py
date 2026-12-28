"""The before-and-after scores are only fair if no test project is trained on."""
import json

from evaluation import real_bugs
from finetune import bugs, teach
from guards import map_added_lines

FIX = ("diff --git a/src/x.py b/src/x.py\n--- a/src/x.py\n+++ b/src/x.py\n@@ -5,3 +5,4 @@ def f():\n"
       " a\n-bug\n+good\n+more\n c\n")


def _row(n=0, repo="someone/thing", patch=FIX):
    return {"instance_id": f"{repo}-{n}", "repo": repo, "patch": patch, "problem_statement": "It breaks."}


def test_test_projects_are_never_used():
    for repo in ("pandas-dev/pandas", "someone/youtube-dl", "yt-dlp/yt-dlp", "Textualize/tqdm", "psf/black"):
        assert bugs.pairs([_row(repo=repo)]) == []
    assert len(bugs.pairs([_row()])) == 1


def test_a_project_is_only_ever_in_one_split_and_cannot_dominate():
    found = bugs.pairs([_row(n) for n in range(20)])
    assert len(found) == bugs.PER_REPO and len({p["split"] for p in found}) == 1


def test_only_single_file_code_changes_are_used():
    docs = FIX.replace("src/x.py", "docs/x.md")
    assert bugs.code_only(docs + FIX) == FIX
    assert bugs.code_only(docs) is None
    assert bugs.code_only(FIX + FIX.replace("x.py", "y.py")) is None
    assert bugs.code_only(FIX.replace("-bug\n", "").replace("-5,3", "-5,2")) is None


def test_new_code_shows_no_removed_lines_and_keeps_line_numbers():
    new = bugs.as_new_code(real_bugs.reverse(FIX))
    assert "good" not in new and "\n-bug" not in new
    assert map_added_lines(new) == {"src/x.py": {5, 6, 7}}


def test_several_changes_become_one_review_with_all_their_findings():
    pair = {f"{k}_review": {"summary": k, "findings": [{"file": k}] if k == "buggy" else []} for k in ("buggy", "fixed")}
    pairs = [{**pair, "buggy": FIX.replace("x.py", f"b{n}.py"), "fixed": FIX.replace("x.py", f"f{n}.py")} for n in range(30)]
    answers = [json.loads(e["messages"][-1]["content"]) for e in teach.examples(pairs, merged=0.5)]
    assert len(answers) < 60 and sum(len(a["findings"]) for a in answers) == 30
