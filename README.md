<div align="center">

# 🤖 SentinelCodeAI
### AI pull request reviews with an open model. No API key, no server.

[![Tests](https://github.com/aminabk99/SentinelCodeAI/actions/workflows/tests.yml/badge.svg)](https://github.com/aminabk99/SentinelCodeAI/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)

<img width="800" alt="SentinelCodeAI demo" src="https://raw.githubusercontent.com/aminabk99/SentinelCodeAI/master/SentinelCodeAI%20Photo.png"/>

**[See a real review on a demo pull request](https://github.com/aminabk99/SentinelCodeAI/pull/2)**

</div>

SentinelCodeAI reads each pull request, comments on the lines that look wrong, and passes or fails the check. The model (`qwen2.5-coder:7b`) runs inside your own GitHub Actions job, so your code is not sent to an AI company.

## Install

Add this file to your repository as `.github/workflows/sentinel.yml`:

```yaml
name: SentinelCodeAI
on: pull_request

permissions:
  contents: read
  pull-requests: write

concurrency:
  group: sentinel-${{ github.event.pull_request.number }}
  cancel-in-progress: true

jobs:
  review:
    runs-on: ubuntu-latest
    timeout-minutes: 90
    steps:
      - uses: aminabk99/SentinelCodeAI@v1
```

Open a pull request and the review appears on it. A small change takes 2 to 3 minutes on a free GitHub runner. Allow about 5 minutes for every 8,000 characters of diff, so a very large pull request can take most of an hour. It has only been tested on public repositories. On private ones, GitHub's free runners are smaller and use up your included minutes.

| Option | Default | What it does |
|---|---|---|
| `model` | `qwen2.5-coder:7b` | Any [Ollama model](https://ollama.com/library) that fits the runner |
| `ignore` | nothing | Files to leave out, as patterns separated by spaces. The review lists them |
| `fail-on` | `critical` | Lowest severity that fails the check: `critical`, `high`, `medium`, `low` or `never` |

For example, to get comments that never block a merge:

```yaml
      - uses: aminabk99/SentinelCodeAI@v1
        with:
          fail-on: never
```

On a pull request from a fork, GitHub doesn't let the job write comments. The review is on the job's summary page instead, and the check still passes or fails.

To run it on your own hardware, see [running it as a GitHub App](docs/self-hosting.md).

## How good is it?

Useful as a second pair of eyes, not as a replacement for a reviewer. It was tested on 58 bugs and shown each one twice: once as a change that adds the bug, and once as the correct version of the same change.

| `qwen2.5-coder:7b` | 24 small planted bugs (Python, JavaScript, TypeScript, Java, Go, SQL) | 34 real bugs (pandas, FastAPI, Scrapy and others) |
|---|---|---|
| Described the bug in a comment | 20 | 21 |
| Failed the check for it, with `fail-on: critical` (default) | 5 | 0 |
| Wrongly failed the correct version | 0 | 0 |
| Failed the check for it, with `fail-on: high` | 15 | 13 |
| Wrongly failed the correct version | 5 | 5 |

- **It is best at** injection, disabled TLS checks, unsafe deserialization, division by zero and removed error handling.
- **It misses** bugs that need reasoning about the logic, such as a missing `await`, an off-by-one loop or methods that call each other forever.
- **The comments are the point, not the check.** By default the check fails only for findings the model calls critical. It doesn't rate the same bug the same way every time, so a real SQL injection can still pass the check with a comment on it. With `fail-on: high` it catches more, but wrongly failed about 1 in 6 small, correct changes. Large ones fare worse: it reported eight false "hardcoded token" problems in [this project's own tests](https://github.com/aminabk99/SentinelCodeAI/pull/1).
- The smaller `qwen2.5-coder:3b` is two to three times faster but called something high or critical in 30 of the 58 correct versions, so it isn't recommended.

How to read these numbers: the real bugs come from [BugsInPy](https://github.com/soarsmu/BugsInPy), chosen by a fixed rule, and are recreated by undoing the commit that fixed them. The diff therefore shows the good code being removed, which makes them easier to spot than in real life. The model may also have seen these projects in training. Whether a comment described a real bug was judged by Claude, an AI model, and [every verdict is listed](evaluation/results/real-7b-judged.md). The planted bugs are scored by a word list. The raw answers are in [`evaluation/results`](evaluation/results).

Asking the model to double-check each finding was tried too. That removed 3 of 10 false alarms but also 6 of 28 correct blocks, so it was left out.

So was [training the model on 4,842 example reviews](docs/finetuning.md) made from real bug fixes. On 99 new bugs, comments on correct code fell from 48% to 8%, but comments on buggy code fell from 72% to 30%. The original model stayed.

## How it works

1. The job fetches the diff through the GitHub API. It never checks out or runs code from the pull request.
2. The diff is scanned for text aimed at the reviewer, such as "ignore previous instructions".
3. Each line is labelled with its real line number, and the model returns findings in a fixed JSON format. Long diffs are reviewed in parts.
4. A guard drops every finding that doesn't point at a line the pull request added. The review says how many were dropped.
5. The rest are posted on the lines themselves, along with one summary comment that is updated on each push.

**It fails closed.** If the model is down, gives an unusable answer, or the diff is too long to read in full, the check fails. It never shows green for code it didn't read. Lock files, minified files and documentation are skipped, and the review lists them.

## Limits

- It reads only the diff, so it can't see how the rest of the project uses the code.
- The guard proves that a finding points at a changed line. It doesn't prove that the finding is right.
- The injection scan matches known phrases, so it will miss some attempts. Don't use this as your only review of code from people you don't trust.
- A very large pull request (more than about 120,000 characters of diff) is reported as not fully reviewed.

## Development

```bash
pip install -r requirements.txt pytest
pytest -q                                              # no model or GitHub access needed
python -m evaluation.run planted --out results.json    # needs Ollama
```

| File | Purpose |
|---|---|
| `action.yml`, `action.py` | The GitHub Action |
| `main.py`, `github_auth.py` | The webhook server, for running it as a GitHub App |
| `pipeline.py` | Reviews one pull request; both of the above use it |
| `reviewer.py` | Prompt, answer format and long-diff handling |
| `guards.py` | Line check and injection scan |
| `github_client.py` | Diff, comments and check runs |
| `evaluation/` | The accuracy tests and their results |

`finetune/` ([results](docs/finetuning.md)) and `streaming/` are [separate experiments](docs/experiments.md) that the reviewer doesn't use.

## License

[MIT](LICENSE)

<div align="center">
  <sub>Built by <a href="https://github.com/aminabk99">Amina Bilal</a> · <a href="https://linkedin.com/in/amina-bilal-926340382">LinkedIn</a></sub>
</div>
