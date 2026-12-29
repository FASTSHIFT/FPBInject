"""Temporary MPU guard regions, programmed via an injected wrapper.

Installs a guard region (no-access / read-only) to turn silent memory
corruption into an explicit MemManage fault, then decodes fault status and
restores the MPU on removal.

Device-verified safety rules:
- host mem-write of MPU registers issues no DSB/ISB and faults the device, so
  the actual RNR/RBAR/RASR update runs inside an injected fl_cmd_ping wrapper
  that masks interrupts, writes the registers, DSB+ISB, restores PRIMASK;
- the MPU is actively used by the firmware, so install scans every region's
  RASR.ENABLE and picks a FREE index; it never overwrites an in-use region;
- guarding address 0 (NULL page) faults this device, and a no-access guard over
  the vector table blocks interrupt fetch; both are refused unless forced;
- the programmer wrapper stays injected for the session; remove disables the
  region through the mailbox, then drains and unpatches the wrapper.

A guarded access faults the device (the point); NuttX may panic/reboot, so a
session can disappear after a real hit. Pair with a fault decoder.
"""

import json
import os
import re
import tempfile
import time
import uuid

from fpbinject.plugins_runtime.errors import PluginError

MPU_TYPE = 0xE000ED90
MPU_CTRL = 0xE000ED94
MPU_RNR = 0xE000ED98
MPU_RBAR = 0xE000ED9C
MPU_RASR = 0xE000EDA0
SCB_CFSR = 0xE000ED28
SCB_HFSR = 0xE000ED2C
SCB_MMFAR = 0xE000ED34
SCB_BFAR = 0xE000ED38
SCB_VTOR = 0xE000ED08
VECTOR_TABLE_SPAN = 0x400

PROGRAMMER_TARGET = "fl_cmd_ping"
TEMPLATE = os.path.join(os.path.dirname(__file__), "templates", "mpu_prog.c.in")
MPUMB_RE = (
    r"MPUMB op=0x([0-9a-fA-F]+) region=0x([0-9a-fA-F]+) rbar=0x([0-9a-fA-F]+) "
    r"rasr=0x([0-9a-fA-F]+) done=0x([0-9a-fA-F]+) inside=0x([0-9a-fA-F]+) "
    r"stop=0x([0-9a-fA-F]+)"
)
MB_KEYS = ("op", "region", "rbar", "rasr", "done", "inside", "stop")

AP = {"no-access": 0, "read-only": 6, "read-write": 3}
ATTRS = (1 << 17) | (1 << 16)  # normal, non-shareable, cacheable (C=1, B=1)
ACTIONS = ("inventory", "install", "status", "remove", "list")
ID_RE = re.compile(r"^mg-[0-9a-f]{8}$")
INJECT_RETRIES = 3


def _nregions(ctx):
    return (ctx.rd32(MPU_TYPE) >> 8) & 0xFF


def _scan(ctx):
    n = _nregions(ctx)
    rnr_orig = ctx.rd32(MPU_RNR)
    regions = {}
    for i in range(n):
        ctx.wr32(MPU_RNR, i)
        rbar = ctx.rd32(MPU_RBAR)
        rasr = ctx.rd32(MPU_RASR)
        en = rasr & 1
        size_enc = (rasr >> 1) & 0x1F
        regions[i] = {
            "rbar": rbar,
            "rasr": rasr,
            "enabled": bool(en),
            "base": rbar & 0xFFFFFFE0,
            "size": 1 << (size_enc + 1) if en else 0,
        }
    ctx.wr32(MPU_RNR, rnr_orig)
    return regions, rnr_orig


def _session_dir(p):
    return p.get("session_dir") or os.path.join(
        os.path.expanduser("~"), ".fpbinject", "mpu-sessions"
    )


def _ensure_dir(p, ctx):
    """Resolve the session dir, falling back to a temp dir if not writable.

    Called before injection so a read-only HOME fails/falls back before the
    device is touched.
    """
    d = _session_dir(p)
    try:
        os.makedirs(d, exist_ok=True)
        probe = os.path.join(d, ".wprobe")
        with open(probe, "w") as f:
            f.write("x")
        os.unlink(probe)
        return d
    except OSError:
        fb = tempfile.mkdtemp(prefix="fpb-mpu-sessions-")
        ctx.step(
            "session_dir_fallback",
            requested=d,
            fallback=fb,
            warning="session dir not writable; using a temp dir (sessions are lost on exit)",
        )
        return fb


def _save(d, sess):
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, sess["id"] + ".json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sess, f, indent=2)
    os.replace(tmp, path)


