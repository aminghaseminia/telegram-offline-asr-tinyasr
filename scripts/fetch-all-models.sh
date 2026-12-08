#!/usr/bin/env bash
# Fetch every published tinyasr model, keep the .gz for the browser demo, and unpack
# the .tzf files for native use. Existing files are skipped.
#
#   scripts/fetch-all-models.sh            # all 12 engine-compatible packs (parallel downloads)
#   scripts/fetch-all-models.sh --check    # verify what is present, download nothing
#
# Three newer upstream packs (bg-sr-hr-bs-sl-mk, ko, vi) need tinyasr 8/9 and are
# intentionally excluded; this project stays pinned to Telegram 13.4.4's engine 7.
#
# Total: ~380 MiB compressed, ~840 MB with unpacked copies.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODELS="$ROOT/models"
SHA="5144cc9dc6251fc6f451d59f3431e1664ab07fc3"
BASE="https://raw.githubusercontent.com/dkaraush/tinyasr/$SHA/models"
RELEASE="v0.1.0"
MIRROR="https://github.com/aminghaseminia/telegram-offline-asr-tinyasr/releases/download/$RELEASE"
# pl-cs-sk was published after Telegram 13.4.4's pinned revision but still uses TZF7.
SHA_MAIN="4171b3adb0b5fbeb99864435910d21cc40057652"
BASE_MAIN="https://raw.githubusercontent.com/dkaraush/tinyasr/$SHA_MAIN/models"
PINNED="ar en-es-it-pt en-fa en-km en-ru-uk fr-de hi-mr-ur id-ms tr-az uz zh"
EXTRA="pl-cs-sk"
UNSUPPORTED="bg-sr-hr-bs-sl-mk ko vi"
ALL="$PINNED $EXTRA"
JOBS=4

cd "$ROOT"
mkdir -p "$MODELS"

url_for() {
  case " $EXTRA " in
    *" $1 "*) echo "$BASE_MAIN/$1.tzf.gz" ;;
    *)        echo "$BASE/$1.tzf.gz" ;;
  esac
}

present() { [ -f "$MODELS/$1.tzf" ]; }
valid_gz() { [ -f "$1" ] && gzip -t "$1" >/dev/null 2>&1; }

if [ "${1:-}" = "--check" ]; then
  missing=0
  for n in $ALL; do
    if present "$n"; then
      printf '  ok      %-18s %s\n' "$n" "$(bin/tinyasr-cli -m "$MODELS/$n.tzf" -v "$MODELS/silero_vad.onnx" --list-langs 2>/dev/null || echo '?')"
    else
      printf '  missing %s\n' "$n"
      missing=$((missing + 1))
    fi
  done
  echo "$missing missing"
  echo "unsupported by the Telegram 13.4.4 engine (tinyasr 7): $UNSUPPORTED"
  exit 0
fi

# shared files
for f in silero_vad.onnx tinylid.bin; do
  if [ ! -f "$MODELS/$f" ]; then
    echo "fetching $f.gz"
    if ! curl -fL --retry 3 -sS -o "$MODELS/$f.gz" "$MIRROR/$f.gz"; then
      echo "release mirror failed for $f; using upstream" >&2
      curl -fL --retry 3 -sS -o "$MODELS/$f.gz" "$BASE/$f.gz"
    fi
    gunzip -kf "$MODELS/$f.gz"
  fi
done

fetch_one() { # name, in a subshell
  local name="$1"
  if ! curl -fL --retry 3 -sS -o "$MODELS/$name.tzf.gz" "$MIRROR/$name.tzf.gz"; then
    echo "release mirror failed for $name; using upstream" >&2
    curl -fL --retry 3 -sS -o "$MODELS/$name.tzf.gz" "$(url_for "$name")"
  fi
}

# models: up to $JOBS downloads at once
launched=0
for name in $ALL; do
  if present "$name"; then
    continue
  fi
  if ! valid_gz "$MODELS/$name.tzf.gz"; then
    rm -f "$MODELS/$name.tzf.gz"
    echo "fetching $name.tzf.gz"
    fetch_one "$name" &
    launched=$((launched + 1))
    if [ $((launched % JOBS)) -eq 0 ]; then
      wait || true
    fi
  fi
done
wait || true

# unpack whatever is still compressed
for gz in "$MODELS"/*.tzf.gz; do
  [ -e "$gz" ] || continue
  if [ ! -f "${gz%.gz}" ]; then
    echo "unpacking $(basename "$gz")"
    gunzip -kf "$gz"
  fi
done

echo
echo "Models in $MODELS:"
for n in $ALL; do
  if present "$n"; then
    printf '  %-18s %s\n' "$n" "$(bin/tinyasr-cli -m "$MODELS/$n.tzf" -v "$MODELS/silero_vad.onnx" --list-langs 2>/dev/null || echo '?')"
  else
    printf '  %-18s FAILED\n' "$n"
  fi
done
echo
echo "Not compatible with tinyasr 7 (Telegram 13.4.4): $UNSUPPORTED"
