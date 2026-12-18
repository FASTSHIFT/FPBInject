# fpb_icu_wasm

LVGL image to PNG for the WebSerial build of the workbench: `icu_lib`
compiled to WebAssembly, with one exported function, `lvgl_to_png(bytes)`.
The server does the same conversion with the `icu` command line tool.

`build.sh` writes the output to `Tools/WebServer/static/js/lib/icu/`, where it
is committed, so CI and the site build do not need Rust.

## Rebuild

```bash
rustup target add wasm32-unknown-unknown
cargo install wasm-bindgen-cli --version 0.2.130
./build.sh            # CARGO_JOBS=2 ./build.sh on a busy machine
```

Then update the table below.

## Committed build

| | |
|---|---|
| icu_lib | 0.11.1 (crates.io, pinned in `Cargo.toml`, locked in `Cargo.lock`) |
| rustc | 1.100.1 (stable, aarch64-apple-darwin) |
| wasm-bindgen | 0.2.130 |
| wasm-opt | not used |
| `fpb_icu_wasm_bg.wasm` sha256 | `9821585e99fa50c423f671fe07a7f1465a49cde8c6faffc8ab8c2098e8d811a8` |
| `fpb_icu_wasm.js` sha256 | `b02e194362c9731e79a092e70128cfadcd963a1f0a7788bd0090e1fc2b49c897` |
