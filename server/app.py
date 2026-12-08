#!/usr/bin/env python3
"""OpenAI-compatible HTTP server for Telegram Offline ASR.

Two backends:

  tinyasr (default)  Telegram's own on-device engine, through bin/tinyasr-cli. CPU only.
  faster-whisper     Optional NVIDIA GPU path (CTranslate2 CUDA) using a Whisper model.
                     Selected with --backend faster-whisper or TINYASR_BACKEND=...
  auto               Use faster-whisper only when CUDA is available, else tinyasr.

tinyasr itself has no CUDA backend: its int4 Zipformer2 kernels are CPU-only. The GPU option is a
different model served through the same OpenAI-compatible API; see docs/gpu.md.

Endpoints
    GET  /health
    GET  /v1/models
    POST /v1/audio/transcriptions    multipart/form-data, OpenAI Whisper schema

Formats: json (default), text, srt, vtt, verbose_json. `stream=true` is rejected.

Run:
    python3 server/app.py --model models/en-ru-uk.tzf --vad models/silero_vad.onnx
    TINYASR_BACKEND=faster-whisper WHISPER_DEVICE=cuda python3 server/app.py
"""

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CLI = os.path.join(ROOT, "bin", "tinyasr-cli")
DEFAULT_MODEL = os.path.join(ROOT, "models", "en-ru-uk.tzf")
DEFAULT_VAD = os.path.join(ROOT, "models", "silero_vad.onnx")
MAX_UPLOAD = int(os.environ.get("TINYASR_MAX_UPLOAD_MB", "200")) * 1024 * 1024

STATE = {
    "backend": "tinyasr",
    "engine": "tinyasr",
    "device": "cpu",
    "model_id": "tinyasr",
    "cli": DEFAULT_CLI,
    "model": DEFAULT_MODEL,
    "vad": DEFAULT_VAD,
    "beam": 4,
    "threads": min(4, os.cpu_count() or 1),
    "langs": [],
    "whisper": None,
    "whisper_model": "large-v3",
    "whisper_device": "cuda",
    "whisper_compute_type": "float16",
}


# ---------------------------------------------------------------- environment

