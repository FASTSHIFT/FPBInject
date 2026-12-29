# FPBInject Architecture

Technical documentation for the FPB-based code injection system.

## Overview

FPBInject enables runtime function hooking on ARM Cortex-M microcontrollers using the Flash Patch and Breakpoint (FPB) hardware unit. It redirects function calls to custom code in RAM without modifying Flash memory.

The system consists of four major components: **Lower Machine** (embedded firmware), **Upper Machine** (WebServer), **Compiler** (cross-compilation toolchain), and **GDB** (symbol resolution engine). They work together to achieve a complete injection workflow.

## System Architecture

### High-Level Overview

```mermaid
graph LR
    Browser["🌐 Browser<br/>Web UI / Terminal / Editor"]

    subgraph Upper["Upper Machine (Python · Flask)"]
        FPI["FPBInject<br/>Orchestrator"]
    end

    subgraph Tools["Host Tools"]
        CC["Compiler<br/>arm-none-eabi-gcc"]
        GDB["GDB<br/>DWARF Engine"]
    end

    subgraph Lower["Lower Machine (ARM Cortex-M)"]
        FW_CORE["Firmware<br/>fl_exec_cmd"]
        FPB_HW["FPB Hardware"]
    end

    Browser -->|"HTTP REST + SSE"| FPI
    FPI -->|"Invoke"| CC
    FPI -->|"GDB/MI"| GDB
    FPI ==>|"UART · Text Protocol<br/>Base64 + CRC-16"| FW_CORE
    GDB -.->|"RSP m/M → Serial"| FW_CORE
    FW_CORE --> FPB_HW
```

### Upper Machine (WebServer)

```mermaid
graph TB
    subgraph Routes["Flask Blueprints (REST API)"]
        R_CONN["connection.py<br/>/connect /status"]
        R_FPB["fpb.py<br/>/fpb/inject /unpatch"]
        R_PATCH["patch.py<br/>/patch/source"]
        R_SYM["symbols.py"]
        R_TRANS["transfer.py"]
        R_WATCH["watch.py · watch_expr.py"]
        R_LOGS["logs.py<br/>/serial /logs"]
    end

    subgraph Core["Core Modules"]
        FPI["FPBInject<br/>fpb_inject.py"]
        PROTO["FPBProtocol<br/>serial_protocol.py"]
        COMP["compile_inject<br/>compiler.py"]
        PGEN["PatchGenerator<br/>patch_generator.py"]
        ELF["elf_utils.py"]
        FT["FileTransfer<br/>file_transfer.py"]
    end

    subgraph GDBStack["GDB Stack"]
        GM["GDBManager"]
        GS["GDBSession"]
        GB["GDBRSPBridge"]
    end

    subgraph Services["Services"]
        DW["DeviceWorker<br/>Serial I/O Thread"]
        FW["FileWatcher<br/>Auto Inject"]
        STATE["AppState<br/>DeviceState"]
    end

    R_FPB --> FPI
    R_PATCH --> PGEN
    R_SYM --> GS
    R_TRANS --> FT
    R_CONN -->|"start on connect"| GM

    FPI --> PROTO
    FPI --> COMP
    FPI --> GS
    FPI --> PGEN
    GM --> GS
    GM --> GB
    GB -->|"RSP m/M"| PROTO

    FPI --> DW
    PROTO --> DW
    FW -->|"File Change"| FPI
    DW --> STATE
```

### Compiler Pipeline

```mermaid
graph LR
    CCJSON["compile_commands.json"] --> FLAGS["Extract Flags<br/>-I -D -mcpu ..."]
    FLAGS --> GCC["gcc -c<br/>→ patch.o"]
    GCC --> LD["ld -Tscript.ld<br/>--just-symbols=firmware.elf<br/>→ patch.elf"]
    LD --> OBJCOPY["objcopy -O binary<br/>→ patch.bin"]
    LD --> NM["nm<br/>→ symbols"]
    OBJCOPY --> BIN["Binary + Symbols"]
    NM --> BIN

    style BIN fill:#dfd,stroke:#0a0
```

> **Two-pass compilation**: First compile at placeholder address `0x20000000` to determine code size, then `alloc` on device, then recompile at the actual RAM address.

### Lower Machine (Firmware)

