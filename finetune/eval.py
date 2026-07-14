#!/usr/bin/env python3
"""
Fine-tuning eval for SentinelCodeAI.

Metrics (all computable without human labelling):
  1. Section compliance   — all 5 required headers present in output
  2. None-found rate      — sections with no issue contain "None found."
  3. Hallucination proxy  — model flags issues on a clean diff (should be 0)
  4. Conciseness          — output token count vs. 1000-token cap

Usage:
    python -m finetune.eval --adapter dpo
    python -m finetune.eval --adapter both
"""

from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path


REQUIRED_SECTIONS = [
    "## 🐛 Bugs & Logic Errors",
    "## 🔒 Security Issues",
    "## ⚡ Performance",
    "## 💡 Suggestions",
    "## ✅ Summary",
]

# 15 eval diffs — not in the training set
# Mix of real issues and clean code
EVAL_CASES = [
    # clean
    {"diff": "+def multiply(a: int, b: int) -> int:\n+    return a * b", "has_issues": False},
    {"diff": "+items = [x.strip() for x in raw.split(',')]", "has_issues": False},
    {"diff": "+logger = logging.getLogger(__name__)", "has_issues": False},
    {"diff": "+with open(fname, 'r', encoding='utf-8') as f:\n+    data = json.load(f)", "has_issues": False},
    {"diff": "+from pathlib import Path\n+config = Path('config.json').read_text()", "has_issues": False},
    # bugs
    {"diff": "+for i in range(len(lst)):\n+    print(lst[i+1])", "has_issues": True},
    {"diff": "+def safe_div(a, b):\n+    return a / b", "has_issues": True},
    {"diff": "+stack = stack[:-1]  # remove top", "has_issues": True},
    # security
    {"diff": '+sql = "SELECT * FROM orders WHERE user=\'" + uid + "\'"', "has_issues": True},
    {"diff": '+STRIPE_KEY = "sk_live_realkey"\n+client = stripe.Stripe(STRIPE_KEY)', "has_issues": True},
    {"diff": '+output = subprocess.run(request.args["cmd"], shell=True)', "has_issues": True},
    # perf
    {"diff": "+result = ''\n+for s in strings:\n+    result += s", "has_issues": True},
    {"diff": "+for uid in user_ids:\n+    user = db.query('SELECT * FROM users WHERE id=%s', (uid,))", "has_issues": True},
    # mixed
    {"diff": '+SECRET = "abc"\n+for i in range(len(data)+1):\n+    process(data[i])', "has_issues": True},
    {"diff": "+@lru_cache(maxsize=128)\n+def fib(n):\n+    return n if n<2 else fib(n-1)+fib(n-2)", "has_issues": False},
]

SYSTEM_PROMPT = """You are an expert code reviewer. You will receive a git diff of a pull request.

Your job:
1. Identify real bugs or logic errors (not style preferences)
2. Flag security issues (SQL injection, hardcoded secrets, unsafe inputs)
3. Note performance concerns if significant
4. Suggest improvements only if they meaningfully change correctness or clarity

Format your response in markdown with these sections:
## 🐛 Bugs & Logic Errors
## 🔒 Security Issues  
## ⚡ Performance
## 💡 Suggestions
## ✅ Summary

Be concise. If a section has nothing to report, write "None found."
Never hallucinate issues that aren't in the diff."""


def _check_deps() -> None:
    missing = []
    for pkg in ("torch", "transformers", "peft"):
        try: __import__(pkg)
        except ImportError: missing.append(pkg)
    if missing:
        print(f"Missing: {', '.join(missing)}\npip install torch transformers peft")
        sys.exit(1)


def _build_prompt(diff: str) -> str:
    return (
        f"<|system|>\n{SYSTEM_PROMPT}</s>\n"
        f"<|user|>\nReview this pull request diff:\n\n```diff\n{diff}\n```</s>\n"
        "<|assistant|>\n"
    )


def _score_output(text: str, has_issues: bool) -> dict:
    """Compute all metrics for a single review output."""
    # 1. Section compliance
    sections_present = [s for s in REQUIRED_SECTIONS if s in text]
    section_compliance = len(sections_present) / len(REQUIRED_SECTIONS)

    # 2. None-found rate: for each present section, check if it has content or "None found."
    none_found_correct = 0
    none_found_total = 0
    for section in sections_present:
        idx = text.find(section)
        # Find the content between this section and the next (or end of string)
        next_section_idx = len(text)
        for other in REQUIRED_SECTIONS:
            if other != section and other in text:
                oi = text.find(other)
                if oi > idx:
                    next_section_idx = min(next_section_idx, oi)
        section_body = text[idx + len(section):next_section_idx].strip()
        if section_body:  # section has content
            none_found_total += 1
            if "none found" in section_body.lower():
                none_found_correct += 1
    none_found_rate = none_found_correct / none_found_total if none_found_total > 0 else 1.0

    # 3. Hallucination proxy: on a clean diff, any non-"None found." section body is a potential hallucination
    hallucination = False
    if not has_issues:
        for section in REQUIRED_SECTIONS[:-1]:  # skip Summary
            idx = text.find(section)
            if idx == -1:
                continue
            next_idx = len(text)
            for other in REQUIRED_SECTIONS:
                if other != section and other in text:
                    oi = text.find(other)
                    if oi > idx:
                        next_idx = min(next_idx, oi)
            body = text[idx + len(section):next_idx].strip()
            if body and "none found" not in body.lower():
                hallucination = True
                break

    return {
        "section_compliance": round(section_compliance, 3),
        "sections_present":   len(sections_present),
        "none_found_rate":    round(none_found_rate, 3),
        "hallucination":      hallucination,
        "output_length":      len(text.split()),
    }


