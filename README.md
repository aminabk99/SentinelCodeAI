<div align="center">

# 🤖 SentinelCodeAI
### AI-Powered GitHub Pull Request Reviews — Fully Local

A GitHub App that automatically reviews every pull request using a **locally hosted LLM**.  
No API key. No cloud. No cost.

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)
![Ollama](https://img.shields.io/badge/Ollama-qwen2.5--coder:7b-black?style=for-the-badge)
![GitHub](https://img.shields.io/badge/GitHub-App-181717?style=for-the-badge&logo=github&logoColor=white)

<img width="800" alt="SentinelCodeAI demo" src="https://raw.githubusercontent.com/aminabk99/SentinelCodeAI/master/SentinelCodeAI_Photo.png"/>

</div>

---

## How It Works

1. Developer opens a PR → GitHub fires a webhook to the FastAPI server
2. Server verifies the HMAC-SHA256 signature and fetches the diff
3. Diff is sent to a local LLM via Ollama
4. Bot posts a structured review comment on the PR automatically

**Review covers:** 🐛 Bugs · 🔒 Security · ⚡ Performance · 💡 Suggestions · ✅ Summary

---
```
## Project Structure
SentinelCodeAI/
├── main.py              # FastAPI webhook server — signature verification, PR event handling
├── github_auth.py       # GitHub App JWT generation and installation token exchange
├── github_client.py     # Fetch PR diffs and post review comments via GitHub API
├── reviewer.py          # Sends diff to Ollama and returns structured review
├── .gitignore           # Excludes .env and private-key.pem
└── SentinelCodeAI_Photo.png  # Demo screenshot

```
## Setup

**Requirements:** Python 3.11+ · [Ollama](https://ollama.com) · [ngrok](https://ngrok.com) · GitHub account

**1. Clone & install**
```bash
git clone https://github.com/aminabk99/SentinelCodeAI
cd SentinelCodeAI
python -m venv venv && source venv/Scripts/activate  # Windows
pip install fastapi uvicorn requests PyJWT cryptography python-dotenv
```

**2. Pull the model** (~4.7GB)
```bash
ollama pull qwen2.5-coder:7b
```

**3. Create a GitHub App**
- GitHub → Settings → Developer Settings → GitHub Apps → **New GitHub App**
- Permissions: Pull Requests (Read & Write), Contents (Read)
- Subscribe to: Pull request events
- Save your **App ID**, **Webhook Secret**, and download your **Private Key** (.pem)
- Install the app on your repo

**4. Configure `.env`**
```env
GITHUB_APP_ID=your_app_id
GITHUB_PRIVATE_KEY_PATH=private-key.pem
GITHUB_WEBHOOK_SECRET=your_secret
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=qwen2.5-coder:7b
```

**5. Run** (3 terminals)
```bash
ollama serve                           # Terminal 1
uvicorn main:app --reload --port 8000  # Terminal 2
ngrok http 8000                        # Terminal 3
```
Set your GitHub App Webhook URL to `https://your-ngrok-url.ngrok-free.dev/webhook`

**6. Test** — open a PR on any repo the app is installed on. The bot reviews it automatically.

---

## Hardest Part
**GitHub App auth** — short-lived JWTs signed with RSA keys, exchanged for installation-scoped tokens. A silent `401` from a mismatched webhook secret took the most debugging to crack.

## Most Interesting
**Prompt engineering shapes everything.** Adding "never hallucinate issues not in the diff" and enforcing strict output sections turned vague responses into genuinely useful reviews.

---

## Security
- `.env` and `private-key.pem` are in `.gitignore` — never commit them
- Every webhook request verified with HMAC-SHA256

## Future Improvements
- Inline comments on specific changed lines
- Severity scoring with GitHub status checks
- Claude / GPT-4 API support
- Cloud deployment for 24/7 uptime

---

<div align="center">
  <sub>Built by <a href="https://github.com/aminabk99">Amina Bilal</a> · <a href="https://linkedin.com/in/amina-bilal-926340382">LinkedIn</a></sub>
</div>

---

## Fine-Tuning with LoRA & DPO

SentinelCodeAI's reviewer has one job: produce a structured 5-section markdown review for every PR diff, flag real issues, and write "None found." for any section that has nothing to report. The base `tinyllama` model frequently skips sections, hallucinates bugs on clean diffs, or outputs unstructured prose. LoRA SFT + DPO fixes all three.

### What's in `finetune/`

| File | Purpose |
|------|---------|
| `config.py` | Base model (TinyLlama), LoRA rank/alpha, training args (max_seq_length=1024) |
| `data/generate_sft.py` | 40 (diff → correct review) pairs across 7 categories |
| `data/generate_dpo.py` | 40 preference pairs covering 4 failure modes |
| `train_sft.py` | LoRA SFT — teaches the 5-section output format |
| `train_dpo.py` | DPO from SFT checkpoint — reinforces "None found." and no hallucination |
| `eval.py` | Measures section compliance, none-found rate, hallucination on clean diffs |

### Dataset

**SFT — 40 examples:**

| Category | Count |
|----------|-------|
| SQL injection | 5 |
| Hardcoded secrets | 5 |
| Logic / off-by-one errors | 8 |
| Performance issues | 5 |
| Security (non-SQL) | 5 |
| Clean code ("None found." in most sections) | 7 |
| Multi-issue diffs | 5 |

**DPO — 40 preference pairs (chosen vs. rejected):**

| Failure mode in rejected | Count |
|--------------------------|-------|
| Missing sections (only reports one section, skips rest) | 10 |
| Hallucinated issues (flags bugs not in the diff) | 10 |
| Wrong format (plain prose, no headers) | 10 |
| Skips "None found." (leaves sections blank) | 10 |

### Quick start

```bash
# Install fine-tuning deps
pip install torch transformers peft trl datasets accelerate

# Generate datasets
python -m finetune.data.generate_sft
python -m finetune.data.generate_dpo

# Train
python -m finetune.train_sft    # ~25 min on GPU
python -m finetune.train_dpo    # ~15 min on GPU

# Evaluate
python -m finetune.eval --adapter both
```

### Expected results (illustrative)

| Model | Section Compliance | None-Found Rate | Hallucinations on clean diffs |
|-------|-------------------|-----------------|-------------------------------|
| Base TinyLlama | ~40% | ~35% | 4/5 |
| + SFT (LoRA r=16) | ~80% | ~75% | 1/5 |
| + DPO (SFT→DPO) | ~92% | ~90% | 0/5 |

> **Section compliance** = fraction of responses containing all 5 required headers. **None-found rate** = fraction of empty sections that correctly say "None found." rather than leaving them blank. **Hallucination on clean diffs** = how often the model flags bugs on syntactically and semantically correct code.

---

## Real-Time Streaming & Multimodal Review (Project 5)

SentinelCodeAI's webhook handler now supports **streaming inference** and **multimodal input** (code diff + CI screenshot).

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
