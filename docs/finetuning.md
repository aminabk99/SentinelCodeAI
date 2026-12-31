# Can fine-tuning make the reviewer better?

**No, not this way.** SentinelCodeAI's model, `qwen2.5-coder:7b`, was trained on 4,842 example reviews made from real bug fixes. The trained model raises far fewer false alarms, but it also misses many more bugs. The action still uses the original model.

A follow-up test suggests why. When a diff doesn't show the old, correct code, neither model can tell a real bug from its fix, and neither can one four times larger.

## Results

Each model reviewed every bug and its correct version three times. A useful reviewer comments on the bug and stays quiet on the correct version, so the gap between the two is what matters.

| Bugs | Model | Commented on the bug | Commented on the correct version | Gap (95% range) |
|---|---|---|---|---|
| 99 new real bugs | original | 72% | 48% | +24 (+12 to +35) |
| | fine-tuned | 30% | 8% | +21 (+12 to +30) |
| The same 99, old code hidden | original | 59% | 62% | −3 (−12 to +5) |
| | fine-tuned | 8% | 6% | +3 (−3 to +9) |
| 24 planted bugs | original | 92% | 50% | +42 (+22 to +61) |
| | fine-tuned | 64% | 25% | +39 (+18 to +60) |
| 34 real bugs from the README | original | 70% | 48% | +22 (+1 to +42) |
| | fine-tuned | 21% | 13% | +8 (−9 to +24) |

"Commented" means that something was posted on a line. It doesn't mean that the comment described the bug. In one run over the 99 new bugs, a second AI model judged that the original described 61 of them and the fine-tuned one 26. That judge agreed with the README's published verdicts on 27 of 34 bugs, so take its counts as rough.

**Where the trained model is better.** Counting only high and critical findings on the 99 new bugs, it flags 30% of bugs and 8% of correct versions, against 27% and 18% for the original. That advantage didn't carry over to the 34 README bugs, where it flags 21% and 13% against 46% and 19%.

### Why it didn't work

Given a bug and its correct version, how often does a model flag the bug more often? Guessing gives 50%.

| Model | 24 planted bugs | 99 real bugs, old code hidden |
|---|---|---|
| original 7B | 79% | 48% |
| fine-tuned 7B | 81% | 54% (48% to 59%) |
| original 7B, reasoning first | 81% | 42% |
| `qwen3-coder:30b`, which wrote the training reviews | 54% | 48% |
| `qwen3-coder:30b`, reasoning first | 62% | 53% |

On real bugs with the old code hidden, every model is close to guessing. The gap in the first table therefore seems to come largely from seeing the good code being removed. Training mostly taught the model to say less, and more of the same seemed unlikely to help, so there was no second round and no DPO.

The likely missing piece is context: the rest of the file and the functions it calls. That is a guess and hasn't been tested.

## How it was done

1. **Find real bugs** (`bugs.py`). [SWE-rebench-V2](https://huggingface.co/datasets/nebius/SWE-rebench-V2) (CC BY 4.0) lists 32,079 pull requests, 17,743 of them bug fixes. 4,628 change a single code file in a small way. Undoing such a fix gives a change that adds the bug. Every project used in the tests was left out.
2. **Write the reviews** (`teach.py`). `qwen3-coder:30b` wrote the ideal review for each bug, knowing the fix. A bug was kept only if that model could also guess it without knowing the answer. It wrote 293 small security examples as well. Every bug comes with its correct version, which teaches the model when to stay quiet.
3. **Train** (`train.py`). QLoRA on `Qwen2.5-Coder-7B-Instruct`: rank 16, two epochs, 6.5 hours on two free Kaggle T4 GPUs.
4. **Compare** (`evaluate` in `job.sh`). The adapter is merged into the model and shrunk to 4 bits like the original. Both then run through the same reviewer code.

### What went wrong on the way

- Undone fixes give the bug away, because the diff shows the good code being removed. Most training examples therefore show only the new code.
- A model that knows the answer calls almost every bug obvious. That is why it had to guess first.
- The first automatic judge accepted nearly any comment as a match. The current one must describe the bug before it sees the comments.

### Limits

- One training run with one set of settings. Another recipe could do better.
- The ranges cover luck in which bugs were picked, not differences between training runs.
- The planted bugs were written for this project. The real ones are all from Python projects, and the original model may have seen them before.
- In a small sample, a few training reviews had a garbled suggestion.

## Run it

`python -m finetune.compare` rebuilds the numbers in both tables from the saved answers in [`evaluation/results/finetune`](../evaluation/results/finetune), without a model.

To repeat the training, add a `KAGGLE_API_TOKEN` secret and start the **Fine-tuning** workflow from the Actions tab: `teach`, then `train` (after `teach`), `evaluate` (after `train`) and `diagnose` (after `evaluate`). The `smoke` option runs a tiny version of the first three without a GPU. The full run takes roughly 20 of Kaggle's 30 free GPU hours a week.
