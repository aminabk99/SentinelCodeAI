"""
Multimodal review: code diff (text) + CI screenshot (image).

Workflow
--------
1. The CI screenshot is sent to llava (Ollama vision model) with the prompt:
   "What errors or failures do you see in this CI/test output screenshot?"
2. llava returns a structured description of the visible errors.
3. That description is prepended to the diff as additional context before
   the review model generates the full structured review.
4. The combined review is streamed back via SSE exactly like a text-only review.

This makes the review model aware of:
  - Runtime errors visible in the screenshot (not in the diff)
  - Test failure output
  - Type errors, import errors, assertion messages
  - Any text/console output captured in the screenshot

Image format: base64-encoded PNG or JPEG.
Max image size: 5 MB (enforced before sending to llava).

Usage (via the /analyze/multimodal endpoint)
--------------------------------------------
    POST /analyze/multimodal
    Content-Type: application/json

    {
        "diff": "...",
        "image_b64": "<base64-encoded PNG/JPEG>",
        "image_mime": "image/png"   // optional, default: image/png
    }
"""

from __future__ import annotations

import base64
import json
import time

import httpx

from streaming.config import OLLAMA_BASE_URL, VISION_MODEL, REVIEW_MODEL

_MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB

_VISION_PROMPT = (
    "This is a screenshot of a CI/CD pipeline run or test output. "
    "List all errors, failures, exceptions, and warnings you can read in the image. "
    "Be concise — one bullet per issue. If you see no errors, say 'No errors visible.'"
)

_CONTEXT_HEADER = "## CI Screenshot Analysis (llava)\n{vision_output}\n\n---\n\n"


def _validate_image(image_b64: str) -> bytes:
    """Decode and size-check the image. Raises ValueError on failure."""
    try:
        image_bytes = base64.b64decode(image_b64)
    except Exception as exc:
        raise ValueError(f"Invalid base64 image: {exc}") from exc
    if len(image_bytes) > _MAX_IMAGE_BYTES:
        raise ValueError(
            f"Image too large ({len(image_bytes) / 1024 / 1024:.1f} MB). Max 5 MB."
        )
    return image_bytes


def analyze_image(image_b64: str) -> str:
    """
    Send the CI screenshot to llava and return a text description of visible errors.
    Synchronous — used inside a background task or threadpool.
    """
    _validate_image(image_b64)  # validates size

    payload = {
        "model": VISION_MODEL,
        "prompt": _VISION_PROMPT,
        "images": [image_b64],
        "stream": False,
        "options": {"temperature": 0.1, "num_predict": 300},
    }

    try:
        r = httpx.post(
            f"{OLLAMA_BASE_URL}/api/generate",
            json=payload,
            timeout=60.0,
        )
        r.raise_for_status()
        return r.json().get("response", "").strip()
    except Exception as exc:
        return f"[Vision model unavailable: {exc}]"


def build_multimodal_diff(diff: str, image_b64: str) -> str:
    """
    Run llava on the screenshot, prepend the extracted error context to the diff.
    Returns an augmented diff string ready for the review model.
    """
    vision_output = analyze_image(image_b64)
    header = _CONTEXT_HEADER.format(vision_output=vision_output)
    return header + diff


async def stream_multimodal_review(diff: str, image_b64: str):
    """
    Async generator: analyze image → augment diff → stream review.
    Yields the same event format as stream_review().
    """
    from streaming.streamer import stream_review
    from streaming.latency_tracker import record_latency

    t0 = time.perf_counter()

    # Step 1 — vision analysis (synchronous, ~3-10s)
    yield {"type": "vision_start", "elapsed_ms": 0.0}
    import asyncio
    loop = asyncio.get_event_loop()
    vision_output = await loop.run_in_executor(None, analyze_image, image_b64)
    vision_ms = round((time.perf_counter() - t0) * 1000, 1)
    yield {"type": "vision_done", "vision_text": vision_output, "elapsed_ms": vision_ms}

    # Step 2 — build augmented diff
    header = _CONTEXT_HEADER.format(vision_output=vision_output)
    augmented_diff = header + diff

    # Step 3 — stream review of augmented diff
    full_text = ""
    timed_out = False
    async for event in stream_review(augmented_diff):
        yield event
        if event["type"] == "token":
            full_text += event["text"]
        elif event["type"] in ("done", "timeout"):
            full_text = event["full_text"]
            timed_out = event["type"] == "timeout"

    total_ms = round((time.perf_counter() - t0) * 1000, 1)
    record_latency(
        endpoint="/analyze/multimodal",
        elapsed_ms=total_ms,
        timed_out=timed_out,
        vision_ms=vision_ms,
    )
