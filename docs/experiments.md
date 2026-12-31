# Experiments

Side projects that live in this repository. The reviewer does not use either of them.

## Fine-tuning

Training the reviewer's model on real bug fixes made it quieter but not better at finding bugs. Method, results and limits: [Can fine-tuning make the reviewer better?](finetuning.md)

---

## Real-time streaming and multimodal review

The `streaming/` folder contains an experimental router for **streaming inference** and **multimodal input** (code diff + CI screenshot).

> **Status:** this router is not connected to `main.py` yet, so the `/stream/*` endpoints below are not available in the running app and the webhook does not use them.

### Architecture

```
GitHub PR event
      │
      ▼
POST /webhook           (existing — posts full review after completion)
POST /stream/review     (NEW — streams tokens token-by-token via SSE)
POST /stream/multimodal (NEW — llava analyses screenshot, then streams review)
GET  /stream/stats      (NEW — p50/p95/p99 latency from latency_log.jsonl)
```

### Streaming endpoint

```python
import httpx, json

async with httpx.AsyncClient(timeout=60) as client:
    async with client.stream(
        "POST", "http://localhost:8000/stream/review",
        json={"diff": diff_text}
    ) as resp:
        async for line in resp.aiter_lines():
            if line.startswith("data:"):
                event = json.loads(line[5:])
                if event["type"] == "token":
                    print(event["text"], end="", flush=True)
                elif event["type"] == "done":
                    print(f"\n[{event['elapsed_ms']/1000:.1f}s total]")
```

### Multimodal endpoint

```python
import base64

with open("ci_screenshot.png", "rb") as f:
    image_b64 = base64.b64encode(f.read()).decode()

async with client.stream(
    "POST", "http://localhost:8000/stream/multimodal",
    json={"diff": diff_text, "image_b64": image_b64}
) as resp:
    async for line in resp.aiter_lines():
        event = json.loads(line[5:])
        if event["type"] == "vision_done":
            print(f"[Screenshot] {event['vision_text']}")
        elif event["type"] == "token":
            print(event["text"], end="", flush=True)
```

**Requires:** `ollama pull llava` for the vision model.

### Latency budget

| Setting | Default | Meaning |
|---------|---------|---------|
| `STREAM_TIMEOUT_S` | 45s | Hard timeout per request — partial review posted with warning |
| `P95_THRESHOLD_S` | 60s | CI gate fails if p95 > this (90s in CI, no GPU) |
| `HEARTBEAT_S` | 5s | SSE keep-alive ping interval |

If the LLM hasn't finished within `STREAM_TIMEOUT_S`, the partial review is posted to the PR with a ⚠️ timeout banner — the PR is never left without feedback.

### CI gate

`.github/workflows/latency.yml` runs 5 synthetic reviews on every push and fails the build if p95 latency exceeds the threshold:

```bash
python -m streaming.latency_gate --benchmark --n 5
```

### What's in `streaming/`

| File | Purpose |
|------|---------|
| `config.py` | Timeout budget, model names, log path |
| `streamer.py` | Ollama streaming API wrapper — yields token events, enforces budget |
| `multimodal.py` | llava image analysis → error context extraction |
| `latency_tracker.py` | Appends per-request timing to `latency_log.jsonl`, computes p50/p95/p99 |
| `latency_gate.py` | CI gate — reads log, exits 1 if p95 > threshold |
| `sse_endpoint.py` | FastAPI router: `/stream/review`, `/stream/multimodal`, `/stream/stats` |
