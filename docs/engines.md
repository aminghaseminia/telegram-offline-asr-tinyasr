# Ways to run tinyasr

All paths use the same engine, the same model files and the same decoder settings. Audio in is
always **mono float32 at 16 kHz**; the wrappers convert for you where noted.

Prerequisites:

```bash
make setup models build     # once
```

---

## 1. Native CLI

The most direct path. Reads WAV (PCM 8/16/24/32-bit, float 32/64-bit, any channels/rate), converts
and resamples in-process, and prints text, word JSON or SRT.

```bash
./bin/tinyasr-cli -m models/en-ru-uk.tzf -v models/silero_vad.onnx -l en speech.wav
./bin/tinyasr-cli --json speech.wav | jq '.words[:3]'
./bin/tinyasr-cli --srt speech.wav > speech.srt
```

Build details: `cli/` is a separate Cargo package with a path dependency on `vendor/tinyasr`. It has
no crates.io dependencies. `make cli` places the binary in `bin/`.

For formats other than WAV, use `scripts/transcribe.sh` (ffmpeg wrapper) or convert manually:

```bash
ffmpeg -i input.mp3 -ar 16000 -ac 1 -c:a pcm_s16le /tmp/speech.wav
```

Exit codes: `0` success, `1` model/audio/argument error, `2` usage. Diagnostics and the speed line go
to stderr; transcripts go to stdout.

---

## 2. Rust API

Add the vendored crate as a path dependency, or copy `vendor/tinyasr`:

```rust
use tinyasr::{Files, Models, Transcription};

let asr = std::fs::read("models/en-ru-uk.tzf")?;
let vad = std::fs::read("models/silero_vad.onnx")?;
let mut models = Models::load(Files { asr: &asr, vad: &vad })?;
models.set_threads(4);                       // 1 = calling thread only

// Whole file: iterator over sentence-ish pieces, each Vec<Word>.
let audio: Vec<f32> = /* 16 kHz mono */;
let mut t = Transcription::new(&models, &audio, &["en"], 4);
println!("language: {}", t.lang());
for piece in &mut t {
    let text = piece.iter().map(|w| w.text.as_str()).collect::<Vec<_>>().join(" ");
    println!("{text}");
}
```

For live audio use `Session`:

```rust
use tinyasr::{Models, Session};

let mut s = Session::new(&models, &["en"], Default::default());
for chunk in mic_chunks_16k_f32 {
    for event in s.push(&chunk) {
        // Event::Commit(Vec<Word>) | Event::Partial { open, tail } | ...
    }
}
for event in s.finish() { /* flush */ }
```

`Session::push` takes the model's chunk size (`models.chunk_ms()`), returns events; partials replace
the previous partial, commits append final words. `Models` is read-only after loading and can serve
multiple sessions; `Session` is not thread-safe, but separate sessions may run on separate threads.

Cargo features: `default = ["std"]`, `c-api` (adds the C ABI and `ffi` module). The crate is
`no_std`-capable on embedded targets (no threads, no C API).

---

## 3. C API

Build the static archive and shared library:

```bash
make lib
# bin/libtinyasr.a
# bin/libtinyasr.dylib   (macOS)  /  bin/libtinyasr.so (Linux)
```

Header: `vendor/tinyasr/include/tinyasr.h` (installed copy: `bin/` is not needed for the header; point
your include path at `vendor/tinyasr/include`).

Core calls:

```c
uint32_t tinyasr_version(void);

tinyasr_models *tinyasr_load(const uint8_t *asr, size_t asr_len,
                             const uint8_t *vad, size_t vad_len,
                             char *err, size_t err_len);
void tinyasr_free(tinyasr_models *m);
void tinyasr_set_threads(tinyasr_models *m, uint32_t threads);
void tinyasr_set_parallel_for(tinyasr_models *m, tinyasr_parallel_for f, void *user, uint32_t threads);

uint32_t tinyasr_lang_count(const tinyasr_models *m);
const char *tinyasr_lang(const tinyasr_models *m, uint32_t i);

/* whole file */
tinyasr_file *tinyasr_file_new(const tinyasr_models *m, const float *pcm, size_t n,
                               const char *langs, uint32_t beam);
const char *tinyasr_file_next(tinyasr_file *f);   /* JSON words, NULL at end */
const char *tinyasr_file_lang(const tinyasr_file *f);
float tinyasr_file_progress(const tinyasr_file *f);
void tinyasr_file_free(tinyasr_file *f);

/* live */
tinyasr_session *tinyasr_session_new(...);
const char *tinyasr_session_push(tinyasr_session *s, const float *pcm, size_t n);
const char *tinyasr_session_finish(tinyasr_session *s);
void tinyasr_session_free(tinyasr_session *s);
```

