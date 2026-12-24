#!/usr/bin/env bash
# Download a pinned Ollama release, check it, start it, and get $MODEL.
set -euo pipefail

VERSION=0.40.25
case "$(uname -m)" in
  x86_64)  ARCH=amd64 SHA256=48dae470e2cf4a5d42d36dcf8a9364facef4bd277bf2a7a5e7518a9991d4ef99 ;;
  aarch64) ARCH=arm64 SHA256=cdc2e8b70f6550fc42979eafc2dc1b8d1d2ed9343f430660696bb0a81027c373 ;;
  *) echo "::error::SentinelCodeAI needs a 64-bit Linux runner"; exit 1 ;;
esac

export OLLAMA_MODELS="$HOME/.sentinel/models"
work="${RUNNER_TEMP:-/tmp}/sentinel-ollama"
mkdir -p "$OLLAMA_MODELS" "$work"

curl -fsSL --retry 3 -o "$work/ollama.tar.zst" \
  "https://github.com/ollama/ollama/releases/download/v$VERSION/ollama-linux-$ARCH.tar.zst"
echo "$SHA256  $work/ollama.tar.zst" | sha256sum --check --quiet
skip=()
command -v nvidia-smi >/dev/null || skip=(--exclude='*cuda*')    # large, and useless without a GPU
tar --zstd -xf "$work/ollama.tar.zst" -C "$work" "${skip[@]}"
rm "$work/ollama.tar.zst"

nohup "$work/bin/ollama" serve > "$work/ollama.log" 2>&1 &
for _ in $(seq 30); do
  curl -fsS http://localhost:11434/api/version >/dev/null 2>&1 && break
  sleep 1
done
"$work/bin/ollama" show "$MODEL" >/dev/null 2>&1 || "$work/bin/ollama" pull "$MODEL"
