# NVIDIA GPU support

**Read this first:** tinyasr — the engine extracted from Telegram — is **CPU-only**. Its int4
Zipformer2 kernels (NEON, AVX2/VNNI, WASM SIMD) have no CUDA implementation, and upcasting it to a
PyTorch/ONNX graph would be a different project. "GPU support" here means an **optional second
backend**, [faster-whisper](https://github.com/SYSTRAN/faster-whisper) running on CTranslate2 CUDA,
served through the **same OpenAI-compatible API**. Stop and start the backend; clients do not change.

| | tinyasr (default) | faster-whisper (GPU profile) |
|---|---|---|
| Device | CPU | NVIDIA GPU (or CPU) |
| Model | Telegram's Zipformer2 packs | Whisper `large-v3` by default |
| Latency | Very fast on desktop CPU | Fast on a modern GPU |
| Offline | Fully, after model download | Fully, after Hugging Face download |
| Telemetry | None | None |
| API | `/v1/audio/transcriptions` | identical |

If you need *this exact Telegram model* accelerated by CUDA, the honest answer is that it cannot be
done without writing new GPU kernels. If you need GPU throughput and can accept Whisper quality,
use the profile below.

---

## Requirements

- Linux host with an NVIDIA GPU (Ampere/Ada/Hopper recommended) and a recent driver
- Docker Engine + Compose v2
- [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html)
- Enough VRAM for the chosen model (see the table below)

Verify the host first:

```bash
nvidia-smi
docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi
```

If the second command fails, fix the driver/toolkit before touching this project.

---

## Quick start

```bash
cd ~/Projects/telegram-offline-asr-tinyasr
docker compose --profile gpu up --build
# or let the wrapper detect the GPU:
make run
```

The first start downloads the Whisper weights into the `whisper-cache` volume (several GB for
`large-v3`), so the healthcheck allows up to 15 minutes. Watch progress with:

```bash
docker compose --profile gpu logs -f gpu
```

Then use the normal API:

```bash
curl -s http://127.0.0.1:8000/health | python3 -m json.tool
curl -s http://127.0.0.1:8000/v1/audio/transcriptions \
  -F file=@speech.mp3 -F language=en -F response_format=verbose_json
```

`/health` reports the active backend:

```json
{
  "status": "ok",
  "engine": "faster-whisper",
  "backend": "faster-whisper",
  "device": "cuda",
  "model": "whisper-large-v3",
  "gpu": ["NVIDIA GeForce RTX 4090, 24564 MiB, 550.54.15"]
}
```

Or with Make:

```bash
make compose-gpu
```

---

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `WHISPER_MODEL` | `large-v3` | any faster-whisper model id/size: `large-v3`, `distil-large-v3`, `medium`, `small`, local path |
| `WHISPER_DEVICE` | `cuda` | `cuda` or `cpu` |
| `WHISPER_COMPUTE_TYPE` | `float16` | `float16`, `int8_float16`, `int8`, `float32` |
| `TINYASR_PORT` | `8000` | host port |
| `TINYASR_MAX_UPLOAD_MB` | `200` | upload cap |
| `HF_HOME` | `/cache/huggingface` | model cache (named volume `whisper-cache`) |

Examples:

```bash
WHISPER_MODEL=distil-large-v3 docker compose --profile gpu up
WHISPER_COMPUTE_TYPE=int8_float16 WHISPER_MODEL=medium docker compose --profile gpu up
WHISPER_DEVICE=cpu WHISPER_MODEL=small docker compose --profile gpu up   # no GPU, still works
```

Approximate VRAM for `float16`:

| Model | VRAM | Notes |
|---|---|---|
| `large-v3` | ~10 GB | best accuracy |
| `distil-large-v3` | ~6 GB | ~2× faster, slightly lower WER |
| `medium` | ~5 GB | good balance |
| `small` | ~2 GB | fast, lower accuracy |
| `base` / `tiny` | <1 GB | drafts/tests |

`int8_float16` roughly halves the weights; accuracy loss is small for most speech.

---

## Running natively (without Docker)

```bash
python3 -m pip install "faster-whisper>=1.0,<2"
export TINYASR_BACKEND=faster-whisper
export WHISPER_DEVICE=cuda
export WHISPER_MODEL=large-v3
python3 server/app.py --host 127.0.0.1 --port 8000
```

CPU only:

```bash
TINYASR_BACKEND=faster-whisper WHISPER_DEVICE=cpu WHISPER_MODEL=small \
  python3 server/app.py --port 8000
```

The same server can run tinyasr instead:

```bash
TINYASR_BACKEND=tinyasr python3 server/app.py
```

`--backend auto` picks faster-whisper only when CTranslate2 sees a CUDA device and the package is
installed; otherwise it stays on tinyasr. It never silently selects a GPU it cannot use.

---

## API differences

- `response_format`: `json`, `text`, `srt`, `vtt`, `verbose_json`. Whisper `verbose_json` includes
  `segments` (with times) in addition to `words`.
- `language`: ISO-639-1 (`en`, `fa`, `ru`, …) or omitted for auto-detect. tinyasr additionally
  accepts its variant codes (`uz-latn`, `uz-cyrl`).
- `stream=true`: **not supported** by either backend (the server returns a clear 400). Use one
  request per file or run the server behind a queue.
- `model`, `temperature`, `prompt`, `timestamp_granularities[]` are accepted fields but not used to
  change decoding (one model per process; `beam` is the server-wide setting).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `could not select device driver "" with capabilities: [[gpu]]` | Install NVIDIA Container Toolkit; restart Docker. |
| `CUDA was requested but no NVIDIA GPU is visible` | `nvidia-smi` on host; pass `--gpus all`; check `NVIDIA_VISIBLE_DEVICES`. |
| `libcudnn` / `libcublas` errors | Use the CUDA 12.4 + cuDNN image (`Dockerfile.gpu`) and a driver new enough for CUDA 12.4. |
| OOM while loading | Use `distil-large-v3`, `medium`, or `int8_float16`. |
| Health stays `starting` | First run is downloading weights; `docker compose logs -f gpu`. |
| No GPU but need speed | Keep tinyasr (default) — it is usually faster than Whisper on CPU for short clips. |

> The Compose GPU path and `Dockerfile.gpu` were authored and linted on a machine **without** Docker
> or an NVIDIA GPU. The formatting/API logic is covered by `tests/test_whisper_format.py`; validate
> the image on your GPU host with the commands above.

## Why not vLLM?

vLLM is for autoregressive Hugging Face LLMs; it does not serve TZF7 Zipformer2 models. Newer vLLM
releases have experimental audio support for some Whisper checkpoints, but that is not the engine
in this repository and is not wired here. The GPU path above is CTranslate2, which is the supported
way to run Whisper on NVIDIA hardware with this API shape.