`tinyasr_load` **copies** the model bytes: you may free your buffers immediately. Returned strings
are owned by the object and valid until its next call. Every function accepts `NULL` and does
nothing, so a failed load needs no special path.

Compile the included example (static link):

```bash
# C example consumes raw f32le 16 kHz mono
ffmpeg -i speech.mp3 -f f32le -ac 1 -ar 16000 speech.f32

clang -O2 -I vendor/tinyasr/include examples/transcribe.c \
      vendor/tinyasr/target/release/libtinyasr.a -lpthread -lm -o bin/tinyasr-c
./bin/tinyasr-c models/en-ru-uk.tzf models/silero_vad.onnx speech.f32 en
```

Dynamic linking instead:

```bash
clang -O2 -I vendor/tinyasr/include examples/transcribe.c \
      -L bin -ltinyasr -Wl,-rpath,@loader_path -o bin/tinyasr-c-dyn   # macOS
# Linux: -Wl,-rpath,'$$ORIGIN'
```

### Threads and CPU affinity

`tinyasr_set_threads(m, n)` starts `n-1` helper threads on first parallel step; they inherit the
calling thread's CPU affinity. On Linux/Android pin the calling thread to the fastest cluster before
the first session/file call (Telegram does exactly this in `tinyasr_jni.c`). Mixing big and little
cores is often slower than using the big cluster alone, because each step waits for its slowest task.

`tinyasr_set_parallel_for` lets you supply your own pool (e.g. GCD `dispatch_apply_f` on Apple
platforms) instead. Both produce bit-identical results for any thread count.

---

## 4. Python via ctypes

No wheels, no FFI generator. Build the shared library (`make lib`) and run:

```bash
python3 examples/transcribe.py speech.wav
python3 examples/transcribe.py --lang ru --json interview.mp3
python3 examples/transcribe.py --lib /path/to/libtinyasr.dylib speech.wav
```

The example binds the C ABI with `ctypes`, feeds f32 samples decoded by `ffmpeg`, and iterates
`tinyasr_file_next`. It keeps the model loaded for the process lifetime; for a long-lived worker,
load once and create one `tinyasr_file` per request.

Caveats: keep the `ctypes` buffers (model bytes, float array) alive for the duration of the call;
`tinyasr_load` copies model bytes, but `tinyasr_file_new` **copies** the PCM too, so the float array
can be released after it returns. All calls must come from the thread that owns the session/file.

---

## 5. OpenAI-compatible HTTP server

```bash
make serve                          # 127.0.0.1:8000
python3 server/app.py --help        # host/port/model/vad/beam/threads
```

| Method | Path | Description |
|---|---|---|
| GET | `/health` | backend, engine, device, model, languages, GPU |
| GET | `/v1/models` | OpenAI model list (one entry) |
| POST | `/v1/audio/transcriptions` | multipart upload |

```bash
curl -s http://127.0.0.1:8000/v1/audio/transcriptions \
  -F file=@speech.mp3 \
  -F language=en \
  -F response_format=verbose_json
```

Fields: `file` (required), `language` (optional), `response_format`
(`json` | `text` | `srt` | `vtt` | `verbose_json`), `model` (ignored), `stream` (must be false).
Non-WAV uploads are converted with `ffmpeg`; without ffmpeg the server accepts WAV only.
`verbose_json` returns `task`, `language`, `duration`, `text`, `words[]` (and `segments[]` on the
Whisper backend).

Implementation notes:

- Stdlib `http.server`, threaded, one model loaded at startup, one CLI process per request. Fine for
  local tools and low concurrency; for high throughput, embed the C API (ctypes or a small Rust
  service) to avoid process startup and repeated model reads.
- Requests are synchronous. There is **no SSE streaming** and no `/v1/chat/completions`.
- Upload limit 200 MB, per-request timeout 10 min.
- The server is HTTP/1.1 with `Content-Length`; it is not intended to face the public internet. Put
  it behind a reverse proxy and auth if needed.

OpenAI SDK example is in the main README. Because it speaks the same shape, tools that accept a
custom `base_url` for Whisper can point here — but the model is tinyasr, not Whisper, so quality and
language support differ.

---

## 6. Browser / WebAssembly

```bash
make web
# http://127.0.0.1:8080/web/
```

