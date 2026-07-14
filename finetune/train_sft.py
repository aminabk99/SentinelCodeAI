#!/usr/bin/env python3
"""
LoRA SFT for SentinelCodeAI code review.

Same PEFT/TRL structure as Local_LLM_Agent but with longer sequences
(max_seq_length=1024) since diffs + reviews are much longer than JSON actions.

Usage:
    python -m finetune.data.generate_sft   # generate dataset first
    python -m finetune.train_sft
"""

from __future__ import annotations
import json
import sys


def _check_deps() -> None:
    missing = [p for p in ("torch", "transformers", "peft", "trl", "datasets") if not __import__(p, globals(), locals(), [], 0) and True]
    # simpler check:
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
    from transformers import AutoTokenizer, AutoModelForCausalLM, TrainingArguments
    from peft import LoraConfig, get_peft_model, TaskType
    from trl import SFTTrainer, DataCollatorForCompletionOnlyLM

    from finetune.config import (
        BASE_MODEL, SFT_DATA_PATH, SFT_ADAPTER, LoRAConfig, SFTTrainingConfig,
    )
    from finetune.data.generate_sft import generate as gen_sft

    # 1. Dataset
    if not SFT_DATA_PATH.exists():
        print("Generating SFT dataset...")
        examples = gen_sft()
        SFT_DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
        with SFT_DATA_PATH.open("w", encoding="utf-8") as f:
            for ex in examples: f.write(json.dumps(ex) + "\n")

    raw = [json.loads(l) for l in SFT_DATA_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]

    def _format(ex: dict) -> dict:
        return {"text": (
            f"<|system|>\n{ex['system']}</s>\n"
            f"<|user|>\n{ex['prompt']}</s>\n"
            f"<|assistant|>\n{ex['completion']}</s>\n"
        )}

    dataset = Dataset.from_list([_format(e) for e in raw])
    print(f"Dataset: {len(dataset)} examples")

    # 2. Tokenizer
    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL, trust_remote_code=True)
    tokenizer.pad_token = tokenizer.eos_token
    tokenizer.padding_side = "right"

    # 3. Model
    cfg = SFTTrainingConfig()
    lora_cfg = LoRAConfig()
    device_map = "auto" if torch.cuda.is_available() else "cpu"
    dtype = torch.float16 if torch.cuda.is_available() else torch.float32

    model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL, torch_dtype=dtype, device_map=device_map, trust_remote_code=True,
    )
    model.config.use_cache = False

    # 4. LoRA
    model = get_peft_model(model, LoraConfig(
        r=lora_cfg.r, lora_alpha=lora_cfg.lora_alpha,
        lora_dropout=lora_cfg.lora_dropout, bias=lora_cfg.bias,
        task_type=TaskType.CAUSAL_LM, target_modules=lora_cfg.target_modules,
    ))
    model.print_trainable_parameters()

    # 5. Training
    training_args = TrainingArguments(
        output_dir=cfg.output_dir,
        num_train_epochs=cfg.num_train_epochs,
        per_device_train_batch_size=cfg.per_device_train_batch_size,
        gradient_accumulation_steps=cfg.gradient_accumulation_steps,
        learning_rate=cfg.learning_rate, warmup_ratio=cfg.warmup_ratio,
        lr_scheduler_type=cfg.lr_scheduler_type, logging_steps=cfg.logging_steps,
        save_strategy=cfg.save_strategy,
        fp16=cfg.fp16 and torch.cuda.is_available(), report_to="none",
        dataloader_num_workers=0,
    )
    collator = DataCollatorForCompletionOnlyLM(
        response_template="<|assistant|>\n", tokenizer=tokenizer,
    )
    trainer = SFTTrainer(
        model=model, train_dataset=dataset, args=training_args,
        data_collator=collator, dataset_text_field="text",
        max_seq_length=cfg.max_seq_length, packing=cfg.packing,
    )

    print("\nStarting SFT training...")
    trainer.train()

    SFT_ADAPTER.mkdir(parents=True, exist_ok=True)
    trainer.model.save_pretrained(str(SFT_ADAPTER))
    tokenizer.save_pretrained(str(SFT_ADAPTER))
    print(f"\nSFT adapter saved → {SFT_ADAPTER}")
    print("Next: python -m finetune.train_dpo")


if __name__ == "__main__":
    main()
