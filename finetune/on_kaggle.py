"""Run one step on a free Kaggle GPU and bring the output back.

    python finetune/on_kaggle.py teach --commit <sha> --out out
    python finetune/on_kaggle.py train --commit <sha> --out out --after teach

Needs KAGGLE_API_TOKEN. Each step is a private Kaggle script that clones this
repository at the given commit and runs finetune/job.sh. --after gives it the
output of an earlier step.
"""

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

SCRIPT = """import os, subprocess
subprocess.run(["git", "clone", "-q", "https://github.com/aminabk99/SentinelCodeAI", "/tmp/repo"], check=True)
subprocess.run(["git", "-C", "/tmp/repo", "checkout", "-q", "{commit}"], check=True)
subprocess.run(["nvidia-smi"], check=True)
subprocess.run(["bash", "/tmp/repo/finetune/job.sh", "{job}", "/kaggle/working", "/kaggle/input"], check=True,
               env={{**os.environ, **{env}}})
"""
SHOWN = ("complete", "error", "cancel")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("job", choices=("teach", "train", "evaluate", "diagnose"))
    parser.add_argument("--commit", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--after", default="", help="earlier steps, separated by commas")
    parser.add_argument("--env", default="", help="NAME=value settings for the job, separated by commas")
    parser.add_argument("--wait-hours", type=float, default=5.5)
    parser.add_argument("--fetch-only", action="store_true", help="don't start it, only wait for the last run")
    args = parser.parse_args()

    from kaggle import api
    api.authenticate()
    user = api.get_config_value("username")
    name = lambda job: f"{user}/sentinel-{job}"
    if not args.fetch_only:
        with tempfile.TemporaryDirectory() as folder:
            env = dict(pair.split("=", 1) for pair in args.env.split(",") if pair)
            (Path(folder) / "main.py").write_text(SCRIPT.format(commit=args.commit, job=args.job, env=env))
            (Path(folder) / "kernel-metadata.json").write_text(json.dumps({
                "id": name(args.job), "title": f"sentinel-{args.job}", "code_file": "main.py", "language": "python",
                "kernel_type": "script", "is_private": "true", "enable_gpu": "true", "enable_internet": "true",
                "machine_shape": "NvidiaTeslaT4", "kernel_sources": [name(j) for j in args.after.split(",") if j]}))
            result = api.kernels_push(folder)
        if result is None or result.error:
            sys.exit(f"Kaggle refused the job: {result and result.error}")
        print(f"Started version {result.version_number} of {name(args.job)}", flush=True)
        time.sleep(30)

    deadline, last = time.time() + args.wait_hours * 3600, ""
    while time.time() < deadline:
        state = api.kernels_status(name(args.job))
        status = str(state.status).split(".")[-1].lower()
        if status != last:
            print(time.strftime("%H:%M"), status, flush=True)
            last = status
        if status.startswith(SHOWN):
            args.out.mkdir(parents=True, exist_ok=True)
            page = None         # the finished model (.gguf, 5 GB) stays on Kaggle
            while True:
                _, page = api.kernels_output(name(args.job), str(args.out), r".*(?<!\.gguf)$", force=True, page_token=page, page_size=200)
                if not page:
                    break
            if not status.startswith("complete"):
                print(state.failure_message)
            return 0 if status.startswith("complete") else 1
        time.sleep(60)
    print("Still running. Fetch it later with --fetch-only.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