`web/` contains upstream's demo page and prebuilt WASM: `tinyasr.wasm` (SIMD128),
`tinyasr-relaxed.wasm` (relaxed SIMD), plus multithreaded variants (`-mt`) that need
`SharedArrayBuffer`/COOP+COEP headers. The page fetches models from `../models/` (`.gz` preferred),
decompresses with `DecompressionStream`, records from the microphone or accepts an audio file, and
runs entirely client-side.

The static `python3 -m http.server` in `make web` does **not** send COOP/COEP headers, so use the
single-threaded WASM build in that setup (the page falls back automatically). For multithreaded WASM,
serve with appropriate headers (e.g. a tiny Flask/Node server).

---

## 7. Docker / Compose

```bash
docker compose up --build                 # API on :8000
docker compose --profile web up           # + browser demo on :8080
docker compose --profile tools run --rm cli \
  -m /app/models/en-ru-uk.tzf -v /app/models/silero_vad.onnx /audio/en.wav
```

- Multi-stage: Rust builds `tinyasr-cli` and `libtinyasr.so`; the runtime is
  `python:3.12-slim-bookworm` plus `ffmpeg`.
- Models are **not** baked into the image (large + GPL); `./models` is mounted at
  `/app/models:ro`. Run `make models` or `make models-all` first.
- The `tinyasr` service exposes the OpenAI-compatible server on `0.0.0.0:8000`
  (`TINYASR_PORT` changes the host port) with a `/health` healthcheck.
- `TINYASR_MODEL`, `TINYASR_BEAM`, `TINYASR_THREADS` are passed as CLI arguments by Compose.
- The `web` profile serves the repo root with `python3 -m http.server`, so `/web/` finds
  `../models/`; `TINYASR_WEB_PORT` changes the host port.
- The `cli` profile mounts `./testdata` at `/audio`; add `-v /host/dir:/audio:ro` for other files.

Build the image without Compose:

```bash
docker build -t tinyasr .
docker run --rm -p 8000:8000 -v "$PWD/models:/app/models:ro" tinyasr
```

These files were added but **not executed on this machine** (Docker is not installed here);
the native paths above are the tested ones.

---

## 8. NVIDIA GPU (optional, faster-whisper)

**tinyasr is CPU-only.** There is no CUDA path for its int4 Zipformer2 kernels, so this section is a
different model behind the same API: [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
running Whisper on CTranslate2 CUDA.

```bash
docker compose --profile gpu up --build
# or natively:
python3 -m pip install "faster-whisper>=1.0,<2"
TINYASR_BACKEND=faster-whisper WHISPER_DEVICE=cuda WHISPER_MODEL=large-v3 \
  python3 server/app.py
```

`/health` reports `engine: faster-whisper`, `device: cuda`, the model id and the visible GPUs.
`WHISPER_MODEL` accepts `large-v3`, `distil-large-v3`, `medium`, `small`, or a local path;
`WHISPER_COMPUTE_TYPE` accepts `float16`, `int8_float16`, `int8`, `float32`.
`TINYASR_BACKEND=auto` uses faster-whisper only when CUDA is actually available.

Requirements, VRAM guidance, native setup, API differences and troubleshooting:
[gpu.md](gpu.md).

---

## 9. Android / JNI (original Telegram integration)

Telegram calls the same functions from `tinyasr_jni.c` through a static Rust archive. The Java
package is `org.telegram.ui.Dictation`. See [android.md](android.md) for the file map, model
download flow, storage paths, and how to pull models from a device you control.

The Android build uses the same `tinyasr.h`; if you add the engine to your own app, compile the Rust
crate for `aarch64-linux-android` (and other ABIs) and link `libtinyasr.a` into your `libtmessages.so`
or a JNI library. `tinyasr_set_threads` and CPU pinning matter more on phones than on desktop.

---

## 10. Engines that do **not** work

| Engine | Status | Why |
|---|---|---|
| vLLM | ❌ | No HF/PyTorch checkpoint; custom TZF7 int4 Zipformer2 runtime, not an autoregressive LLM. |
| TGI / TensorRT-LLM | ❌ | Same reason; no model architecture entry. |
| llama.cpp | ❌ | Different format and architecture (GGUF LLM). |
| ONNX Runtime | ⚠️ VAD only | `silero_vad.onnx` is ONNX; the recognizer is not. |
| whisper.cpp | ➖ alternative | Different model; works on CPU/GPU but is not this engine. |
| faster-whisper | ✅ optional backend | GPU profile in this project; different model (Whisper), not tinyasr. |
| sherpa-onnx / k2 | ➖ alternative | Supports transducer models, but not the TZF7 container/weights. |

Converting TZF7 to ONNX would require reimplementing the container and kernels; upstream does not
publish an exporter. The practical "server" answer is the OpenAI-compatible shim above.
