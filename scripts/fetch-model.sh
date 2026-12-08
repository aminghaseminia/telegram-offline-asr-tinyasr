#!/usr/bin/env bash
# Download a public tinyasr model from the upstream repository (GPL-3.0-or-later)
# and decompress it into models/. Also fetches Silero VAD and the tinylid language ID.
#
#   scripts/fetch-model.sh                # en-ru-uk (English, Russian, Ukrainian)
#   scripts/fetch-model.sh en-fa          # Persian
#   scripts/fetch-model.sh --list         # all published models
#
# Model files are large (~29-36 MB gzip, ~33-48 MB unpacked). Keep the .gz files
# for the browser demo; the native CLI uses the unpacked files.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MODELS="$ROOT/models"
SHA="5144cc9dc6251fc6f451d59f3431e1664ab07fc3"
BASE="https://raw.githubusercontent.com/dkaraush/tinyasr/$SHA/models"
# this project's release mirror (preferred; upstream is the fallback)
RELEASE="v0.1.0"
MIRROR="https://github.com/aminghaseminia/telegram-offline-asr-tinyasr/releases/download/$RELEASE"
# published after Telegram 13.4.4 pinned revision but still TZF7
SHA_MAIN="4171b3adb0b5fbeb99864435910d21cc40057652"
BASE_MAIN="https://raw.githubusercontent.com/dkaraush/tinyasr/$SHA_MAIN/models"
EXTRA="pl-cs-sk"
UNSUPPORTED="bg-sr-hr-bs-sl-mk ko vi"

url_for() {
  case " $EXTRA " in
    *" $1 "*) echo "$BASE_MAIN/$1.tzf.gz" ;;
    *)        echo "$BASE/$1.tzf.gz" ;;
  esac
}

ALL="ar en-es-it-pt en-fa en-km en-ru-uk fr-de hi-mr-ur id-ms pl-cs-sk tr-az uz zh"

list() {
  cat <<'EOF'
Supported by the Telegram 13.4.4 engine (tinyasr 7), GPL-3.0-or-later:

  ar                  Arabic
  en-es-it-pt         English, Spanish, Italian, Portuguese
  en-fa               English, Persian
  en-km               English, Khmer (CER)
  en-ru-uk            English, Russian, Ukrainian   (default; fetched by `make models`)
  fr-de               French, German
  hi-mr-ur            Hindi, Marathi, Urdu
  id-ms               Indonesian, Malay
  pl-cs-sk*           Polish, Czech, Slovak
  tr-az               Turkish, Azerbaijani
  uz                  Uzbek (Latin / mixed / Cyrillic)
  zh                  Chinese (Simplified / Traditional, CER)

  * published after Telegram 13.4.4's pinned revision; fetched from a
    newer upstream commit. Same TZF7 engine format.

Published upstream but NOT compatible with tinyasr 7 (they need the newer
engine, version 8/9; this project stays pinned to Telegram 13.4.4):

  bg-sr-hr-bs-sl-mk   Bulgarian, Serbian, Croatian, Bosnian, Slovenian, Macedonian
  ko                  Korean (CER)
  vi                  Vietnamese

Sizes and WER: docs/models.md
EOF
}

fetch() { # name (without .tzf.gz)
  local name="$1" url
  url="$(url_for "$name")"
  mkdir -p "$MODELS"
  if [ -f "$MODELS/$name.tzf" ]; then
    echo "models/$name.tzf already present"
  else
    echo "Downloading $name.tzf.gz ..."
    if ! curl -fL --retry 3 --progress-bar -o "$MODELS/$name.tzf.gz" "$MIRROR/$name.tzf.gz"; then
      echo "release mirror failed; falling back to upstream" >&2
      curl -fL --retry 3 --progress-bar -o "$MODELS/$name.tzf.gz" "$url"
    fi
    gunzip -kf "$MODELS/$name.tzf.gz"
    echo "models/$name.tzf  ($(du -h "$MODELS/$name.tzf" | cut -f1))"
  fi
}

common() { # VAD + tinylid, needed by every model
  mkdir -p "$MODELS"
  for f in silero_vad.onnx tinylid.bin; do
    if [ -f "$MODELS/$f" ]; then
      continue
    fi
    echo "Downloading $f.gz ..."
    if ! curl -fL --retry 3 --progress-bar -o "$MODELS/$f.gz" "$MIRROR/$f.gz"; then
      echo "release mirror failed; falling back to upstream" >&2
      curl -fL --retry 3 --progress-bar -o "$MODELS/$f.gz" "$BASE/$f.gz"
    fi
    gunzip -kf "$MODELS/$f.gz"
  done
}

if [ $# -eq 0 ]; then
  set -- en-ru-uk
fi

case "$1" in
  --list|-l) list; exit 0 ;;
  --help|-h) sed -n '2,12p' "$0"; exit 0 ;;
esac

name="$1"
case " $UNSUPPORTED " in
  *" $name "*)
    echo "$name is published upstream but needs tinyasr 8/9; this project is pinned to the" >&2
    echo "Telegram 13.4.4 engine (tinyasr 7). Use one of: $ALL" >&2
    exit 1
    ;;
esac
if ! printf '%s\n' $ALL | grep -qx "$name"; then
  echo "unknown model: $name" >&2
  echo "run scripts/fetch-model.sh --list" >&2
  exit 1
fi

common
fetch "$name"
echo "Done. Try: bin/tinyasr-cli -m models/$name.tzf -v models/silero_vad.onnx speech.wav"
