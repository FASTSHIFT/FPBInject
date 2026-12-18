#!/usr/bin/env bash
#
# build.sh - Build the LVGL-to-PNG WebAssembly module of the WebSerial build.
#
# Output (committed, so the site builds without Rust):
#   Tools/WebServer/static/js/lib/icu/fpb_icu_wasm.js
#   Tools/WebServer/static/js/lib/icu/fpb_icu_wasm_bg.wasm
#
# Needs: rustup target add wasm32-unknown-unknown
#        cargo install wasm-bindgen-cli --version 0.2.130
# Uses wasm-opt (binaryen) when it is installed.

set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/../WebServer/static/js/lib/icu"
WASM="$HERE/target/wasm32-unknown-unknown/release/fpb_icu_wasm.wasm"

cd "$HERE"
cargo build --release --target wasm32-unknown-unknown "${CARGO_JOBS:+-j$CARGO_JOBS}"
mkdir -p "$OUT"
wasm-bindgen --target no-modules --no-typescript \
    --remove-name-section --remove-producers-section \
    --out-dir "$OUT" "$WASM"

if command -v wasm-opt >/dev/null 2>&1; then
    wasm-opt -Os --enable-bulk-memory --enable-nontrapping-float-to-int \
        "$OUT/fpb_icu_wasm_bg.wasm" -o "$OUT/fpb_icu_wasm_bg.wasm"
fi

ls -l "$OUT"
