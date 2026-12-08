#!/usr/bin/env python3
"""Call the tinyasr C API directly through ctypes — no CLI subprocess.

Build the shared library first:
    cd vendor/tinyasr && cargo build --release --features c-api
    # macOS: target/release/libtinyasr.dylib   Linux: libtinyasr.so
    cp target/release/libtinyasr.* ../../bin/

Then:
    python3 examples/transcribe.py speech.wav
    python3 examples/transcribe.py --lang ru --model models/en-ru-uk.tzf speech.mp3
    python3 examples/transcribe.py --json speech.wav

Any input format ffmpeg understands is decoded to 16 kHz mono float32 in memory.
"""

import argparse
import ctypes
import json
import os
import struct
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_library(path=None):
    if path:
        candidates = [path]
    else:
        candidates = [
            os.path.join(ROOT, "bin", "libtinyasr.dylib"),
            os.path.join(ROOT, "bin", "libtinyasr.so"),
            os.path.join(ROOT, "vendor", "tinyasr", "target", "release", "libtinyasr.dylib"),
            os.path.join(ROOT, "vendor", "tinyasr", "target", "release", "libtinyasr.so"),
        ]
    for p in candidates:
        if p and os.path.exists(p):
            return ctypes.CDLL(p), p
    raise SystemExit("libtinyasr not found; build it with `make lib` or pass --lib")


def bind(lib):
    lib.tinyasr_version.restype = ctypes.c_uint32

    lib.tinyasr_load.argtypes = [
        ctypes.c_void_p, ctypes.c_size_t,  # asr bytes
        ctypes.c_void_p, ctypes.c_size_t,  # vad bytes
        ctypes.c_char_p, ctypes.c_size_t,  # err buffer
    ]
    lib.tinyasr_load.restype = ctypes.c_void_p
    lib.tinyasr_free.argtypes = [ctypes.c_void_p]

    lib.tinyasr_lang_count.argtypes = [ctypes.c_void_p]
    lib.tinyasr_lang_count.restype = ctypes.c_uint32
    lib.tinyasr_lang.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    lib.tinyasr_lang.restype = ctypes.c_char_p

    lib.tinyasr_set_threads.argtypes = [ctypes.c_void_p, ctypes.c_uint32]

    lib.tinyasr_file_new.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(ctypes.c_float), ctypes.c_size_t,
        ctypes.c_char_p, ctypes.c_uint32,
    ]
    lib.tinyasr_file_new.restype = ctypes.c_void_p
    lib.tinyasr_file_next.argtypes = [ctypes.c_void_p]
    lib.tinyasr_file_next.restype = ctypes.c_char_p
    lib.tinyasr_file_lang.argtypes = [ctypes.c_void_p]
    lib.tinyasr_file_lang.restype = ctypes.c_char_p
    lib.tinyasr_file_progress.argtypes = [ctypes.c_void_p]
    lib.tinyasr_file_progress.restype = ctypes.c_float
    lib.tinyasr_file_free.argtypes = [ctypes.c_void_p]


def decode_audio(path):
    """ffmpeg -> mono 16 kHz f32le on stdout."""
    p = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", path,
         "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
        capture_output=True,
    )
    if p.returncode != 0:
        raise SystemExit("ffmpeg failed: " + p.stderr.decode(errors="replace"))
    n = len(p.stdout) // 4
    return list(struct.unpack("<%df" % n, p.stdout[: n * 4]))


def read(path):
    with open(path, "rb") as f:
        return f.read()


def main():
    ap = argparse.ArgumentParser(description="tinyasr via ctypes")
    ap.add_argument("audio")
    ap.add_argument("--model", default=os.path.join(ROOT, "models", "en-ru-uk.tzf"))
    ap.add_argument("--vad", default=os.path.join(ROOT, "models", "silero_vad.onnx"))
    ap.add_argument("--lib", default=None)
    ap.add_argument("--lang", default=None, help="language code, default: all the model's")
    ap.add_argument("--beam", type=int, default=4)
    ap.add_argument("--threads", type=int, default=min(4, os.cpu_count() or 1))
    ap.add_argument("--json", action="store_true", help="print word-level JSON")
    args = ap.parse_args()

    lib, libpath = load_library(args.lib)
    bind(lib)
    print("engine: tinyasr %d (%s)" % (lib.tinyasr_version(), libpath), file=sys.stderr)

    asr_bytes, vad_bytes = read(args.model), read(args.vad)
    asr_buf = ctypes.create_string_buffer(asr_bytes)
    vad_buf = ctypes.create_string_buffer(vad_bytes)
    err = ctypes.create_string_buffer(256)
    models = lib.tinyasr_load(asr_buf, len(asr_bytes), vad_buf, len(vad_bytes), err, 256)
    if not models:
        raise SystemExit("tinyasr_load: " + err.value.decode(errors="replace"))

    lib.tinyasr_set_threads(models, args.threads)
    langs = [lib.tinyasr_lang(models, i).decode() for i in range(lib.tinyasr_lang_count(models))]
    if args.lang and args.lang.lower() not in [l.lower() for l in langs]:
        raise SystemExit("language %r not in model; has: %s" % (args.lang, ", ".join(langs)))

    pcm = decode_audio(args.audio)
    arr = (ctypes.c_float * len(pcm))(*pcm)
    f = lib.tinyasr_file_new(
        models, arr, len(pcm),
        args.lang.encode() if args.lang else None,
        args.beam,
    )
    if not f:
        raise SystemExit("tinyasr_file_new failed")

    words = []
    detected = None
    try:
        lang_ptr = lib.tinyasr_file_lang(f)
        detected = lang_ptr.decode() if lang_ptr else None
        while True:
            piece = lib.tinyasr_file_next(f)
            if not piece:
                break
            words.extend(json.loads(piece.decode()))
    finally:
        lib.tinyasr_file_free(f)
        lib.tinyasr_free(models)

    # build the text with the per-word join flag
    out = ""
    for w in words:
        if out and not w.get("join"):
            out += " "
        out += w["text"]

    if args.json:
        print(json.dumps({"language": detected or args.lang or (langs[0] if langs else None), "text": out, "words": words}, ensure_ascii=False))
    else:
        print(out)


if __name__ == "__main__":
    main()