```mermaid
graph TB
    UART["UART RX"] --> STREAM["fl_stream<br/>Line Buffer + Parse"]
    STREAM --> EXEC["fl_exec_cmd<br/>argparse → Command Dispatch"]

    EXEC --> ALLOC["fl_allocator<br/>Block Allocator"]
    EXEC --> FILE["fl_file<br/>POSIX / LIBC / FATFS"]
    EXEC --> FPB_DRV["fpb_inject<br/>FPB Register Ops"]
    EXEC --> TRAMP["fpb_trampoline<br/>Flash Trampoline"]
    EXEC --> DBGMON["fpb_debugmon<br/>DebugMonitor Exception"]

    FPB_DRV --> FPB_HW["FPB Unit · 0xE0002000"]
    TRAMP --> FLASH["Flash · Trampoline Code"]
    TRAMP --> SRAM["SRAM · Target Addr Table"]
    DBGMON --> DEMCR["DEMCR · DebugMonitor Control"]
    DBGMON --> FPB_HW
```

## Injection Workflow (End-to-End)

```mermaid
sequenceDiagram
    actor User
    participant FW as FileWatcher
    participant FPI as FPBInject
    participant PG as PatchGenerator
    participant GDB as Symbols (nm, GDB fallback)
    participant CC as Compiler
    participant Proto as FPBProtocol
    participant DW as DeviceWorker
    participant Dev as Device (Firmware)

    User->>FW: Save source file (with FPB_INJECT marker)
    FW->>PG: Detect marked functions
    PG-->>FW: target_func_name
    FW->>FPI: inject(target_func, source)

    Note over FPI: 1. Symbol Resolution
    FPI->>GDB: lookup(target_func)
    GDB-->>FPI: orig_addr = 0x08001234

    Note over FPI: 2. First Compile (placeholder addr)
    FPI->>CC: compile(base_addr=0x20000000)
    CC-->>FPI: code_size = 256 bytes

    Note over FPI: 3. Device Memory Allocation
    FPI->>Proto: send_cmd("alloc --size 264 --crc CRC")
    Proto->>DW: Submit to worker thread
    DW->>Dev: fl --cmd alloc --size 264 --crc CRC
    Dev-->>DW: [FLOK] Allocated 264 at 0x20001000
    DW-->>Proto: Parse response
    Proto-->>FPI: alloc_addr = 0x20001000

    Note over FPI: 4. Second Compile (actual addr)
    FPI->>CC: compile(base_addr=0x20001000)
    CC-->>FPI: binary + symbols

    Note over FPI: 5. Chunked Upload
    loop Every chunk (upload_chunk_size, default 64 B)
        FPI->>Proto: upload(offset, chunk, crc)
        Proto->>DW: Submit to worker thread
        DW->>Dev: fl --cmd upload --addr OFFSET --data BASE64 --crc CRC
        Dev-->>DW: [FLOK] Uploaded N bytes
    end

    Note over FPI: 6. Activate Patch
    FPI->>Proto: send_cmd("tpatch --comp 0 --orig 0x08001234 --target 0x20001000 --crc CRC")
    Proto->>DW: Submit to worker thread
    DW->>Dev: fl --cmd tpatch ...  (dpatch on FPB v2)
    Dev->>Dev: FPB REMAP → Trampoline → RAM
    Dev-->>DW: [FLOK] Trampoline 0: 0x08001234 → 0x20001000

    FPI-->>User: ✅ Injection Successful
```

## Communication Protocol Stack

```mermaid
graph LR
    subgraph L5["Application Layer"]
        CMD["fl --cmd ping/info/alloc/upload/patch/..."]
    end

    subgraph L4["Encoding Layer"]
        B64["Base64 Encoding (binary data)"]
        CRC["CRC-16 Checksum"]
    end

    subgraph L3["Framing Layer"]
        REQ["Request: fl --cmd CMD --arg VAL\\n"]
        RSP_OK["Success: [FLOK] message"]
        RSP_ERR["Failure: [FLERR] message"]
        RSP_DATA["Data: [FLOK] ... data=BASE64\\n[FLEND]"]
    end

    subgraph L2["Transport Layer"]
        UART["UART (pyserial ↔ fl_stream)"]
        CHUNK["Fragmented TX (serial_tx_fragment_size)"]
        RETRY["Auto Retry (transfer_max_retries)"]
    end

    subgraph L1["Physical Layer"]
        USB["USB-Serial / JTAG-UART"]
    end

    CMD --> B64 --> REQ --> CHUNK --> USB
    USB --> RSP_OK
    USB --> RSP_ERR
    USB --> RSP_DATA
    CRC -.->|"Verify"| B64
    RETRY -.->|"Retry on Failure"| CHUNK
```

