"""Software breakpoints via hot-patch wrappers (nuttx-breakpoint).

A wrapper patch pauses the calling thread at the target function entry;
the host inspects the scene with the existing mem-read/exec CLI, then
releases the thread. Sessions are discrete JSON files so every sub-action
is a single non-interactive command with one JSON result (AI friendly).

Hard safety invariants (device-verified, design doc section 6.2):
- never unpatch while a thread is inside the patch: remove releases the
  thread first and drains through ctx.safe_unpatch(inside_addr=...);
- signatures are resolved, never guessed: nsh cmd_* builtins take three
  arguments, fl_cmd_* takes two, everything else needs DWARF or an
  explicit signature param;
- the pause loop yields the CPU via usleep and auto-resumes after a
  built-in timeout so a lost host cannot wedge the target task;
- fl commands go through ctx.fl_oneshot, never exec "fl ..." (watchdog).
"""

import json
import os
import re
import tempfile
import time
import uuid

from fpbinject.plugins_runtime.errors import PluginError

TEMPLATE = os.path.join(os.path.dirname(__file__), "templates", "wrap_pause.c.in")
ACTIONS = ("set", "wait", "status", "resume", "remove", "list")
ID_RE = re.compile(r"^bp-[0-9a-f]{8}$")
POLL_INTERVAL = 0.2
REMOVE_ANNOUNCE_TIMEOUT = 3.0
BACKLOG_BYTES = 16384

# Substrings of symbols the fl/console task is likely to call. Pausing any of
# them can lock the inspection channel (device-verified: console output path).
# Overridable with allow_console_target; extend with the deny_targets param.
CONSOLE_DENY = (
    "fl_cmd_",
    "fl_println",
    "fl_response",
    "fl_output",
    "fl_echo",
    "nuttx_output",
    "printf",
    "vprintf",
    "puts",
    "putchar",
    "up_putc",
    "up_lowputc",
    "uart_write",
    "serial_write",
    "console_write",
    "nxsem_",
    "sem_wait",
    "sem_post",
    "malloc",
    "free",
    "realloc",
)


def _bpaddr_re(slot):
    """Announcement pattern bound to one slot (session attribution)."""
    return (
        r"BPADDR slot=%d paused=0x([0-9a-fA-F]+) resume=0x([0-9a-fA-F]+) "
        r"hits=0x([0-9a-fA-F]+) inside=0x([0-9a-fA-F]+) stop=0x([0-9a-fA-F]+)" % slot
    )


# Words that can never be a parameter name (bare type declarators).
_TYPE_WORDS = {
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
}


# -- signature handling ------------------------------------------------------


def _split_params(text):
    """Split a parameter list on top-level commas (paren-aware)."""
    parts, depth, cur = [], 0, ""
    for ch in text:
        if ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


def _name_params(params):
    """Give every parameter a name; return (declarations, argument names)."""
    decls, names = [], []
    for i, raw in enumerate(params):
        p = re.sub(r"\s+", " ", raw).strip()
        fallback = "a%d" % i
        if "(*" in p:
            # Function pointer parameter: name goes inside the (*).
            names.append(fallback)
            decls.append(re.sub(r"\(\s*\*", "(*" + fallback, p, count=1))
            continue
        m = re.match(r"^(.*?)((?:\[[^\]]*\])+)$", p)
        base, suffix = (m.group(1), m.group(2)) if m else (p, "")
        words = base.replace("*", " ").split()
        if (
            len(words) >= 2
            and re.match(r"^[A-Za-z_]\w*$", words[-1])
            and words[-1] not in _TYPE_WORDS
        ):
            names.append(words[-1])
            decls.append(p)
        else:
            names.append(fallback)
            decls.append((base + " " + fallback + suffix).strip())
    return decls, names


def _parse_signature(sig):
    """Parse a C prototype into (return_type, param_decls, arg_names).

    Accepts 'ret name(params)' or a bare '(params)' list (int assumed).
    Returns None when the string is not a usable prototype.
    """
    sig = sig.strip().rstrip(";").strip()
    if sig.startswith("("):
        ret, inner = "int", sig[1 : sig.rfind(")")]
    else:
        m = re.match(r"^(.*?)\b([A-Za-z_]\w*)\s*\((.*)\)$", sig, re.S)
        if not m:
            return None
        ret, inner = m.group(1).strip() or "int", m.group(3).strip()
    params = [] if inner in ("", "void") else _split_params(inner)
    decls, names = _name_params(params)
    return ret, decls, names


