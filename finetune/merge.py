"""Add the trained adapter into the original weights: W + BA, one ordinary model again.

    python -m finetune.merge ADAPTER OUT
"""

import sys

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

from finetune.train import BASE

adapter, out = sys.argv[1:]
model = AutoModelForCausalLM.from_pretrained(BASE, dtype=torch.float16)
PeftModel.from_pretrained(model, adapter).merge_and_unload().save_pretrained(out)
AutoTokenizer.from_pretrained(BASE).save_pretrained(out)
