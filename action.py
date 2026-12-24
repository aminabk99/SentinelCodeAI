# action.py
"""Entry point for the GitHub Action (see action.yml).

Reads the pull request from the workflow event, reviews it, and exits 1 when
the check should fail. It never checks out or runs code from the pull request.
"""

import json
import logging
import os
import sys

import requests

from pipeline import review_pull_request

log = logging.getLogger("sentinel")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    fail_on = os.getenv("SENTINEL_FAIL_ON", "critical")
    if fail_on not in ("critical", "high", "medium", "low", "never"):
        print(f"::error::fail-on must be critical, high, medium, low or never, not '{fail_on}'")
        return 1
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
        event = json.load(f)
    pr = event.get("pull_request")
    if not pr:
        print("::error::SentinelCodeAI only runs on the pull_request event.")
        return 1

    owner, repo = os.environ["GITHUB_REPOSITORY"].split("/")
    try:
        result = review_pull_request(owner, repo, pr["number"], pr["head"]["sha"],
                                     os.environ["GITHUB_TOKEN"], where="a GitHub Actions runner",
                                     fail_on=fail_on,
                                     ignore=tuple(os.getenv("SENTINEL_IGNORE", "").split()))
    except requests.RequestException as e:
        print(f"::error::The review could not be completed: {e}")
        return 1

    # Always shown on the run page, even for a fork, where commenting is not allowed.
    if path := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as f:
            f.write(result.report + "\n")
    level = {"failure": "error", "neutral": "warning"}.get(result.conclusion, "notice")
    print(f"::{level}::SentinelCodeAI: {result.title}")
    return 1 if result.conclusion == "failure" else 0


if __name__ == "__main__":
    sys.exit(main())