## GDB Integration Architecture

```mermaid
graph TB
    subgraph IDE["External IDE (VS Code / CLion)"]
        CORTEX["Cortex-Debug<br/>target remote :3333"]
    end

    subgraph Upper["WebServer"]
        GM["GDBManager"]
        GS["GDBSession<br/>(pygdbmi)"]
        GB_INT["Internal RSP Bridge<br/>(Auto-assigned Port)"]
        GB_EXT["External RSP Bridge<br/>(external_gdb_port, default 3333)"]
        PROTO2["FPBProtocol"]
        DW2["DeviceWorker"]
    end

    subgraph GDB_Proc2["GDB Process"]
        GDB2["arm-none-eabi-gdb<br/>Load firmware.elf"]
        DWARF2["DWARF Parser<br/>Symbol/Type/Addr"]
    end

    subgraph Device2["Device"]
        MEM["Device Memory"]
    end

    %% GDB as DWARF engine
    GM -->|"Start/Stop"| GS
    GM -->|"Start/Stop"| GB_INT
    GM -->|"Start/Stop"| GB_EXT
    GS -->|"GDB/MI<br/>file firmware.elf<br/>target remote :PORT"| GDB2
    GDB2 --> DWARF2
    GDB2 -->|"RSP m/M packets"| GB_INT
    GB_INT -->|"read_memory_fn<br/>write_memory_fn"| PROTO2
    PROTO2 --> DW2
    DW2 -->|"fl --cmd read/write"| MEM

    %% External IDE
    CORTEX -->|"RSP over TCP"| GB_EXT
    GB_EXT -->|"read_memory_fn<br/>write_memory_fn"| DW2

    style DWARF2 fill:#ffd,stroke:#aa0
```

The core value of GDB in FPBInject is not debugging, but serving as a **DWARF parsing engine**. It is started in the background when a device connects. Function addresses are normally resolved from a cached `nm` listing of the ELF; GDB is only asked when `nm` does not know the symbol.

| Purpose | GDB Command | Caller |
|---------|-------------|--------|
| Symbol address resolution (fallback) | `info address func_name` | `FPBInject._resolve_symbol_addr()` |
| Type information query | `ptype struct_name` | Frontend Watch expressions |
| Struct layout | `print sizeof(struct)` | Frontend symbol search |
| Function signature extraction | `whatis func_name` | CLI `signature` command |

The internal RSP Bridge forwards GDB memory read/write requests (`m`/`M` packets) to device serial commands (`fl --cmd read/write`), enabling GDB to transparently access device memory. The external RSP Bridge allows IDEs to connect directly; its port is the `external_gdb_port` setting (default 3333, `0` disables it).

## FPB Unit

### What is FPB?

The Flash Patch and Breakpoint unit is a Cortex-M debug component designed for:
1. Setting hardware breakpoints
2. Patching Flash bugs without reprogramming

FPBInject repurposes FPB's REMAP feature for code injection.

### FPB Versions

| Version | Architecture | REMAP | Breakpoint |
|---------|--------------|-------|------------|
| FPBv1 | Cortex-M3/M4 (ARMv7-M) | ✅ | ✅ |
| FPBv2 | Cortex-M23/M33/M55 (ARMv8-M) | ❌ | ✅ |

> **Note**: ARMv8-M removed REMAP, requiring DebugMonitor mode.

### FPB Resources (FPBv1, e.g. STM32F103)

| Resource | Count | Range |
|----------|-------|-------|
| Code Comparators | 6 | 0x00000000 - 0x1FFFFFFF |
| Literal Comparators | 2 | 0x00000000 - 0x1FFFFFFF |
| REMAP Table | 6 entries | SRAM (32-byte aligned) |

> FPBv2 (ARMv8-M) increases code comparators to 8 but removes REMAP support.

### FPB Registers

| Register | Address | Description |
|----------|---------|-------------|
| FP_CTRL | 0xE0002000 | Control register |
| FP_REMAP | 0xE0002004 | Remap table base |
| FP_COMP0-7 | 0xE0002008-24 | Code/Literal comparators |

