# Telegram Android integration (reference)

This is the original host that the extracted engine comes from: **Telegram Android 13.4.4**,
package `org.telegram.messenger` (this fork uses `org.plusma.telegram`). It is useful if you want to
reuse the JNI layer, understand the model lifecycle, or pull models from a device you control.

## File map

| Path (in Telegram's repo) | Role |
|---|---|
| `TMessagesProj/jni/tinyasr_jni.c` | JNI bridge: load, langs, sessions, files, CPU pinning |
| `TMessagesProj/jni/tinylid_jni.c` | JNI bridge for spoken-language identification |
| `TMessagesProj/jni/CMakeLists.txt` | links `tgrust` (tlottie + tinyasr + tinylid + wallet + mtproto) |
| `TMessagesProj/jni/prebuild/include/tinyasr/tinyasr.h` | C API used by the bridge |
| `TMessagesProj/jni/prebuild/include/RUST_BUNDLE_COMMITS` | pinned Rust commits per ABI |
| `TMessagesProj/src/main/java/org/telegram/ui/Dictation/` | Java side (see below) |
| `TMessagesProj/src/main/java/org/telegram/ui/Components/TranscribeButton.java` | local voice-message transcription |
| `TMessagesProj/src/main/java/org/telegram/ui/Stories/recorder/StoryCaptions.java` | story captions |
| `TMessagesProj/src/main/java/org/telegram/ui/VoiceLive/` | live captions / calls |

Key Java classes:

- `DictationAsr` — model registry, load/update, native method declarations, sessions and file jobs.
- `DictationModels` — server list (`messages.getTranscriptionModels`), downloads, gzip unpack,
  Document-id bookkeeping, daily update checks.
- `DictationRecognizer` / `DictationTranscript` — streaming state and rendering.
- `SpeechSettingsActivity` — language/model management, download/delete, premium gate.
- `DictationLid` / `tinylid` — spoken language detection before choosing a model.
- `LiveCaptions` — call/voice-chat captions.

## Model storage

`DictationAsr.dir()` returns `ApplicationLoader.applicationContext.getFilesDir()/tinyasr`.
Files are stored **uncompressed**:

```text
/data/data/<package>/files/tinyasr/
  en-ru-uk.tzf        recognizer, TZF7, ~63 MB
  silero_vad.onnx     VAD, ~2.1 MB
  tinylid.bin         language ID, ~4.2 MB
```

`DictationModels` downloads each gzipped Document through `FileLoader` into the cache, unzips it into
the path above, and drops the cache copy. Model names come from the language set (`en-ru-uk.tzf`),
and downloads are remembered by Document id in `SharedPreferences` (`speech_doc_<name>`), with the
list cached as `speech_models` and a timestamp. Updates are checked at most once per day, prefer
Wi-Fi and auto-download; a model rejected by `tinyasr_load` is deleted and re-fetched later.

## Server protocol

```text
messages.getTranscriptionModels#081f6321 version:int = Vector<TranscriptionModel>;
transcriptionModel#00c16f15 document:Document languages:Vector<string> version:int;
```

- `version` is `tinyasr_version()` (7 in 13.4.4). The server returns no model newer than the engine.
- The list is per app, not per account: Telegram asks with a production account
  (`UserConfig.getProductionAccount()`) and caches the answer.
- `languages` entries that are not `tinylid`/`silero-vad` identify recognizer models; empty list or a
  failed request disables on-device speech features (`DictationModels.hasModels()`).
- Availability is also gated by the `speech_to_text` app config and premium status
  (`DictationAsr.isAllowed`); the settings screen shows upgrade UI for free accounts.

The model Documents are account-bound Telegram files, not a public CDN. Do not assume they can be
fetched without an authorized client.

## JNI surface (from `tinyasr_jni.c`)

```text
Java_org_telegram_ui_Dictation_DictationAsr_nativePinFast
Java_..._nativeLoad(JNIEnv*, jclass, jstring asrPath, jstring vadPath) -> jlong
Java_..._nativeFree(jlong)
Java_..._nativeVersion() -> jint
Java_..._nativeLangs(jlong) -> jobjectArray
Java_..._nativeSessionNew(jlong, jstring langs, jstring startLang, jint beam, jboolean lowCpu)
Java_..._nativeSessionPush(jlong, jbyteArray pcm, jint offset, jint length)
Java_..._nativeSessionFinish(jlong)
Java_..._nativeSessionFree(jlong)
Java_..._nativeFile(jlong, jstring path, jstring langs, jint beam)   // transcribe an Opus/OGG file
```

The bridge reads files into memory (copy semantics of `tinyasr_load`), calls
`tinyasr_set_threads` with the fast-core count, and pins the calling thread with
`sched_setaffinity` before any session/file work. `nativeSessionPush` converts interleaved PCM16
little-endian to float in `[-1, 1]`; `nativeFile` decodes OGG/Opus with `opusfile` first.

## Pulling a model from your own device

The app stores models in internal storage. That is readable only if the build is **debuggable** or
the device is rooted.

Debug build (e.g. this fork's `afatDebug` with `org.plusma.telegram`):

```bash
adb shell run-as org.plusma.telegram ls files/tinyasr
adb exec-out run-as org.plusma.telegram cat files/tinyasr/en-ru-uk.tzf > en-ru-uk.tzf
adb exec-out run-as org.plusma.telegram cat files/tinyasr/silero_vad.onnx > silero_vad.onnx
adb exec-out run-as org.plusma.telegram cat files/tinyasr/tinylid.bin > tinylid.bin
```

Rooted device / emulator:

```bash
adb root
adb pull /data/data/org.telegram.messenger/files/tinyasr ./tinyasr
# or: adb shell su -c 'cat /data/data/.../files/tinyasr/en-ru-uk.tzf' > en-ru-uk.tzf
```

Release builds without root: internal storage is not accessible; there is no supported `adb pull`.
Use the engine with the public upstream models instead (`scripts/fetch-model.sh`), as this project
does.

If you do extract a Telegram-served `.tzf`, verify it loads with the same engine version:

```bash
./bin/tinyasr-cli -m /path/to/model.tzf -v models/silero_vad.onnx --list-langs
```

A file from a newer TZF version than the engine is rejected by `tinyasr_load` with a reason — it
will not crash, but it will not decode either.

## Reusing the JNI layer

1. Build the Rust crate for each Android ABI:

   ```bash
   rustup target add aarch64-linux-android armv7-linux-androideabi i686-linux-android x86_64-linux-android
   cargo build --release --features c-api --target aarch64-linux-android
   ```

2. Link `libtinyasr.a` into your native library and add `tinyasr_jni.c` plus the header to your
   CMake/ndk-build sources.
3. Declare the native methods in a Java class and keep model buffers alive only for the load call
   (the loader copies them).
4. On phones, pin to the fast cluster (`/sys/devices/system/cpu/cpu*/cpu_capacity`) and pass that
   count to `tinyasr_set_threads`; do not spread work across little cores.

For the full Android model lifecycle and premium gating, read `DictationAsr.java` and
`DictationModels.java` in the Telegram tree. They are GPL-3.0-or-later like the rest of the app.
