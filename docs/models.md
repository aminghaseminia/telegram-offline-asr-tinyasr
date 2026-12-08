# Models

All models are TZF7 files read by tinyasr 7 — the same format and revision compiled into Telegram
Android 13.4.4. Each `.tzf` is a Zipformer2 transducer with int4 weights, an end-of-turn head,
punctuation, capitalisation and word-level timings. They are language packs; the engine is shared.

Source: <https://github.com/dkaraush/tinyasr/tree/5144cc9dc6251fc6f451d59f3431e1664ab07fc3/models>
(commit pinned to Telegram 13.4.4). License: **GPL-3.0-or-later**, including the model files.

## Fetch

```bash
scripts/fetch-model.sh --list
scripts/fetch-model.sh en-ru-uk      # one pack
scripts/fetch-all-models.sh          # all 12 engine-compatible packs (parallel, idempotent)
scripts/fetch-all-models.sh --check  # verify what is present
scripts/checksums.sh --check         # SHA-256 of every downloaded file
```

The scripts download `.tzf.gz` from the pinned upstream commit, keep the gzip for the browser demo,
and gunzip the native file into `models/`. They also fetch shared `silero_vad.onnx` and
`tinylid.bin`. Files are never overwritten if the unpacked model already exists.

The same 12 packs and shared files are published as release assets on this repository
(`v0.1.0`). The scripts prefer the release mirror and fall back to upstream.

This project copy already contains all 12 packs compatible with the pinned engine, both `.gz` and
unpacked.

Eleven packs exist at the Telegram-13.4.4-pinned revision. `pl-cs-sk` was published afterwards; the
scripts fetch it from a newer pinned upstream commit (`4171b3ad…`) because it still uses TZF7 and
loads with engine 7.

Three packs published upstream — `bg-sr-hr-bs-sl-mk`, `ko`, `vi` — require tinyasr 8/9. They are
listed for completeness but deliberately **not** downloaded: the Telegram 13.4.4 engine rejects
their newer container version. Supporting them would mean moving off the exact engine revision the
app ships; this project does not do that.

## Published models

WER %, second pass (beam 4) / streaming (greedy), from the upstream README. CER = character error
rate (scripts without spaces).

