#!/usr/bin/env python3
"""
DPO fine-tuning for SentinelCodeAI.

Starts from SFT adapter and reinforces the preference signal:
  chosen  = correct 5-section review with "None found."
  rejected = hallucinated / missing sections / wrong format / empty sections

Usage:
    python -m finetune.train_dpo
Adapter saved to: finetune/adapters/dpo/
"""

from __future__ import annotations
import json
import sys


def _check_deps() -> None:
    missing = []
    for pkg in ("torch", "transformers", "peft", "trl", "datasets"):
        try: __import__(pkg)
        except ImportError: missing.append(pkg)
    if missing:
        print(f"Missing: {', '.join(missing)}\npip install torch transformers peft trl datasets accelerate")
        sys.exit(1)


def main() -> None:
    _check_deps()

    import torch
    from datasets import Dataset
    from transformers import AutoTokenizer, AutoModelForCausalLM
    from peft import PeftModel, LoraConfig, TaskType, get_peft_model
    from trl import DPOTrainer, DPOConfig

    from finetune.config import (
        BASE_MODEL, DPO_DATA_PATH, SFT_ADAPTER, DPO_ADAPTER, LoRAConfig, DPOTrainingConfig,
    )
    from finetune.data.generate_dpo import generate as gen_dpo

    # 1. Dataset
    if not DPO_DATA_PATH.exists():
        print("Generating DPO dataset...")
        examples = gen_dpo()
        DPO_DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
        with DPO_DATA_PATH.open("w", encoding="utf-8") as f:
            for ex in examples: f.write(json.dumps(ex) + "\n")

    raw = [json.loads(l) for l in DPO_DATA_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]

    def _format(ex: dict) -> dict:
        return {
            "prompt":   f"<|system|>\n{ex['system']}</s>\n<|user|>\n{ex['prompt']}</s>\n<|assistant|>\n",
            "chosen":   ex["chosen"] + "</s>",
            "rejected": ex["rejected"] + "</s>",
        }

    dataset = Dataset.from_list([_format(e) for e in raw])
    print(f"DPO dataset: {len(dataset)} preference pairs")

    # 2. Tokenizer
    tok_path = str(SFT_ADAPTER) if SFT_ADAPTER.exists() else BASE_MODEL
    tokenizer = AutoTokenizer.from_pretrained(tok_path, trust_remote_code=True)
    tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = "left"

    # 3. Model
    device_map = "auto" if torch.cuda.is_available() else "cpu"
    dtype = torch.float16 if torch.cuda.is_available() else torch.float32

    base_model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL, torch_dtype=dtype, device_map=device_map, trust_remote_code=True,
    )

    if SFT_ADAPTER.exists():
        model = PeftModel.from_pretrained(base_model, str(SFT_ADAPTER), is_trainable=True)
    else:
        print("WARNING: No SFT adapter found — starting DPO from base model.")
        lora_cfg = LoRAConfig()
        model = get_peft_model(base_model, LoraConfig(
            r=lora_cfg.r, lora_alpha=lora_cfg.lora_alpha,
            lora_dropout=lora_cfg.lora_dropout, bias=lora_cfg.bias,
            task_type=TaskType.CAUSAL_LM, target_modules=lora_cfg.target_modules,
        ))

    model.config.use_cache = False
    ref_model = AutoModelForCausalLM.from_pretrained(
        tok_path if SFT_ADAPTER.exists() else BASE_MODEL,
        torch_dtype=dtype, device_map=device_map, trust_remote_code=True,
    )

    # 4. DPO config
    cfg = DPOTrainingConfig()
    dpo_config = DPOConfig(
        output_dir=cfg.output_dir,
        num_train_epochs=cfg.num_train_epochs,
        per_device_train_batch_size=cfg.per_device_train_batch_size,
        gradient_accumulation_steps=cfg.gradient_accumulation_steps,
        learning_rate=cfg.learning_rate, beta=cfg.beta,
        warmup_ratio=cfg.warmup_ratio, lr_scheduler_type=cfg.lr_scheduler_type,
        logging_steps=cfg.logging_steps, save_strategy=cfg.save_strategy,
        fp16=cfg.fp16 and torch.cuda.is_available(),
        max_length=cfg.max_length, max_prompt_length=cfg.max_prompt_length,
        report_to="none",
    )

    print("\nStarting DPO training...")
    trainer = DPOTrainer(
        model=model, ref_model=ref_model, args=dpo_config,
        train_dataset=dataset, tokenizer=tokenizer,
    )
    trainer.train()

    DPO_ADAPTER.mkdir(parents=True, exist_ok=True)
    trainer.model.save_pretrained(str(DPO_ADAPTER))
    tokenizer.save_pretrained(str(DPO_ADAPTER))
    print(f"\nDPO adapter saved → {DPO_ADAPTER}")
    print("Next: python -m finetune.eval")


if __name__ == "__main__":
    main()
