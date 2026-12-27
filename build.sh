#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

mkdir -p build

optimize_wasm() {
  local wasm="$1"
  wasm-opt -O3 --enable-bulk-memory --enable-bulk-memory-opt "$wasm" -o "${wasm}.opt"
  mv "${wasm}.opt" "$wasm"
}

echo "==> Building Motoko benchmark with moc from PATH"
MOC="${MOC:-moc}"
echo "    using compiler: $(command -v "${MOC}") ($("${MOC}" --version))"
PKG_ARGS=""
if command -v vessel >/dev/null 2>&1; then
  PKG_ARGS=$(vessel sources 2>/dev/null | grep '^--package' | tail -n 1 || true)
fi
if [[ -z "${PKG_ARGS}" ]]; then
  # Fall back to the packages already installed in .vessel.
  PKG_ARGS="--package core .vessel/core/v2.7.2/src --package sha2 .vessel/sha2/0.4.0/src"
fi
# shellcheck disable=SC2086
"${MOC}" -wasi-system-api --release ${PKG_ARGS} -c motoko/Bench.mo -o build/motoko_bench.wasm
optimize_wasm build/motoko_bench.wasm
"${MOC}" -wasi-system-api --release ${PKG_ARGS} -c motoko/BenchSha2.mo -o build/motoko_sha2_bench.wasm
optimize_wasm build/motoko_sha2_bench.wasm

echo "==> Building Rust benchmark with cargo (wasm32-unknown-unknown)"
find_wasm_ld() {
  if command -v wasm-ld >/dev/null 2>&1; then
    command -v wasm-ld
    return 0
  fi
  local candidate
  for candidate in \
    /nix/store/*-lld-*/bin/wasm-ld \
    /nix/store/*-llvm-binutils-*/bin/wasm-ld \
    /nix/store/*-rustc-*/lib/rustlib/*/bin/rust-lld \
    /nix/store/*-rust-default-*/lib/rustlib/*/bin/rust-lld \
    /nix/store/*-rust-minimal-*/lib/rustlib/*/bin/rust-lld; do
    if [[ -x "${candidate}" && "${candidate}" != *"*" ]]; then
      echo "${candidate}"
      return 0
    fi
  done
  find /nix/store -maxdepth 4 -type f -name 'wasm-ld' 2>/dev/null | head -n 1
}

WASM_LD=$(find_wasm_ld || true)
if [[ -z "${WASM_LD}" ]]; then
  echo "error: could not find wasm-ld (needed to link the Rust wasm target)" >&2
  exit 1
fi
echo "    using linker: ${WASM_LD}"

(
  cd rust
  RUSTFLAGS="${RUSTFLAGS:-} -C linker=${WASM_LD}" \
    cargo build --release --target wasm32-unknown-unknown --offline
)
cp rust/target/wasm32-unknown-unknown/release/sha256_bench_rust.wasm build/rust_bench.wasm
optimize_wasm build/rust_bench.wasm

echo "==> Building fuel_runner host (Wasmtime instruction/fuel counter)"
cargo build --release --offline --manifest-path tools/fuel_runner/Cargo.toml
cp tools/fuel_runner/target/release/fuel_runner build/fuel_runner

echo "==> Built:"
ls -lh build/motoko_bench.wasm build/motoko_sha2_bench.wasm build/rust_bench.wasm build/fuel_runner