| File | Size gz | Language | FLEURS | Common Voice |
|---|---|---|---|---|
| `en-ru-uk` | 31.9 MiB | English | 7.62 / 10.46 | 13.53 / 17.54 |
|  |  | Russian | 5.47 / 7.22 | 4.89 / 7.04 |
|  |  | Ukrainian | 6.13 / 8.22 | 7.78 / 10.29 |
| `en-es-it-pt` | 30.7 MiB | Spanish | 5.15 / 6.53 | 7.82 / 10.26 |
|  |  | Italian | 4.90 / 6.33 | 8.64 / 10.97 |
|  |  | Portuguese | 6.63 / 8.15 | 6.63 / 8.48 |
| `uz` | 32.6 MiB | Uzbek (Latin) | 10.06 / 12.95 | 7.05 / 9.32 |
|  |  | Uzbek (mixed) | 9.69 / 12.67 | 6.81 / 9.24 |
|  |  | Uzbek (Cyrillic) | 9.95 / 12.86 | 6.93 / 9.36 |
| `en-fa` | 28.7 MiB | Persian | 5.87 / 7.23 | 14.29 / 15.98 |
| `en-km` | 28.7 MiB | Khmer (CER) | 8.21 / 9.95 | — |
| `ar` | 29.8 MiB | Arabic | 4.73 / 5.21 | 5.95 / 6.53 |
| `id-ms` | 29.9 MiB | Indonesian | 5.59 / 7.54 | 5.61 / 10.19 |
|  |  | Malay | 7.98 / 10.01 | — |
| `fr-de` | 30.8 MiB | French | 8.35 / 9.82 | 13.63 / 15.21 |
|  |  | German | 6.88 / 7.96 | 9.30 / 10.20 |
| `zh` | 35.5 MiB | Chinese Simplified (CER) | 9.16 | 12.57 |
|  |  | Chinese Traditional (CER) | 9.04 | — |
| `tr-az` | 29.9 MiB | Turkish | 7.72 / 9.12 | 9.19 / 11.03 |
|  |  | Azerbaijani | 10.47 / 12.15 | 8.97 / 10.33 |
| `hi-mr-ur` | 30.4 MiB | Hindi | 10.70 / 12.51 | 11.62 / 17.36 |
|  |  | Marathi | 19.09 / 20.22 | 17.97 / 19.36 |
|  |  | Urdu | 13.72 / 15.07 | 13.14 / 17.27 |
| `pl-cs-sk` | 30.3 MiB | Polish | 7.08 / 8.13 | 5.53 / 6.36 |
|  |  | Czech | 8.06 / 9.05 | 5.44 / 6.37 |
|  |  | Slovak | 5.21 / 5.80 | 8.06 / 9.17 |
| `bg-sr-hr-bs-sl-mk` † | 35.1 MiB | Bulgarian | 9.13 / 12.46 | 10.68 / 14.33 |
|  |  | Serbian (Cyrillic) | 6.58 / 10.56 | 6.13 / 9.85 |
|  |  | Serbian (Latin) | 6.39 / 11.36 | — |
|  |  | Croatian | 8.40 / 12.42 | — |
|  |  | Bosnian | 8.99 / 13.11 | — |
|  |  | Slovenian | 11.17 / 16.39 | 9.41 / 14.36 |
|  |  | Macedonian | 6.08 / 7.95 | 6.12 / 9.21 |
| `ko` † | 36.0 MiB | Korean (CER) | 5.63 / 6.82 | 5.49 / 7.43 |
| `vi` † | 35.1 MiB | Vietnamese | 6.93 / 9.82 | 5.54 / 10.24 |

† Needs tinyasr 8/9; not loadable by the Telegram 13.4.4 engine (tinyasr 7).

## Language codes

`bin/tinyasr-cli -m models/<file>.tzf --list-langs` prints the codes the file itself names. Most are
plain ISO-639-1 (`en`, `ru`, `fa`). Some carry variants, e.g. `uz-latn`, `uz-cyrl`,
`uz-latin-russian`, which are distinct codes. Matching is case-insensitive.

With several languages the recognizer runs every full-context pass in each and keeps the most
confident result. That multiplies decode cost roughly by the number of languages, so pass one code
when you know it. The streaming pass is always greedy and single-language at a time.

## Shared files

| File | Size | Purpose |
|---|---|---|
| `silero_vad.onnx` | 1.9 MB gz / 2.1 MB | Speech/silence segmentation; v5 or v6 supported |
| `tinylid.bin` | 3.7 MB gz / 4.2 MB | Spoken-language identification (optional for the CLI) |
| `tinypar.tpar` | 0.7 MB | Upstream parameter bundle used by some newer tooling; not needed here |

The CLI needs the model and the VAD. `tinylid` is for language auto-detection (Telegram runs it
before choosing a model); it is downloaded for completeness and used by the browser demo.

## Versions and compatibility

`tinyasr_version()` is 7. The loader accepts TZF7, TZF6, TZF5, TZF4, TZF3 and older TZF1/TZF2 files;
a file from a newer format is rejected with a reason instead of crashing. Telegram asks its server
for models matching the compiled version (`messages.getTranscriptionModels` takes the version
number), so mixing a newer server model with an older engine is not expected to work.

## Telegram's server models vs these files

Telegram's own model Documents are delivered through MTProto to logged-in clients and are not part
of the APK. This project deliberately uses the author's public GPL releases rather than extracting
account-bound Documents. They are the same engine format and the same families of languages; build
numbers may differ as upstream retrains. Do not redistribute Telegram-served Documents unless their
license allows it — the public upstream files already carry GPL-3.0-or-later.
