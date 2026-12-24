# pipeline.py
"""Review one pull request. Shared by the GitHub Action and the webhook server.

fetch diff -> scan for prompt injection -> structured LLM review -> drop
unanchored findings -> ask about each finding again -> post one summary comment and new inline comments.
"""

import logging
import os
from dataclasses import dataclass

from github_client import (
    check_conclusion,
    get_pr_diff,
    post_inline_comments,
    upsert_summary_comment,
)
from guards import detect_injection, filter_findings
from reviewer import confirm, is_minor, render_markdown, review_diff, skip_files

log = logging.getLogger("sentinel")


@dataclass
class Result:
    conclusion: str     # success | neutral | failure
    title: str
    report: str         # the full review, in Markdown
    findings: list      # confirmed ones only


def analyze(diff: str, ignore: tuple[str, ...] = ()) -> dict:
    """Review a diff without touching GitHub (the evaluation uses this too)."""
    reviewable, skipped = skip_files(diff, ignore)
    if reviewable.strip():
        review = review_diff(reviewable)
    else:
        review = {"summary": "There was nothing to review.", "findings": [], "complete": True}
    kept, dropped = filter_findings(review["findings"], reviewable)
    kept = [{**f, "confirmed": confirm(f, reviewable)} for f in kept]
    # The scan covers the skipped files too: it costs nothing.
    return {**review, "findings": kept, "dropped": dropped, "skipped": skipped,
            "injections": detect_injection(diff)}


def review_pull_request(owner: str, repo: str, number: int, head_sha: str, token: str,
                        where: str = "this machine", fail_on: str = "high",
                        ignore: tuple[str, ...] = ()) -> Result:
    review = analyze(get_pr_diff(owner, repo, number, token), ignore)
    findings = [f for f in review["findings"] if f["confirmed"]]
    unconfirmed, injections = len(review["findings"]) - len(findings), review["injections"]
    log.info("PR#%s: %d findings, %d unconfirmed, %d dropped as unanchored, %d injection flags, complete=%s",
             number, len(findings), unconfirmed, len(review["dropped"]), len(injections), review["complete"])

    conclusion, title = check_conclusion(findings, complete=review["complete"], fail_on=fail_on)
    if unconfirmed and conclusion == "success":
        conclusion, title = "neutral", "Only unconfirmed findings"
    if injections and conclusion != "failure":
        conclusion, title = "neutral", "Prompt injection detected: manual review advised"

    report = _render(review, where)
    upsert_summary_comment(owner, repo, number, report, token)
    if inline := [f for f in findings if not is_minor(f)]:
        post_inline_comments(owner, repo, number, head_sha, inline, token)
    return Result(conclusion, title, report, findings)


def _render(review: dict, where: str) -> str:
    report = "## 🤖 SentinelCodeAI Review\n\n" + render_markdown(review)
    if review["injections"]:
        report += (
            "\n\n---\n⚠️ **Possible prompt injection in this diff.** "
            f"{len(review['injections'])} line(s) look like instructions to the reviewer. "
            "Please read them yourself:\n"
            + "\n".join(f"- `{s.replace('`', '')}`" for s in review["injections"][:5])
        )
    if review["skipped"]:
        names = ", ".join(f"`{p}`" for p in review["skipped"][:10])
        more = len(review["skipped"]) - 10
        report += f"\n\n---\n**Not reviewed** (generated files, or ignored in the workflow): {names}"
        report += f" and {more} more" if more > 0 else ""
    report += f"\n\n---\n*Reviewed by {os.getenv('OLLAMA_MODEL', 'a local model')} running on {where}. "
    if review["dropped"]:
        report += f"{len(review['dropped'])} finding(s) that matched no changed line were removed. "
    return report + "An AI review can miss bugs and raise false alarms.*"
