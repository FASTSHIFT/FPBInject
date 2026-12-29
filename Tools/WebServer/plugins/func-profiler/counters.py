"""Counter sources for func-profiler: DWT cycles and Armv8.1-M PMU events.

Device-verified facts (docs/plugin-system-design.md, section 2):
- DWT_CYCCNT is 32-bit; unsigned subtraction is naturally wrap-safe.
- M55 PMU event counters are 16-bit (writing 0x12345678 reads back 0x5678);
  deltas must be taken mod 65536 inside the wrapper patch, never from
  host-side before/after reads (fast events wrap between two reads).
- The firmware does not use the Arm PMU, but the plugin must not assume
  that: every touched register is saved before configuration and restored
  on cleanup.

This module is loaded by plugin.py from its own directory (plugins are
imported by path, so a plain ``import counters`` would not resolve).
"""

from fpbinject.plugins_runtime.errors import PluginError

# DWT (Cortex-M generic): CTRL bit0 = CYCCNTENA, CYCCNT at +0x04.
DWT_CTRL = 0xE0001000
DWT_CYCCNT = 0xE0001004
DWT_CTRL_CYCCNTENA = 0x1

# PMU (Armv8.1-M): EVCNTR(n) = base+4n (16-bit), EVTYPER(n) = base+0x400+4n.
PMU_BASE = 0xE0003000
PMU_EVTYPER_OFF = 0x400
PMU_CNTENSET = PMU_BASE + 0xC00
PMU_CNTENCLR = PMU_BASE + 0xC20
PMU_CTRL = PMU_BASE + 0xE04
PMU_CTRL_EN = 0x1
PMU_CTRL_EVENT_RESET = 0x2

# Architectural event numbers; extending the table adds a metric.
PMU_EVENTS = {
    "icache-miss": 0x01,  # L1I_CACHE_REFILL
    "dcache-miss": 0x03,  # L1D_CACHE_REFILL
    "dcache-access": 0x04,  # L1D_CACHE
    "icache-access": 0x14,  # L1I_CACHE
}

# Short keys used in the PFADDR/PFSTAT/PFCALL serial lines and C variables.
SHORT_KEYS = {
    "cycles": "cyc",
    "icache-miss": "i",
    "dcache-miss": "d",
    "icache-access": "ia",
    "dcache-access": "da",
}

# Result dict keys (JSON friendly underscores).
RESULT_KEYS = {
    "cycles": "cycles",
    "icache-miss": "icache_miss",
    "dcache-miss": "dcache_miss",
    "icache-access": "icache_access",
    "dcache-access": "dcache_access",
}

KNOWN_METRICS = ("cycles",) + tuple(PMU_EVENTS)

# A single-call 16-bit delta above this is close to the wrap limit: the
# true delta may have wrapped more than once. Flag it, suggest CHAIN mode.
WRAP_SUSPECT_THRESHOLD = 0xF000


def parse_metrics(text):
    """Parse the comma-separated metrics param; keep order, drop duplicates."""
    out = []
    for part in str(text).split(","):
        m = part.strip().lower()
        if not m:
            continue
        if m not in KNOWN_METRICS:
            raise PluginError(
                "bad_params",
                "Unknown metric %r" % m,
                known=list(KNOWN_METRICS),
            )
        if m not in out:
            out.append(m)
    if not out:
        raise PluginError("bad_params", "metrics must list at least one metric")
    return out


def dwt_delta(before, after):
    """32-bit cycle delta; unsigned wrap is safe by construction."""
    return (after - before) & 0xFFFFFFFF


def pmu_delta(before, after):
    """16-bit PMU delta mod 65536; returns (delta, wrap_suspect)."""
    delta = (after - before) & 0xFFFF
    return delta, delta > WRAP_SUSPECT_THRESHOLD


class DwtCycleCounter:
    """DWT_CYCCNT: 32-bit free-running cycle counter (Cortex-M generic)."""

    metric = "cycles"
    key = "cyc"
    width = 32
    snap_addr = DWT_CYCCNT

    def __init__(self):
        self._saved_ctrl = None

    def setup(self, ctx):
        self._saved_ctrl = ctx.rd32(DWT_CTRL)
        # RMW: keep every other DWT feature bit as the firmware left it.
        ctx.wr32(DWT_CTRL, self._saved_ctrl | DWT_CTRL_CYCCNTENA)

    def restore(self, ctx):
        if self._saved_ctrl is not None:
            ctx.wr32(DWT_CTRL, self._saved_ctrl)
            self._saved_ctrl = None

    def delta(self, before, after):
        return dwt_delta(before, after), False


class PmuEventCounter:
    """One Armv8.1-M PMU event counter (16-bit) bound to a metric.

    CTRL and CNTENSET are bank-wide: the first counter configured saves
    their originals (shared dict) and is the one that restores them, so
    later counters never snapshot an already-modified bank state.
    """

    width = 16

    def __init__(self, metric, index, shared=None):
        if metric not in PMU_EVENTS:
            raise PluginError("bad_params", "No PMU event for metric %r" % metric)
        self.metric = metric
        self.key = SHORT_KEYS[metric]
        self.index = index
        self.event = PMU_EVENTS[metric]
        self.snap_addr = PMU_BASE + 4 * index
        self.evtyper_addr = PMU_BASE + PMU_EVTYPER_OFF + 4 * index
        self._shared = shared if shared is not None else {}
        self._owner = False
        self._saved_evtyper = None

    def setup(self, ctx):
        if "ctrl" not in self._shared:
            self._shared["ctrl"] = ctx.rd32(PMU_CTRL)
            self._shared["cntenset"] = ctx.rd32(PMU_CNTENSET)
            self._owner = True
        self._saved_evtyper = ctx.rd32(self.evtyper_addr)
        ctx.wr32(self.evtyper_addr, self.event)
        # CNTENSET is write-1-to-set: only our own bit is touched.
        ctx.wr32(PMU_CNTENSET, 1 << self.index)
        # Enable the PMU and reset event counters so we start from zero.
        ctx.wr32(PMU_CTRL, self._shared["ctrl"] | PMU_CTRL_EN | PMU_CTRL_EVENT_RESET)

    def restore(self, ctx):
        if self._saved_evtyper is None:
            return
        # CNTENSET cannot clear bits; disable our counter through CNTENCLR
        # first, then put every saved register back to its original value.
        ctx.wr32(PMU_CNTENCLR, 1 << self.index)
        ctx.wr32(self.evtyper_addr, self._saved_evtyper)
        self._saved_evtyper = None
        if self._owner and "ctrl" in self._shared:
            # Owner restores the bank-wide registers once, after every
            # PMU counter of this run has been disabled (reverse order).
            ctx.wr32(PMU_CNTENSET, self._shared["cntenset"])
            ctx.wr32(PMU_CTRL, self._shared["ctrl"])
            self._shared.clear()
            self._owner = False

    def delta(self, before, after):
        return pmu_delta(before, after)


def build_counters(metrics):
    """Counter objects in metric order; PMU counters get indices 0..n-1."""
    out = []
    index = 0
    shared = {}
    for m in metrics:
        if m == "cycles":
            out.append(DwtCycleCounter())
        else:
            out.append(PmuEventCounter(m, index, shared))
            index += 1
    return out
