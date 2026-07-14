#!/usr/bin/env python3
"""
CI latency gate for SentinelCodeAI streaming pipeline.

Reads streaming/latency_log.jsonl (written by real requests or
the synthetic benchmark below) and fails the build if:
  - p95 latency > P95_THRESHOLD_S
  - timeout_rate > MAX_TIMEOUT_RATE

Can also run a self-contained synthetic benchmark (--benchmark flag)
that fires N reviews against the running Ollama server and records
real latency before checking the gate.

Exit codes:
  0 = gate passed
  1 = gate failed or Ollama unavailable

Usage:
    # Gate only (reads existing log)
    python -m streaming.latency_gate

    # Benchmark then gate (used in CI)
    python -m streaming.latency_gate --benchmark --n 5
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time

from streaming.config import P95_THRESHOLD_S, STREAM_TIMEOUT_S

MAX_TIMEOUT_RATE = 0.10   # fail if >10% of requests time out

# Synthetic diffs for the CI benchmark (no Ollama model quality needed —
# we're measuring latency, not review quality)
_SYNTHETIC_DIFFS = [
    "+def add(a, b): return a + b",
    "+API_KEY = 'sk-hardcoded-secret'\n+client = Client(api_key=API_KEY)",
    '+sql = "SELECT * FROM users WHERE id = " + user_id\n+cursor.execute(sql)',
    "+for i in range(len(items)+1):\n+    process(items[i])",
    "+result = ''\n+for s in strings:\n+    result += s",
]


async def _run_benchmark(n: int) -> list[float]:
    """Run n synthetic reviews and return list of elapsed_ms values."""
    from streaming.streamer import stream_review_collect
    from streaming.latency_tracker import record_latency

    latencies = []
    for i, diff in enumerate((_SYNTHETIC_DIFFS * ((n // len(_SYNTHETIC_DIFFS)) + 1))[:n]):
        print(f"  [{i+1}/{n}] Reviewing synthetic diff...", end="", flush=True)
        t0 = time.perf_counter()
        _, elapsed_ms, timed_out = await stream_review_collect(diff)
        latencies.append(elapsed_ms)
        record_latency("/stream/review", elapsed_ms, timed_out=timed_out)
        status = "TIMEOUT" if timed_out else f"{elapsed_ms/1000:.1f}s"
        print(f" {status}")

    return latencies


def _check_gate() -> bool:
    """Read latency log and check thresholds. Returns True if passed."""
    from streaming.latency_tracker import compute_stats

    stats = compute_stats()

    if stats["n"] == 0:
        print("No latency records found. Run with --benchmark first, or send real requests.")
        return False

    p95_s = stats["elapsed_ms"].get("p95", 0) / 1000
    timeout_rate = stats["timeout_rate"]

    print(f"\n{'─'*50}")
    print(f" Latency Gate Results (last {stats['n']} requests)")
    print(f"{'─'*50}")
    print(f"  p50:          {stats['elapsed_ms'].get('p50',0)/1000:.2f}s")
    print(f"  p95:          {p95_s:.2f}s   (threshold: {P95_THRESHOLD_S:.0f}s)")
    print(f"  p99:          {stats['elapsed_ms'].get('p99',0)/1000:.2f}s")
    print(f"  mean:         {stats['elapsed_ms'].get('mean',0)/1000:.2f}s")
    print(f"  timeout rate: {timeout_rate:.1%}   (threshold: {MAX_TIMEOUT_RATE:.0%})")

    passed = True
    if p95_s > P95_THRESHOLD_S:
        print(f"\n  ✗ FAIL  p95 {p95_s:.1f}s > threshold {P95_THRESHOLD_S:.0f}s")
        passed = False
    else:
        print(f"\n  ✓ PASS  p95 {p95_s:.1f}s ≤ threshold {P95_THRESHOLD_S:.0f}s")

    if timeout_rate > MAX_TIMEOUT_RATE:
        print(f"  ✗ FAIL  timeout rate {timeout_rate:.1%} > {MAX_TIMEOUT_RATE:.0%}")
        passed = False
    else:
        print(f"  ✓ PASS  timeout rate {timeout_rate:.1%} ≤ {MAX_TIMEOUT_RATE:.0%}")

    print()
    return passed


def main() -> None:
    parser = argparse.ArgumentParser(description="SentinelCodeAI latency gate")
    parser.add_argument("--benchmark", action="store_true",
                        help="Run synthetic reviews before checking gate")
    parser.add_argument("--n", type=int, default=5,
                        help="Number of synthetic reviews to run (default: 5)")
    args = parser.parse_args()

    if args.benchmark:
        print(f"Running {args.n} synthetic reviews against Ollama...")
        try:
            asyncio.run(_run_benchmark(args.n))
        except Exception as exc:
            print(f"Benchmark failed: {exc}")
            print("Is Ollama running? Try: ollama serve")
            sys.exit(1)

    passed = _check_gate()
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
