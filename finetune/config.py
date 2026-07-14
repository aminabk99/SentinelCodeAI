"""
Fine-tuning configuration for SentinelCodeAI code review.

Task: given a PR diff, produce a structured markdown review in exactly
this 5-section format:

    ## 🐛 Bugs & Logic Errors
    ## 🔒 Security Issues
    ## ⚡ Performance
    ## 💡 Suggestions
    ## ✅ Summary

Fine-tuning teaches:
  1. Always emit all 5 sections — never skip one
  2. Write "None found." for sections with nothing to report
  3. Never hallucinate issues not present in the diff
  4. Stay concise — one bullet per issue, no padding

Base model: TinyLlama/TinyLlama-1.1B-Chat-v1.0
  Same family as the Ollama tinyllama used by the agent.
  Small enough for single-GPU fine-tuning (6–8 GB VRAM) or Colab.

Code review sequences are longer than JSON actions, so max_seq_length
is increased to 1024 and batch size reduced accordingly.
"""

from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
REPO_ROOT    = Path(__file__).parent.parent
FINETUNE_DIR = Path(__file__).parent
DATA_DIR     = FINETUNE_DIR / "data"
ADAPTER_DIR  = FINETUNE_DIR / "adapters"

SFT_DATA_PATH = DATA_DIR / "sft_dataset.jsonl"
DPO_DATA_PATH = DATA_DIR / "dpo_dataset.jsonl"
SFT_ADAPTER   = ADAPTER_DIR / "sft"
DPO_ADAPTER   = ADAPTER_DIR / "dpo"

# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------
BASE_MODEL = "TinyLlama/TinyLlama-1.1B-Chat-v1.0"

# Required section headers — used in eval to measure format compliance
REQUIRED_SECTIONS = [
    "## 🐛 Bugs & Logic Errors",
    "## 🔒 Security Issues",
    "## ⚡ Performance",
    "## 💡 Suggestions",
    "## ✅ Summary",
]

# ---------------------------------------------------------------------------
# LoRA hyperparameters
# ---------------------------------------------------------------------------
@dataclass
class LoRAConfig:
    r: int              = 16
    lora_alpha: int     = 32
    lora_dropout: float = 0.05
    bias: str           = "none"
    task_type: str      = "CAUSAL_LM"
    target_modules: list[str] = field(default_factory=lambda: [
        "q_proj", "v_proj", "k_proj", "o_proj",
        "gate_proj", "up_proj", "down_proj",
    ])

# ---------------------------------------------------------------------------
# SFT training arguments
# ---------------------------------------------------------------------------
@dataclass
class SFTTrainingConfig:
    output_dir: str          = str(SFT_ADAPTER)
    num_train_epochs: int    = 3
    per_device_train_batch_size: int = 2    # smaller than LLM_Agent (longer sequences)
    gradient_accumulation_steps: int = 8   # effective batch = 16
    learning_rate: float     = 2e-4
    warmup_ratio: float      = 0.05
    lr_scheduler_type: str   = "cosine"
    logging_steps: int       = 5
    save_strategy: str       = "epoch"
    fp16: bool               = True
    max_seq_length: int      = 1024        # diffs + reviews need more space
    packing: bool            = False

# ---------------------------------------------------------------------------
# DPO training arguments
# ---------------------------------------------------------------------------
@dataclass
class DPOTrainingConfig:
    output_dir: str          = str(DPO_ADAPTER)
    num_train_epochs: int    = 2
    per_device_train_batch_size: int = 1
    gradient_accumulation_steps: int = 16  # effective batch = 16
    learning_rate: float     = 5e-5
    beta: float              = 0.1
    warmup_ratio: float      = 0.1
    lr_scheduler_type: str   = "cosine"
    logging_steps: int       = 5
    save_strategy: str       = "epoch"
    fp16: bool               = True
    max_length: int          = 1024
    max_prompt_length: int   = 768
