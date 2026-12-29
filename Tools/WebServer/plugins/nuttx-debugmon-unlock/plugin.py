"""DebugMonitor unlock via the secure-world console.

Device-verified flow: enter cu toward the TEE console, wait for its prompt,
write the debug-authentication register, leave cu with two Ctrl-C, confirm
the exec channel is back. Idempotent; every failure path restores the
console instead of leaving it inside cu.
"""

import os
import tempfile
import time

from fpbinject.plugins_runtime.errors import PluginError

TEMPLATE = os.path.join(os.path.dirname(__file__), "templates", "probe_ping.c.in")


def _probe(ctx):
    """Side-effect-free inject+unpatch of fl_cmd_ping.

    True = unlocked, False = DebugMonitor locked, None = skipped (no ELF).
    Other inject errors propagate.
    """
    try:
        sym = ctx.resolve_symbol("fl_cmd_ping")
    except PluginError as e:
        if e.code in ("no_elf", "symbol_not_found"):
            ctx.step("probe_skipped", reason=e.code)
            return None
        raise
    with open(TEMPLATE, "r", encoding="utf-8") as f:
        src = f.read().replace("@ORIG@", "%08x" % sym["addr"])
    fd, path = tempfile.mkstemp(suffix=".c", prefix="fpb_probe_")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(src)
        r = ctx.client.inject("fl_cmd_ping", path, elf=ctx.elf_path)
        if not r.get("success"):
            err = r.get("error", "")
            if "DebugMonitor" in err:
                return False
            raise PluginError("inject_failed", err)
        ctx.safe_unpatch(r["slot"], grace=0.3)
        return True
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def _recover_console(ctx):
    """Best effort: leave cu and confirm the shell answers. Never raises."""
    ok = False
    try:
        ctx.serial_send_raw("\x03")
        time.sleep(0.4)
        ctx.serial_send_raw("\x03")
        time.sleep(1.0)
        r = ctx.client.exec_cmd("echo fpb_console_ok", timeout=5)
        ok = bool(r.get("success"))
    except Exception:
        ok = False
    ctx.step("console_recovery", exec_ok=ok)
    return ok


def run(ctx, p):
    reg = int(p["reg"], 0)
    val = p["val"]

    # 1. Idempotency: a successful probe means already unlocked.
    if p["probe"]:
        st = _probe(ctx)
        if st is True:
            ctx.step("already_unlocked")
            return {"already_unlocked": True, "probe_verified": True}

    # 2. Unlock sequence. The console must be restored on every exit path.
    entered = False
    before = after = None
    try:
        # cu is an nsh command: at the fl> interactive prompt it is ignored
        # (device-verified). Leave the fl loop first so cu reaches nsh.
        cur0 = ctx.serial_cursor()
        ctx.serial_send_raw("q\r")
        try:
            ctx.wait_marker(r"\[FLEXIT\]", 1.5, since=cur0)
        except PluginError:
            pass  # already at nsh (q is an unknown command there)
        time.sleep(0.5)  # let post-reset console output settle before entering cu
        cur = ctx.serial_cursor()
        ctx.serial_send_raw("cu -l %s\r" % p["tee_dev"])
        entered = True
        seen = False
        delay = 0.5
        for _ in range(max(1, p["prompt_retries"])):
            ctx.check_abort()
            ctx.serial_send_raw("\r")
            try:
                _, cur = ctx.wait_marker(r"tee>", 2.0, since=cur)
                seen = True
                break
            except PluginError as e:
                if e.code != "timeout":
                    raise
            time.sleep(delay)  # back off so a slow-booting console can catch up
            delay = min(delay * 1.5, 3.0)
        if not seen:
            tail = ""
            try:
                tail = ctx.client.serial_read_window(tail=600, max_bytes=600).get(
                    "data", ""
                )
            except Exception:
                tail = ""
            raise PluginError(
                "no_prompt",
                "No tee> prompt after %d retries; the console may still be "
                "booting, or another client is writing the serial. Recent "
                "serial tail: %r" % (p["prompt_retries"], tail[-300:]),
                serial_tail=tail[-300:],
            )
        ctx.step("tee_prompt")

        cur = ctx.serial_cursor()
        ctx.serial_send_raw("mw %x=%08x 4\r" % (reg, val))
        pat = r"0x%x\s*=\s*0x([0-9a-fA-F]+)\s*->\s*0x([0-9a-fA-F]+)" % reg
        m, _ = ctx.wait_marker(pat, 4.0, since=cur)
        before, after = int(m.group(1), 16), int(m.group(2), 16)
        ctx.step("reg_write", reg=hex(reg), before=hex(before), after=hex(after))
    finally:
        if entered:
            _recover_console(ctx)

    # 3. Verify: exec channel, then (optionally) a real probe injection.
    ctx.exec_cmd("echo fpb_unlock_ok", timeout=5)
    out = {
        "already_unlocked": False,
        "reg": hex(reg),
        "reg_before": hex(before) if before is not None else None,
        "reg_after": hex(after) if after is not None else None,
        "probe_verified": None,
    }
    if p["probe"]:
        st = _probe(ctx)
        out["probe_verified"] = st
        if st is False:
            raise PluginError(
                "verify_failed",
                "Register written but probe injection still reports DebugMonitor locked",
            )
    ctx.step("unlocked")
    return out
