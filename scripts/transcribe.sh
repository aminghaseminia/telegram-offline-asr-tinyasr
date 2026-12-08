#!/usr/bin/env bash
# Transcribe any audio file the CLI understands, converting it with ffmpeg first.
#
#   scripts/transcribe.sh speech.mp3
#   scripts/transcribe.sh speech.m4a --lang en --json
#
# The first argument is the input file; everything after it is passed to tinyasr-cli.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLI="$ROOT/bin/tinyasr-cli"

if [ $# -lt 1 ]; then
  echo "usage: $0 <audio> [tinyasr-cli options...]" >&2
  exit 2
fi
if [ ! -x "$CLI" ]; then
  echo "$CLI not found; run 'make build' first" >&2
  exit 1
fi

input="$1"
shift

tmp="$(mktemp "${TMPDIR:-/tmp}/tinyasr.XXXXXX.wav")"
trap 'rm -f "$tmp"' EXIT

ffmpeg -hide_banner -loglevel error -y -i "$input" -ar 16000 -ac 1 -c:a pcm_s16le "$tmp"
"$CLI" "$@" "$tmp"
