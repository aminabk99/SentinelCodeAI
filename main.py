# main.py
"""SentinelCodeAI webhook server.

Flow: verify signature -> answer GitHub -> review the PR (pipeline.py) -> open a
pass/fail check run. The GitHub Action (action.py) runs the same pipeline.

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
from github_client import create_check_run
from pipeline import review_pull_request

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
        result = review_pull_request(owner, repo_name, pr["number"], head_sha, token)
        create_check_run(owner, repo_name, head_sha, result.conclusion, result.title, result.report, token)
    except Exception:
        log.exception("Review of %s/%s#%s crashed", owner, repo_name, pr["number"])
        if token:
            create_check_run(
                owner, repo_name, head_sha, "failure", "Review could not be completed",
                "SentinelCodeAI hit an internal error, so this PR was not fully reviewed. "
                "See the server log.", token,
            )


@app.get("/health")
def health():
    return {"status": "ok"}
