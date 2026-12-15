#!/usr/bin/env bash
# Builds the plugin's tool for every platform it ships for into bin/<target>/ (cargo-zigbuild with zig as the
# cross linker; `rustup target add` each target once). Run right before a push that bumps the version.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
targets=(x86_64-unknown-linux-musl aarch64-unknown-linux-musl x86_64-apple-darwin aarch64-apple-darwin x86_64-pc-windows-gnu)
for t in "${targets[@]}"; do
  cargo zigbuild --quiet --release --manifest-path "$root/tools/Cargo.toml" --bin ai-dev-team-tool --target "$t"
  exe=ai-dev-team-tool
  case $t in *windows*) exe=ai-dev-team-tool.exe ;; esac
  mkdir -p "$root/bin/$t"
  cp "$root/tools/target/$t/release/$exe" "$root/bin/$t/$exe"
  echo "built bin/$t/$exe ($(wc -c < "$root/bin/$t/$exe") bytes)"
done
