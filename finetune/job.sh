#!/usr/bin/env bash
# One step of the fine-tuning, on a Kaggle GPU or, with SMOKE=1, a tiny version on any machine.
#   bash finetune/job.sh teach|train|evaluate|diagnose OUT [folder with the earlier steps' output]
set -euo pipefail
cd "$(dirname "$0")/.."
JOB=$1 OUT=$(realpath -m "$2") IN=$(realpath -m "${3:-$2}")
mkdir -p "$OUT"
OLLAMA="${RUNNER_TEMP:-/tmp}/sentinel-ollama/bin/ollama"
command -v zstd >/dev/null || { apt-get -qq update; apt-get -qq install -y zstd; }
find_in() { find "$IN" -name "$1" -print -quit; }

if [ -n "${SMOKE:-}" ]; then
  export TEACHER=qwen2.5-coder:1.5b BASE_MODEL=Qwen/Qwen2.5-Coder-0.5B-Instruct
  BASE=qwen2.5-coder:0.5b REPEATS=1 TEACH=(--limit 4 --written 1 --hours 0.3 --keep-all) TRAIN=(--epochs 0.3 --batch 4)
else
  export TEACHER=qwen3-coder:30b BASE_MODEL=Qwen/Qwen2.5-Coder-7B-Instruct
  BASE=qwen2.5-coder:7b REPEATS=3 TEACH=(--hours "${HOURS:-6}" --written "${WRITTEN:-15}" --dev "${DEV:-150}") TRAIN=(--epochs "${EPOCHS:-2}")
fi
export OLLAMA_NUM_PARALLEL=6 OLLAMA_KEEP_ALIVE=1h

case $JOB in
teach)
  pip install -q -r requirements-action.txt datasets==5.2.0
  MODEL=$TEACHER bash scripts/start_ollama.sh
  python -m finetune.teach --out "$OUT/data" "${TEACH[@]}"
  ;;
train)
  pip install -q -r requirements-action.txt -r finetune/requirements.txt
  data=$(dirname "$(find_in train.jsonl)")
  cards=$(nvidia-smi -L 2>/dev/null | wc -l || true)
  export PYTORCH_ALLOC_CONF=expandable_segments:True
  torchrun --nproc_per_node "$((cards > 0 ? cards : 1))" -m finetune.train --data "$data" --out "$OUT/adapter" "${TRAIN[@]}"
  rm -rf "$OUT/adapter/checkpoints"
  ;;
evaluate)
  pip install -q -r requirements-action.txt -r finetune/requirements.txt
  MODEL=$BASE bash scripts/start_ollama.sh
  export OLLAMA_MODELS="$HOME/.sentinel/models"
  # Ollama no longer loads adapters, so make one model and shrink it the way the original was.
  python -m finetune.merge "$(dirname "$(find_in adapter_model.safetensors)")" /tmp/merged
  git clone -q --depth 1 --branch v1.2.0 https://github.com/ggml-org/llama.cpp /tmp/llama.cpp
  PYTHONPATH=/tmp/llama.cpp/gguf-py python /tmp/llama.cpp/convert_hf_to_gguf.py /tmp/merged --outtype f16 --outfile /tmp/merged.gguf 2>&1 | tail -3
  rm -rf /tmp/merged ~/.cache/huggingface/hub     # four copies of the model don't fit on the disk
  lib=$(dirname "$OLLAMA")/../lib/ollama
  LD_LIBRARY_PATH=$lib "$lib/llama-quantize" /tmp/merged.gguf "$OUT/sentinel-reviewer.gguf" Q4_K_M 2>&1 | tail -2
  rm /tmp/merged.gguf
  { echo "FROM $OUT/sentinel-reviewer.gguf"; printf 'TEMPLATE """%s"""\n' "$("$OLLAMA" show --template "$BASE")"; } > /tmp/Modelfile
  "$OLLAMA" create sentinel-reviewer -f /tmp/Modelfile
  "$OLLAMA" show sentinel-reviewer; "$OLLAMA" show "$BASE"
  [ -d /tmp/BugsInPy ] || git clone -q https://github.com/soarsmu/BugsInPy /tmp/BugsInPy
  git -C /tmp/BugsInPy checkout -q 11c5f1eea954a42132cfd06bf257766a7963e0fd
  mkdir -p "$OUT/results"
  for model in "$BASE" sentinel-reviewer; do
    for i in $(seq "$REPEATS"); do
      for set in planted real fresh "fresh --as-new"; do
        [ -n "${SMOKE:-}" ] && [ "$set" != planted ] && continue
        name="${model//[:.]/-}-${set// --/-}-$i"
        # shellcheck disable=SC2086
        OLLAMA_MODEL=$model python -m evaluation.run $set --bugsinpy /tmp/BugsInPy --workers 6 --out "$OUT/results/$name.json" > "$OUT/results/$name.log" ||
          { cat "$OUT/results/$name.log"; exit 1; }
        tail -1 "$OUT/results/$name.log"
      done
    done
  done
  "$OLLAMA" stop "$BASE"; "$OLLAMA" stop sentinel-reviewer
  "$OLLAMA" pull "$TEACHER" 2>&1 | tail -1
  python -m finetune.judge "$OUT"/results/*.json --bugsinpy /tmp/BugsInPy
  python -m finetune.compare "$OUT"/results/*.json | tee "$OUT/comparison.md"
  ;;
diagnose)
  pip install -q -r requirements-action.txt
  MODEL=$BASE bash scripts/start_ollama.sh
  { echo "FROM $(find_in sentinel-reviewer.gguf)"; printf 'TEMPLATE """%s"""\n' "$("$OLLAMA" show --template "$BASE")"; } > /tmp/Modelfile
  "$OLLAMA" create sentinel-reviewer -f /tmp/Modelfile 2>/dev/null
  git clone -q https://github.com/soarsmu/BugsInPy /tmp/BugsInPy
  git -C /tmp/BugsInPy checkout -q 11c5f1eea954a42132cfd06bf257766a7963e0fd
  mkdir -p "$OUT/judged"
  python -m finetune.diagnose --bugsinpy /tmp/BugsInPy --out "$OUT/diagnosis.json" sentinel-reviewer:4 "$BASE:3" "$BASE:2:think"
  "$OLLAMA" stop "$BASE"; "$OLLAMA" stop sentinel-reviewer
  "$OLLAMA" pull "$TEACHER" 2>&1 | tail -1
  cp evaluation/results/real-7b.json "$OUT/judged/published.json"
  find "$IN" \( -name 'qwen*-fresh-1.json' -o -name 'sentinel*-fresh-1.json' \) -exec cp {} "$OUT/judged/" \;
  python -m finetune.judge "$OUT"/judged/*.json --bugsinpy /tmp/BugsInPy
  python -m finetune.diagnose --bugsinpy /tmp/BugsInPy --out "$OUT/diagnosis-teacher.json" "$TEACHER:1" "$TEACHER:1:think"
  ;;
esac
