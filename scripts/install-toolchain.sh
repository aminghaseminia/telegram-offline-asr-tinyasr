#!/usr/bin/env bash
# Install a project-local Rust toolchain into ./.cargo and ./.rustup.
# Nothing is written outside this directory and the shell is not modified.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export RUSTUP_HOME="$ROOT/.rustup"
export CARGO_HOME="$ROOT/.cargo"
export PATH="$CARGO_HOME/bin:$PATH"

if [ -x "$CARGO_HOME/bin/cargo" ] && "$CARGO_HOME/bin/cargo" --version >/dev/null 2>&1; then
  echo "Rust already installed: $("$CARGO_HOME/bin/rustc" --version)"
  exit 0
fi

mkdir -p "$ROOT/.install"
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64)  target=aarch64-apple-darwin ;;
  Darwin-x86_64) target=x86_64-apple-darwin ;;
  Linux-x86_64)  target=x86_64-unknown-linux-gnu ;;
  Linux-aarch64) target=aarch64-unknown-linux-gnu ;;
  *) echo "unsupported host: $(uname -s) $(uname -m)" >&2; exit 1 ;;
esac

url="https://static.rust-lang.org/rustup/dist/$target/rustup-init"
echo "Downloading rustup ($target)..."
curl -fL --retry 3 --progress-bar -o "$ROOT/.install/rustup-init" "$url"
chmod +x "$ROOT/.install/rustup-init"
"$ROOT/.install/rustup-init" -y --profile minimal --default-toolchain stable --no-modify-path
echo
echo "Installed: $("$CARGO_HOME/bin/rustc" --version)"
