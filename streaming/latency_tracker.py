"""
Per-request latency tracking for the streaming pipeline.

Appends one JSON record per request to streaming/latency_log.jsonl.
compute_stats() reads the last N records and returns p50/p95/p99.
Used by latency_gate.py in CI.

Record format:
{
    "ts":          "2026-07-14T12:00:00Z",
    "endpoint":    "/stream/review",
    "elapsed_ms":  4210.3,
    "timed_out":   false,
    "vision_ms":   null     // only for /analyze/multimodal
}
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from streaming.config import LATENCY_LOG

_lock = threading.Lock()


def record_latency(
    endpoint: str,
    elapsed_ms: float,
    timed_out: bool = False,
    vision_ms: Optional[float] = None,
) -> None:
    record = {
        "ts":         datetime.now(timezone.utc).isoformat(),
        "endpoint":   endpoint,
        "elapsed_ms": round(elapsed_ms, 1),
        "timed_out":  timed_out,
        "vision_ms":  round(vision_ms, 1) if vision_ms is not None else None,
    }
    with _lock:
        with LATENCY_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")


def _percentile(data: list[float], p: int) -> float:
    if not data:
        return 0.0
    s = sorted(data)
    k = (len(s) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 1)


def compute_stats(last_n: int = 500) -> dict:
    """
    Read the last N records from latency_log.jsonl and return:
    {
        "n": int,
        "timeout_rate": float,
        "elapsed_ms": {"p50": float, "p95": float, "p99": float, "mean": float},
        "vision_ms":  {"p50": float, "p95": float, "p99": float}  // multimodal only
    }
    """
    if not LATENCY_LOG.exists():
        return {"n": 0, "timeout_rate": 0.0, "elapsed_ms": {}, "vision_ms": {}}

    records = []
    try:
        for line in LATENCY_LOG.read_text(encoding="utf-8").splitlines()[-last_n:]:
            if line.strip():
                records.append(json.loads(line))
    except Exception:
        return {"n": 0, "timeout_rate": 0.0, "elapsed_ms": {}, "vision_ms": {}}

    if not records:
        return {"n": 0, "timeout_rate": 0.0, "elapsed_ms": {}, "vision_ms": {}}

    elapsed = [r["elapsed_ms"] for r in records]
    timeouts = [r for r in records if r.get("timed_out")]
    vision   = [r["vision_ms"] for r in records if r.get("vision_ms") is not None]

    return {
        "n":            len(records),
        "timeout_rate": round(len(timeouts) / len(records), 4),
        "elapsed_ms": {
            "p50":  _percentile(elapsed, 50),
            "p95":  _percentile(elapsed, 95),
            "p99":  _percentile(elapsed, 99),
            "mean": round(sum(elapsed) / len(elapsed), 1),
        },
        "vision_ms": {
            "p50":  _percentile(vision, 50),
            "p95":  _percentile(vision, 95),
            "p99":  _percentile(vision, 99),
        } if vision else {},
    }
