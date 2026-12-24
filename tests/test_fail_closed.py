"""The bot must never show green for a diff it did not fully review."""
import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

import main
import reviewer
from github_client import check_conclusion, post_review
from guards import filter_findings, map_added_lines
from tests.conftest import SAMPLE_DIFF

SECRET = b"test-secret"
PAYLOAD = {
    "action": "opened",
    "installation": {"id": 1},
    "pull_request": {"number": 7, "head": {"sha": "abc"}},
    "repository": {"name": "repo", "owner": {"login": "me"}},
}
CLEAN = '{"summary": "fine", "findings": []}'


@pytest.fixture
def github(monkeypatch):
    """Replace GitHub with recorders; returns what was posted."""
    posted = {"checks": [], "comments": [], "diff": SAMPLE_DIFF}
    monkeypatch.setattr(main, "WEBHOOK_SECRET", SECRET)
    monkeypatch.setattr(main, "get_installation_token", lambda _id: "token")
    monkeypatch.setattr(main, "get_pr_diff", lambda *a: posted["diff"])
    monkeypatch.setattr(main, "post_pr_comment", lambda o, r, n, body, t: posted["comments"].append(body))
    monkeypatch.setattr(main, "post_review", lambda *a: False)
    monkeypatch.setattr(main, "create_check_run",
                        lambda o, r, sha, conclusion, title, summary, t: posted["checks"].append(conclusion))
    return posted


def _send(payload=PAYLOAD, secret=SECRET):
    body = json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()
    return TestClient(main.app).post("/webhook", content=body, headers={
        "X-Hub-Signature-256": signature, "X-GitHub-Event": "pull_request"})


def test_clean_review_passes(github, monkeypatch):
    monkeypatch.setattr(reviewer, "_ask_model", lambda diff: CLEAN)
    assert _send().status_code == 202
    assert github["checks"] == ["success"]


@pytest.mark.parametrize("answer", ["not json", "{}", '{"summary": "x", "findings": "none"}', '{"summary": "cut of'])
def test_unusable_model_answer_fails_the_check(github, monkeypatch, answer):
    monkeypatch.setattr(reviewer, "_ask_model", lambda diff: answer)
    _send()
    assert github["checks"] == ["failure"]
    assert "No issues found" not in github["comments"][0]


def test_model_down_fails_the_check(github, monkeypatch):
    def down(diff):
        raise ConnectionError("ollama is not running")

    monkeypatch.setattr(reviewer, "_ask_model", down)
    _send()
    assert github["checks"] == ["failure"]


def test_crash_fails_the_check(github, monkeypatch):
    def broken(*args):
        raise RuntimeError("github is down")

    monkeypatch.setattr(main, "get_pr_diff", broken)
    _send()
    assert github["checks"] == ["failure"]


def test_forged_and_unconfigured_webhooks_are_refused(github, monkeypatch):
    assert _send(secret=b"wrong").status_code == 401
    monkeypatch.setattr(main, "WEBHOOK_SECRET", b"")
    assert _send(secret=b"").status_code == 503
    assert not main.verify_signature(b"x", "sha256=" + hmac.new(b"", b"x", hashlib.sha256).hexdigest())
    assert github["checks"] == []


def _file_diff(path, added):
    lines = "".join(f"+value_{i} = {i}\n" for i in range(1, added + 1))
    return f"diff --git a/{path} b/{path}\n--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{added} @@\n{lines}"


def test_every_added_line_of_a_long_diff_reaches_the_model(monkeypatch):
    diff = _file_diff("small.py", 5) + _file_diff("big.py", 2000)
    seen = []
    monkeypatch.setattr(reviewer, "_ask_model", lambda d: seen.append(d) or CLEAN)
    review = reviewer.review_diff(diff)

    assert review["complete"] and len(seen) > 1
    assert all(len(chunk) <= reviewer.MAX_CHUNK_CHARS for chunk in seen)
    sent = [line for chunk in seen for line in chunk.splitlines() if line.startswith("+value_")]
    assert sent == [line for line in diff.splitlines() if line.startswith("+value_")]
    # A continued piece starts at the right line number: line N holds value_N.
    header, first = seen[2].splitlines()[3:5]
    assert f"+{first.split('_')[1].split(' ')[0]} @@" in header


def test_oversized_diffs_are_incomplete(monkeypatch):
    monkeypatch.setattr(reviewer, "_ask_model", lambda d: CLEAN)
    monkeypatch.setattr(reviewer, "MAX_CHUNKS", 1)
    assert not reviewer.review_diff(_file_diff("big.py", 2000))["complete"]
    minified = _file_diff("a.js", 1) + "+" + "x" * 20_000 + "\n"
    assert not reviewer.review_diff(minified)["complete"]


def test_blocking_findings_win_over_incomplete():
    assert check_conclusion([{"severity": "high"}], complete=False)[1] == "1 blocking issue(s) found"
    assert check_conclusion([{"severity": "medium"}], complete=False)[0] == "failure"


def test_inline_comment_uses_the_real_path(monkeypatch):
    diff = _file_diff("backend/app.py", 3)
    kept, _ = filter_findings([
        {"file": "app.py", "line": 2, "severity": "high", "title": "t", "detail": "d"}], diff)
    sent = {}

    class Ok:
        def raise_for_status(self):
            pass

    monkeypatch.setattr("github_client.requests.post", lambda url, json, headers: sent.update(json) or Ok())
    assert post_review("o", "r", 1, "sha", "s", kept, "t")
    assert sent["comments"][0]["path"] == "backend/app.py"


def test_ambiguous_file_name_is_dropped():
    diff = _file_diff("a1/app.py", 3) + _file_diff("a2/app.py", 3)
    assert filter_findings([{"file": "app.py", "line": 2}], diff)[0] == []


def test_added_line_cannot_pose_as_a_file_header():
    diff = ("diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n"
            "@@ -1 +1,3 @@\n import os\n+++ b/other.py\n+eval(data)\n")
    assert map_added_lines(diff) == {"x.py": {2, 3}}
