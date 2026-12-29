# FPBInject CLI Tool

A lightweight command-line interface for ARM binary patching designed for AI agent integration.

## Overview

`fpbinject` is a pure CLI tool installed with the `fpbinject` Python package (entry point `fpbinject.cli.fpb_cli:main`, source in `Tools/WebServer/cli/`). All commands output JSON for easy parsing by AI assistants or scripts.

Key design principles:
- **Offline ELF analysis** (analyze/disasm/search/compile) works without any device or server.
- **Device commands** go through the WebServer proxy. `--port` is optional when the server already has a device connected.
- **Remote control** lets you operate a device attached to another machine over the network.

## Requirements

- Python 3.9+
- ARM GCC toolchain (`arm-none-eabi-gcc`) — for offline compilation
- Optional: [Ghidra](https://ghidra-sre.org/) — for decompilation

## Installation

```bash
pip install fpbinject          # or: pip install --pre fpbinject
```

This installs two commands: `fpbinject` (this CLI) and `fpbinject-server` (the WebServer). Python dependencies such as `pyserial` come with the package. From a source checkout, run `pip install .` in the repository root.

## Global Options

```
fpbinject [OPTIONS] <command> [args...]

General:
  -v, --verbose              Enable verbose output
  --quiet                    Suppress stderr transfer notices/progress
                             (stdout JSON only)
  --version                  Show version
  --elf <path>               Path to ELF file
  --compile-commands <path>  Path to compile_commands.json

Connection (only needed to open a port when no device is connected yet):
  --port, -p <device>        Serial port (optional in proxy mode, see below)
  --baudrate, -b <rate>      Serial baudrate (default: 115200)
  --auto-connect             Connect to the port on startup
  --data-bits <5|6|7|8>      Data bits (default: 8)
  --parity <none|even|odd|mark|space>   (default: none)
  --stop-bits <1|1.5|2>      Stop bits (default: 1)
  --flow-control <none|rtscts|dsrdtr|xonxoff>   (default: none)
  --dtr-on-connect           Initial DTR state on connect
  --rts-on-connect           Initial RTS state on connect

Transfer tuning (run `doctor` to get suggested values):
  --upload-chunk-size <bytes>     PC -> device block size (16-512, default: 64)
  --download-chunk-size <bytes>   Device -> PC block size (128-8192, default: 512)
  --serial-tx-fragment-size <bytes>   TX fragment size (0=disabled, 0-256,
                                      default: 0; alias --tx-chunk-size)
  --serial-tx-fragment-delay <seconds>   Delay between TX fragments (0.001-0.1,
                                        default: 0.002; alias --tx-chunk-delay)
  --transfer-max-retries <num>   Retries for file transfer and exec when a
                                 request is damaged or lost (0-20, default: 10;
                                 alias --max-retries)

Server selection:
  --direct                   Force direct serial (skip proxy detection)
  -s, --server <handle>      Pick a server by discovery handle, hostname,
                             or full URL. Examples:
                                 -s bench:5501
                                 -s bench             (when unique on LAN)
                                 -s http://1.2.3.4:5500
                             If omitted: FPB_SERVER env, then mDNS
                             auto-discovery, then http://127.0.0.1:5500.
  --no-discovery             Disable mDNS auto-discovery
  --token <token>            Auth token (or set FPB_TOKEN env). Required
                             when the server returns 401/403.
```

`--server-url` and `FPB_SERVER_URL` still work for backwards compatibility but are deprecated; use `-s` / `FPB_SERVER` instead.

### About `--port`

The serial port belongs to the **WebServer**, not the CLI. When a server is already running and has a device connected, `--port` is not needed — the CLI attaches to the server's existing connection. This applies to **both local and remote** servers: as long as `/api/status` reports `connected=true`, you can run device commands without `--port`.

`--port` is only required when:
- No server is running locally (triggers auto-launch + direct fallback).
- The local or remote server is reachable but has no device connected yet (tells it which port to open).

Without `--port` the CLI never opens a serial port directly — it either attaches to a server that already owns one, or stays offline (ELF analysis / compile commands always work). In remote mode the CLI still attaches to a reachable server even before a device is connected; device commands will fail until you connect a device, but offline ELF/compile commands remain available.

## Operating Modes

The CLI runs in exactly one of four mutually-exclusive modes. The mode is decided once, before any command is dispatched, by the connection resolver. You don't pick a mode by name — you pick it by the inputs the resolver reads.

| Mode | When | Auth |
|------|------|------|
| **Offline** | The subcommand is ELF-only (`analyze`, `disasm`, `decompile`, `signature`, `search`, `get-symbols`, `compile`) or admin-only (`discover`, `server-stop`, `disconnect`) | Never |
| **Local Proxy** | Server is on this host (loopback or a local interface IP) | None for localhost; LAN-bound server admins should still set a token |
| **Remote Proxy** | Server is on another host | `--token` / `FPB_TOKEN` required when the server returns 401/403 |
| **Direct Serial** | `--direct` is set explicitly | None; bypasses the WebServer entirely |

### How the mode is chosen

The resolver runs through this list and stops at the first match:

1. **Offline / admin subcommand** → Offline.
2. **`--direct`** → Direct Serial. Requires `--port`. Rejected with `-s` / `--server-url`.
3. **`-s / --server <handle>`** → resolve the handle, then Local or Remote Proxy.
4. **`FPB_SERVER`** env var → same handle resolution as `-s`.
5. *(deprecated)* `--server-url <URL>` → URL only.
6. *(deprecated)* `FPB_SERVER_URL` env → URL only.
7. **A single CLI-launched server** found via PID file → Local Proxy on `127.0.0.1:<port>`.
8. **`http://127.0.0.1:5500/api/status` reachable** → Local Proxy on the default port.
9. **`--no-discovery`** → Local Proxy on `http://127.0.0.1:5500` (no probe of LAN).
10. **mDNS browse for ~3 s** on `_fpbinject._tcp.local.`:
    - 0 results → Local Proxy on `http://127.0.0.1:5500` (fallback).
    - 1 result → Local or Remote Proxy (already loopback-normalized when same-host).
    - 2+ results → list candidates on stderr, exit `2`. Re-run with `-s host:port`.

`--port` only ever names the **device serial port**, never the server port. To talk to a server on a non-default TCP port, use `-s 127.0.0.1:5501`.

### Handle forms accepted by `-s` / `FPB_SERVER`

| Form | Example | Behaviour |
|------|---------|-----------|
| URL | `http://1.2.3.4:5500` | Used verbatim. |
| `host:port` | `bench:5501` | Looked up via mDNS; must match exactly one server. |
| `host` | `bench` | Looked up via mDNS; must match exactly one server (else exit `2` with hints). |

### Exit codes

| Code | Meaning |
|------|---------|
| `0`  | Success |
| `1`  | Runtime failure (connect / auth / IO / invalid flag combination / unresolvable handle), or any command whose JSON result has `"success": false` |
| `2`  | Multiple servers matched a handle or were discovered with no `-s` — disambiguate |

### Invalid flag combinations

| Combo | Reason | Behaviour |
|-------|--------|-----------|
| `--direct -s …` (or `--direct --server-url …`) | Direct mode bypasses the WebServer | Rejected with one-line error, exit `1` |
| `--direct` without `--port` for a device command | Direct mode opens a serial port — there is nothing to do without one | Rejected with one-line error, exit `1` |

## Remote Control

```bash
# On the machine with the device (B): start WebServer
fpbinject-server --host 0.0.0.0 --http-port 5500
#   🔑 Token: dd88d5df

# On the controlling machine (A) — pick the server by hostname or handle:
export FPB_TOKEN=dd88d5df
export FPB_SERVER=B-host:5500           # use this server for the whole shell
fpbinject info
fpbinject mem-read 0x20000000 64
fpbinject serial-send "ps"

# Or per-command:
fpbinject -s B-host:5500 info

# If the remote server has no device connected yet:
fpbinject -s B-host:5500 --port /dev/ttyACM0 connect

# URL still works when DNS-style names aren't available:
fpbinject -s http://192.168.1.20:5500 info
```

Notes:

- `--token` is required when the remote server returns 401/403. Use `FPB_TOKEN` env to keep it out of shell history.
- `--elf` / `--compile-commands` paths in inject commands refer to **server-side** paths.
- ELF analysis commands (analyze/disasm/search) always operate on the **local** ELF file.

## Auto-Discovery (mDNS)

The discovery step browses `_fpbinject._tcp.local.`. Three behaviours worth knowing:

- **Same-host normalization.** A server advertising both `127.0.0.1` and a LAN IP (e.g. on a multi-homed machine) is always classified as Local Proxy and the URL is rewritten to `127.0.0.1:<port>`. You will never be prompted for a token to talk to a server you started yourself.
- **Handle resolution.** `-s bench:5501` and `-s bench` both browse mDNS to find the matching server, so you don't have to copy URLs by hand. `-s` of a URL skips discovery.
- **Token never travels over mDNS.** TXT records carry `txtvers`, `version`, `auth` (advertised intent), `device`, `path`, `id` (stable per-installation UUID). Tokens come from `--token`, `FPB_TOKEN`, or the server's startup banner.

### `discover` — list visible servers

```bash
fpbinject discover [--timeout 3.0] [--json]
```

Default output is a human-friendly table:

```text
HANDLE        URL                       AUTH   DEVICE  VERSION
bench:5500     http://127.0.0.1:5500    token  none    1.6.6
bench:5501     http://127.0.0.1:5501    none   none    1.6.6
bench:5500    http://192.168.1.20:5500 token  sensor  1.6.6
```

`--json` returns a machine-readable list (used to be the default).

For the full protocol contract see [Tools/WebServer/docs/mdns_discovery_protocol.md](../Tools/WebServer/docs/mdns_discovery_protocol.md).

## Commands

### Offline Commands (No Device Required)

#### `analyze` - Analyze a function

```bash
fpbinject analyze <elf_path> <func_name>
```

Returns address, signature, and assembly line count.

#### `disasm` - Get disassembly

```bash
fpbinject disasm <elf_path> <func_name>
```

#### `decompile` - Decompile to pseudo-C

```bash
fpbinject decompile <elf_path> <func_name>
```

Requires Ghidra. Set `ghidra_path` in config or ensure `analyzeHeadless` is in PATH.

#### `signature` - Get function signature

```bash
fpbinject signature <elf_path> <func_name>
```

#### `search` - Search for functions

```bash
fpbinject search <elf_path> <pattern>
```

Returns up to 20 matching symbols with addresses.

#### `get-symbols` - Get all symbols from ELF

```bash
fpbinject get-symbols <elf_path> [--filter <pattern>] [--limit <num>]
```

More comprehensive than `search` — returns all symbol types via `nm`.

#### `compile` - Compile patch (offline validation)

```bash
fpbinject compile <source_file> --elf <elf> --compile-commands <path> [--addr <base>]
```

Verifies the patch compiles correctly without needing a device.

### Connection Commands

#### `connect` - Connect to device

```bash
fpbinject --port /dev/ttyACM0 connect
```

#### `disconnect` - Disconnect from device

```bash
fpbinject disconnect
```

#### `server-stop` - Stop CLI-launched WebServer

```bash
fpbinject server-stop [--server-port <port>]
```

### Device Commands (Requires Device)

#### `info` - Get device FPB info

```bash
fpbinject info
```

Returns FPB version, slot count, active patches, and build time.

#### `inject` - Inject patch to device

```bash
fpbinject inject <target_func> <source_file> [options]

Options:
  --mode <mode>   Patch mode: trampoline|debugmon|direct (default: trampoline)
  --comp <num>    FPB slot number (-1 for auto, default: -1)
  --addr <addr>   Address of the function to replace (same as <target_func>@<addr>)
  --verify        Verify patch after injection
```

**Example:**
```bash
fpbinject --elf firmware.elf --compile-commands build/compile_commands.json \
    inject digitalWrite patch.c
```

**Functions that share a name.** Static functions of the same name in different files, and C++ overloads, give several ELF symbols with one name. `inject` does not pick one: it fails with `"error"` and a `"candidates"` list (`addr`, `type`, `name`, and `location` as `file:line` when the ELF has debug info). Repeat the command with the address of the one you mean:

```bash
fpbinject inject blink_cb patch.c --addr 0x08005230     # or: inject blink_cb@0x08005230 patch.c
```

The address must be one of the candidates (the Thumb bit is ignored). For a name with a single function, `name@addr` is accepted only when the address is that function's.

#### `unpatch` - Remove patch
```bash
fpbinject unpatch --comp <slot>
fpbinject unpatch --all
```

#### `test-serial` - Test serial throughput

```bash
fpbinject test-serial [--start-size 16] [--max-size 4096] [--timeout 2.0] \
    [--trials 8] [--min-success-rate 1.0]
```

3-phase probing to find the largest block size the link carries reliably. Each size is sampled `--trials` times and accepted only if the success fraction reaches `--min-success-rate`.

#### `doctor` - Diagnose serial reliability

```bash
fpbinject doctor [--start-size 16] [--max-size 512] [--timeout 2.0] [--trials 8]
```

Probes the link and prints copy-paste tuning flags (`--upload-chunk-size`, `--serial-tx-fragment-size`, ...). Run it when transfers fail with CRC errors or timeouts.

### Serial I/O Commands

#### `serial-send` - Send data to device

```bash
fpbinject serial-send <data> [--no-read] [--timeout 1.0]
```

> WARNING: Avoid sending `fl` commands directly — use `inject`/`unpatch`/`info` instead.

#### `serial-read` - Read serial output

```bash
fpbinject serial-read [--timeout 1.0] [--lines 50] [--since <cursor>] \
    [--max-bytes 4096] [--tail <n>] [--drop] [--grep <regex>]
```

- `--since` enables incremental reads: pass the `next` value from the previous response to get only new data.
- `--max-bytes` caps the returned data (default 4096).
- `--tail <n>` returns only the newest `n` bytes and ignores `--since`.
- `--drop` skips the buffered backlog and only advances the cursor.
- `--grep <regex>` filters on the server (`re.search`); only matching entries count against `--tail` / `--max-bytes`. An invalid regex returns `success: false` with `invalid_grep: true`.

### Memory Access Commands

#### `mem-read` - Read device memory

```bash
fpbinject mem-read <addr> <length> [--fmt hex|raw|u32]
```

#### `mem-write` - Write to device memory

```bash
fpbinject mem-write <addr> <hex_data>
```

#### `mem-dump` - Dump memory to file

```bash
fpbinject mem-dump <addr> <length> <output_file>
```

### Command Execution

#### `exec` - Run a shell command on the device

```bash
fpbinject exec "<command line>" [--timeout 10]
```

The command line is sent Base64-encoded with a CRC, so quotes, spaces and shell metacharacters reach the device unchanged. A request that is damaged or lost is resent (the retry budget is the same `--transfer-max-retries` used by file transfer); once the device has started the command it is never sent again, so non-idempotent commands (`rm`, `reboot`, ...) do not run twice.

```json
{
  "success": true,
  "ret": 0,
  "output": "total 0\n",
  "replayed": false,
  "started": true,
  "output_truncated": false,
  "elapsed_ms": 123.4,
  "error_code": "",
  "error": ""
}
```

- `success` means the command ran and its result was verified; the command's own exit status is `ret`. When `success` is `false`, `error_code` says why (`unknown_state`, `device_suspect`, `request_failed`, `not_supported`, `spawn_failed`, `device_error`, `busy`).
- The process exit code is `0` when `success` is `true`, otherwise `1`.
- `--timeout` is optional: it is how many seconds to wait for the command to finish (default 10, and the value is only sent to the device when you pass it). The device does **not** stop a running command, so avoid commands that block (reading stdin, long-running apps). If the wait expires the result is `unknown_state` and further `exec` calls are refused (`device_suspect`) until the device answers a ping again.
- The host does not check the command length (same as the `--path` commands); the limit is the device line buffer (1024 characters on the NuttX port). Upload a script with `file-upload` and run it instead of passing long commands.
- The device firmware needs exec support (NuttX: `CONFIG_FPBINJECT_EXEC_INHERIT_PRIORITY=y`, the default, starts commands at the priority of the fl task; with it off, `CONFIG_SYSTEM_SYSTEM=y` is needed and `system()` runs them at `CONFIG_SYSTEM_SYSTEM_PRIORITY`); `info` reports `Exec: enabled|disabled`, and so does the device-info popup of the web UI. There is no separate switch on the WebServer: whoever can reach it can already type into the device shell with `serial-send`, so `exec` adds reliability (CRC, no double execution, exit status), not new access.

### Virtual Serial Passthrough

Expose the server's serial port as a PTY so other tools (`cat`, `minicom`, `tail`) can read the log while the server owns the device.

```bash
fpbinject vserial-start [--symlink <path>]
fpbinject vserial-status
fpbinject vserial-stop
```

Without `--symlink` the server config decides the path (`auto` derives it from the port name, e.g. `/dev/ttyACM0` -> `/tmp/fpb-ttyACM0`). These commands need a running server.

### File Transfer Commands

#### `file-list` - List device directory

```bash
fpbinject file-list [path]
```

#### `file-stat` - Get file info

```bash
fpbinject file-stat <path>
```

#### `file-download` - Download file from device

```bash
fpbinject file-download <remote_path> <local_path>
```

#### `file-upload` - Upload file to device

```bash
fpbinject file-upload <local_path> <remote_path>
```

#### `file-remove` - Remove file on device

```bash
fpbinject file-remove <path>
```

#### `file-mkdir` - Create directory on device

```bash
fpbinject file-mkdir <path>
```

#### `file-rename` - Rename file/directory on device

```bash
fpbinject file-rename <old_path> <new_path>
```

## Typical Workflow

```bash
# Step 1: Search for target functions (offline)
fpbinject search firmware.elf "write"

# Step 2: Analyze the target function
fpbinject analyze firmware.elf digitalWrite

# Step 3: Compile and validate patch offline
fpbinject compile patch.c --elf firmware.elf --compile-commands build/compile_commands.json

# Step 4: Inject to device
fpbinject --port /dev/ttyACM0 --elf firmware.elf \
    --compile-commands build/compile_commands.json \
    inject digitalWrite patch.c

# Step 5: Verify or rollback
fpbinject info
fpbinject unpatch --comp 0
```

## Writing Patch Code

Create a source file with `/* FPB_INJECT */` marker:

```c
// patch_digitalWrite.c
#include <stdint.h>
#include <stdio.h>

/* FPB_INJECT */
void digitalWrite(uint8_t pin, uint8_t val) {
    printf("Patched: pin=%d val=%d\r\n", (int)pin, (int)val);
}
```

The function name must match the target function you want to replace in the firmware.

> **Note**: Calling the original function from injected code is NOT supported due to FPB hardware limitations.

### Patch Modes

| Mode | Description | FPB Version |
|------|-------------|-------------|
| `trampoline` | Code trampoline (default) | v1 only |
| `debugmon` | DebugMonitor exception | v1 and v2 |
| `direct` | Direct code replacement | v1 only |

FPB v2 devices auto-switch to `debugmon` mode regardless of the requested mode.

On ARMv8-M parts with TrustZone, `debugmon` needs the Non-secure side to own the DebugMonitor. If `inject` fails with `DebugMonitor init failed`, unlock it with the plugin:

```bash
fpbinject plugin run nuttx-debugmon-unlock --yes
```

The result also carries a `hint` pointing to this command. Background:
[DebugMonitor unavailable on TrustZone targets](Architecture.md#debugmonitor-unavailable-on-trustzone-targets).

### Workflow Plugins

Multi-step device procedures are packaged as plugins. Discover and run them:

```bash
fpbinject plugin list                       # available plugins (JSON)
fpbinject plugin describe <name>            # parameter schema (JSON)
fpbinject plugin run <name> --key value ... # run; single JSON result on stdout
```

| Plugin | Purpose |
|--------|---------|
| `nuttx-debugmon-unlock` | Unlock DebugMonitor after a reset (idempotent, self-recovering). |
| `nuttx-breakpoint` | Software breakpoint: `--action set/wait/status/resume/remove/list`. |
| `func-profiler` | Per-function cycle + I/D-cache miss profiling (`--report mem/once/each`). |
| `dwt-sampler` | Windowed DWT profiling-counter sampling + cycle window. |
| `mpu-guard` | Temporary MPU guard on a free region (`--action inventory/install/status/remove/list`). |

High-risk plugins (`inject` / `raw-serial`) require `--yes`. The result envelope is
`{plugin, success, elapsed_ms, steps, result, error_code, error}`; progress is
JSON-lines on stderr. `error_code` is a stable enum for programmatic branching.
See the [plugin design](../Tools/WebServer/docs/plugin-system-design.md).

## Output Format

All commands return JSON to stdout:

```json
{"success": true, ...}
{"success": false, "error": "Error message"}
```

Verbose logging goes to stderr (`-v` flag).

## Tips for AI Agents

1. Check the `success` field before processing results.
2. Use `jq` for filtering: `fpbinject search firmware.elf gpio | jq '.symbols[].name'`
3. **`--port` is optional** when a WebServer is already running with a connected device.
4. FPB slot count varies by device (typically 6 for v1, 8 for v2).
5. Patch functions MUST include `/* FPB_INJECT */` marker comment.
6. For remote devices, set the `FPB_TOKEN` env var and use `-s <handle|URL>`.
7. Paths in `inject` via proxy refer to the **server's** filesystem.
8. **Prefer plugins for multi-step workflows.** Run `fpbinject plugin list` and
   `plugin describe <name>` to discover capabilities and their exact parameters.
9. `inject` reporting `DebugMonitor init failed` → run
   `fpbinject plugin run nuttx-debugmon-unlock --yes`, then retry the inject.
10. Plugin results are a single JSON object; branch on `success` / `error_code`
    (e.g. `ambiguous_symbol` → retry with `name@0xADDR` from `candidates`).

## Related Documentation

- [Architecture](Architecture.md) - Technical implementation details
- [WebServer Guide](../Tools/WebServer/docs/) - Web-based injection interface
