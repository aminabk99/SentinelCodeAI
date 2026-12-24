"""The Action's exit code is the pull request's pass or fail."""
import json

import pytest

import action
import pipeline
import reviewer
from github_client import check_conclusion
from tests.conftest import SAMPLE_DIFF


def _answer(*severities):
    return json.dumps({"summary": "s", "findings": [
        {"file": "app.py", "line": 2, "severity": s, "category": "security", "title": "Hardcoded password",
         "detail": "d", "suggestion": "f"} for s in severities]})


@pytest.fixture
def run(monkeypatch, tmp_path):
    def _run(answer, fail_on="high", diff=SAMPLE_DIFF):
        event, summary = tmp_path / "event.json", tmp_path / "summary.md"
        event.write_text(json.dumps({"pull_request": {"number": 1, "head": {"sha": "abc"}}}))
        monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
        monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
        monkeypatch.setenv("GITHUB_TOKEN", "t")
        monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
        monkeypatch.setenv("SENTINEL_FAIL_ON", fail_on)
        monkeypatch.setattr(pipeline, "get_pr_diff", lambda *a: diff)
        # A fork's read-only token: neither kind of comment can be posted.
        monkeypatch.setattr(pipeline, "upsert_summary_comment", lambda *a: False)
        monkeypatch.setattr(pipeline, "post_inline_comments", lambda *a: False)
        monkeypatch.setattr(reviewer, "_ask_model", lambda *a, **k: answer)
        code = action.main()
        return code, summary.read_text() if summary.exists() else ""
    return _run


def test_blocking_finding_fails_and_is_reported_without_comment_access(run):
    code, summary = run(_answer("critical"))
    assert code == 1 and "Hardcoded password" in summary


def test_clean_passes_and_unusable_answer_fails(run):
    assert run(_answer())[0] == 0
    assert run("not json")[0] == 1
    assert run("not json", fail_on="never")[0] == 1


def test_fail_on_moves_the_threshold(run):
    assert run(_answer("medium"))[0] == 0
    assert run(_answer("medium"), fail_on="medium")[0] == 1
    assert run(_answer("critical"), fail_on="never")[0] == 0
    assert run(_answer(), fail_on="hihg")[0] == 1
    assert check_conclusion([{"severity": "high"}], fail_on="critical")[0] == "neutral"


def test_lock_files_are_skipped_and_named(run):
    lock = ("diff --git a/web/package-lock.json b/web/package-lock.json\n--- a/web/package-lock.json\n"
            "+++ b/web/package-lock.json\n@@ -0,0 +1 @@\n+" + "x" * 50_000 + "\n")
    code, summary = run(_answer(), diff=lock + SAMPLE_DIFF)
    assert code == 0 and "`web/package-lock.json`" in summary


def test_code_cannot_pose_as_a_lock_file():
    diff = SAMPLE_DIFF.replace(" x = 1", "+++ b/yarn.lock\n x = 1")
    assert reviewer.skip_files(diff) == (diff, [])


def test_lines_are_numbered_for_the_model():
    text = reviewer.number_lines(SAMPLE_DIFF)
    assert "FILE: app.py" in text and '    2 +| password = "hunter2"' in text
    assert "    5  | x = 1" in text


def _second_answer(monkeypatch, second):
    """The first call returns a finding; the second is asked to confirm it."""
    def ask(code, *args, question="", **kwargs):
        return second() if question else _answer("critical")
    monkeypatch.setattr(reviewer, "_ask_model", ask)


def test_a_doubted_finding_is_shown_but_does_not_block(run, monkeypatch):
    run(_answer())
    _second_answer(monkeypatch, lambda: '{"reasoning": "no", "correct": false}')
    assert action.main() == 0
    result = pipeline.review_pull_request("o", "r", 1, "sha", "t")
    assert result.conclusion == "neutral" and not result.findings
    assert "Hardcoded password" in result.report and "No issues found" not in result.report


def test_a_finding_stands_if_it_cannot_be_checked(run, monkeypatch):
    def timeout():
        raise reviewer.requests.Timeout()

    run(_answer())
    _second_answer(monkeypatch, timeout)
    assert action.main() == 1


def test_excerpt_is_from_the_right_file():
    other = SAMPLE_DIFF.replace("app.py", "other.py").replace("hunter2", "elsewhere")
    text = reviewer.excerpt(other + SAMPLE_DIFF, "app.py", 2)
    assert "hunter2" in text and "elsewhere" not in text


def test_ignored_files_are_skipped_and_named(run, monkeypatch):
    monkeypatch.setenv("SENTINEL_IGNORE", "fixtures/* app.py")
    code, summary = run(_answer("critical"))
    assert code == 0 and "**Not reviewed**" in summary and "`app.py`" in summary


def test_minor_notes_are_not_commented_on_lines(run, monkeypatch):
    run(_answer("low", "medium"))
    posted = []
    monkeypatch.setattr(pipeline, "post_inline_comments", lambda *a: posted.extend(a[4]))
    action.main()
    assert [f["severity"] for f in posted] == ["medium"]
