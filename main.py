# main.py
"""SentinelCodeAI webhook server.

Flow: verify signature -> answer GitHub -> fetch diff -> scan for prompt
injection -> structured LLM review -> drop hallucinated findings -> post inline
review + summary -> open a pass/fail check run.

The check is only green when the whole diff was reviewed. If the model is down,
returns something unusable, or the diff is too large, the check fails instead.
"""

import hashlib
import hmac
import json
import logging
import os

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request

from github_auth import get_installation_token
from github_client import (
    get_pr_diff,
    post_pr_comment,
    post_review,
    create_check_run,
    check_conclusion,
)
from guards import detect_injection, filter_findings
from reviewer import review_diff, render_markdown

load_dotenv()
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
log = logging.getLogger("sentinel")

app = FastAPI(title="SentinelCodeAI")
WEBHOOK_SECRET = os.getenv("GITHUB_WEBHOOK_SECRET", "").strip().encode()


def verify_signature(payload: bytes, sig_header: str) -> bool:
    """Verify the webhook really came from GitHub (HMAC-SHA256)."""
    if not WEBHOOK_SECRET:
        return False    # an empty key would let anyone forge a valid signature
    if not sig_header or not sig_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(WEBHOOK_SECRET, payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), sig_header.encode())


@app.post("/webhook", status_code=202)
async def webhook(request: Request, background: BackgroundTasks):
    if not WEBHOOK_SECRET:
        log.error("GITHUB_WEBHOOK_SECRET is not set; refusing all webhooks.")
        raise HTTPException(status_code=503, detail="Webhook secret is not configured")

    payload_bytes = await request.body()
    if not verify_signature(payload_bytes, request.headers.get("X-Hub-Signature-256", "")):
        raise HTTPException(status_code=401, detail="Invalid signature")

    if request.headers.get("X-GitHub-Event") != "pull_request":
        return {"status": "ignored"}
    payload = json.loads(payload_bytes)
    if payload.get("action") not in ("opened", "synchronize"):
        return {"status": "ignored"}

    # GitHub drops a delivery after 10 seconds and a local review takes longer,
    # so answer now and review in the background.
    background.add_task(process_pull_request, payload)
    return {"status": "review started"}


def process_pull_request(payload: dict) -> None:
    """Review one PR. An unexpected error becomes a failed check, not silence."""
    pr, repo = payload["pull_request"], payload["repository"]
    owner, repo_name, head_sha = repo["owner"]["login"], repo["name"], pr["head"]["sha"]
    token = None
    try:
        token = get_installation_token(payload["installation"]["id"])
        _review_pull_request(owner, repo_name, pr["number"], head_sha, token)
    except Exception:
        log.exception("Review of %s/%s#%s crashed", owner, repo_name, pr["number"])
        if token:
            create_check_run(
                owner, repo_name, head_sha, "failure", "Review could not be completed",
                "SentinelCodeAI hit an internal error, so this PR was not fully reviewed. "
                "See the server log.", token,
            )


def _review_pull_request(owner: str, repo_name: str, pr_number: int, head_sha: str, token: str) -> None:
    diff = get_pr_diff(owner, repo_name, pr_number, token)
    if not diff.strip():
        log.info("PR#%s: empty diff, skipped", pr_number)
        return

    injections = detect_injection(diff)
    review = review_diff(diff)
    kept, dropped = filter_findings(review["findings"], diff)
    review["findings"] = kept
    log.info("PR#%s: %d findings kept, %d dropped as unanchored, %d injection flags, complete=%s",
             pr_number, len(kept), len(dropped), len(injections), review["complete"])

    summary = "## 🤖 SentinelCodeAI Review\n\n" + render_markdown(review)
    if injections:
        summary += (
            "\n\n---\n⚠️ **Prompt-injection detected in this diff.** "
            f"{len(injections)} suspicious line(s) tried to instruct the reviewer; "
            "they were treated as data, not commands. Review manually:\n"
            + "\n".join(f"- `{s}`" for s in injections[:5])
        )
    summary += f"\n\n---\n*Local review via {os.getenv('OLLAMA_MODEL', 'ollama')} · "
    if dropped:
        summary += f"{len(dropped)} unverifiable finding(s) filtered out · "
    summary += "no code left this machine.*"

    # Inline review, with a plain-comment fallback so the PR always gets feedback.
    if not (kept and post_review(owner, repo_name, pr_number, head_sha, summary, kept, token)):
        post_pr_comment(owner, repo_name, pr_number, summary, token)

    conclusion, title = check_conclusion(kept, complete=review["complete"])
    if injections and conclusion == "success":
        conclusion, title = "neutral", "Prompt injection detected — manual review advised"
    create_check_run(owner, repo_name, head_sha, conclusion, title, review["summary"], token)


@app.get("/health")
def health():
    return {"status": "ok"}