def _dwarf_signature(ctx, name):
    """DWARF prototype for name, or None. Never guess.

    The symbols backend falls back to a bare name or 'name()' when it has
    no type information; both are rejected. A prototype for a different
    function (substring match in the backend) is rejected too.
    """
    sig = ctx.signature(name)
    if not sig or "(" not in sig:
        return None
    if re.match(r"^\s*%s\s*\(\s*\)\s*$" % re.escape(name), sig):
        return None
    m = re.match(r"^(.*?)\b([A-Za-z_]\w*)\s*\(.*\)$", sig.strip(), re.S)
    if not m or m.group(2) != name:
        return None
    return sig


def _resolve_signature(ctx, p, name):
    sig = (p.get("signature") or "").strip()
    if not sig:
        if name.startswith("cmd_"):
            # nsh builtins: device-verified three-argument convention.
            sig = "int %s(void *vtbl, int argc, char **argv)" % name
        elif name.startswith("fl_cmd_"):
            sig = "int %s(void *a, void *b)" % name
        else:
            sig = _dwarf_signature(ctx, name) or ""
    if not sig:
        raise PluginError(
            "no_signature",
            "No signature for %r; pass an explicit 'signature' prototype" % name,
            target=name,
        )
    parsed = _parse_signature(sig)
    if parsed is None:
        raise PluginError(
            "no_signature", "Cannot parse signature %r" % sig, target=name
        )
    return parsed


# -- wrapper generation ------------------------------------------------------


def _render(name, ret, decls, args, orig_addr, usleep_addr, auto_resume_ms):
    with open(TEMPLATE, "r", encoding="utf-8") as f:
        src = f.read()
    if ret == "void":
        orig_decl, ret_stmt = "", "return;"
    else:
        orig_decl, ret_stmt = ret + " r = ", "return r;"
    repl = {
        "@NAME@": name,
        "@RET@": ret,
        "@PARAMS@": ", ".join(decls) if decls else "void",
        "@ARGS@": ", ".join(args),
        "@ORIG@": "%08x" % (orig_addr & ~1),
        "@USLEEP@": "%08x" % (usleep_addr & ~1),
        "@AUTO_RESUME_MS@": str(auto_resume_ms),
        "@ORIG_DECL@": orig_decl,
        "@RETURN@": ret_stmt,
    }
    for key, val in repl.items():
        src = src.replace(key, val)
    return src


# -- session persistence -----------------------------------------------------


def _session_dir(p):
    return p.get("session_dir") or os.path.join(
        os.path.expanduser("~"), ".fpbinject", "bp-sessions"
    )