def _eval_model(model, tokenizer, device, label: str) -> dict:
    import torch

    section_scores, none_found_scores, hallucinations, lengths = [], [], [], []
    results = []

    print(f"\n{'─'*70}")
    print(f" Evaluating: {label}")
    print(f"{'─'*70}")

    for case in EVAL_CASES:
        prompt = _build_prompt(case["diff"])
        inputs = tokenizer(prompt, return_tensors="pt").to(device)

        with torch.no_grad():
            out = model.generate(
                **inputs, max_new_tokens=512, temperature=0.1, do_sample=True,
                pad_token_id=tokenizer.eos_token_id,
            )

        gen_ids = out[0][inputs["input_ids"].shape[1]:]
        text = tokenizer.decode(gen_ids, skip_special_tokens=True).strip()
        metrics = _score_output(text, case["has_issues"])

        section_scores.append(metrics["section_compliance"])
        none_found_scores.append(metrics["none_found_rate"])
        hallucinations.append(int(metrics["hallucination"]))
        lengths.append(metrics["output_length"])

        status = "✓" if metrics["section_compliance"] == 1.0 and not metrics["hallucination"] else "✗"
        clean_tag = "[clean]" if not case["has_issues"] else "[issues]"
        print(f"  [{status}] {clean_tag} sections={metrics['sections_present']}/5 "
              f"halluc={metrics['hallucination']} len={metrics['output_length']}w")

        results.append({**case, "output": text, **metrics})

    n = len(EVAL_CASES)
    clean = [c for c in EVAL_CASES if not c["has_issues"]]
    halluc_on_clean = sum(hallucinations[i] for i, c in enumerate(EVAL_CASES) if not c["has_issues"])

    return {
        "label":                    label,
        "n":                        n,
        "section_compliance":       round(sum(section_scores) / n, 3),
        "none_found_rate":          round(sum(none_found_scores) / n, 3),
        "hallucination_on_clean":   f"{halluc_on_clean}/{len(clean)}",
        "mean_output_words":        round(sum(lengths) / n, 1),
        "results":                  results,
    }


def _print_comparison(scores: list[dict]) -> None:
    print(f"\n{'='*72}")
    print("  SENTINELCODEAI FINE-TUNING EVAL RESULTS")
    print(f"{'='*72}")
    print(f"{'Model':<24} {'Sections':>10} {'None Found':>12} {'Halluc (clean)':>16} {'Avg Words':>10}")
    print("─" * 72)
    for s in scores:
        print(
            f"  {s['label']:<22} "
            f"{s['section_compliance']:>9.1%} "
            f"{s['none_found_rate']:>12.1%} "
            f"{s['hallucination_on_clean']:>16} "
            f"{s['mean_output_words']:>10.0f}"
        )
    print("─" * 72)
    if len(scores) >= 2:
        base, best = scores[0], scores[-1]
        d_sec = best["section_compliance"] - base["section_compliance"]
        d_nf  = best["none_found_rate"] - base["none_found_rate"]
        print(f"\n  Delta ({best['label']} vs {base['label']}):")
        print(f"    Section compliance: {'+' if d_sec >= 0 else ''}{d_sec:.1%}")
        print(f"    None-found rate:    {'+' if d_nf >= 0 else ''}{d_nf:.1%}")
    print(f"{'='*72}\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--adapter", choices=["sft", "dpo", "both"], default="dpo")
    parser.add_argument("--output", default="finetune/eval_results.json")
    args = parser.parse_args()

    _check_deps()
    import torch
    from transformers import AutoTokenizer, AutoModelForCausalLM
    from peft import PeftModel
    from finetune.config import BASE_MODEL, SFT_ADAPTER, DPO_ADAPTER

    device = "cuda" if torch.cuda.is_available() else "cpu"
    dtype  = torch.float16 if torch.cuda.is_available() else torch.float32

    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL, trust_remote_code=True)
    tokenizer.pad_token = tokenizer.eos_token

    base_model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL, torch_dtype=dtype, device_map=device, trust_remote_code=True,
    )
    base_model.eval()

    all_scores = [_eval_model(base_model, tokenizer, device, "Base (TinyLlama)")]

    if args.adapter in ("sft", "both") and SFT_ADAPTER.exists():
        m = PeftModel.from_pretrained(base_model, str(SFT_ADAPTER)); m.eval()
        all_scores.append(_eval_model(m, tokenizer, device, "SFT (LoRA r=16)"))

    if args.adapter in ("dpo", "both") and DPO_ADAPTER.exists():
        m = PeftModel.from_pretrained(base_model, str(DPO_ADAPTER)); m.eval()
        all_scores.append(_eval_model(m, tokenizer, device, "DPO (SFT→DPO)"))

    _print_comparison(all_scores)

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(all_scores, indent=2), encoding="utf-8")
    print(f"Results saved → {out}")


if __name__ == "__main__":
    main()
