"""func-profiler: per-function cycle + I/D cache-miss profiling.

One wrapper patch measures DWT_CYCCNT (32-bit) and M55 PMU event counters
(16-bit) in the same call window: entry snapshot -> ORIG -> exit delta.
The host never diffs fast PMU counters itself (they wrap between reads);
it only mem-reads the patch-local accumulators announced via PFADDR.

Trigger discipline (device-verified, design doc section 5.4): never launch
fl through exec (this port always enters the interactive loop and hangs
flexec -> watchdog reset); fl commands go through ctx.fl_oneshot. Unload
always goes through ctx.safe_unpatch (inside-counter drain).
"""

import importlib.util
import os
import re
import tempfile
import time

from fpbinject.plugins_runtime.errors import PluginError

_HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(_HERE, "templates", "wrap_prof.c.in")

ANNOUNCE_TIMEOUT = 30.0
CAL_ANNOUNCE_TIMEOUT = 10.0
PFSTAT_TIMEOUT = 2.0
POLL_INTERVAL = 0.2
CALIBRATION_PINGS = 5
CALIBRATION_TARGET = "fl_cmd_ping"


def _load_counters():
    """Load counters.py from this directory (plugins are imported by path)."""
    path = os.path.join(_HERE, "counters.py")
    spec = importlib.util.spec_from_file_location("fpb_profiler_counters", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


counters = _load_counters()

_TYPE_KEYWORDS = frozenset(
    [
        "void",
        "char",
        "short",
        "int",
        "long",
        "float",
        "double",
        "signed",
        "unsigned",
        "const",
        "volatile",
        "struct",
        "union",
        "enum",
        "bool",
        "_Bool",
        "static",
        "register",
    ]
)


# -- signature resolution ------------------------------------------------


def _split_params(text):
    """Split a parameter list on top-level commas (function pointers safe)."""
    parts = []
    depth = 0
    cur = ""
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


def _parse_param(text, idx):
    """Return (declaration, argname) for one prototype parameter, or None."""
    text = text.strip()
    if text in ("", "void"):
        return None
    # Function-pointer parameter: void (*cb)(int) -> keep the shape, name it.
    m = re.match(r"^(.*?\(\s*\*\s*)([A-Za-z_]\w*)(\s*\)\s*\(.*\))$", text, re.S)
    if m:
        return (m.group(1) + m.group(2) + m.group(3), m.group(2))
    # Named parameter: the trailing identifier is the name unless it is a
    # type keyword ("unsigned int") or there is no type left before it.
    m = re.match(r"^(.*?)([A-Za-z_]\w*)\s*((?:\[[^\]]*\])*)$", text, re.S)
    if m and m.group(1).strip() and m.group(2) not in _TYPE_KEYWORDS:
        return ("%s %s%s" % (m.group(1).strip(), m.group(2), m.group(3)), m.group(2))
    # Anonymous parameter ("int", "char**"): synthesize a positional name.
    m = re.match(r"^(.*?)((?:\[[^\]]*\])*)$", text, re.S)
    name = "a%d" % idx
    return ("%s %s%s" % (m.group(1).strip(), name, m.group(2)), name)


def _parse_param_list(text):
    params = []
    for i, part in enumerate(_split_params(text)):
        p = _parse_param(part, i)
        if p is not None:
            params.append(p)
    return params


def _parse_explicit(sig):
    """Parse 'RET (*)(TYPES)' or 'RET (TYPES)'; None when unparseable."""
    sig = sig.strip()
    m = re.match(r"^(.*?)\(\s*\*\s*\)\s*\((.*)\)\s*$", sig, re.S)
    if not m:
        m = re.match(r"^(.*?)\((.*)\)\s*$", sig, re.S)
    if not m or not m.group(1).strip():
        return None
    return (m.group(1).strip(), _parse_param_list(m.group(2)))


def _parse_prototype(proto):
    """Parse a DWARF prototype 'RET name(PARAMS)'; None when unparseable."""
    m = re.match(r"^(.*?)\b([A-Za-z_]\w*)\s*\((.*)\)\s*$", proto.strip(), re.S)
    if not m or not m.group(1).strip():
        return None
    return (m.group(1).strip(), _parse_param_list(m.group(3)))


def _resolve_signature(ctx, p, name):
    """Explicit param -> DWARF prototype -> name convention -> no_signature."""
    if p["signature"].strip():
        parsed = _parse_explicit(p["signature"])
        if parsed is None:
            raise PluginError(
                "bad_params", "Cannot parse signature %r" % p["signature"]
            )
        return parsed
    dwarf = ctx.signature(name)
    if dwarf:
        parsed = _parse_prototype(dwarf)
        if parsed is not None:
            return parsed
    if name.startswith("cmd_"):
        # NuttX nsh builtins are (vtbl, argc, argv); a two-arg forward
        # dereferences a garbage pointer and panics (device-verified).
        return (
            "int",
            [("void* vtbl", "vtbl"), ("int argc", "argc"), ("char** argv", "argv")],
        )
    if name.startswith("fl_cmd_"):
        return ("int", [("void* a0", "a0"), ("void* a1", "a1")])
    raise PluginError(
        "no_signature",
        "No C prototype for %r: DWARF is unavailable and the name matches no "
        "builtin convention. Pass an explicit prototype, e.g. "
        "--signature 'int %s(void*, int, char**)'. The 'signature' CLI command "
        "returns only the symbol name when DWARF is absent, so it cannot be "
        "auto-parsed." % (name, name),
        target=name,
    )


# -- C source generation ---------------------------------------------------


def _render(ret, params, name, addr, cnts, report, call_orig=True):
    with open(TEMPLATE, "r", encoding="utf-8") as f:
        tpl = f.read()
    ptypes = ", ".join(decl for decl, _ in params) or "void"
    args = ", ".join(arg for _, arg in params)

    stats, snap, accum = [], [], []
    ann_fmt, ann_args = [], []
    stat_fmt, stat_args = ["n=%u"], ["prof_calls"]
    call_fmt, call_args = ["n=%u"], ["prof_calls"]
    for c in cnts:
        k = c.key
        stats.append("static volatile unsigned int prof_%s_total;" % k)
        stats.append("static volatile unsigned int prof_%s_min = 0xFFFFFFFFu;" % k)
        stats.append("static volatile unsigned int prof_%s_max;" % k)
        snap.append("    unsigned int s_%s = PROF_RD32(0x%08Xu);" % (k, c.snap_addr))
        if c.width == 16:
            accum.append(
                "    unsigned int d_%s = (PROF_RD32(0x%08Xu) - s_%s) & 0xFFFFu;"
                % (k, c.snap_addr, k)
            )
            accum.append("    if (d_%s > 0xF000u) prof_wrap++;" % k)
        else:
            accum.append(
                "    unsigned int d_%s = PROF_RD32(0x%08Xu) - s_%s;"
                % (k, c.snap_addr, k)
            )
        accum.append("    prof_%s_total += d_%s;" % (k, k))
        accum.append("    if (d_%s < prof_%s_min) prof_%s_min = d_%s;" % (k, k, k, k))
        accum.append("    if (d_%s > prof_%s_max) prof_%s_max = d_%s;" % (k, k, k, k))
        ann_fmt.append("%s=0x%%x %smin=0x%%x %smax=0x%%x" % (k, k, k))
        ann_args.extend(
            "(unsigned int)&prof_%s_%s" % (k, w) for w in ("total", "min", "max")
        )
        stat_fmt.append("%s=%%u %smin=%%u %smax=%%u" % (k, k, k))
        stat_args.extend("prof_%s_%s" % (k, w) for w in ("total", "min", "max"))
        call_fmt.append("%s=%%u" % k)
        call_args.append("d_%s" % k)
    ann_fmt.append("n=0x%x inside=0x%x pflag=0x%x wrap=0x%x stop=0x%x")
    ann_args.extend(
        "(unsigned int)&prof_%s" % w
        for w in ("calls", "inside", "pflag", "wrap", "stop")
    )

    if report == "once":
        report_block = (
            "    if (prof_pflag) {\n"
            "        prof_pflag = 0;\n"
            '        fl_println("PFSTAT %s", %s);\n'
            "    }" % (" ".join(stat_fmt), ", ".join(stat_args))
        )
    elif report == "each":
        report_block = '    fl_println("PFCALL %s", %s);' % (
            " ".join(call_fmt),
            ", ".join(call_args),
        )
    else:  # mem: zero serial output beyond the one PFADDR announcement
        report_block = ""

    if not call_orig:
        orig_call = "    /* null-ORIG calibration: original is not called */"
        ret_stmt = "    return 0;"
    elif ret == "void":
        orig_call = "    ORIG(%s);" % args
        ret_stmt = "    return;"
    else:
        orig_call = "    %s prof_ret = ORIG(%s);" % (ret, args)
        ret_stmt = "    return prof_ret;"

    repl = {
        "@RET@": ret,
        "@NAME@": name,
        "@PARAMS@": ptypes,
        "@PTYPES@": ptypes,
        "@ARGS@": args,
        "@ORIG@": "%08x" % addr,
        "@STATS@": "\n".join(stats),
        "@SNAP@": "\n".join(snap),
        "@ACCUM@": "\n".join(accum),
        "@ANN_FMT@": " ".join(ann_fmt),
        "@ANN_ARGS@": ", ".join(ann_args),
        "@REPORT@": report_block,
        "@ORIGCALL@": orig_call,
        "@RETURN@": ret_stmt,
    }
    for key, val in repl.items():
        tpl = tpl.replace(key, val)
    return tpl


def _write_temp(src):
    fd, path = tempfile.mkstemp(suffix=".c", prefix="fpb_prof_")
    with os.fdopen(fd, "w") as f:
        f.write(src)
    return path


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def _parse_addrs(line):
    return {k: int(v, 16) for k, v in re.findall(r"(\w+)=0x([0-9a-fA-F]+)", line)}


def _required_keys(cnts):
    keys = ["n", "inside", "pflag", "wrap", "stop"]
    for c in cnts:
        keys += [c.key, c.key + "min", c.key + "max"]
    return keys


def _read_announcement(ctx, since, timeout, required):
    """Wait for a COMPLETE PFADDR line carrying every required key.

    A long announcement can arrive partially or be interleaved with other log
    lines; accepting a partial line used to leak a bare KeyError. Only accept a
    line that is newline-terminated and parses to all required keys, retrying
    until timeout (a deterministic, retryable error instead of a crash).
    """
    end = time.time() + timeout
    buf = ""
    cur = since
    rx = re.compile(r"PFADDR [^\r\n]*")
    while time.time() < end:
        ctx.check_abort()
        r = ctx.client.serial_read(since=cur, timeout=0.5)
        buf += r.get("raw_data", "")
        cur = r.get("raw_next", cur)
        for m in rx.finditer(buf):
            if buf[m.end() : m.end() + 1] not in ("\n", "\r"):
                continue  # line not fully arrived yet
            addrs = _parse_addrs(m.group(0))
            if all(k in addrs for k in required):
                return addrs, cur
        if len(buf) > 65536:
            buf = buf[-32768:]
        time.sleep(0.1)
    raise PluginError(
        "timeout", "PFADDR announcement not complete within %gs" % timeout
    )


# -- run flow ---------------------------------------------------------------


def _calibrate(ctx, p, cnts):
    """Null-ORIG wrapper on fl_cmd_ping: measures entry/wrapper overhead.

    Returns the average cycle cost of one empty wrapped call, or None if
    no hit was counted. The calibration patch is always drained/unpatched
    before the real patch goes in (cleanup covers the failure path too).
    """
    sym = ctx.resolve_symbol(CALIBRATION_TARGET)
    params = [("void* a0", "a0"), ("void* a1", "a1")]
    src = _render("int", params, sym["name"], sym["addr"], cnts, "mem", call_orig=False)
    path = _write_temp(src)
    state = {"slot": None, "inside": None, "stop": None, "done": False}

    def _clean():
        if state["slot"] is not None and not state["done"]:
            ctx.safe_unpatch(
                state["slot"],
                inside_addr=state["inside"],
                grace=p["grace"],
                stop_addr=state["stop"],
            )
            state["done"] = True

    ctx.on_cleanup(_clean)
    try:
        cur = ctx.serial_cursor()
        r = ctx.inject(CALIBRATION_TARGET, path)
        state["slot"] = r["slot"]
        # fl through exec would hang flexec; one-shot raw transactions only.
        # The null-ORIG wrapper replaces fl_cmd_ping's responder, so no
        # [FLOK]/[FLEND] is printed: rely on the [FLEXIT] exit marker.
        ctx.fl_oneshot("ping", expect_reply=False)
        addrs, cur = _read_announcement(
            ctx, cur, CAL_ANNOUNCE_TIMEOUT, _required_keys(cnts)
        )
        state["inside"] = addrs.get("inside")
        state["stop"] = addrs.get("stop")
        for _ in range(CALIBRATION_PINGS - 1):
            ctx.check_abort()
            ctx.fl_oneshot("ping", expect_reply=False)
        n = ctx.rd32(addrs["n"])
        total = ctx.rd32(addrs["cyc"])
        overhead = round(total / n, 2) if n else None
        ctx.step("calibrate", calls=n, overhead_estimate=overhead)
        ctx.safe_unpatch(
            state["slot"],
            inside_addr=state["inside"],
            grace=p["grace"],
            stop_addr=state["stop"],
        )
        state["done"] = True
        return overhead
    finally:
        _unlink(path)


def _collect(ctx, p, addrs):
    """Poll the patch calls counter until N hits or the duration expires."""
    want = p["calls"]
    end = time.time() + p["duration"]
    while True:
        ctx.check_abort()
        n = ctx.rd32(addrs["n"])
        if want > 0:
            if n >= want:
                return n
        elif time.time() >= end:
            return n
        time.sleep(POLL_INTERVAL)


def _read_stats(ctx, cnts, addrs, n):
    out = {}
    for c in cnts:
        k = c.key
        total = ctx.rd32(addrs[k])
        mn = ctx.rd32(addrs[k + "min"])
        mx = ctx.rd32(addrs[k + "max"])
        out[counters.RESULT_KEYS[c.metric]] = {
            "total": total,
            "avg": round(total / n, 2) if n else 0.0,
            "min": mn if n else None,
            "max": mx if n else None,
        }
    return out


def run(ctx, p):
    metrics = counters.parse_metrics(p["metrics"])
    report = p["report"]
    if report not in ("mem", "once", "each"):
        raise PluginError("bad_params", "report must be mem|once|each", got=report)
    trigger = p["trigger"].strip()
    if trigger.startswith("fl"):
        # Device-verified: exec "fl ..." enters the interactive loop, hangs
        # flexec and trips the watchdog. fl goes through ctx.fl_oneshot only.
        raise PluginError(
            "bad_params",
            "trigger must not start with 'fl' (fl via exec hangs the device); "
            "use a plain nsh command",
            trigger=trigger,
        )
    if p["calls"] < 0:
        raise PluginError("bad_params", "calls must be >= 0")
    if p["duration"] <= 0:
        raise PluginError("bad_params", "duration must be > 0")
    if p["grace"] < 0:
        raise PluginError("bad_params", "grace must be >= 0")
    if p["calibrate"] and "cycles" not in metrics:
        raise PluginError("bad_params", "calibrate requires 'cycles' in metrics")

    sym = ctx.resolve_symbol(p["target"])
    name, addr = sym["name"], sym["addr"]
    ret, params = _resolve_signature(ctx, p, name)
    cnts = counters.build_counters(metrics)

    # Save originals and configure counters; restore on every exit path.
    # Registered before setup so a partial setup is still rolled back.
    def _restore():
        for c in reversed(cnts):
            try:
                c.restore(ctx)
            except Exception as e:  # noqa: BLE001 - keep restoring the rest
                ctx.step("restore_error", counter=c.metric, error=str(e))

    ctx.on_cleanup(_restore)
    for c in cnts:
        c.setup(ctx)
    ctx.step("counters_configured", metrics=metrics)

    overhead = None
    if p["calibrate"]:
        overhead = _calibrate(ctx, p, cnts)

    src = _render(ret, params, name, addr, cnts, report, call_orig=True)
    path = _write_temp(src)
    ctx.on_cleanup(lambda: _unlink(path))
    state = {"slot": None, "inside": None, "stop": None, "done": False}

    def _clean():
        if state["slot"] is not None and not state["done"]:
            ctx.safe_unpatch(
                state["slot"],
                inside_addr=state["inside"],
                grace=p["grace"],
                stop_addr=state["stop"],
            )
            state["done"] = True

    cur = ctx.serial_cursor()
    r = ctx.inject(p["target"], path)
    state["slot"] = r["slot"]
    ctx.on_cleanup(_clean)

    # The trigger provokes the FIRST hit, so it must run before waiting for
    # the announcement. The cursor was taken before inject, so an early
    # announcement is still captured.
    if trigger:
        ctx.exec_cmd(trigger)
        ctx.step("trigger", cmd=trigger)

    try:
        addrs, cur = _read_announcement(
            ctx, cur, ANNOUNCE_TIMEOUT, _required_keys(cnts)
        )
    except PluginError as e:
        if e.code == "timeout":
            raise PluginError(
                "timeout",
                "Target %r was never called or its PFADDR announcement was "
                "incomplete within %gs; pass a --trigger command or provoke a "
                "natural call" % (name, ANNOUNCE_TIMEOUT),
                target=name,
            )
        raise
    state["inside"] = addrs.get("inside")
    state["stop"] = addrs.get("stop")
    ctx.step("announced", addrs={k: hex(v) for k, v in sorted(addrs.items())})

    _collect(ctx, p, addrs)

    if report == "once":
        ctx.wr32(addrs["pflag"], 1)
        try:
            m, cur = ctx.wait_marker(r"PFSTAT [^\r\n]*", PFSTAT_TIMEOUT, since=cur)
            ctx.step("pfstat", line=m.group(0))
        except PluginError as e:
            if e.code != "timeout":
                raise
            ctx.step(
                "pfstat_timeout",
                note="no further hit before timeout; stats come from mem-read",
            )

    n = ctx.rd32(addrs["n"])
    wrap = ctx.rd32(addrs["wrap"])
    result = {
        "calls": n,
        "metrics": _read_stats(ctx, cnts, addrs, n),
        "wrap_suspect": wrap,
        "overhead_estimate": overhead,
        "report": report,
    }
    notes = [
        "PMU/DWT counters are core-wide: preemption during ORIG attributes "
        "other tasks' events to this call; prefer min/avg over a single max."
    ]
    if overhead is None:
        notes.append(
            "overhead not calibrated: totals include debugmon entry + wrapper "
            "cost (pass calibrate=true to estimate it)"
        )
    if wrap > 0:
        notes.append(
            "wrap_suspect > 0: a 16-bit PMU delta exceeded 0xF000 and may have "
            "wrapped more than once; consider chained (32-bit) PMU counters"
        )
    if p["calls"] > 0:
        notes.append(
            "calls is 'at least N': collection stops at the first poll seeing "
            "n >= N, so a hot target overshoots (result.calls may exceed N); "
            "with report=once the PFSTAT line's n can differ from result.calls"
        )
    result["notes"] = notes
    ctx.step("collected", calls=n, wrap_suspect=wrap)
    return result
