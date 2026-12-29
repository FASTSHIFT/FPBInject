"""Windowed DWT profiling-counter sampler.

The Cortex-M DWT block has five 8-bit event counters (CPI/EXC/SLEEP/LSU/FOLD)
plus the 32-bit CYCCNT. This plugin enables the selected counters, drains them
periodically into host-side accumulators over a window, and reports an accurate
CYCCNT cycle count for the same window.

Device-verified facts that shape the design:
- the counters exist and run once their DWT_CTRL enable bits are set;
- they are 8-bit, so a fast event stream wraps between host polls; deltas are
  taken mod 256 and a large delta raises wrap_suspect (the total is then a
  lower bound). Shorten poll_interval to reduce loss;
- PCSR PC sampling is NOT usable on this part (DWT_CTRL.NOTRCPKT=1), so this is
  a counter sampler, not a PC histogram.

DWT_CTRL is saved and restored on every exit path.
"""

import time

from fpbinject.plugins_runtime.errors import PluginError

DWT_CTRL = 0xE0001000
DWT_CYCCNT = 0xE0001004
CYCCNTENA = 1 << 0

# metric -> (counter address, DWT_CTRL enable bit)
COUNTERS = {
    "cpi": (0xE0001008, 1 << 17),
    "exc": (0xE000100C, 1 << 18),
    "sleep": (0xE0001010, 1 << 19),
    "lsu": (0xE0001014, 1 << 20),
    "fold": (0xE0001018, 1 << 21),
}
WRAP_THRESHOLD = 0xF0


def _parse_metrics(text):
    out = []
    for tok in text.split(","):
        m = tok.strip().lower()
        if not m:
            continue
        if m not in COUNTERS:
            raise PluginError(
                "bad_params", "Unknown metric %r" % m, known=sorted(COUNTERS)
            )
        if m not in out:
            out.append(m)
    if not out:
        raise PluginError("bad_params", "metrics must list at least one counter")
    return out


def run(ctx, p):
    if p["duration"] <= 0:
        raise PluginError("bad_params", "duration must be > 0")
    if p["poll_interval"] <= 0:
        raise PluginError("bad_params", "poll_interval must be > 0")
    trigger = p["trigger"].strip()
    if trigger.startswith("fl"):
        raise PluginError(
            "bad_params",
            "trigger must not start with 'fl' (fl via exec hangs the device)",
            trigger=trigger,
        )
    metrics = _parse_metrics(p["metrics"])

    orig = ctx.rd32(DWT_CTRL)

    def _restore():
        try:
            ctx.wr32(DWT_CTRL, orig)
        except Exception as e:  # noqa: BLE001
            ctx.step("restore_error", error=str(e))

    ctx.on_cleanup(_restore)

    enable = CYCCNTENA
    for m in metrics:
        enable |= COUNTERS[m][1]
    ctx.wr32(DWT_CTRL, orig | enable)
    ctx.step("counters_enabled", metrics=metrics, dwt_ctrl=hex(orig | enable))

    if trigger:
        ctx.exec_cmd(trigger)
        ctx.step("trigger", cmd=trigger)

    prev = {m: ctx.rd32(COUNTERS[m][0]) & 0xFF for m in metrics}
    total = {m: 0 for m in metrics}
    wrap = {m: 0 for m in metrics}
    samples = 0
    c0 = ctx.rd32(DWT_CYCCNT)
    end = time.time() + p["duration"]
    while True:
        ctx.check_abort()
        if time.time() >= end:
            break
        time.sleep(p["poll_interval"])
        samples += 1
        for m in metrics:
            cur = ctx.rd32(COUNTERS[m][0]) & 0xFF
            delta = (cur - prev[m]) & 0xFF
            total[m] += delta
            if delta > WRAP_THRESHOLD:
                wrap[m] += 1
            prev[m] = cur
    window_cycles = (ctx.rd32(DWT_CYCCNT) - c0) & 0xFFFFFFFF

    result = {
        "window_cycles": window_cycles,
        "duration": p["duration"],
        "poll_interval": p["poll_interval"],
        "effective_poll_interval": (
            round(p["duration"] / samples, 4) if samples else None
        ),
        "samples": samples,
        "metrics": {m: {"total": total[m], "wrap_suspect": wrap[m]} for m in metrics},
        "notes": [
            "DWT event counters are 8-bit: totals accumulate mod-256 deltas and "
            "are a lower bound when wrap_suspect > 0; shorten poll_interval.",
            "window_cycles comes from the 32-bit CYCCNT and is wrap-safe.",
            "poll_interval is best-effort: host mem-read round-trips dominate, so "
            "the actual sampling period is effective_poll_interval (duration/samples), "
            "usually larger than the requested poll_interval.",
        ],
    }
    ctx.step("collected", window_cycles=window_cycles, samples=samples)
    return result
