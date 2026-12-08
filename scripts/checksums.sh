#!/usr/bin/env bash
# Create or verify models/SHA256SUMS.
#
#   scripts/checksums.sh          # write checksums for everything in models/
#   scripts/checksums.sh --check  # verify downloads
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT/models"

if command -v sha256sum >/dev/null 2>&1; then
  HASH=(sha256sum)
else
  HASH=(shasum -a 256)
fi

if [ "${1:-}" = "--check" ]; then
  [ -f SHA256SUMS ] || { echo "models/SHA256SUMS missing; run scripts/checksums.sh" >&2; exit 1; }
  "${HASH[@]}" -c SHA256SUMS
else
  # shellcheck disable=SC2035
  "${HASH[@]}" *.tzf *.onnx *.bin *.gz > SHA256SUMS
  echo "wrote models/SHA256SUMS ($(wc -l < SHA256SUMS | tr -d ' ') files)"
fi
