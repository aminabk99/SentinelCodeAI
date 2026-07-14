"""
Streaming + multimodal configuration for SentinelCodeAI.

Latency budget model:
  STREAM_TIMEOUT_S  — hard wall-clock limit per review request.
                      If the LLM hasn't finished by this point, we flush
                      whatever tokens arrived and append a timeout warning.
  P95_THRESHOLD_S   — p95 latency limit enforced in CI.
                      The latency gate fails the build if p95 exceeds this.
  HEARTBEAT_S       — SSE keep-alive ping interval (prevents proxy timeouts).

Vision model:
  VISION_MODEL      — Ollama model used for image analysis (llava or bakllava).
                      Must be pulled first: `ollama pull llava`.
"""

from __future__ import annotations
import os
from pathlib import Path

# Ollama connection
OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
REVIEW_MODEL:    str = os.getenv("OLLAMA_MODEL", "qwen2.5-coder:7b")
VISION_MODEL:    str = os.getenv("OLLAMA_VISION_MODEL", "llava")

# Latency budgets
STREAM_TIMEOUT_S: float = float(os.getenv("STREAM_TIMEOUT_S", "45"))
P95_THRESHOLD_S:  float = float(os.getenv("P95_THRESHOLD_S", "60"))
HEARTBEAT_S:      float = float(os.getenv("HEARTBEAT_S", "5"))

# Latency log
LATENCY_LOG: Path = Path(__file__).parent / "latency_log.jsonl"
