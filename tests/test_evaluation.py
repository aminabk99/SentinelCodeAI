"""The answer key must point at real lines, or the published numbers mean nothing."""
import json

import reviewer
from evaluation import real_bugs, run
from evaluation.planted import CASES
from guards import map_added_lines


def test_every_planted_bug_is_on_an_added_line():
    cases = list(run.planted_cases())
    assert len({c[0] for c in cases}) == len(CASES)
    for case, (case_id, buggy, fixed, lines, _) in zip(CASES, cases):
        added = map_added_lines(buggy)[case.path]
        text = {n: l for n, l in enumerate((case.before + case.code.replace("@@", case.bug)).split("\n"), 1)}
        bug_lines = {n for n in lines if text.get(n) in case.bug.split("\n")}
        assert len(bug_lines) >= len(case.bug.split("\n")) and bug_lines <= added, case_id
        assert buggy != fixed


def test_a_comment_about_something_else_is_not_a_catch(monkeypatch):
    def answer(title):
        return json.dumps({"summary": "", "findings": [
            {"file": "shop/orders.py", "line": 4, "severity": "high", "category": "bug", "title": title}]})

    case = [c for c in run.planted_cases() if c[0] == "sql-injection"]
    monkeypatch.setattr(reviewer, "_ask_model", lambda *a, **k: answer("SQL injection"))
    assert run.evaluate(case)[0]["caught"]
    monkeypatch.setattr(reviewer, "_ask_model", lambda *a, **k: answer("Missing docstring"))
    result = run.evaluate(case)[0]
    assert not result["caught"] and result["false_alarm"]


def test_reversing_a_fix_restores_the_bug():
    fix = ("diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -5,3 +5,4 @@ def f():\n"
           " a\n-bug\n+good\n+more\n c\n")
    undone = real_bugs.reverse(fix)
    assert "@@ -5,4 +5,3 @@ def f():\n a\n-good\n-more\n+bug\n c\n" in undone
    assert map_added_lines(undone) == {"x.py": {6}}
    assert real_bugs.reverse(undone) == fix
