# github_client.py
import logging

import requests

log = logging.getLogger("sentinel.github")
_API = "https://api.github.com"
_TIMEOUT = 30
_MARKER = "<!-- sentinelcodeai -->"    # how we recognise our own comments


def _headers(token: str, accept: str = "application/vnd.github+json") -> dict:
    return {"Authorization": f"Bearer {token}", "Accept": accept}


def _list_all(url: str, token: str) -> list[dict]:
    items, page = [], 1
    while True:
        r = requests.get(url, params={"per_page": 100, "page": page},
                         headers=_headers(token), timeout=_TIMEOUT)
        r.raise_for_status()
        batch = r.json()
        items += batch
        if len(batch) < 100:
            return items
        page += 1


def _is_ours(comment: dict) -> bool:
    """Our marker, posted by a bot. A person could copy the marker into a comment."""
    return _MARKER in (comment.get("body") or "") and comment["user"]["type"] == "Bot"


def get_pr_diff(owner: str, repo: str, pr_number: int, token: str) -> str:
    """Fetch the raw unified diff of a pull request."""
    url = f"{_API}/repos/{owner}/{repo}/pulls/{pr_number}"
    r = requests.get(url, headers=_headers(token, "application/vnd.github.diff"), timeout=_TIMEOUT)
    r.raise_for_status()
    return r.text


def upsert_summary_comment(owner: str, repo: str, pr_number: int, body: str, token: str) -> bool:
    """Keep one summary comment per PR, updated on every push.

    Returns False if we may not comment, as for a pull request from a fork,
    where GitHub gives workflows a read-only token.
    """
    base = f"{_API}/repos/{owner}/{repo}/issues"
    # GitHub refuses a comment over 65,536 characters.
    payload = {"body": f"{_MARKER}\n{body[:60_000]}"}
    try:
        ours = [c for c in _list_all(f"{base}/{pr_number}/comments", token) if _is_ours(c)]
        if ours:
            r = requests.patch(f"{base}/comments/{ours[0]['id']}", json=payload,
                               headers=_headers(token), timeout=_TIMEOUT)
        else:
            r = requests.post(f"{base}/{pr_number}/comments", json=payload,
                              headers=_headers(token), timeout=_TIMEOUT)
        r.raise_for_status()
        return True
    except requests.RequestException as e:
        log.warning("Summary comment not posted: %s", e)
        return False


def post_inline_comments(owner, repo, pr_number, commit_sha, findings, token) -> bool:
    """Comment on the changed lines, except lines we already commented on.

    Best effort: the summary comment already lists every finding.
    """
    url = f"{_API}/repos/{owner}/{repo}/pulls/{pr_number}"
    try:
        done = {(c["path"], c.get("line")) for c in _list_all(f"{url}/comments", token) if _is_ours(c)}
        comments = []
        for f in findings:
            if (f["file"], f["line"]) in done:
                continue
            body = f"{_MARKER}\n{_badge(f['severity'])} **{f['title']}**\n\n{f['detail']}"
            if f.get("suggestion"):
                body += f"\n\n**Suggested fix:** {f['suggestion']}"
            comments.append({"path": f["file"], "line": f["line"], "side": "RIGHT", "body": body})
        if not comments:
            return True
        payload = {"commit_id": commit_sha, "event": "COMMENT", "comments": comments}
        r = requests.post(f"{url}/reviews", json=payload, headers=_headers(token), timeout=_TIMEOUT)
        r.raise_for_status()
        return True
    except requests.RequestException as e:
        log.warning("Inline comments not posted: %s", e)
        return False


def create_check_run(owner, repo, head_sha, conclusion, title, summary, token) -> bool:
    """Open a completed Check Run so the PR gets a pass/fail signal.

    Best-effort: requires the app's 'Checks: write' permission. Failures are
    logged, not fatal.
    """
    url = f"{_API}/repos/{owner}/{repo}/check-runs"
    payload = {
        "name": "SentinelCodeAI",
        "head_sha": head_sha,
        "status": "completed",
        "conclusion": conclusion,     # success | neutral | failure
        "output": {"title": title, "summary": summary[:60_000]},
    }
    try:
        r = requests.post(url, json=payload, headers=_headers(token), timeout=_TIMEOUT)
        r.raise_for_status()
        return True
    except Exception as e:
        log.warning("Check run not created (%s). Grant the app 'Checks: write' to enable the gate.", e)
        return False


_SEVERITIES = ("low", "medium", "high", "critical")


def check_conclusion(findings, complete: bool = True, fail_on: str = "critical") -> tuple[str, str]:
    """Map findings to a GitHub check conclusion + human title.

    An incomplete review can never pass: "nothing found" only means something
    if the whole diff was actually read.
    """
    blocking = () if fail_on == "never" else _SEVERITIES[_SEVERITIES.index(fail_on):]
    n = sum(1 for f in findings if f.get("severity") in blocking)
    if n:
        return "failure", f"{n} blocking issue(s) found"
    if not complete:
        return "failure", "Review could not be completed"
    if any(f.get("severity") != "low" for f in findings):
        return "neutral", "Non-blocking issues found"
    return "success", "No blocking issues"


def _badge(sev: str) -> str:
    return {"critical": "🔴 Critical", "high": "🟠 High",
            "medium": "🟡 Medium", "low": "🔵 Low"}.get(sev, "🔵 Low")
