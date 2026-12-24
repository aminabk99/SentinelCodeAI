"""Comments must land on the right line and must not pile up on every push."""
import pytest
import requests

import github_client as gh
from guards import filter_findings

DIFF = ("diff --git a/backend/app.py b/backend/app.py\n--- /dev/null\n+++ b/backend/app.py\n"
        "@@ -0,0 +1,3 @@\n+a = 1\n+b = 2\n+c = 3\n")


class FakeGitHub:
    """Stores comments like GitHub does."""

    def __init__(self, status=200):
        self.status, self.issue, self.inline = status, [], []

    def _reply(self, body=None):
        r = requests.Response()
        r.status_code = self.status
        r.json = lambda: body
        return r

    def get(self, url, params, **kw):
        store = self.issue if "/issues/" in url else self.inline
        first = (params["page"] - 1) * 100
        return self._reply(store[first:first + 100])

    def post(self, url, json, **kw):
        bot = {"user": {"type": "Bot"}}
        if url.endswith("/reviews"):
            self.inline += [{**c, **bot} for c in json["comments"]]
        elif self.status < 400:
            self.issue.append({"id": len(self.issue), **json, **bot})
        return self._reply()

    def patch(self, url, json, **kw):
        self.issue[int(url.split("/")[-1])].update(json)
        return self._reply()


@pytest.fixture
def api(monkeypatch):
    fake = FakeGitHub()
    for verb in ("get", "post", "patch"):
        monkeypatch.setattr(gh.requests, verb, getattr(fake, verb))
    return fake


def _finding(line):
    return {"file": "app.py", "line": line, "severity": "high", "title": "t", "detail": "d"}


def test_inline_comment_uses_the_real_path_and_is_not_repeated(api):
    kept, _ = filter_findings([_finding(2)], DIFF)
    assert gh.post_inline_comments("o", "r", 1, "sha", kept, "t")
    kept, _ = filter_findings([_finding(2), _finding(3)], DIFF)
    assert gh.post_inline_comments("o", "r", 1, "sha2", kept, "t")
    assert [(c["path"], c["line"]) for c in api.inline] == [("backend/app.py", 2), ("backend/app.py", 3)]


def test_second_push_updates_the_summary_even_past_one_page(api):
    api.issue = [{"id": i, "body": "chat", "user": {"type": "User"}} for i in range(120)]
    api.issue[5]["body"] = gh._MARKER + " copied by a person"
    gh.upsert_summary_comment("o", "r", 1, "first", "t")
    gh.upsert_summary_comment("o", "r", 1, "second", "t")
    assert len(api.issue) == 121
    assert api.issue[-1]["body"].endswith("second") and "copied" in api.issue[5]["body"]


def test_read_only_token_is_not_fatal(api):
    api.status = 403
    assert gh.upsert_summary_comment("o", "r", 1, "s", "t") is False
    assert gh.post_inline_comments("o", "r", 1, "sha", [_finding(2)], "t") is False
