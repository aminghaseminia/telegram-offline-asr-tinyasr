# Build stage: compile the CLI and the C-API shared library.
FROM rust:1-slim-bookworm AS build
WORKDIR /src

COPY vendor/tinyasr vendor/tinyasr
COPY cli cli

RUN cd cli && cargo build --release
RUN cd vendor/tinyasr && cargo build --release --features c-api

# Runtime: Python stdlib server + ffmpeg for non-WAV uploads.
FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY --from=build /src/cli/target/release/tinyasr-cli bin/tinyasr-cli
COPY --from=build /src/vendor/tinyasr/target/release/libtinyasr.so bin/libtinyasr.so
COPY server server
COPY examples examples
COPY docs docs
COPY README.md LICENSE ./

# Models are not baked in: mount them at /app/models.
VOLUME ["/app/models"]
EXPOSE 8000
ENTRYPOINT ["python3", "server/app.py", "--host", "0.0.0.0", "--port", "8000"]
