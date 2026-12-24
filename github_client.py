# github_client.py
import logging

import requests

log = logging.getLogger("sentinel.github")
_API = "https://api.github.com"


def get_pr_diff(owner: str, repo: str, pr_number: int, token: str) -> str:
    """Fetch the raw unified diff of a pull request."""
    url = f"{_API}/repos/{owner}/{repo}/pulls/{pr_number}"
    r = requests.get(url, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github.diff",
    })
    r.raise_for_status()
    return r.text


def post_pr_comment(owner: str, repo: str, pr_number: int, body: str, token: str):
    """Post a plain issue-level comment on the PR (summary / fallback)."""
    url = f"{_API}/repos/{owner}/{repo}/issues/{pr_number}/comments"
    r = requests.post(url, json={"body": body}, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
    })
    r.raise_for_status()
    return r.json()


def post_review(owner, repo, pr_number, commit_sha, summary, findings, token) -> bool:
    """Post a single review with inline comments anchored to changed lines.

    Returns True on success. On failure (e.g. a line isn't part of the diff,
    or the app lacks permission) returns False so the caller can fall back to a
    plain summary comment -- the PR is never left without feedback.
    """
    comments = []
    for f in findings:
        if not f.get("line") or not f.get("file"):
            continue
        body = f"{_badge(f['severity'])} **{f['title']}**\n\n{f['detail']}"
        if f.get("suggestion"):
            body += f"\n\n**Suggested fix:** {f['suggestion']}"
        comments.append({
            "path": f["file"],
            "line": int(f["line"]),
            "side": "RIGHT",
            "body": body,
        })

    url = f"{_API}/repos/{owner}/{repo}/pulls/{pr_number}/reviews"
    payload = {"commit_id": commit_sha, "body": summary, "event": "COMMENT", "comments": comments}
    try:
        r = requests.post(url, json=payload, headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
        })
        r.raise_for_status()
        return True
    except Exception as e:
        log.warning("Inline review failed (%s); will fall back to a summary comment.", e)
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
        "output": {"title": title, "summary": summary},
    }
    try:
        r = requests.post(url, json=payload, headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
        })
        r.raise_for_status()
        return True
    except Exception as e:
        log.warning("Check run not created (%s). Grant the app 'Checks: write' to enable the gate.", e)
        return False


def check_conclusion(findings, complete: bool = True) -> tuple[str, str]:
    """Map findings to a GitHub check conclusion + human title.

    An incomplete review can never pass: "nothing found" only means something
    if the whole diff was actually read.
    """
    sevs = {f.get("severity") for f in findings}
    if sevs & {"critical", "high"}:
        n = sum(1 for f in findings if f.get("severity") in ("critical", "high"))
        return "failure", f"{n} blocking issue(s) found"
    if not complete:
        return "failure", "Review could not be completed"
    if "medium" in sevs:
        return "neutral", "Non-blocking issues found"
    return "success", "No blocking issues"


def _badge(sev: str) -> str:
    return {"critical": "🔴 Critical", "high": "🟠 High",
            "medium": "🟡 Medium", "low": "🔵 Low"}.get(sev, "🔵 Low")