def _load(d, sid):
    if not sid or not ID_RE.match(sid):
        raise PluginError("bad_params", "Missing or malformed param 'id'")
    try:
        with open(os.path.join(d, sid + ".json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        raise PluginError("bad_params", "Unknown MPU session %r" % sid)


def _server_url(ctx):
    url = getattr(ctx.client, "base_url", "")
    if not url:
        url = getattr(getattr(ctx.client, "_proxy", None), "base_url", "")
    return url or ""


def _check_server(ctx, sess):
    url = sess.get("server_url") or ""
    cur = _server_url(ctx)
    if url and cur and url != cur:
        raise PluginError(
            "bad_params",
            "Session belongs to server %s, current server is %s" % (url, cur),
            id=sess["id"],
        )


def _overlap(regions, idx, base, size):
    lo, hi = base, base + size
    return [
        i
        for i, r in regions.items()
        if i != idx and r["enabled"] and r["base"] < hi and lo < r["base"] + r["size"]
    ]


def _inject_programmer(ctx):
    sym = ctx.resolve_symbol(PROGRAMMER_TARGET)
    with open(TEMPLATE, "r", encoding="utf-8") as f:
        src = f.read().replace("@ORIG@", "%08x" % sym["addr"])
    fd, path = tempfile.mkstemp(suffix=".c", prefix="fpb_mpu_")
    with os.fdopen(fd, "w") as f:
        f.write(src)
    try:
        last = None
        for _ in range(INJECT_RETRIES):
            try:
                return ctx.inject(PROGRAMMER_TARGET, path)
            except PluginError as e:
                last = e
                time.sleep(0.5)
        raise last
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def _mailbox(ctx, cur):
    m, _ = ctx.wait_marker(MPUMB_RE, 15.0, since=cur)
    return {k: int(m.group(i), 16) for i, k in enumerate(MB_KEYS, 1)}


def _program(ctx, mb, region, rbar, rasr, op):
    ctx.wr32(mb["region"], region)
    ctx.wr32(mb["rbar"], rbar)
    ctx.wr32(mb["rasr"], rasr)
    ctx.wr32(mb["op"], op)
    ctx.fl_oneshot("ping")
    return ctx.rd32(mb["done"])


def _region_rasr(ctx, region):
    rnr = ctx.rd32(MPU_RNR)
    ctx.wr32(MPU_RNR, region)
    rasr = ctx.rd32(MPU_RASR)
    ctx.wr32(MPU_RNR, rnr)
    return rasr


def _inventory(ctx):
    regions, _ = _scan(ctx)
    return {
        "ctrl": hex(ctx.rd32(MPU_CTRL)),
        "regions": [
            {
                "index": i,
                "enabled": r["enabled"],
                "base": hex(r["base"]) if r["enabled"] else None,
                "size": r["size"] if r["enabled"] else None,
                "rasr": hex(r["rasr"]),
            }
            for i, r in sorted(regions.items())
        ],
        "free": [i for i, r in sorted(regions.items()) if not r["enabled"]],
    }


def _install(ctx, p, d):
    if not p["addr"]:
        raise PluginError("bad_params", "action=install requires 'addr'")
    try:
        addr = int(p["addr"], 0)
    except ValueError:
        raise PluginError("bad_params", "addr must be an integer (hex ok)")
    size = p["size"]
    if size < 32 or (size & (size - 1)) != 0:
        raise PluginError("bad_params", "size must be a power of two >= 32")
    if size > (1 << 32):
        raise PluginError("bad_params", "size too large")
    if addr % size != 0:
        raise PluginError(
            "bad_params", "addr %s must be aligned to size %d" % (hex(addr), size)
        )
    access = p["access"]
    if access not in AP:
        raise PluginError("bad_params", "access must be one of %s" % sorted(AP))
    force = bool(p.get("force"))
    d = _ensure_dir(p, ctx)  # before injection: fail/fallback before touching device

    # Hazard guards (device-verified): NULL page and the vector table.
    if addr < size and not force:  # guard covers address 0
        raise PluginError(
            "unsafe_state",
            "guard covers the NULL page (addr 0), which faults this device; "
            "pass force=true to override",
        )
    if access == "no-access":
        vtor = ctx.rd32(SCB_VTOR)
        if addr < vtor + VECTOR_TABLE_SPAN and vtor < addr + size and not force:
            raise PluginError(
                "unsafe_state",
                "no-access guard covers the vector table (VTOR=%s); "
                "blocking vector fetch faults interrupt entry" % hex(vtor),
                vtor=hex(vtor),
            )

    regions, rnr_orig = _scan(ctx)
    want = p["region"]
    if want >= 0:
        if want not in regions:
            raise PluginError("bad_params", "region %d out of range" % want)
        if regions[want]["enabled"]:
            raise PluginError(
                "unsafe_state", "region %d is in use; refusing to overwrite" % want
            )
        idx = want
    else:
        free = [i for i, r in sorted(regions.items()) if not r["enabled"]]
        if not free:
            raise PluginError("no_slots", "No free MPU region")
        idx = free[0]
    hits = _overlap(regions, idx, addr, size)
    if hits:
        ctx.step(
            "overlap_warning",
            region=idx,
            overlaps=hits,
            warning="guard overlaps enabled regions; higher index wins",
        )

    size_enc = size.bit_length() - 2
    rasr = 1 | (size_enc << 1) | (AP[access] << 24) | ATTRS
    if p["xn"]:
        rasr |= 1 << 28

    cur = ctx.serial_cursor()
    inj = _inject_programmer(ctx)
    slot = inj["slot"]
    state = {
        "slot": slot,
        "mb": None,
        "programmed": False,
        "region": idx,
        "committed": False,
    }

    def _clean():
        if state["committed"]:
            return
        if state["mb"] is not None:
            if state["programmed"]:
                try:
                    _program(ctx, state["mb"], state["region"], 0, 0, 2)
                except Exception as e:  # noqa: BLE001
                    ctx.step("cleanup_error", error=str(e))
            try:
                ctx.safe_unpatch(
                    state["slot"],
                    inside_addr=state["mb"]["inside"],
                    stop_addr=state["mb"]["stop"],
                    grace=0.5,
                )
            except Exception as e:  # noqa: BLE001
                ctx.step("cleanup_error", error=str(e))

    ctx.on_cleanup(_clean)
    ctx.fl_oneshot("ping")  # first hit announces the mailbox
    mb = _mailbox(ctx, cur)
    state["mb"] = mb

    done = _program(ctx, mb, idx, addr & 0xFFFFFFE0, rasr, 1)
    if done != 1:
        raise PluginError("device_error", "MPU install did not complete", done=done)
    readback = _region_rasr(ctx, idx)
    if not (readback & 1):
        raise PluginError(
            "device_error", "MPU region did not enable", readback=hex(readback)
        )
    state["programmed"] = True

    sid = "mg-" + uuid.uuid4().hex[:8]
    sess = {
        "id": sid,
        "slot": slot,
        "region": idx,
        "addr": hex(addr),
        "size": size,
        "access": access,
        "xn": bool(p["xn"]),
        "rasr": hex(rasr),
        "rnr_orig": rnr_orig,
        "mailbox": mb,
        "state": "active",
        "created_at": time.time(),
        "server_url": _server_url(ctx),
    }
    _save(d, sess)
    state["committed"] = True  # session owns region + programmer; skip cleanup
    ctx.step("installed", id=sid, region=idx, addr=hex(addr), size=size)
    return {
        "id": sid,
        "region": idx,
        "addr": hex(addr),
        "size": size,
        "access": access,
        "state": "active",
    }


def _status(ctx, p, d):
    sess = _load(d, p["id"])
    _check_server(ctx, sess)
    rasr = _region_rasr(ctx, sess["region"])
    cfsr = ctx.rd32(SCB_CFSR)
    return {
        "id": sess["id"],
        "region": sess["region"],
        "enabled": bool(rasr & 1),
        "rasr": hex(rasr),
        "cfsr": hex(cfsr),
        "hfsr": hex(ctx.rd32(SCB_HFSR)),
        "memmanage_fault": bool(cfsr & 0xFF),
        "busfault": bool(cfsr & 0xFF00),
        # MMFAR/BFAR hold historical values; only meaningful when the matching
        # fault flag is set, so return null otherwise to avoid misreading.
        "mmfar": hex(ctx.rd32(SCB_MMFAR)) if (cfsr & 0xFF) else None,
        "bfar": hex(ctx.rd32(SCB_BFAR)) if (cfsr & 0xFF00) else None,
    }


def _remove(ctx, p, d):
    sess = _load(d, p["id"])
    _check_server(ctx, sess)
    mb = sess["mailbox"]
    done = _program(ctx, mb, sess["region"], 0, 0, 2)
    if done != 2:
        raise PluginError("device_error", "MPU remove did not complete", done=done)
    ctx.safe_unpatch(
        sess["slot"], inside_addr=mb["inside"], stop_addr=mb["stop"], grace=0.5
    )
    try:
        os.unlink(os.path.join(d, sess["id"] + ".json"))
    except OSError:
        pass
    ctx.step("removed", id=sess["id"], region=sess["region"])
    return {"id": sess["id"], "removed": True, "region": sess["region"]}


def _list(d):
    out = []
    if os.path.isdir(d):
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".json"):
                continue
            try:
                with open(os.path.join(d, fn), "r", encoding="utf-8") as f:
                    s = json.load(f)
            except (OSError, ValueError):
                continue
            out.append({k: s.get(k) for k in ("id", "region", "addr", "size", "state")})
    return {"sessions": out, "count": len(out)}


def run(ctx, p):
    action = p.get("action") or ""
    if action not in ACTIONS:
        raise PluginError(
            "bad_params", "Unknown action %r" % action, actions=list(ACTIONS)
        )
    d = _session_dir(p)
    if action == "inventory":
        return _inventory(ctx)
    if action == "install":
        return _install(ctx, p, d)
    if action == "status":
        return _status(ctx, p, d)
    if action == "remove":
        return _remove(ctx, p, d)
    return _list(d)
