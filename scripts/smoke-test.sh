#!/usr/bin/env bash
# End-to-end smoke test: build, make speech, transcribe through all three paths.
# macOS uses `say`; Linux needs espeak-ng (or an existing testdata/*.wav).
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

CLI="bin/tinyasr-cli"
MODEL="${TINYASR_MODEL:-models/en-ru-uk.tzf}"
VAD="${TINYASR_VAD:-models/silero_vad.onnx}"

for f in "$CLI" "$MODEL" "$VAD"; do
  [ -f "$f" ] || { echo "missing $f — run 'make build models'" >&2; exit 1; }
done

mkdir -p testdata
if [ ! -f testdata/smoke.wav ]; then
  text="Hello, this is a smoke test of the Telegram offline speech recognition engine."
  if command -v say >/dev/null 2>&1; then
    say -o testdata/smoke.aiff "$text"
    ffmpeg -hide_banner -loglevel error -y -i testdata/smoke.aiff -ar 16000 -ac 1 -c:a pcm_s16le testdata/smoke.wav
  elif command -v espeak-ng >/dev/null 2>&1; then
    espeak-ng -w testdata/smoke.wav "$text"
  else
    echo "no say/espeak-ng: put a 16 kHz mono WAV at testdata/smoke.wav" >&2
    exit 1
  fi
fi

echo "== CLI =="
out="$(./bin/tinyasr-cli -m "$MODEL" -v "$VAD" -l en testdata/smoke.wav)"
printf '%s\n' "$out"
[ -n "$out" ] || { echo "empty transcript" >&2; exit 1; }

echo "== JSON =="
./bin/tinyasr-cli -m "$MODEL" -v "$VAD" -l en --json testdata/smoke.wav | head -c 300; echo

if [ -f bin/libtinyasr.dylib ] || [ -f bin/libtinyasr.so ]; then
  echo "== ctypes =="
  python3 examples/transcribe.py --model "$MODEL" --vad "$VAD" --lang en testdata/smoke.wav
fi

if [ -x bin/tinyasr-c ]; then
  echo "== C API =="
  ffmpeg -hide_banner -loglevel error -y -i testdata/smoke.wav -f f32le -ac 1 -ar 16000 testdata/smoke.f32
  ./bin/tinyasr-c "$MODEL" "$VAD" testdata/smoke.f32 en | head -1
fi

echo "OK"
