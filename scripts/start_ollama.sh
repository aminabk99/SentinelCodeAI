#!/usr/bin/env bash
# Install Ollama on a Linux runner, start it, and make sure $MODEL is present.
set -euo pipefail

export OLLAMA_MODELS="$HOME/.sentinel/models"
mkdir -p "$OLLAMA_MODELS"

if ! command -v ollama >/dev/null; then
  curl -fsSL --retry 3 https://ollama.com/install.sh | OLLAMA_VERSION="$OLLAMA_VERSION" sh
fi
# The installer may start its own service, which keeps models somewhere we don't cache.
sudo systemctl stop ollama 2>/dev/null || true

nohup ollama serve > "${RUNNER_TEMP:-/tmp}/ollama.log" 2>&1 &
for _ in $(seq 30); do
  curl -fsS http://localhost:11434/api/version >/dev/null 2>&1 && break
  sleep 1
done
ollama show "$MODEL" >/dev/null 2>&1 || ollama pull "$MODEL"
