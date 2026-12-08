# Telegram Offline ASR (tinyasr) — build and run helpers
#
#   make setup    install a project-local Rust toolchain (if needed)
#   make models   fetch the default en-ru-uk model + VAD
#   make build    build the CLI, static library, shared library and C example
#   make test     generate speech and run the smoke tests
#   make serve    OpenAI-compatible HTTP server on :8000
#   make web      static server for the browser demo on :8080
#   make compose  Docker Compose: API on :8000
#   make compose-gpu  Docker Compose: NVIDIA GPU (faster-whisper) on :8000
#   make run      Compose, auto-pick GPU when nvidia-smi is available
#   make clean

SHELL := /bin/bash
ROOT  := $(CURDIR)

CARGO      := $(ROOT)/.cargo/bin/cargo
RUSTC      := $(ROOT)/.cargo/bin/rustc
export CARGO_HOME  := $(ROOT)/.cargo
export RUSTUP_HOME := $(ROOT)/.rustup
export PATH        := $(ROOT)/.cargo/bin:$(PATH)

MODEL ?= models/en-ru-uk.tzf
VAD   ?= models/silero_vad.onnx
PORT  ?= 8000
WEBPORT ?= 8080

.PHONY: all setup models build cli lib cexample test test-api test-all serve web compose compose-web compose-gpu compose-cli compose-down run checksums verify-models clean distclean

all: build

setup:
	@if [ ! -x "$(CARGO)" ]; then scripts/install-toolchain.sh; else echo "Rust: $$($(RUSTC) --version)"; fi

$(CARGO):
	@scripts/install-toolchain.sh

models: $(MODEL) $(VAD)

models-all:
	@scripts/fetch-all-models.sh

$(MODEL) $(VAD):
	@scripts/fetch-model.sh en-ru-uk

build: cli lib cexample

cli: $(CARGO)
	cd cli && $(CARGO) build --release
	@mkdir -p bin
	@cp cli/target/release/tinyasr-cli bin/
	@echo "bin/tinyasr-cli"

lib: $(CARGO)
	cd vendor/tinyasr && $(CARGO) build --release --features c-api
	@mkdir -p bin
	@cp vendor/tinyasr/target/release/libtinyasr.a bin/
	@if [ -f vendor/tinyasr/target/release/libtinyasr.dylib ]; then cp vendor/tinyasr/target/release/libtinyasr.dylib bin/; fi
	@if [ -f vendor/tinyasr/target/release/libtinyasr.so ]; then cp vendor/tinyasr/target/release/libtinyasr.so bin/; fi
	@echo "bin/libtinyasr.{a,dylib|so}"

cexample: lib
	@mkdir -p bin
	@if [ "$$(uname -s)" = Darwin ]; then \
	  clang -O2 -I vendor/tinyasr/include examples/transcribe.c vendor/tinyasr/target/release/libtinyasr.a \
	    -lpthread -lm -o bin/tinyasr-c; \
	else \
	  cc -O2 -I vendor/tinyasr/include examples/transcribe.c vendor/tinyasr/target/release/libtinyasr.a \
	    -lpthread -ldl -lm -o bin/tinyasr-c; \
	fi
	@echo "bin/tinyasr-c"

test: build models
	scripts/smoke-test.sh

test-api: build models
	python3 -m unittest -v tests/test_api.py tests/test_whisper_format.py

test-all: test test-api

serve: build models
	python3 server/app.py --host 127.0.0.1 --port $(PORT) --model $(MODEL) --vad $(VAD)

web:
	@echo "open http://127.0.0.1:$(WEBPORT)/web/  (Ctrl-C to stop)"
	python3 -m http.server $(WEBPORT) --bind 127.0.0.1

compose: models
	docker compose up --build

compose-web: models
	docker compose --profile web up --build

compose-gpu:
	docker compose --profile gpu up --build

run:
	@scripts/run.sh

compose-cli: models
	docker compose --profile tools run --rm cli \
	  -m /app/models/$(notdir $(MODEL)) -v /app/models/$(notdir $(VAD)) /audio/en.wav

compose-down:
	docker compose down

checksums:
	@scripts/checksums.sh

verify-models:
	@scripts/checksums.sh --check

clean:
	rm -rf cli/target vendor/tinyasr/target bin testdata
	rm -f models/*.tzf models/*.onnx models/*.bin

distclean: clean
	rm -rf .cargo .rustup .install
