"""
Ollama streaming inference wrapper with latency budget enforcement.

Usage
-----
    from streaming.streamer import stream_review

    async for event in stream_review(diff):
        # event is a dict:
        #   {"type": "token",   "text": "...", "elapsed_ms": 142}
        #   {"type": "done",    "full_text": "...", "elapsed_ms": 4210, "timed_out": False}
        #   {"type": "timeout", "full_text": "...", "elapsed_ms": 45000}
        #   {"type": "error",   "message": "...", "elapsed_ms": ...}

The latency budget is enforced via asyncio.wait_for — if the LLM hasn't
returned by STREAM_TIMEOUT_S, we flush the partial result with a warning
banner and emit a "timeout" event. The webhook handler can still post the
partial review rather than leaving the PR without a comment.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import AsyncIterator

import httpx

from streaming.config import OLLAMA_BASE_URL, REVIEW_MODEL, STREAM_TIMEOUT_S
from reviewer import SYSTEM_PROMPT

_TIMEOUT_BANNER = (
    "\n\n---\n"
    "⚠️ **Review timed out** — the above is a partial result. "
    "The model did not finish within the latency budget "
    f"({STREAM_TIMEOUT_S:.0f}s). Re-trigger the review for a complete analysis."
)


async def stream_review(
    diff: str,
    model: str = REVIEW_MODEL,
    timeout_s: float = STREAM_TIMEOUT_S,
) -> AsyncIterator[dict]:
    """
    Async generator that streams review tokens from Ollama.

    Yields dicts:
      {"type": "token",   "text": str,  "elapsed_ms": float}
      {"type": "done",    "full_text": str, "elapsed_ms": float, "timed_out": False}
      {"type": "timeout", "full_text": str, "elapsed_ms": float}
      {"type": "error",   "message": str,   "elapsed_ms": float}
    """
    if len(diff) > 12000:
        diff = diff[:12000] + "\n\n[diff truncated — showing first 12000 chars]"

    prompt = f"Review this pull request diff:\n\n```diff\n{diff}\n```"
    payload = {
        "model": model,
        "prompt": prompt,
        "system": SYSTEM_PROMPT,
        "stream": True,
        "options": {"temperature": 0.1, "num_predict": 1000},
    }

    t0 = time.perf_counter()
    collected: list[str] = []

    try:
        async with httpx.AsyncClient(timeout=timeout_s + 5) as client:
            async with client.stream(
                "POST",
                f"{OLLAMA_BASE_URL}/api/generate",
                json=payload,
            ) as response:
                response.raise_for_status()

                async def _generate():
                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue
                        chunk = json.loads(line)
                        token = chunk.get("response", "")
                        if token:
                            collected.append(token)
                            elapsed = (time.perf_counter() - t0) * 1000
                            yield {"type": "token", "text": token, "elapsed_ms": round(elapsed, 1)}
                        if chunk.get("done"):
                            break

                try:
                    async for event in asyncio.wait_for(
                        _async_exhaust(_generate()), timeout=timeout_s
                    ):
                        yield event
                except asyncio.TimeoutError:
                    elapsed = (time.perf_counter() - t0) * 1000
                    full = "".join(collected) + _TIMEOUT_BANNER
                    yield {"type": "timeout", "full_text": full, "elapsed_ms": round(elapsed, 1)}
                    return

        elapsed = (time.perf_counter() - t0) * 1000
        yield {
            "type": "done",
            "full_text": "".join(collected),
            "elapsed_ms": round(elapsed, 1),
            "timed_out": False,
        }

    except Exception as exc:
        elapsed = (time.perf_counter() - t0) * 1000
        yield {"type": "error", "message": str(exc), "elapsed_ms": round(elapsed, 1)}


async def _async_exhaust(gen):
    """Helper: convert an async generator into an async generator for wait_for."""
    async for item in gen:
        yield item


async def stream_review_collect(diff: str, **kwargs) -> tuple[str, float, bool]:
    """
    Convenience wrapper: collect the full review text, total latency, and timeout flag.
    Returns (full_text, elapsed_ms, timed_out).
    """
    full_text = ""
    elapsed_ms = 0.0
    timed_out = False

    async for event in stream_review(diff, **kwargs):
        if event["type"] == "token":
            full_text += event["text"]
        elif event["type"] in ("done", "timeout"):
            full_text = event["full_text"]
            elapsed_ms = event["elapsed_ms"]
            timed_out = event["type"] == "timeout"
            break
        elif event["type"] == "error":
            full_text = f"[Error: {event['message']}]"
            elapsed_ms = event["elapsed_ms"]
            break

    return full_text, elapsed_ms, timed_out