## Patch Modes

### 1. Trampoline Mode (Default)

Best for: Cortex-M3/M4

```mermaid
flowchart TB
    subgraph Flash
        TF["target_func<br/>@ 0x08001234"]
        TR["trampoline_n<br/>LDR PC, [Rx]"]
    end
    
    subgraph SRAM
        TA["target_addr<br/>= 0x20001000"]
        IF["patched_func()<br/>@ 0x20001000"]
    end
    
    TF -->|"FPB REMAP"| TR
    TR -->|"load target"| TA
    TA -->|"jump"| IF
```

**How it works:**
1. FPB redirects original function to pre-placed trampoline in Flash
2. Trampoline reads target address from RAM table
3. Trampoline jumps to injection code in RAM

### 2. DebugMonitor Mode

Best for: ARMv8-M or when trampolines unavailable

```mermaid
flowchart LR
    A["Function<br/>Call"] --> B["DebugMonitor<br/>Exception"]
    B --> C["Stack PC<br/>Modified"]
    C --> D["patched_func()"]
```

**How it works:**
1. FPB generates breakpoint (not REMAP)
2. DebugMonitor exception triggers
3. Handler modifies stacked PC to redirect execution
4. Exception return continues at inject function

**Exception Stack Frame:**

| Offset | Register | Description |
|--------|----------|-------------|
| SP+0 | R0 | preserved |
| SP+4 | R1 | preserved |
| SP+8 | R2 | preserved |
| SP+12 | R3 | preserved |
| SP+16 | R12 | preserved |
| SP+20 | LR | preserved |
| SP+24 | PC | ← MODIFIED to patched_func |
| SP+28 | xPSR | preserved |

### 3. Direct Mode

For special cases with direct RAM REMAP support.

## Memory Allocation

