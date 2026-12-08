#!/usr/bin/env bash
# Start the stack, choosing the NVIDIA GPU backend when a GPU is present.
#
#   scripts/run.sh                 # CPU tinyasr API, or GPU faster-whisper if nvidia-smi works
#   scripts/run.sh --profile web   # extra Compose arguments are passed through
#
# Requires Docker Engine + Compose v2. The GPU path also requires the NVIDIA
# Container Toolkit; see docs/gpu.md.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if ! command -v docker >/dev/null 2>&1; then
  echo "docker not found; install Docker Engine/Desktop and Compose v2" >&2
  exit 1
fi

if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then
  echo "NVIDIA GPU detected — starting faster-whisper GPU backend (docs/gpu.md)"
  exec docker compose --profile gpu up --build "$@"
fi

echo "No NVIDIA GPU detected — starting the tinyasr CPU backend"
exec docker compose up --build "$@"