def _ensure_dir(p, ctx):
    """Resolve the session dir, falling back to a temp dir if not writable.

    Called before any injection so a read-only HOME fails (or falls back)
    before the device is touched, not after.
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
        fb = tempfile.mkdtemp(prefix="fpb-bp-sessions-")
        ctx.step(
            "session_dir_fallback",
            requested=d,
            fallback=fb,
            warning="session dir not writable; using a temp dir (sessions are lost on exit)",
        )
        return fb


def _device_boot(ctx):
    try:
        info = ctx.info()
    except Exception:
        return None
    return info.get("device_build_time") or info.get("info", {}).get("build_time")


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
        raise PluginError("bad_params", "Unknown breakpoint session %r" % sid)


def _parse_bpaddr(m):
    keys = ("paused", "resume", "hits", "inside", "stop")
    return {k: int(m.group(i), 16) for i, k in enumerate(keys, 1)}


def _announcement(ctx, sess, timeout):
    """Find this session's BPADDR announcement.

    The target may hit between set and wait, leaving the announcement in
    the ring buffer before wait starts; search the recent backlog first,
    then wait for new output. The slot number in the announcement attributes
    it to this session even with concurrent breakpoints.
    """
    pat = _bpaddr_re(sess["slot"])
    try:
        w = ctx.client.serial_read_window(tail=BACKLOG_BYTES, max_bytes=BACKLOG_BYTES)
        matches = list(re.finditer(pat, w.get("data", "")))
        if matches:
            return _parse_bpaddr(matches[-1])
    except Exception:
        pass
    m, _ = ctx.wait_marker(pat, timeout)
    return _parse_bpaddr(m)


def _check_server(ctx, sess):
    url = sess.get("server_url") or ""
    cur = _server_url(ctx)
    if url and cur and url != cur:
        raise PluginError(
            "bad_params",
            "Session belongs to server %s, current server is %s" % (url, cur),
            id=sess["id"],
        )


def _server_url(ctx):
    url = getattr(ctx.client, "base_url", "")
    if not url:
        url = getattr(getattr(ctx.client, "_proxy", None), "base_url", "")
    return url or ""


# -- actions -----------------------------------------------------------------


def _set(ctx, p, d):
    target = p.get("target") or ""
    if not target:
        raise PluginError("bad_params", "action=set requires 'target'")
    auto_resume = float(p.get("auto_resume") or 0.0)
    if auto_resume <= 0:
        raise PluginError("bad_params", "auto_resume must be > 0 seconds")
    d = _ensure_dir(p, ctx)  # before injection: fail/fallback before touching device

    sym = ctx.resolve_symbol(target)
    name, addr = sym["name"], sym["addr"]
    deny = list(CONSOLE_DENY)
    deny += [t.strip() for t in (p.get("deny_targets") or "").split(",") if t.strip()]
    hit = next((t for t in deny if t in name), None)
    if hit:
        if not p.get("allow_console_target"):
            raise PluginError(
                "bad_params",
                "Target %r matches console-reachable pattern %r; pausing it may "
                "lock the inspection channel (the fl/console task calls it). "
                "Pass allow_console_target=true to override." % (name, hit),
                target=name,
                pattern=hit,
            )
        ctx.step(
            "console_target_warning",
            target=name,
            pattern=hit,
            warning="pausing a console-reachable function may block exec/fl inspection",
        )

    ret, decls, args = _resolve_signature(ctx, p, name)
    try:
        usleep_addr = ctx.resolve_symbol("usleep")["addr"]
    except PluginError as e:
        raise PluginError(
            e.code, "usleep symbol is required for the pause loop: " + e.message
        )

    src = _render(name, ret, decls, args, addr, usleep_addr, int(auto_resume * 1000))
    fd, path = tempfile.mkstemp(suffix=".c", prefix="fpb_bp_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(src)
        r = ctx.inject("%s@0x%08x" % (name, addr), path)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass

    sid = "bp-" + uuid.uuid4().hex[:8]
    sess = {
        "id": sid,
        "target": name,
        "target_addr": hex(addr),
        "slot": r.get("slot"),
        "state": "armed",
        "created_at": time.time(),
        "server_url": _server_url(ctx),
        # Flag addresses are announced by the patch on the first hit only.
        "addrs": {},
        "auto_resume": auto_resume,
        "device_build_time": _device_boot(ctx),
    }
    _save(d, sess)
    ctx.step("armed", id=sid, slot=sess["slot"], target=name)
    return {
        "id": sid,
        "slot": sess["slot"],
        "state": "armed",
        "target_addr": hex(addr),
    }


def _wait(ctx, p, d):
    sess = _load(d, p.get("id"))
    _check_server(ctx, sess)
    timeout = float(p.get("timeout") or 60.0)
    deadline = time.time() + timeout
    if not sess["addrs"]:
        sess["addrs"] = _announcement(ctx, sess, max(0.1, deadline - time.time()))
        _save(d, sess)
        ctx.step(
            "bpaddr", id=sess["id"], **{k: hex(v) for k, v in sess["addrs"].items()}
        )
    a = sess["addrs"]
    while time.time() < deadline:
        ctx.check_abort()
        if ctx.rd32(a["paused"]) == 1:
            sess["state"] = "paused"
            _save(d, sess)
            hits = ctx.rd32(a["hits"])
            ctx.step("paused", id=sess["id"], hits=hits)
            return {
                "id": sess["id"],
                "state": "paused",
                "hits": hits,
                "paused_addr": hex(a["paused"]),
                "resume_addr": hex(a["resume"]),
            }
        time.sleep(POLL_INTERVAL)
    raise PluginError(
        "timeout",
        "Breakpoint %s not hit within %ss" % (sess["id"], timeout),
        id=sess["id"],
    )


def _status(ctx, p, d):
    sess = _load(d, p.get("id"))
    _check_server(ctx, sess)
    out = {
        "id": sess["id"],
        "state": sess["state"],
        "target": sess["target"],
        "slot": sess["slot"],
    }
    if sess["addrs"]:
        a = sess["addrs"]
        out["paused"] = ctx.rd32(a["paused"])
        out["hits"] = ctx.rd32(a["hits"])
        out["inside"] = ctx.rd32(a["inside"])
    return out


def _resume(ctx, p, d):
    sess = _load(d, p.get("id"))
    _check_server(ctx, sess)
    if not sess["addrs"]:
        raise PluginError(
            "bad_params",
            "Breakpoint has not hit yet; flag addresses are unknown",
            id=sess["id"],
        )
    a = sess["addrs"]
    ctx.wr32(a["resume"], 1)
    sess["state"] = "resumed"
    _save(d, sess)
    hits = ctx.rd32(a["hits"])
    ctx.step("resumed", id=sess["id"], hits=hits)
    return {"id": sess["id"], "state": "resumed", "hits": hits}


def _remove(ctx, p, d):
    sess = _load(d, p.get("id"))
    _check_server(ctx, sess)
    if not sess["addrs"]:
        # Never hit yet: give the announcement a short grace window so a
        # concurrently hitting thread is still drained through its counter.
        try:
            sess["addrs"] = _announcement(ctx, sess, REMOVE_ANNOUNCE_TIMEOUT)
            _save(d, sess)
        except PluginError as e:
            if e.code != "timeout":
                raise
            ctx.step("no_hit_before_remove", id=sess["id"])
    inside = None
    release = None
    diag = None
    if sess["addrs"]:
        a = sess["addrs"]
        # Gate new hits FIRST (stop=1), then release the paused thread through
        # the drain's release_addr. Writing resume before stop lets a hot-path
        # target re-pause and clear resume again (device-verified race).
        ctx.wr32(a["stop"], 1)
        sess["state"] = "resumed"
        _save(d, sess)
        inside = a["inside"]
        release = a["resume"]
        diag = {"paused": a["paused"], "resume": a["resume"], "stop": a["stop"]}
    # unsafe_state keeps the session file so the caller can retry removal.
    ctx.safe_unpatch(
        sess["slot"],
        inside_addr=inside,
        stop_addr=sess["addrs"].get("stop") if sess["addrs"] else None,
        release_addr=release,
        diag_addrs=diag,
        grace=0.5,
        timeout=15.0,
    )
    try:
        os.unlink(os.path.join(d, sess["id"] + ".json"))
    except OSError:
        pass
    ctx.step("removed", id=sess["id"])
    return {"id": sess["id"], "removed": True}


def _list(ctx, d):
    out = []
    info = None
    try:
        info = ctx.info()
    except Exception:
        info = None
    cur_boot = None
    occupied = set()
    if info is not None:
        cur_boot = info.get("device_build_time") or info.get("info", {}).get(
            "build_time"
        )
        occupied = {
            s.get("id")
            for s in info.get("info", {}).get("slots", [])
            if s.get("occupied")
        }
    if os.path.isdir(d):
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".json"):
                continue
            try:
                with open(os.path.join(d, fn), "r", encoding="utf-8") as f:
                    s = json.load(f)
            except (OSError, ValueError):
                continue
            rec = {k: s.get(k) for k in ("id", "target", "state", "slot", "created_at")}
            if info is None:
                rec["stale"] = None  # device unreachable: cannot verify
            else:
                boot = s.get("device_build_time")
                rebooted = bool(boot and cur_boot and boot != cur_boot)
                rec["stale"] = rebooted or (s.get("slot") not in occupied)
            out.append(rec)
    return {"sessions": out, "count": len(out)}


def run(ctx, p):
    action = p.get("action") or ""
    if action not in ACTIONS:
        raise PluginError(
            "bad_params", "Unknown action %r" % action, actions=list(ACTIONS)
        )
    d = _session_dir(p)
    if action == "set":
        return _set(ctx, p, d)
    if action == "wait":
        return _wait(ctx, p, d)
    if action == "status":
        return _status(ctx, p, d)
    if action == "resume":
        return _resume(ctx, p, d)
    if action == "remove":
        return _remove(ctx, p, d)
    return _list(ctx, d)
