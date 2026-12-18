# Vendored libraries

Third-party files the workbench loads, kept here so it works without network
access (the WebSerial build included). They are copied unchanged from the
packages below; each folder holds the package's license.

| Folder / file | Package | Version | Source | License |
|---------------|---------|---------|--------|---------|
| `ace/` | ace-builds (`src-min-noconflict`) | 1.32.6 | npm | BSD-3-Clause |
| `xterm/xterm.js`, `xterm/xterm.css` | xterm | 5.3.0 | npm | MIT |
| `xterm/xterm-addon-fit.js` | xterm-addon-fit | 0.8.0 | npm | MIT |
| `highlight/` | highlight.js (cdn-release) | 11.9.0 | GitHub | BSD-3-Clause |
| `codicons/` | @vscode/codicons (`dist/`) | 0.0.32 | npm | CC-BY-4.0 (icons), MIT (code) |
| `icu/` | icu_lib, built by `Tools/icu_wasm/build.sh` | 0.11.1 | crates.io | MIT |
| `i18next.min.js` | i18next | | npm | MIT |
| `beautify.min.js` | js-beautify | | npm | MIT |

`ace/` holds the modes that `_getAceMode()` in `features/transfer.js` can pick
(Ace has no `cmake` mode), the two themes, and the syntax-check workers of
those modes. Ace loads them from the folder of `ace.js` when a file needs them.

To update a library, download the same files of the new version from
`https://cdn.jsdelivr.net/npm/<package>@<version>/<path>` and change the
version here.
