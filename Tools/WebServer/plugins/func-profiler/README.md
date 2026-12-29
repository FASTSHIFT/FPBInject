# func-profiler

Per-function cycle + I/D cache-miss profiling with a single wrapper patch.
One injection measures DWT_CYCCNT (32-bit) and Armv8.1-M PMU event counters
(**16-bit**) in the same call window: entry snapshot -> ORIG -> exit delta.

See `docs/plugin-system-design.md` §6.3 for the design and the device-verified
constraints behind it.

## Usage

```bash
fpbinject plugin run func-profiler --target blink_cb --calls 20 --yes
fpbinject plugin run func-profiler --target cmd_demo --duration 5 \
    --trigger "some_nsh_cmd" --report once --calibrate --yes
```

## Parameters

| param | default | notes |
|---|---|---|
| target | (required) | function name or `name@0xADDR` |
| metrics | `cycles,icache-miss,dcache-miss` | also `icache-access`, `dcache-access` |
| calls | 0 | >0: stop after N hits; 0: collect for `duration` |
| duration | 10.0 | seconds, used when calls=0 |
| trigger | "" | plain nsh command via exec; must **not** start with `fl` |
| report | `mem` | `mem`: zero serial output after PFADDR; `once`: one PFSTAT on the next hit; `each`: one PFCALL per hit (floods the console for hot functions) |
| calibrate | false | null-ORIG overhead baseline on `fl_cmd_ping` (needs `cycles`) |
| signature | "" | explicit prototype, e.g. `int (*)(void*, int, char**)` |
| elf | "" | ELF override |
| grace | 0.5 | safe_unpatch quiet period (seconds) |

## Signature resolution

Explicit `signature` -> DWARF prototype -> name conventions
(`cmd_*`: `int (void* vtbl, int argc, char** argv)`; `fl_cmd_*`:
`int (void*, void*)`) -> `no_signature` error. Guessing a two-argument
nsh builtin signature panics the device (design doc pitfall #5).

## Safety / discipline

- `fl` is never launched through exec (hangs flexec -> watchdog); fl
  commands go through `ctx.fl_oneshot` only.
- Unload always goes through `ctx.safe_unpatch` with the patch `inside`
  counter drained; unpatching while a thread is inside the patch panics.
- DWT_CTRL / PMU CTRL / CNTENSET / EVTYPER originals are saved before
  configuration and restored on every exit path (including failures).
- PMU deltas are computed mod 65536 inside the patch; a single-call delta
  above 0xF000 bumps `wrap_suspect` (consider chained 32-bit counters).
- PMU/DWT are core-wide counters: preemption during ORIG attributes other
  tasks' events to the call; prefer min/avg over a single max.