FPBInject supports two allocation modes. CMake builds select one with `FL_ALLOC_MODE` (`STATIC` is the default); the NuttX port selects it with `CONFIG_FPBINJECT_BUF_SIZE` (see [NuttX Integration](#nuttx-integration)).

### Static Mode (Default, `FL_ALLOC_STATIC`)

Uses a fixed buffer managed by `fl_alloc_t` — a bitmap-based fixed-block allocator. The buffer is placed in a dedicated RAM section:

```c
static uint8_t s_code_buf[1024] __attribute__((aligned(4), section(".ram_code")));
static fl_alloc_t s_alloc;

fl_alloc_init(&s_alloc, s_code_buf, sizeof(s_code_buf));
```

Buffer layout:

```
[ bitmap (ceil(n/8) bytes) ][ size_table (n bytes) ][ block0 ][ block1 ] ... [ blockN-1 ]
```

Each block is `FL_ALLOC_BLOCK_SIZE` bytes (default 64). Allocations are contiguous runs of blocks tracked via bitmap. Supports `fl_malloc` / `fl_free` with O(n) first-fit search.

### Dynamic Mode (`FL_ALLOC_LIBC`)

Delegates directly to the platform's `malloc` / `free`:

```c
ctx.malloc_cb = malloc;
ctx.free_cb = free;
```

No additional alignment handling — the platform allocator is expected to return suitably aligned memory.

## Compilation Process

### 1. Extract Compiler Flags

Parse `compile_commands.json` to get:
- Include paths (`-I`)
- Defines (`-D`)
- CPU/arch flags (`-mcpu`, `-mthumb`, etc.)

If a `.d` dependency file is available, the raw compiler command is used directly (passthrough mode) for maximum accuracy.

### 2. Compile Injection Code

```bash
arm-none-eabi-gcc <cflags> -c \
    -ffunction-sections -fdata-sections \
    -Wno-error \
    -o inject.o patch.c
```

For C++ sources, `gcc` is automatically replaced with `g++`.

### 3. Link at Target Address

```bash
arm-none-eabi-gcc <cflags> -nostartfiles -nostdlib \
    -T inject.ld \
    -Wl,--gc-sections \
    -Wl,--allow-multiple-definition \
    -Wl,-u,<inject_func> \
    -o inject.elf inject.o \
    -Wl,--just-symbols=firmware.elf
```

The linker script places `.text` at the target RAM address. `--just-symbols` provides firmware symbol addresses without pulling in firmware code. `inject.o` must come before `--just-symbols` so the patch definition wins over the firmware's symbol.

### 4. Extract Binary

```bash
arm-none-eabi-objcopy -O binary inject.elf inject.bin
```

BSS is included in the binary (zeroed) via a sentinel `.fpb_end` section, ensuring static/global variables are properly initialized after upload.

> **Two-pass compilation**: First compile at placeholder address `0x20000000` to determine code size, then `alloc` on device, then recompile at the actual RAM address.

## Protocol

### Serial Commands

| Command | Key Arguments | Description |
|---------|---------------|-------------|
| `ping` | — | Connection test, responds `PONG` |
| `info` | — | Query FPB status, slot states, version |
| `alloc` | `--size N --crc CRC` | Allocate RAM buffer, returns address |
| `upload` | `--addr OFFSET --data BASE64 --crc CRC` | Write binary chunk to last allocation |
| `read` | `--addr ADDR --len N --crc CRC` | Read device memory, returns Base64 |
| `write` | `--addr ADDR --data BASE64 --crc CRC` | Write to arbitrary address |
| `patch` | `--comp N --orig ADDR --target ADDR --crc CRC` | Set FPB patch directly (no trampoline) |
| `tpatch` | `--comp N --orig ADDR --target ADDR --crc CRC` | Set patch via Flash trampoline (Cortex-M3/M4) |
| `dpatch` | `--comp N --orig ADDR --target ADDR --crc CRC` | Set patch via DebugMonitor (ARMv8-M) |
| `unpatch` | `--comp N --crc CRC` / `--all` | Clear one or all patches, frees memory |
| `enable` | `--comp N --enable 0\|1 --crc CRC` / `--all` | Enable or disable patch slot(s) |
| `echo` | `--data HEX` | Throughput test: echoes length and CRC |
| `echoback` | `--len N` | Throughput test: sends N bytes back as Base64 |
| `hello` | — | Call `fl_hello()` to verify injection |
| `exec` | `--data BASE64 --seq ID [--timeout MS] --crc CRC` / `--seq ID --crc CRC` (query) | Run a shell command through the port's `exec_cb` (NuttX: `system()`); see below |
| `fopen` | `--path PATH [--mode r\|w\|a] --crc CRC` | Open file on device filesystem |
| `fwrite` | `--data BASE64 --crc CRC` | Write to open file |
| `fread` | `--len N` | Read from open file, returns Base64 |
| `fclose` | — | Close open file |
| `fcrc` | `--len N` | CRC-16 of open file |
| `fseek` | `--addr OFFSET --crc CRC` | Seek open file |
| `fstat` | `--path PATH --crc CRC` | File metadata |
| `flist` | `--path PATH --crc CRC` | List directory |
| `fremove` | `--path PATH --crc CRC` | Delete file |
| `fmkdir` | `--path PATH --crc CRC` | Create directory |
| `frename` | `--path SRC --newpath DST --crc CRC` | Rename file |

`read` and `write` access device memory with plain loads and stores of one width, the widest that the address and the length are a multiple of (32, 16 or 8 bit, like NSH `mw`/`mh`/`mb`), never with `memcpy`. A device register such as the DWT cycle counter is read with a 4-byte aligned request of 4 bytes.

The request CRC (`-r` / `--crc`) is required on every command above that lists it: a request without one is refused with `CRC required`, so a line that lost its tail cannot run on what is left. `unpatch --all` and `enable --all` have no `comp` to protect and carry none. `fread`, `fcrc`, `fclose`, `ping`, `echo`, `echoback`, `info` and `hello` have no request CRC; for `fcrc` the `-r` option is the running CRC of the previous chunk. A malformed option value fails the whole request (`Invalid arguments`).

### Response Format

```
[FLOK] <message>          # Success (single line)
[FLERR] <message>         # Failure

[FLOK] ... data=BASE64    # Success with binary payload
[FLEND]                   # End of multi-line response
[FLEXIT]                  # The interactive fl loop was left (NuttX port)
```

CRC-16 covers `addr(4B) + len(4B) + payload` for upload/read/write commands, and `comp(4B) + orig(4B) + target(4B)` for patch commands.

### `exec` Command

`exec` runs a shell command on the device. The command line travels Base64-encoded (no quoting problems) and CRC-protected; the platform decides how to run it through the `exec_cb` callback in `fl_context_t` (NuttX: with `CONFIG_FPBINJECT_EXEC_INHERIT_PRIORITY=y`, the default, a task spawned at the priority of the fl task; otherwise `system()`, enabled when `CONFIG_SYSTEM_SYSTEM=y`). The command's own stdout/stderr go straight to the console.

```
host:   fl -c exec -d <base64(cmd)> --seq 0x<id16> [--timeout <ms>] -r 0x<crc>
device: [FLEXEC] seq=<id> crc=0x<crc>                    # command is about to start
        <command stdout / stderr>
        [FLOK] EXEC seq=<id> ret=<status> crc=0x<crc>      # result (negative ret = could not start, -errno)
        [FLEND]
```

- Request CRC covers `seq(4B) + timeout(4B) + len(4B) + command`; the start line carries `crc(seq)` and the result line `crc(seq + ret)` (all little-endian).
- `--seq` makes a repeated request idempotent: the device caches the last result and answers a repeat with `... replay=1` instead of running the command again. A request without `-d` (`fl -c exec --seq <id> -r <crc>`) is a read-only **query** of that cached result.
- The host resends a request only while the device has not shown the start line; once it has, a damaged result is recovered with a query. See `Tools/WebServer/docs/exec-command-design.md`.
- `--timeout` is optional and only sent when the user asks for one (absent = 0); it is handed to the callback unchanged, and the NuttX port does not enforce it, so avoid commands that block.
- `--seq` is a 16-bit id sent as `0x%04X`; the host never reuses its previous id and picks a new one if the device replays a request that cannot have run (see the design doc).

## API Reference

### FPB Functions

```c
fpb_result_t fpb_init(void);
void         fpb_deinit(void);
fpb_result_t fpb_set_patch(uint8_t comp_id, uint32_t original_addr, uint32_t patch_addr);
fpb_result_t fpb_clear_patch(uint8_t comp_id);
fpb_result_t fpb_enable_patch(uint8_t comp_id, bool enable);
const fpb_state_t* fpb_get_state(void);
fpb_result_t fpb_get_info(fpb_info_t* info);
```

### Trampoline Functions

```c
void     fpb_trampoline_set_target(uint32_t comp, uint32_t target);
void     fpb_trampoline_clear_target(uint32_t comp);
uint32_t fpb_trampoline_get_address(uint32_t comp);
```

### DebugMonitor Functions

```c
int      fpb_debugmon_init(void);
void     fpb_debugmon_deinit(void);
int      fpb_debugmon_set_redirect(uint8_t comp_id, uint32_t original_addr, uint32_t redirect_addr);
int      fpb_debugmon_clear_redirect(uint8_t comp_id);
uint32_t fpb_debugmon_get_redirect(uint32_t original_addr);
bool     fpb_debugmon_is_active(void);
void     fpb_debugmon_handler(uint32_t* stack_frame);
```

## Limitations

1. **Address Range**: Code region only (0x00000000 - 0x1FFFFFFF)
2. **Hook Count**: 6-8 simultaneous patches (FPB v1: 6, FPB v2: 8)
3. **Instruction Set**: Thumb/Thumb-2 only
4. **Debugger Conflict**: Debuggers may use FPB for breakpoints

## NuttX Integration

On NuttX, DebugMonitor uses native `up_debugpoint_add()` API:

```c
up_debugpoint_add(DEBUGPOINT_BREAKPOINT, addr, size, callback, &info);
```

Replace vendor's PANIC handler with NuttX's handler:

```c
irq_attach(NVIC_IRQ_DBGMONITOR, arm_dbgmonitor, NULL);
```

### Kconfig options

| Option | Default | Meaning |
|--------|---------|---------|
| `FPBINJECT` | n | Build the `fl` application |
| `FPBINJECT_PRIORITY` / `FPBINJECT_STACKSIZE` | 110 / 8192 | Task priority and stack size of `fl` |
| `FPBINJECT_BUF_SIZE` | -1 | Code buffer size. `-1`: allocate patches with libc `malloc`/`free` (dynamic). `> 0`: use a static buffer of that size |
| `FPBINJECT_LINE_SIZE` | 1024 | Command line buffer of the interactive loop |
| `FPBINJECT_EXEC_INHERIT_PRIORITY` | y | `exec` runs the command in a task at the priority of `fl`; when off, `exec` uses `system()` (needs `SYSTEM_SYSTEM`) |
| `FPBINJECT_EXEC_STACKSIZE` | 4096 | Stack of that exec task |
| `FPBINJECT_ECHO_CTRL` | y | While `fwrite`, `upload` and `write` commands arrive, `fl` disables the echo of its console (clears `ECHO` with `tcsetattr`) so a long request line is not sent back; `fseek` and `echo` (what a host sends between two attempts of a write) leave it alone, any other command (`fclose` for a file) and the end of the `fl` loop enable it again. Works on any tty (UART, USB CDC, the pty of `adb shell`) and does not need `SERIAL_TERMIOS`; if the console refuses, its echo stays as it is |
| `FPBINJECT_ENABLE_FPB` | y on Cortex-M3/M4/M7/M33/M55 | Use the FPB. Off on other targets (patch commands return `FL_ERR_DISABLED`) |
| `FPBINJECT_ENABLE_TRAMPOLINE` | y | Trampoline mode (`tpatch`) |
| `FPBINJECT_ENABLE_DEBUGMON` | y | DebugMonitor mode (`dpatch`) |

Turning an option off defines `FL_NO_FPB`, `FPB_NO_TRAMPOLINE` or `FPB_NO_DEBUGMON` for the build.

### DebugMonitor unavailable on TrustZone targets

On an ARMv8-M part running a Non-secure image, `dpatch` fails with
`DebugMonitor init failed` and the log shows
`DEMCR.MON_EN not set ... DebugMonitor unavailable`.

**Cause.** When the secure side enables secure invasive debug, `DEMCR.SDME`
(bit 20) reads 1 and the DebugMonitor belongs to the Secure state. A Non-secure
write to `DEMCR.MON_EN` is then ignored. An FPB breakpoint hit cannot be taken
as a DebugMonitor exception and escalates to a HardFault (`HFSR.FORCED`,
`DFSR.BKPT`, `CFSR=0`), so this is not an MPU/XN execute restriction.

Secure invasive debug is controlled by `DAUTHCTRL.SPIDENSEL` (0xE000EE04). A
secure image that calls `up_secure_irq(NVIC_IRQ_DBGMONITOR, true)` (for
example when a JTAG/SWD debug option is enabled) clears it, so authorization
follows the hardware debug signals. `DHCSR.S_SDE` (bit 20) shows the same state.

**Detection.** `fpb_debugmon_init()` reads `DEMCR` after `arm_enable_dbgmonitor()`
and fails when `MON_EN` did not stick and no debugger is attached
(`DHCSR.C_DEBUGEN == 0`). `dpatch` then returns an error instead of arming a
breakpoint that would crash the device.

**Fix.** Preferably build the secure image without secure invasive debug, or
call `up_secure_irq(NVIC_IRQ_DBGMONITOR, false)` there so the Non-secure side
owns the DebugMonitor.

**Temporary workaround (until the next reset).** From the secure-side shell:

```
mw e000ee04=00000001 4     # SPIDENSEL=1, INTSPIDEN=0: secure invasive debug off
mw e000edfc 4              # expect 0x01010000 (SDME=0, MON_EN=1)
```

`DEMCR.SDME` is read-only and cannot be cleared by a direct write. The change
is lost on reset. The sequence (enter the secure shell, `mw`, leave it with
two Ctrl-C) can be stored as a Quick Command macro. The step text accepts
`\xHH` escapes, so a Ctrl-C step is written as `\x03` with "Append newline"
turned off.

**Automated.** The whole sequence (enter the secure console, wait for its
prompt, write the register, leave with two Ctrl-C, verify the exec channel,
and confirm with a side-effect-free probe injection) is packaged as a plugin:

```bash
fpbinject plugin run nuttx-debugmon-unlock --yes
```

It is idempotent and self-recovering, and `inject` adds a `hint` pointing to it
when it fails with `DebugMonitor init failed`.

## References

- [ARM Cortex-M3 TRM](https://developer.arm.com/documentation/ddi0337)
- [ARM Debug Interface Spec](https://developer.arm.com/documentation/ihi0031)
- [STM32F103 Reference Manual](https://www.st.com/resource/en/reference_manual/rm0008.pdf)
