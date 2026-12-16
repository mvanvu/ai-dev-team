#!/usr/bin/env bash
# Builds the plugin's tool for every platform it ships for into bin/<target>/ (cargo-zigbuild with zig as the
# cross linker; `rustup target add` each target once). Run right before a push that bumps the version.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
if [ -n "$(git -C "$root" status --porcelain --untracked-files=all -- tools/src)" ]; then
  echo "build-tools: commit or remove the uncommitted files under tools/src first (bin/SOURCE_HASH hashes tracked files only)" >&2
  exit 1
fi
targets=(x86_64-unknown-linux-musl aarch64-unknown-linux-musl x86_64-apple-darwin aarch64-apple-darwin x86_64-pc-windows-gnu)
for t in "${targets[@]}"; do
  cargo zigbuild --quiet --release --manifest-path "$root/tools/Cargo.toml" --bin ai-dev-team-tool --target "$t"
  exe=ai-dev-team-tool
  case $t in *windows*) exe=ai-dev-team-tool.exe ;; esac
  mkdir -p "$root/bin/$t"
  # A running copy makes an in-place overwrite fail ("Text file busy") or, on macOS, kill the process.
  cp "$root/tools/target/$t/release/$exe" "$root/bin/$t/$exe.tmp"
  mv -f "$root/bin/$t/$exe.tmp" "$root/bin/$t/$exe"
  echo "built bin/$t/$exe ($(wc -c < "$root/bin/$t/$exe") bytes)"
done
# check-plugin compares this with the hash of tools/ now, so bin/ never ships behind its source
cargo run --quiet --manifest-path "$root/tools/Cargo.toml" --bin ai-dev-team-tool -- source-hash > "$root/bin/SOURCE_HASH"
echo "bin/SOURCE_HASH $(cat "$root/bin/SOURCE_HASH")"
