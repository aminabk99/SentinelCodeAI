"""
FastAPI router for real-time streaming review endpoints.

Endpoints
---------
POST /stream/review
    Accepts {diff: str} and streams the review token-by-token as
    Server-Sent Events. The client receives each token the moment
    Ollama generates it — no waiting for the full review.

    SSE event format:
        event: token
        data: {"text": "## 🐛", "elapsed_ms": 142.3}

        event: done
        data: {"full_text": "...", "elapsed_ms": 4210.1, "timed_out": false}

        event: timeout
        data: {"full_text": "...", "elapsed_ms": 45001.0}

        event: error
        data: {"message": "Connection refused", "elapsed_ms": 12.1}

POST /analyze/multimodal
    Accepts {diff: str, image_b64: str} and streams:
      1. vision_start / vision_done events (llava processing the screenshot)
      2. Then token events from the augmented review

GET /stream/stats
    Returns latency statistics from latency_log.jsonl.
    Shape: {n, timeout_rate, elapsed_ms: {p50, p95, p99, mean}, vision_ms: {...}}
"""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from streaming.latency_tracker import compute_stats, record_latency

router = APIRouter(prefix="/stream", tags=["streaming"])


class ReviewRequest(BaseModel):
    diff: str


class MultimodalRequest(BaseModel):
    diff: str
    image_b64: str
    image_mime: str = "image/png"


def _sse(event: str, data: dict) -> str:
    """Format a Server-Sent Event frame."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def _review_stream_generator(diff: str):
    """Async generator yielding SSE frames for a text-only review."""
    from streaming.streamer import stream_review

    async for event in stream_review(diff):
        etype = event["type"]
        yield _sse(etype, event)

        if etype in ("done", "timeout", "error"):
            # Record latency after completion
            record_latency(
                endpoint="/stream/review",
                elapsed_ms=event.get("elapsed_ms", 0),
                timed_out=(etype == "timeout"),
            )
            # SSE: tell client stream is finished
            yield _sse("close", {})
            break

        # Heartbeat: yield a comment line every N seconds to prevent proxy timeout
        # (handled by Ollama keeping the connection alive — no explicit ping needed here)


async def _multimodal_stream_generator(diff: str, image_b64: str):
    """Async generator yielding SSE frames for a multimodal review."""
    from streaming.multimodal import stream_multimodal_review

    async for event in stream_multimodal_review(diff, image_b64):
        yield _sse(event["type"], event)
        if event["type"] in ("done", "timeout", "error"):
            yield _sse("close", {})
            break


@router.post("/review")
async def stream_review_endpoint(req: ReviewRequest):
    """Stream a code review for the given diff as Server-Sent Events."""
    if not req.diff.strip():
        raise HTTPException(status_code=400, detail="diff cannot be empty")

    return StreamingResponse(
        _review_stream_generator(req.diff),
        media_type="text/event-stream",
        headers={
            "Cache-Control":               "no-cache",
            "X-Accel-Buffering":           "no",   # disable nginx buffering
            "Access-Control-Allow-Origin": "*",
        },
    )


@router.post("/multimodal", tags=["multimodal"])
async def stream_multimodal_endpoint(req: MultimodalRequest):
    """
    Stream a multimodal review:
      1. llava analyses the CI screenshot → vision events
      2. Review model generates the full review → token events
    """
    if not req.diff.strip():
        raise HTTPException(status_code=400, detail="diff cannot be empty")
    if not req.image_b64.strip():
        raise HTTPException(status_code=400, detail="image_b64 cannot be empty")

    # Validate image eagerly (before starting the stream)
    try:
        from streaming.multimodal import _validate_image
        _validate_image(req.image_b64)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return StreamingResponse(
        _multimodal_stream_generator(req.diff, req.image_b64),
        media_type="text/event-stream",
        headers={
            "Cache-Control":               "no-cache",
            "X-Accel-Buffering":           "no",
            "Access-Control-Allow-Origin": "*",
        },
    )


@router.get("/stats")
def get_latency_stats(last_n: int = 500):
    """Return p50/p95/p99 latency stats from the streaming latency log."""
    return compute_stats(last_n=last_n)
