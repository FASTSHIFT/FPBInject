# dwt-sampler

Windowed sampler for the Cortex-M DWT profiling counters. Enables the selected
8-bit event counters (CPI / exception / sleep / LSU / fold), drains them
periodically over a window, and reports an accurate 32-bit CYCCNT cycle count
for the same window.

```bash
fpbinject plugin run dwt-sampler --yes --duration 5 --metrics cpi,exc,sleep
fpbinject plugin run dwt-sampler --yes --duration 3 --trigger "some_nsh_cmd"
```

Notes:
- The event counters are 8-bit; fast streams wrap between host polls. Totals
  accumulate mod-256 deltas and are a lower bound when `wrap_suspect > 0`.
  Shorten `--poll_interval` to reduce loss.
- `window_cycles` (CYCCNT) is 32-bit and wrap-safe.
- PCSR PC sampling is not usable on parts with DWT_CTRL.NOTRCPKT=1; this plugin
  is a counter sampler, not a PC histogram.
- DWT_CTRL is restored on every exit path.
