"""Fine-tune the reviewer's model with QLoRA.

The 7 billion weights stay frozen and are held in 4 bits, so they fit on a free
16 GB graphics card. Next to each big weight matrix W sit two thin ones, A and B,
and the model computes W x + B(A x). Only A and B are trained: under 1% as many
numbers. finetune/merge.py adds BA into W afterwards.

The loss counts only the review, not the prompt, so the model learns to write
reviews and not to write diffs.

    torchrun --nproc_per_node 2 -m finetune.train --data data --out adapter
"""

import argparse
import json
import math
import os
from pathlib import Path

import torch
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, Trainer, TrainingArguments

BASE = os.getenv("BASE_MODEL", "Qwen/Qwen2.5-Coder-7B-Instruct")
MAX_TOKENS = 3_000
IGNORE = -100           # a label the loss skips


def encode(messages: list[dict], tokenizer) -> dict:
    """Token ids for one conversation, with labels only on the answer."""
    prompt = tokenizer.apply_chat_template(messages[:-1], tokenize=False, add_generation_prompt=True)
    answer = messages[-1]["content"] + "<|im_end|>\n"
    p, a = (tokenizer(t, add_special_tokens=False)["input_ids"] for t in (prompt, answer))
    return {"input_ids": p + a, "labels": [IGNORE] * len(p) + a}


def read_jsonl(path: Path) -> list[dict]:
    """Not splitlines(), which also breaks at rare characters that real code contains."""
    return [json.loads(line) for line in path.read_text().split("\n") if line]


def load_rows(path: Path, tokenizer) -> list[dict]:
    rows = [encode(row["messages"], tokenizer) for row in read_jsonl(path)]
    kept = [r for r in rows if len(r["input_ids"]) <= MAX_TOKENS]
    print(f"{path.name}: {len(kept)} examples, {len(rows) - len(kept)} too long, "
          f"{sum(len(r['input_ids']) for r in kept) / max(len(kept), 1):.0f} tokens on average")
    return kept


def dev_rows(path: Path, tokenizer) -> list[dict]:
    from finetune.teach import chat
    rows = [encode(chat(p[k], p[f"{k}_review"])["messages"], tokenizer) for p in read_jsonl(path) for k in ("buggy", "fixed")]
    return [r for r in rows if len(r["input_ids"]) <= MAX_TOKENS]


def collate(pad: int):
    def pad_batch(rows: list[dict]) -> dict:
        n = max(len(r["input_ids"]) for r in rows)
        fill = lambda key, value: torch.tensor([r[key] + [value] * (n - len(r[key])) for r in rows])
        return {"input_ids": fill("input_ids", pad), "labels": fill("labels", IGNORE),
                "attention_mask": torch.tensor([[1] * len(r["input_ids"]) + [0] * (n - len(r["input_ids"])) for r in rows])}
    return pad_batch


class ReviewTrainer(Trainer):
    """Scores the 152,000 possible next words only where a word of the review comes next.

    Doing it for the whole prompt too, which the loss ignores, runs out of memory.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.model_accepts_loss_kwargs = False      # the loss below is a plain average per example

    def compute_loss(self, model, inputs, return_outputs=False, num_items_in_batch=None):
        labels = inputs["labels"][0]                # one example at a time
        next_word = labels.roll(-1)
        next_word[-1] = IGNORE
        spots = (next_word != IGNORE).nonzero().squeeze(1)
        out = model(input_ids=inputs["input_ids"], attention_mask=inputs["attention_mask"], logits_to_keep=spots)
        loss = torch.nn.functional.cross_entropy(out.logits[0].float(), next_word[spots])
        return (loss, out) if return_outputs else loss


def load_model(rank: int):
    gpu = torch.cuda.is_available()
    four_bit = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                                  bnb_4bit_compute_dtype=torch.float16) if gpu else None
    model = AutoModelForCausalLM.from_pretrained(BASE, quantization_config=four_bit, attn_implementation="sdpa",
                                                 dtype=torch.float16 if gpu else torch.float32,
                                                 device_map={"": int(os.getenv("LOCAL_RANK", 0))} if gpu else None)
    if gpu:
        model = prepare_model_for_kbit_training(model, gradient_checkpointing_kwargs={"use_reentrant": False})
    model.config.use_cache = False
    return get_peft_model(model, LoraConfig(
        r=rank, lora_alpha=2 * rank, lora_dropout=0.05, task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--epochs", type=float, default=2)
    parser.add_argument("--rank", type=int, default=16)
    parser.add_argument("--lr", type=float, default=1e-4)
    parser.add_argument("--batch", type=int, default=16, help="examples per update, over all cards")
    args = parser.parse_args()

    tokenizer = AutoTokenizer.from_pretrained(BASE)
    train, dev = load_rows(args.data / "train.jsonl", tokenizer), dev_rows(args.data / "dev.jsonl", tokenizer)[:200]
    model = load_model(args.rank)
    model.print_trainable_parameters()
    gpu, cards = torch.cuda.is_available(), int(os.getenv("WORLD_SIZE", 1))
    steps = math.ceil(len(train) * args.epochs / args.batch)
    trainer = ReviewTrainer(
        model=model, train_dataset=train, eval_dataset=dev, data_collator=collate(tokenizer.pad_token_id),
        args=TrainingArguments(
            output_dir=str(args.out / "checkpoints"), num_train_epochs=args.epochs, learning_rate=args.lr,
            per_device_train_batch_size=1, per_device_eval_batch_size=1,
            gradient_accumulation_steps=max(1, args.batch // cards),
            lr_scheduler_type="cosine", warmup_steps=max(1, steps // 20), max_grad_norm=1.0,
            fp16=gpu, gradient_checkpointing=gpu, gradient_checkpointing_kwargs={"use_reentrant": False},
            eval_strategy="steps", eval_steps=max(1, steps // 8), eval_on_start=True, prediction_loss_only=True,
            save_strategy="epoch", save_only_model=True, logging_steps=5, report_to="none", seed=0,
            remove_unused_columns=False, ddp_find_unused_parameters=False))
    trainer.train()
    if trainer.is_world_process_zero():
        model.save_pretrained(args.out)
        tokenizer.save_pretrained(args.out)
        (args.out / "log.json").write_text(json.dumps(trainer.state.log_history, indent=1))


if __name__ == "__main__":
    main()