def nvidia_info():
    """List visible NVIDIA GPUs, or None. Uses nvidia-smi when present."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.check_output(
            [exe, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
            text=True, timeout=3, stderr=subprocess.DEVNULL,
        ).strip()
        lines = [line.strip() for line in out.splitlines() if line.strip()]
        return lines or None
    except Exception:
        return None


def cuda_available():
    """True when CTranslate2 can see at least one CUDA device."""
    if not importlib.util.find_spec("ctranslate2"):
        return False
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def faster_whisper_available():
    return importlib.util.find_spec("faster_whisper") is not None


# ---------------------------------------------------------------- tinyasr backend

def cli(args, timeout=600):
    p = subprocess.run([STATE["cli"]] + args, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout or "tinyasr-cli failed").strip())
    return p


def resolve_language(language):
    """Map an ISO code (en, en-US, uz) to a code the loaded tinyasr model names."""
    if not language or language.lower() == "auto":
        return None
    langs = STATE["langs"]
    exact = [l for l in langs if l.lower() == language.lower()]
    if exact:
        return exact[0]
    base = language.lower().split("-")[0]
    candidates = [l for l in langs if l.lower().split("_")[0].split("-")[0] == base]
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        raise ValueError("language %r is ambiguous for this model (%s); pass an exact code"
                         % (language, ", ".join(candidates)))
    raise ValueError("language %r is not in this model; available: %s" % (language, ", ".join(langs)))


def load_tinyasr():
    if not os.path.exists(STATE["cli"]):
        sys.exit("tinyasr-cli not found: %s (run `make build`)" % STATE["cli"])
    try:
        out = cli(["-m", STATE["model"], "-v", STATE["vad"], "--list-langs"]).stdout
    except Exception as e:
        sys.exit("cannot load tinyasr model: %s" % e)
    STATE["langs"] = [x for x in out.replace(",", " ").split() if x]
    STATE["model_id"] = "tinyasr-" + os.path.splitext(os.path.basename(STATE["model"]))[0]
    STATE["engine"] = "tinyasr"
    STATE["device"] = "cpu"


def transcribe_tinyasr(path, language, response_format):
    language = resolve_language(language)
    common = ["-m", STATE["model"], "-v", STATE["vad"], "-b", str(STATE["beam"]), "-t", str(STATE["threads"])]
    if language:
        common += ["-l", language]

    if response_format == "srt":
        return cli(common + ["--srt", path]).stdout
    if response_format == "vtt":
        return srt_to_vtt(cli(common + ["--srt", path]).stdout)

    data = json.loads(cli(common + ["--json", path]).stdout)
    if response_format == "text":
        return data.get("text", "")
    if response_format == "verbose_json":
        return data
    return {"text": data.get("text", "")}


# ---------------------------------------------------------------- faster-whisper backend

def load_faster_whisper():
    if not faster_whisper_available():
        sys.exit(
            "faster-whisper is not installed.\n"
            "  pip install faster-whisper\n"
            "or use the GPU image: docker compose --profile gpu up --build"
        )
    from faster_whisper import WhisperModel

    device = STATE["whisper_device"]
    if device == "cuda" and not cuda_available():
        sys.exit("CUDA was requested but no NVIDIA GPU is visible to CTranslate2. "
                 "Check the driver/container toolkit or set WHISPER_DEVICE=cpu.")
    kwargs = {"device": device, "compute_type": STATE["whisper_compute_type"]}
    if device == "cpu":
        kwargs["cpu_threads"] = STATE["threads"]
        if kwargs["compute_type"] in ("float16", "bfloat16"):
            kwargs["compute_type"] = "int8"
    try:
        STATE["whisper"] = WhisperModel(STATE["whisper_model"], **kwargs)
    except Exception as e:
        sys.exit("cannot load faster-whisper model %r: %s" % (STATE["whisper_model"], e))

    langs = []
    for module in ("faster_whisper.tokenizer", "faster_whisper.utils"):
        try:
            mod = __import__(module, fromlist=["_LANGUAGE_CODES"])
            langs = sorted(set(getattr(mod, "_LANGUAGE_CODES")))
            break
        except Exception:
            continue
    STATE["langs"] = langs or ["auto"]
    STATE["model_id"] = "whisper-" + STATE["whisper_model"]
    STATE["engine"] = "faster-whisper"
    STATE["device"] = device


def transcribe_faster_whisper(path, language, response_format):
    model = STATE["whisper"]
    kwargs = {"beam_size": STATE["beam"], "word_timestamps": True, "vad_filter": True}
    if language and language.lower() != "auto":
        kwargs["language"] = language.split("-")[0].lower()
    segments, info = model.transcribe(path, **kwargs)

    segs, words = [], []
    for seg in segments:
        text = (seg.text or "").strip()
        segs.append({"text": text, "start": float(seg.start), "end": float(seg.end)})
        seg_words = getattr(seg, "words", None) or []
        if seg_words:
            for w in seg_words:
                raw = w.word or ""
                words.append({
                    "text": raw.strip(),
                    "start": float(w.start),
                    "end": float(w.end),
                    "join": not raw.startswith(" "),
                })
        else:
            words.append({"text": text, "start": float(seg.start), "end": float(seg.end), "join": False})

    text = " ".join(s["text"] for s in segs if s["text"]).strip()
    duration = getattr(info, "duration", None)
    if duration is None:
        duration = segs[-1]["end"] if segs else 0.0
    lang = getattr(info, "language", None) or language or "auto"

    if response_format == "srt":
        return make_srt(segs)
    if response_format == "vtt":
        return segs_to_vtt(segs)
    if response_format == "text":
        return text

    data = {"language": lang, "duration": float(duration), "text": text, "words": words, "segments": segs}
    if response_format == "verbose_json":
        return data
    return {"text": text}


# ---------------------------------------------------------------- shared formatting

def _timestamp(t, sep):
    ms = int(round(max(0.0, float(t)) * 1000.0))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return "%02d:%02d:%02d%s%03d" % (h, m, s, sep, ms)


def make_srt(segs):
    out = []
    for i, seg in enumerate(segs, 1):
        out.append("%d\n%s --> %s\n%s\n" % (
            i, _timestamp(seg["start"], ","), _timestamp(seg["end"], ","), seg["text"]))
    return "\n".join(out)


def srt_to_vtt(srt):
    lines = ["WEBVTT", ""]
    for line in srt.splitlines():
        if "-->" in line:
            line = line.replace(",", ".")
        lines.append(line)
    return "\n".join(lines).rstrip() + "\n"


def segs_to_vtt(segs):
    lines = ["WEBVTT", ""]
    for i, seg in enumerate(segs, 1):
        lines.append(str(i))
        lines.append("%s --> %s" % (_timestamp(seg["start"], "."), _timestamp(seg["end"], ".")))
        lines.append(seg["text"])
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def transcribe(path, language=None, response_format="json"):
    if STATE["backend"] == "faster-whisper":
        return transcribe_faster_whisper(path, language, response_format)
    result = transcribe_tinyasr(path, language, response_format)
    if response_format == "verbose_json":
        result = dict(result)
        result.pop("segments", None)
    return result


# ---------------------------------------------------------------- HTTP

def parse_multipart(content_type, body):
    if "boundary=" not in content_type:
        raise ValueError("not multipart/form-data")
    boundary = content_type.split("boundary=", 1)[1].strip().strip('"')
    raw = (
        b"Content-Type: multipart/form-data; boundary="
        + boundary.encode()
        + b"\r\nMIME-Version: 1.0\r\n\r\n"
        + body
    )
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    fields = {}
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        fields[name] = (part.get_filename(), part.get_payload(decode=True) or b"")
    return fields


def to_wav(src_path, filename):
    """Return a WAV path; convert anything else with ffmpeg when needed."""
    ext = os.path.splitext(filename or "")[1].lower()
    if ext == ".wav":
        return src_path
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("only WAV uploads are supported here (install ffmpeg for mp3/m4a/ogg)")
    out = src_path + ".wav"
    p = subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", src_path,
         "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", out],
        capture_output=True, text=True,
    )
    if p.returncode != 0:
        raise ValueError("ffmpeg could not decode the upload: " + (p.stderr or "").strip())
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "tinyasr-openai/0.2"
    protocol_version = "HTTP/1.1"

    def _send(self, code, body=b"", content_type="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode())

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "authorization, content-type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/health":
            payload = {
                "status": "ok",
                "engine": STATE["engine"],
                "backend": STATE["backend"],
                "device": STATE["device"],
                "model": STATE["model_id"],
                "languages": STATE["langs"],
                "beam": STATE["beam"],
                "gpu": nvidia_info(),
            }
            if STATE["backend"] == "tinyasr":
                payload["vad"] = os.path.basename(STATE["vad"])
                payload["threads"] = STATE["threads"]
            self._json(200, payload)
        elif path == "/v1/models":
            self._json(200, {
                "object": "list",
                "data": [{
                    "id": STATE["model_id"],
                    "object": "model",
                    "owned_by": STATE["engine"],
                }],
            })
        else:
            self._json(404, {"error": {"message": "not found", "type": "invalid_request_error"}})

    def do_POST(self):
        path = urlparse(self.path).path
        if path != "/v1/audio/transcriptions":
            self._json(404, {"error": {"message": "not found", "type": "invalid_request_error"}})
            return

        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > MAX_UPLOAD:
            self._json(413, {"error": {"message": "missing or too large body", "type": "invalid_request_error"}})
            return
        body = self.rfile.read(length)

        tmpdir = tempfile.mkdtemp(prefix="tinyasr-")
        try:
            fields = parse_multipart(self.headers.get("Content-Type", ""), body)
            if "file" not in fields or not fields["file"][1]:
                raise ValueError("missing 'file' field")
            filename, data = fields["file"]
            language = (fields.get("language", (None, b""))[1] or b"").decode().strip() or None
            response_format = (fields.get("response_format", (None, b"json"))[1] or b"json").decode().strip()
            stream = (fields.get("stream", (None, b"false"))[1] or b"false").decode().strip().lower()
            if response_format not in ("json", "text", "srt", "vtt", "verbose_json"):
                raise ValueError("response_format must be json, text, srt, vtt or verbose_json")
            if stream in ("1", "true", "yes"):
                raise ValueError("stream=true is not supported; use stream=false")

            src = os.path.join(tmpdir, "upload" + (os.path.splitext(filename or "")[1] or ".bin"))
            with open(src, "wb") as f:
                f.write(data)
            wav = to_wav(src, filename)

            result = transcribe(wav, language, response_format)
            if response_format == "text":
                self._send(200, result.encode(), "text/plain; charset=utf-8")
            elif response_format == "srt":
                self._send(200, result.encode(), "application/x-subrip; charset=utf-8")
            elif response_format == "vtt":
                self._send(200, result.encode(), "text/vtt; charset=utf-8")
            elif response_format == "verbose_json":
                payload = {
                    "task": "transcribe",
                    "language": result.get("language") or language,
                    "duration": result.get("duration"),
                    "text": result.get("text", ""),
                    "words": result.get("words", []),
                }
                if result.get("segments"):
                    payload["segments"] = result["segments"]
                self._json(200, payload)
            else:
                self._json(200, result)
        except Exception as e:
            self._json(400, {"error": {"message": str(e), "type": "invalid_request_error"}})
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description="OpenAI-compatible server for Telegram Offline ASR")
    ap.add_argument("--backend", choices=("tinyasr", "faster-whisper", "auto"),
                    default=os.environ.get("TINYASR_BACKEND", "tinyasr"))
    ap.add_argument("--cli", default=DEFAULT_CLI)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--vad", default=DEFAULT_VAD)
    ap.add_argument("--beam", type=int, default=4)
    ap.add_argument("--threads", type=int, default=min(4, os.cpu_count() or 1))
    ap.add_argument("--whisper-model", default=os.environ.get("WHISPER_MODEL", "large-v3"))
    ap.add_argument("--whisper-device", default=os.environ.get("WHISPER_DEVICE", "cuda"))
    ap.add_argument("--whisper-compute-type", default=os.environ.get("WHISPER_COMPUTE_TYPE", "float16"))
    ap.add_argument("--host", default=os.environ.get("TINYASR_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("TINYASR_LISTEN_PORT", "8000")))
    args = ap.parse_args()

    backend = args.backend
    if backend == "auto":
        backend = "faster-whisper" if (cuda_available() and faster_whisper_available()) else "tinyasr"

    STATE.update(
        backend=backend, cli=args.cli, model=args.model, vad=args.vad,
        beam=max(1, args.beam), threads=max(1, args.threads),
        whisper_model=args.whisper_model, whisper_device=args.whisper_device,
        whisper_compute_type=args.whisper_compute_type,
    )

    if backend == "faster-whisper":
        load_faster_whisper()
    else:
        load_tinyasr()

    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print("Telegram Offline ASR server on http://%s:%d" % (args.host, args.port))
    print("backend: %s (%s)  model: %s" % (STATE["engine"], STATE["device"], STATE["model_id"]))
    print("languages: %s" % ", ".join(STATE["langs"]))
    if STATE["device"] != "cuda" and nvidia_info():
        print("note: an NVIDIA GPU is visible but this backend is using %s" % STATE["device"])
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
