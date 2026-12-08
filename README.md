# Telegram Offline ASR — `tinyasr`

A ready-to-run extraction of the **on-device speech recognition engine that ships in Telegram
Android 13.4.x** for offline dictation and local voice-message transcription. Upstream, the engine
is called **`tinyasr`** ([dkaraush/tinyasr](https://github.com/dkaraush/tinyasr)) — a dependency-free
Rust implementation of small Zipformer2 transducer models with int4 weights, Silero VAD, punctuation,
capitalisation and word timestamps.

This project vendors the exact engine revision that Telegram 13.4.4 pins, builds it natively on
macOS/Linux, fetches the author's public TZF7 model files (the app downloads its own copies from
Telegram's servers), and gives you eight ways to run it:

| Way | What it is | Where |
|---|---|---|
| **Native CLI** | `tinyasr-cli speech.wav` → text / JSON / SRT | `cli/` |
| **C API** | static or shared library + C example | `examples/transcribe.c` |
| **Python (ctypes)** | call the shared library directly, no subprocess | `examples/transcribe.py` |
| **OpenAI-compatible HTTP** | `POST /v1/audio/transcriptions`, Whisper-style | `server/app.py` |
| **NVIDIA GPU (optional)** | faster-whisper on CTranslate2 CUDA, same API | `docs/gpu.md` |
| **Browser / WASM** | upstream demo, runs fully client-side | `web/` |
| **Android / JNI** | the original Telegram integration | `docs/android.md` |
| **Docker Compose** | API, CLI and web services | `docker-compose.yml` |

> **GPU caveat:** tinyasr itself is CPU-only. The GPU profile runs **faster-whisper (Whisper)**,
> a different model behind the same API. See [GPU support](#nvidia-gpu-support).

vLLM is **not** supported — see [Why not vLLM?](#why-not-vllm).

---

## What was actually extracted

- **The engine** is public source, not a black-box binary. Telegram's APK links a prebuilt Rust
  static archive (`libtgrust.a`; previously `libtinyasr.a`). The repository pins the submodule
  `TMessagesProj/jni/tinyasr` at commit `5144cc9dc6251fc6f451d59f3431e1664ab07fc3` (2026-12-02),
  which is exactly the revision compiled into Telegram 13.4.4. This project vendors that revision
  under `vendor/tinyasr/`.
- **The model files were never in the APK.** Telegram's app downloads them at runtime as gzipped
  Telegram Documents via `messages.getTranscriptionModels`, stores them in `files/tinyasr`, and
  rejects any file whose format version the compiled engine cannot read. The upstream author
  publishes the same TZF7 models in `models/` under GPL-3.0-or-later; this project fetches those.
- **The Java side** (`org.telegram.ui.Dictation`, JNI bridges, settings, premium gate) remains in
  Telegram's app; `docs/android.md` maps it out for reference.

Nothing here is a decompiled or repackaged Telegram APK. Engine source and model weights are the
author's public GPL release; this project adds host builds, wrappers and documentation.

> **License:** engine and models are **GPL-3.0-or-later**. If you distribute an app built on this,
> you must release its source under the GPL. Silero VAD is MIT. Not affiliated with Telegram.

### What is committed

The repository contains source, wrappers, documentation, the browser/WASM demo, tests and model
checksums. It deliberately does **not** commit:

- model weights (`models/*.tzf`, `.onnx`, `.bin`) — large and downloaded by script
- built binaries (`bin/`), Rust `target/` directories, or the local toolchain (`.cargo`, `.rustup`)
- generated test audio (`testdata/`)

First run after cloning:

```bash
make setup          # local Rust toolchain
make models         # en-ru-uk + VAD (or make models-all for all 12 packs)
make build
make test-all
```

The working copy used to prepare this release was also built and tested on macOS arm64 (CLI, ctypes,
C API, HTTP API, browser/WASM). The Docker GPU path was authored but not executed there (no Docker or
NVIDIA GPU); see [docs/gpu.md](docs/gpu.md).

---

## Quick start

Host requirements: macOS 12+ or Linux, `curl`, `gunzip`, and `ffmpeg` for non-WAV input. Rust is
installed **locally into this folder** (`.cargo/`, `.rustup/`), not system-wide.

```bash
cd ~/Projects/telegram-offline-asr-tinyasr

make setup          # installs a pinned local Rust toolchain (skipped if present)
make models         # downloads en-ru-uk.tzf (33 MB gz) + silero_vad.onnx
make build          # builds CLI, static/shared libs, C example   (~1 minute)
make test           # synthesises speech and runs CLI + ctypes + C tests

./bin/tinyasr-cli testdata/smoke.wav
```

Expected output (exact wording depends on the synthesised voice):

```text
Hello, this is a smoke test of the Telegram offline speech recognition engine.
tinyasr: 3.5s audio in 0.08s (44x realtime), language en, 4 thread(s), beam 4
```

The progress line goes to stderr, so stdout stays clean for pipes.

### Transcribe a real file

```bash
scripts/transcribe.sh recording.mp3                 # ffmpeg → temp WAV → CLI
scripts/transcribe.sh interview.m4a --json          # word timestamps, JSON
scripts/transcribe.sh lecture.mp4 --srt > out.srt   # subtitles
```

Or convert yourself and call the CLI directly:

```bash
ffmpeg -i input.mp3 -ar 16000 -ac 1 -c:a pcm_s16le speech.wav
./bin/tinyasr-cli -l en -b 4 speech.wav
```

### CLI reference

```text
tinyasr-cli [OPTIONS] <audio.wav>

  -m, --model <path>    Recognizer model (.tzf)   [models/en-ru-uk.tzf]
  -v, --vad <path>      Silero VAD ONNX           [models/silero_vad.onnx]
  -l, --lang <codes>    en | ru | en,ru,uk | ...  [all model languages]
  -b, --beam <n>        Full-context beam width   [4; 1 = greedy]
  -t, --threads <n>     Inference threads         [min(4, cores)]
      --json            {"language","duration","text","words":[...]}
      --srt             SubRip, one cue per decoded piece
      --list-langs      Print this model's languages
      --version         tinyasr ABI / model-format version
  -h, --help
```

With several languages (`-l en,ru,uk`, or omitting `-l`) every full-context pass runs in each
language and the most confident transcript wins — accurate but proportionally slower. Pin one
language when you know it.

---

## The OpenAI-compatible server

No Python packages required — stdlib only. It shells out to the CLI, so decoding is identical.

```bash
make serve                       # http://127.0.0.1:8000
curl -s http://127.0.0.1:8000/health
```

```bash
curl -s http://127.0.0.1:8000/v1/audio/transcriptions \
     -F file=@speech.wav \
     -F language=en \
     -F response_format=json
# {"text":"Hello, this is ..."}
```

Supported `response_format`: `json` (default), `text`, `srt`, `verbose_json` (includes `words` with
start/end times). Uploads that aren't WAV are converted with `ffmpeg` server-side. The `model` form
field is accepted and ignored (one model per server).

Drop-in with the OpenAI Python SDK:

```python
from openai import OpenAI
client = OpenAI(base_url="http://127.0.0.1:8000/v1", api_key="none")
r = client.audio.transcriptions.create(model="tinyasr", file=open("speech.wav", "rb"))
print(r.text)
```

`GET /v1/models` advertises the loaded model id, so client probes succeed.

---

## Why not vLLM?

vLLM serves autoregressive **Hugging Face Transformers** architectures with paged attention and a
chat/completions API. `tinyasr` is none of that:

- It is a **custom Rust runtime** for Zipformer2 transducers, not a `transformers` model: no
  `config.json`, no tokenizer.json, no `AutoModel`, no PyTorch weights.
- Weights are **int4 inside a TZF7 container**, decoded by bespoke kernels (NEON/i8mm, AVX2/AVX-512
  VNNI, WASM SIMD). There is no vLLM model registry entry and no checkpoint to register.
- It performs **streaming transducer search + VAD + end-of-turn**, not token-by-token text
  generation; vLLM's scheduler and KV-cache model don't map onto it.

There is no supported way to load this model into vLLM, TGI, llama.cpp, TensorRT-LLM or ONNX
Runtime. Only the Silero VAD component is ONNX. If you need a vLLM-style endpoint, use the included
OpenAI-compatible server — most clients only care about the HTTP shape, not the backend. On NVIDIA
hardware the optional faster-whisper profile gives a real GPU backend for a Whisper model; it is
still not tinyasr. If you specifically need vLLM, use a Whisper-family checkpoint that vLLM
supports; that is a different model.

---

## Models

The default fetch is `en-ru-uk`, but **all 12 packs compatible with this engine are already
present** in this copy. Each `.tzf` is one multilingual pack, not one file per language:

```bash
scripts/fetch-model.sh --list          # supported + newer-but-incompatible packs
scripts/fetch-model.sh en-fa           # add one pack later
scripts/fetch-all-models.sh            # fetch/verify the 12 compatible packs (idempotent)
scripts/checksums.sh --check           # SHA-256 of every downloaded file
make models-all                        # same, via make
```

The 12 packs are also published as **release assets** on this repository
([`v0.1.0`](https://github.com/aminghaseminia/telegram-offline-asr-tinyasr/releases/tag/v0.1.0))
so you can download a single pack without cloning model history. The scripts prefer those assets and
fall back to the upstream author's repository if a release asset is unavailable.

| Model | Languages | gzip |
|---|---|---|
| `en-ru-uk` | English, Russian, Ukrainian | 31.9 MiB |
| `en-es-it-pt` | English, Spanish, Italian, Portuguese | 30.7 MiB |
| `en-fa` | Persian (+ English) | 28.7 MiB |
| `en-km` | Khmer (+ English, CER) | 28.7 MiB |
| `ar` | Arabic | 29.8 MiB |
| `fr-de` | French, German | 30.8 MiB |
| `hi-mr-ur` | Hindi, Marathi, Urdu | 30.4 MiB |
| `id-ms` | Indonesian, Malay | 29.9 MiB |
| `ko` † | Korean (CER) | 36.0 MiB |
| `pl-cs-sk` | Polish, Czech, Slovak | 30.3 MiB |
| `tr-az` | Turkish, Azerbaijani | 29.9 MiB |
| `uz` | Uzbek (Latin / mixed / Cyrillic) | 32.6 MiB |
| `vi` † | Vietnamese | 35.1 MiB |
| `zh` | Chinese (Simplified / Traditional, CER) | 35.5 MiB |
| `bg-sr-hr-bs-sl-mk` † | Bulgarian, Serbian, Croatian, Bosnian, Slovenian, Macedonian | 35.1 MiB |

Word error rates and per-language details: [docs/models.md](docs/models.md).
`silero_vad.onnx` (~1.9 MB gz) and `tinylid.bin` (~3.7 MB gz, language identification) are shared.

† Needs tinyasr 8/9; not loadable by the Telegram 13.4.4 engine.

Eleven packs come from the revision pinned to Telegram 13.4.4. `pl-cs-sk` was published later and
is fetched from a newer upstream commit; it still uses TZF7 and loads here. Three other packs
published upstream — `bg-sr-hr-bs-sl-mk`, `ko` and `vi` — require the newer tinyasr 8/9 engine and
are intentionally not included; the loader rejects them with a clear error. This project stays
pinned to the engine Telegram 13.4.4 actually ships.

Models are cached under `models/`; the `.gz` copy is kept for the browser demo, the unpacked copy
is used by native code. A model loads in well under a second and uses roughly its unpacked size in
RAM (int4 stays int4).

---

## Performance

Measured on this machine (Apple silicon, 4 threads, `en-ru-uk`, beam 4):

| Audio | Wall time | Speed |
|---|---|---|
| 5.6 s | 0.07 s | ~79× realtime |
| 3.5 s | 0.08 s | ~44× realtime |

Telegram pins live inference to the fast CPU cluster on Android; upstream reports roughly 1.5× from
two threads on a Snapdragon 8 Elite's prime cores versus one, with device-to-device variation.
Beams > 4 improve accuracy at linear cost. `-t` beyond the number of fast cores usually stops
helping (steps wait for the slowest thread).

---

## Layout

```text
cli/                 tinyasr-cli (Rust, no crates.io dependencies)
vendor/tinyasr/      upstream engine, pinned commit 5144cc9 (GPL-3.0-or-later)
models/              downloaded .tzf / .onnx / .bin (not in git)
server/app.py        OpenAI-compatible stdlib HTTP server
Dockerfile           API image (CLI + shared lib + ffmpeg)
Dockerfile.gpu       optional NVIDIA image (faster-whisper / CTranslate2 CUDA)
docker-compose.yml   API, one-shot CLI, GPU and browser-demo services
tests/               HTTP API tests (unittest)
examples/            C API and Python ctypes clients
scripts/             toolchain, model fetch, ffmpeg wrapper, smoke test
web/                 upstream WASM demo (open web/index.html via a local server)
docs/                engines, models, Android integration
bin/                 built binaries (not in git)
```

### Browser demo

```bash
make web
# open http://127.0.0.1:8080/web/
```

The page downloads the selected model from `models/` (gzip), runs `tinyasr.wasm` in the browser,
and never sends audio anywhere. It needs a server (not `file://`) for WASM and `DecompressionStream`.
Upstream demo: <https://dkaraush.github.io/tinyasr/web/>.

![Browser demo transcribing a WAV entirely on-device](docs/browser-demo.jpg)

### Docker / Compose

```bash
make models                     # once; --profile web needs the .gz files
docker compose up --build       # API + healthcheck on :8000
# or: make compose
```

```bash
# another language pack
TINYASR_MODEL=en-fa docker compose up

# API + browser demo (http://127.0.0.1:8080/web/)
docker compose --profile web up

# one-shot CLI against ./testdata (mounted at /audio)
docker compose --profile tools run --rm cli \
  -m /app/models/en-ru-uk.tzf -v /app/models/silero_vad.onnx /audio/en.wav

# stop
docker compose down
```

Compose mounts `./models` read-only into `/app/models`; nothing model-related is baked into
the image. Host port, model, beam and thread count are configurable via `TINYASR_PORT`,
`TINYASR_MODEL`, `TINYASR_BEAM`, `TINYASR_THREADS`; the web demo uses `TINYASR_WEB_PORT`.
The `tinyasr` service has a `/health` healthcheck.

### NVIDIA GPU support

tinyasr's int4 Zipformer2 kernels are CPU-only; there is no CUDA code to enable. For NVIDIA hardware
the project ships a second backend: **faster-whisper** (Whisper on CTranslate2 CUDA) behind the
**same OpenAI-compatible API**. It is a different model, not an accelerated tinyasr.

```bash
nvidia-smi                                   # host driver
docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi
docker compose --profile gpu up --build       # or: make compose-gpu
# one command that picks CPU vs GPU automatically:
make run
```

```bash
curl -s http://127.0.0.1:8000/health
# {"engine":"faster-whisper","device":"cuda","model":"whisper-large-v3","gpu":["RTX 4090, ..."]}
```

First start downloads weights into the `whisper-cache` volume (up to ~10 GB VRAM for `large-v3`).
Pick a smaller/faster model with `WHISPER_MODEL=distil-large-v3` or `medium`; `WHISPER_DEVICE=cpu`
runs it without a GPU. Full requirements, VRAM table, troubleshooting and the native (non-Docker)
path: [docs/gpu.md](docs/gpu.md).

`TINYASR_BACKEND=auto` selects faster-whisper only when CTranslate2 can see a CUDA device and the
package is installed; otherwise it stays on tinyasr.

### Tests

```bash
make test        # CLI, ctypes, C API end-to-end
make test-api    # 15 API + Whisper-format tests (json/text/srt/vtt/verbose/errors)
make test-all    # both
```

---

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `cannot read model models/...` | Run `make models` or `scripts/fetch-model.sh <name>`. |
| `language 'xx' is not in this model` | `--list-langs`; fetch a model that has it. |
| `tinyasr_load failed: ...` | Corrupt or wrong-version `.tzf`; re-download (engine reads TZF7 and older). |
| `only WAV uploads are supported` | Server side: install `ffmpeg` or convert first. |
| Very slow / one core | Check `-t`; avoid running on efficiency cores (pin the process on Linux). |
| `cargo: command not found` | Use `make build` (it uses the local toolchain) or `source .cargo/env`. |
| Browser demo blank | Serve over HTTP: `make web`, don't open the HTML directly. |
| `CUDA was requested but no NVIDIA GPU is visible` | Fix driver/container toolkit, or set `WHISPER_DEVICE=cpu`; see [docs/gpu.md](docs/gpu.md). |
| `faster-whisper is not installed` | `pip install faster-whisper` or use `docker compose --profile gpu`. |
| GPU image health stays `starting` | First run downloads weights; `docker compose logs -f gpu`. |

---

## Attribution

- **tinyasr** engine and model files: © dkaraush, GPL-3.0-or-later —
  <https://github.com/dkaraush/tinyasr>
- **Silero VAD**: © Silero Team, MIT — <https://github.com/snakers4/silero-vad>
- **faster-whisper** (optional GPU backend): MIT — <https://github.com/SYSTRAN/faster-whisper>
- **OpenAI Whisper** weights (optional GPU backend): MIT
- Telegram Android integration: © Telegram FZ-LLC, GPL-3.0-or-later (studied for the JNI/API mapping)
- The Uzbek model was trained with [kotib.ai](https://kotib.ai/).

See [LICENSE](LICENSE) and [docs/models.md](docs/models.md).
