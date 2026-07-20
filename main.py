# main.py
"""SentinelCodeAI webhook server.

Flow: verify signature -> fetch diff -> scan for prompt injection ->
structured LLM review -> drop hallucinated findings -> post inline review +
summary -> open a pass/fail check run.
"""

import hashlib
import hmac
import json
import logging
import os

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request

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
WEBHOOK_SECRET = os.getenv("GITHUB_WEBHOOK_SECRET", "").encode()


def verify_signature(payload: bytes, sig_header: str) -> bool:
    """Verify the webhook really came from GitHub (HMAC-SHA256)."""
    if not sig_header or not sig_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(WEBHOOK_SECRET, payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig_header)


@app.post("/webhook")
async def webhook(request: Request):
    payload_bytes = await request.body()
    if not verify_signature(payload_bytes, request.headers.get("X-Hub-Signature-256", "")):
        raise HTTPException(status_code=401, detail="Invalid signature")

    if request.headers.get("X-GitHub-Event") != "pull_request":
        return {"status": "ignored"}
    payload = json.loads(payload_bytes)
    if payload.get("action") not in ("opened", "synchronize"):
        return {"status": "ignored"}

    token = get_installation_token(payload["installation"]["id"])
    pr, repo = payload["pull_request"], payload["repository"]
    owner, repo_name, pr_number = repo["owner"]["login"], repo["name"], pr["number"]
    head_sha = pr["head"]["sha"]

    diff = get_pr_diff(owner, repo_name, pr_number, token)
    if not diff.strip():
        return {"status": "empty diff, skipped"}

    injections = detect_injection(diff)
    review = review_diff(diff)
    kept, dropped = filter_findings(review["findings"], diff)
    review["findings"] = kept
    log.info("PR#%s: %d findings kept, %d dropped as unanchored, %d injection flags",
             pr_number, len(kept), len(dropped), len(injections))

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

    conclusion, title = check_conclusion(kept)
    if injections and conclusion == "success":
        conclusion, title = "neutral", "Prompt injection detected — manual review advised"
    create_check_run(owner, repo_name, head_sha, conclusion, title, review["summary"], token)

    return {"status": "review posted", "findings": len(kept), "conclusion": conclusion}


@app.get("/health")
def health():
    return {"status": "ok"}
