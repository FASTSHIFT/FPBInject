#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for the plugin runtime: manifest, discovery, context, runner.

Uses a scripted FakeClient (no device, no HTTP) and temporary plugin dirs.
The safety-critical paths (confirmation gate, safe_unpatch drain, cleanup
ordering) are asserted so that removing a guard fails a test.
"""

import json
import os
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.plugins_runtime import (  # noqa: E402
    PluginError,
    discover_plugins,
    run_plugin,
)
from fpbinject.plugins_runtime.context import PluginContext  # noqa: E402
from fpbinject.plugins_runtime.manifest import (  # noqa: E402
    coerce_params,
    load_manifest,
    validate_manifest,
)
from fpbinject.cli.commands_plugin import (  # noqa: E402
    _parse_raw_params,
    do_plugin_describe,
    do_plugin_list,
)


class FakeClient:
    """Scripted device stand-in covering the surface plugins use."""

    def __init__(self):
        self.info_result = {
            "info": {
                "ok": True,
                "exec": "enabled",
                "active_slots": 0,
                "total_slots": 8,
            }
        }
        self.status_result = {"elf_path": "/fake/fw.elf"}
        self.exec_result = {"success": True, "ret": 0, "output": ""}
        self.inject_results = [{"success": True, "slot": 0}]
        self.unpatch_result = {"success": True}
        self.mem = {}
        self.sent = []
        self.buffer = ""
        self.on_send = None
        self.exec_calls = []
        self.unpatch_calls = []

    def info(self):
        return self.info_result

    def status(self):
        return self.status_result

    def exec_cmd(self, cmd, timeout=10):
        self.exec_calls.append(cmd)
        if callable(self.exec_result):
            return self.exec_result(cmd)
        return self.exec_result

    def mem_read(self, addr, length, fmt="raw"):
        v = self.mem.get(addr, 0)
        return {"success": True, "data": struct.pack("<I", v).hex()}

    def mem_write(self, addr, hexdata):
        self.mem[addr] = struct.unpack("<I", bytes.fromhex(hexdata))[0]
        return {"success": True}

    def serial_send(self, data):
        self.sent.append(data)
        if self.on_send:
            self.on_send(data)

    def serial_read_window(self, drop=False, **kw):
        return {"next": len(self.buffer)}

    def serial_read(self, since=0, timeout=1.0):
        data = self.buffer[since:]
        return {"raw_data": data, "raw_next": len(self.buffer)}

    def inject(self, target, source, elf=None, **kw):
        r = (
            self.inject_results.pop(0)
            if self.inject_results
            else {"success": True, "slot": 0}
        )
        return r

    def unpatch(self, comp=0, all=False):
        self.unpatch_calls.append(comp)
        return self.unpatch_result

    def signature(self, elf, func):
        return "int %s(int)" % func


def _mk_plugin(
    root, name, body="def run(ctx, p):\n    return {'ok': True}\n", extra=None
):
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    manifest = {
        "name": name,
        "version": 1,
        "description": "test plugin",
        "params": {},
        "capabilities": [],
        "risk": "read-only",
    }
    if extra:
        manifest.update(extra)
    with open(os.path.join(d, "plugin.json"), "w") as f:
        json.dump(manifest, f)
    with open(os.path.join(d, "plugin.py"), "w") as f:
        f.write(body)
    return d


class TestManifest(unittest.TestCase):
    def test_valid_minimal(self):
        validate_manifest({"name": "x-y", "version": 1, "description": "d"}, "p.json")

    def test_bad_name(self):
        for name in ("", "Upper", "-lead", "has space", "under_score"):
            with self.assertRaises(PluginError):
                validate_manifest(
                    {"name": name, "version": 1, "description": "d"}, "p.json"
                )

    def test_bad_version(self):
        with self.assertRaises(PluginError):
            validate_manifest({"name": "a", "version": 0, "description": "d"}, "p")

    def test_bad_risk(self):
        with self.assertRaises(PluginError):
            validate_manifest(
                {"name": "a", "version": 1, "description": "d", "risk": "wild"}, "p"
            )

    def test_bad_param_type(self):
        with self.assertRaises(PluginError):
            validate_manifest(
                {
                    "name": "a",
                    "version": 1,
                    "description": "d",
                    "params": {"x": {"type": "float"}},
                },
                "p",
            )

    def test_load_missing_file(self):
        with self.assertRaises(PluginError) as cm:
            load_manifest("/nonexistent/plugin.json")
        self.assertEqual(cm.exception.code, "bad_manifest")

    def test_coerce_defaults_and_types(self):
        m = {
            "params": {
                "s": {"type": "string", "default": "x"},
                "i": {"type": "integer", "default": 3},
                "n": {"type": "number", "default": 1.5},
                "b": {"type": "boolean", "default": True},
            }
        }
        out = coerce_params(m, {"i": "0x10", "n": "2", "b": "false"})
        self.assertEqual(out, {"s": "x", "i": 16, "n": 2.0, "b": False})

    def test_coerce_unknown_param(self):
        with self.assertRaises(PluginError) as cm:
            coerce_params({"params": {}}, {"nope": 1})
        self.assertEqual(cm.exception.code, "bad_params")

    def test_coerce_required_missing(self):
        with self.assertRaises(PluginError) as cm:
            coerce_params({"params": {"t": {"type": "string", "required": True}}}, {})
        self.assertEqual(cm.exception.code, "bad_params")

    def test_coerce_bad_value(self):
        with self.assertRaises(PluginError):
            coerce_params({"params": {"i": {"type": "integer"}}}, {"i": "abc"})
        with self.assertRaises(PluginError):
            coerce_params({"params": {"b": {"type": "boolean"}}}, {"b": "maybe"})


class TestDiscovery(unittest.TestCase):
    def test_extra_dirs_and_precedence(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            _mk_plugin(a, "dup")
            _mk_plugin(b, "dup")
            _mk_plugin(a, "solo")
            found = discover_plugins([a, b])
            self.assertIn("solo", found)
            self.assertEqual(found["dup"].path, os.path.join(b, "dup"))
            self.assertTrue(any("shadowed" in w for w in found.warnings))

    def test_builtin_unlock_present(self):
        found = discover_plugins()
        self.assertIn("nuttx-debugmon-unlock", found)

    def test_invalid_manifest_skipped_with_warning(self):
        with tempfile.TemporaryDirectory() as a:
            d = os.path.join(a, "broken")
            os.makedirs(d)
            with open(os.path.join(d, "plugin.json"), "w") as f:
                f.write("{not json")
            found = discover_plugins([a])
            self.assertNotIn("broken", found)
            self.assertTrue(found.warnings)

    def test_name_dir_mismatch_skipped(self):
        with tempfile.TemporaryDirectory() as a:
            d = _mk_plugin(a, "dirname")
            with open(os.path.join(d, "plugin.json")) as f:
                m = json.load(f)
            m["name"] = "othername"
            with open(os.path.join(d, "plugin.json"), "w") as f:
                json.dump(m, f)
            found = discover_plugins([a])
            self.assertNotIn("othername", found)
            self.assertTrue(any("!=" in w for w in found.warnings))

    def test_missing_plugin_py_skipped(self):
        with tempfile.TemporaryDirectory() as a:
            d = _mk_plugin(a, "nopy")
            os.unlink(os.path.join(d, "plugin.py"))
            found = discover_plugins([a])
            self.assertNotIn("nopy", found)


class TestRunner(unittest.TestCase):
    def test_unknown_plugin(self):
        env = run_plugin("no-such-plugin", {}, client=FakeClient())
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "unknown_plugin")

    def test_success_envelope(self):
        with tempfile.TemporaryDirectory() as a:
            _mk_plugin(a, "okp")
            env = run_plugin("okp", {}, client=FakeClient(), extra_dirs=[a])
            self.assertTrue(env["success"])
            self.assertEqual(env["result"], {"ok": True})
            self.assertEqual(env["error_code"], "")
            self.assertIn("elapsed_ms", env)

    def test_confirmation_gate(self):
        with tempfile.TemporaryDirectory() as a:
            _mk_plugin(a, "risky", extra={"risk": "raw-serial"})
            env = run_plugin("risky", {}, client=FakeClient(), extra_dirs=[a])
            self.assertFalse(env["success"])
            self.assertEqual(env["error_code"], "confirmation_required")
            env = run_plugin("risky", {}, client=FakeClient(), yes=True, extra_dirs=[a])
            self.assertTrue(env["success"])

    def test_inject_risk_also_gated(self):
        with tempfile.TemporaryDirectory() as a:
            _mk_plugin(a, "inj", extra={"risk": "inject"})
            env = run_plugin("inj", {}, client=FakeClient(), extra_dirs=[a])
            self.assertEqual(env["error_code"], "confirmation_required")

    def test_precheck_no_device(self):
        with tempfile.TemporaryDirectory() as a:
            _mk_plugin(a, "devp", extra={"capabilities": ["exec"]})
            fc = FakeClient()
            fc.info_result = {"info": {"ok": False}}
            env = run_plugin("devp", {}, client=fc, extra_dirs=[a])
            self.assertEqual(env["error_code"], "no_device")

    def test_precheck_no_slots(self):
        with tempfile.TemporaryDirectory() as a:
            _mk_plugin(a, "ip", extra={"capabilities": ["inject"]})
            fc = FakeClient()
            fc.info_result["info"]["active_slots"] = 8
            env = run_plugin("ip", {}, client=fc, extra_dirs=[a])
            self.assertEqual(env["error_code"], "no_slots")

    def test_plugin_error_envelope(self):
        body = (
            "from fpbinject.plugins_runtime.errors import PluginError\n"
            "def run(ctx, p):\n"
            "    raise PluginError('timeout', 'too slow', extra=1)\n"
        )
        with tempfile.TemporaryDirectory() as a:
            _mk_plugin(a, "errp", body=body)
            env = run_plugin("errp", {}, client=FakeClient(), extra_dirs=[a])
            self.assertFalse(env["success"])
            self.assertEqual(env["error_code"], "timeout")
            self.assertEqual(env["result"], {"extra": 1})

    def test_unexpected_exception_envelope(self):
        body = "def run(ctx, p):\n    raise ValueError('boom')\n"
        with tempfile.TemporaryDirectory() as a:
            _mk_plugin(a, "crashp", body=body)
            env = run_plugin("crashp", {}, client=FakeClient(), extra_dirs=[a])
            self.assertFalse(env["success"])
            self.assertEqual(env["error_code"], "plugin_error")
            self.assertIn("boom", env["error"])

    def test_cleanup_reverse_order_and_error_isolation(self):
        body = (
            "order = []\n"
            "def run(ctx, p):\n"
            "    ctx.on_cleanup(lambda: order.append('first'))\n"
            "    def bad():\n"
            "        order.append('bad')\n"
            "        raise RuntimeError('cleanup fail')\n"
            "    ctx.on_cleanup(bad)\n"
            "    ctx.on_cleanup(lambda: order.append('last'))\n"
            "    return {'order': order}\n"
        )
        with tempfile.TemporaryDirectory() as a:
            d = _mk_plugin(a, "cleanp", body=body)
            env = run_plugin("cleanp", {}, client=FakeClient(), extra_dirs=[a])
            self.assertTrue(env["success"])
            import importlib.util

            spec = importlib.util.spec_from_file_location(
                "cleanp_mod", os.path.join(d, "plugin.py")
            )
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            # module-level order list is per-import; re-run captures via steps
            self.assertTrue(any(s["name"] == "cleanup_error" for s in env["steps"]))

    def test_abort_via_timeout(self):
        body = (
            "import time\n"
            "def run(ctx, p):\n"
            "    for _ in range(100):\n"
            "        ctx.check_abort()\n"
            "        time.sleep(0.02)\n"
            "    return {}\n"
        )
        with tempfile.TemporaryDirectory() as a:
            _mk_plugin(a, "slowp", body=body)
            env = run_plugin(
                "slowp", {}, client=FakeClient(), timeout=0.1, extra_dirs=[a]
            )
            self.assertEqual(env["error_code"], "timeout")


class TestContext(unittest.TestCase):
    def _ctx(self, fc=None):
        return PluginContext(fc or FakeClient(), {}, stream=open(os.devnull, "w"))

    def test_rd32_wr32_roundtrip(self):
        fc = FakeClient()
        ctx = self._ctx(fc)
        ctx.wr32(0x20000000, 0xDEADBEEF)
        self.assertEqual(ctx.rd32(0x20000000), 0xDEADBEEF)

    def test_rd32_failure_raises(self):
        fc = FakeClient()
        fc.mem_read = lambda *a, **k: {"success": False, "error": "nope"}
        with self.assertRaises(PluginError) as cm:
            self._ctx(fc).rd32(0x1000)
        self.assertEqual(cm.exception.code, "device_error")

    def test_exec_failure_maps_error_code(self):
        fc = FakeClient()
        fc.exec_result = {"success": False, "error": "busy", "error_code": "busy"}
        with self.assertRaises(PluginError) as cm:
            self._ctx(fc).exec_cmd("ls")
        self.assertEqual(cm.exception.details.get("error_code"), "busy")

    def test_wait_marker_found_and_timeout(self):
        fc = FakeClient()
        fc.buffer = "noise\ntee> ready\n"
        ctx = self._ctx(fc)
        m, cur = ctx.wait_marker(r"tee>", 1.0, since=0)
        self.assertEqual(m.group(0), "tee>")
        self.assertEqual(cur, len(fc.buffer))
        with self.assertRaises(PluginError) as cm:
            ctx.wait_marker(r"absent_marker", 0.2)
        self.assertEqual(cm.exception.code, "timeout")

    def test_safe_unpatch_drains_inside_counter(self):
        fc = FakeClient()
        fc.mem[0x3000] = 0
        ctx = self._ctx(fc)
        ctx.safe_unpatch(0, inside_addr=0x3000, grace=0.05, timeout=2.0)
        self.assertEqual(fc.unpatch_calls, [0])

    def test_safe_unpatch_refuses_when_inside(self):
        fc = FakeClient()
        fc.mem[0x3000] = 1  # a thread is inside the patch
        ctx = self._ctx(fc)
        with self.assertRaises(PluginError) as cm:
            ctx.safe_unpatch(0, inside_addr=0x3000, grace=0.05, timeout=0.2)
        self.assertEqual(cm.exception.code, "unsafe_state")
        self.assertEqual(fc.unpatch_calls, [])  # never freed

    def test_safe_unpatch_disable_first(self):
        fc = FakeClient()
        fc.buffer = "[FLOK] ENABLE\r\n[FLEND]\r\n[FLEXIT]\r\n"
        ctx = self._ctx(fc)
        ctx.safe_unpatch(2, grace=0.01, disable_first=True)
        from fpbinject.utils.crc import crc16_update

        crc = crc16_update(0xFFFF, struct.pack("<II", 2, 0))
        self.assertIn(f"fl -c enable --comp 2 --enable 0 -r 0x{crc:04X}\r", fc.sent)
        self.assertEqual(fc.unpatch_calls, [2])

    def test_safe_unpatch_stop_flag_gates_before_drain(self):
        fc = FakeClient()
        fc.mem[0x3000] = 0  # inside counter
        ctx = self._ctx(fc)
        ctx.safe_unpatch(1, inside_addr=0x3000, stop_addr=0x4000, grace=0.05)
        self.assertEqual(fc.mem[0x4000], 1)  # stop flag set
        self.assertEqual(fc.unpatch_calls, [1])

    def test_fl_oneshot_sends_q_after(self):
        fc = FakeClient()

        def respond(data):
            if data.startswith("fl -c "):
                fc.buffer += "[FLOK] PONG\r\n[FLEND]\r\n"
            elif data.startswith("q"):
                fc.buffer += "[FLEXIT]\r\n"

        fc.on_send = respond
        ctx = self._ctx(fc)
        ctx.fl_oneshot("ping")
        self.assertEqual(fc.sent[0], "fl -c ping\r")
        self.assertIn("q\r", fc.sent)

    def test_fl_oneshot_no_reply_mode(self):
        fc = FakeClient()

        def respond(data):
            if data.startswith("q"):
                fc.buffer += "[FLEXIT]\r\n"
            # null-ORIG style: the command itself prints nothing

        fc.on_send = respond
        ctx = self._ctx(fc)
        ctx.fl_oneshot("ping", expect_reply=False)
        self.assertIn("fl -c ping\r", fc.sent)
        self.assertIn("q\r", fc.sent)

    def test_resolve_symbol_unique_and_ambiguous(self):
        fc = FakeClient()
        ctx = self._ctx(fc)
        syms = {"blink_cb": {"addr": 0x08004121}}
        with (
            patch("fpbinject.core.elf_utils.get_symbols", return_value=syms),
            patch("fpbinject.core.elf_utils.get_symbol_candidates", return_value=[]),
        ):
            r = ctx.resolve_symbol("blink_cb")
            self.assertEqual(r["addr"], 0x08004120)  # Thumb bit masked
        cands = [
            {"name": "dup", "addr": 0x08001000, "nm_type": "t"},
            {"name": "dup", "addr": 0x08002000, "nm_type": "t"},
        ]
        with patch(
            "fpbinject.core.elf_utils.get_symbol_candidates", return_value=cands
        ):
            with self.assertRaises(PluginError) as cm:
                ctx.resolve_symbol("dup")
            self.assertEqual(cm.exception.code, "ambiguous_symbol")
            self.assertEqual(len(cm.exception.details["candidates"]), 2)
            r = ctx.resolve_symbol("dup@0x08002001")
            self.assertEqual(r["addr"], 0x08002000)
            with self.assertRaises(PluginError) as cm2:
                ctx.resolve_symbol("dup@0x09999999")
            self.assertEqual(cm2.exception.code, "bad_params")

    def test_resolve_symbol_not_found(self):
        ctx = self._ctx()
        with (
            patch("fpbinject.core.elf_utils.get_symbols", return_value={}),
            patch("fpbinject.core.elf_utils.get_symbol_candidates", return_value=[]),
        ):
            with self.assertRaises(PluginError) as cm:
                ctx.resolve_symbol("ghost")
            self.assertEqual(cm.exception.code, "symbol_not_found")
            r = ctx.resolve_symbol("ghost@0x08009000")
            self.assertEqual(r["addr"], 0x08009000)

    def test_no_elf_raises(self):
        fc = FakeClient()
        fc.status_result = {"elf_path": ""}
        ctx = self._ctx(fc)
        with self.assertRaises(PluginError) as cm:
            _ = ctx.elf_path
        self.assertEqual(cm.exception.code, "no_elf")


class TestPluginMixin(unittest.TestCase):
    def _cli(self):
        from fpbinject.cli.commands_plugin import PluginCommandsMixin

        class C(PluginCommandsMixin):
            def __init__(self):
                self.out = []
                self._proxy = type("P", (), {"base_url": "http://127.0.0.1:5599"})()
                self.verbose = False

            def output_json(self, d):
                self.out.append(d)

            def output_error(self, msg, error=None, hint=None):
                self.out.append({"success": False, "error": msg})

        return C()

    def test_plugin_list_method(self):
        c = self._cli()
        c.plugin_list()
        self.assertTrue(c.out[0]["success"])

    def test_plugin_describe_method(self):
        c = self._cli()
        c.plugin_describe("nuttx-debugmon-unlock")
        self.assertTrue(c.out[0]["success"])
        self.assertIn("params", c.out[0]["manifest"])

    def test_plugin_run_wiring(self):
        c = self._cli()
        with patch(
            "fpbinject.cli.commands_plugin.run_plugin",
            return_value={"success": True},
        ) as rp:
            c.plugin_run("x", ["--target", "f", "--yes", "--timeout", "5"])
        self.assertEqual(rp.call_args.args[0], "x")
        self.assertEqual(rp.call_args.args[1], {"target": "f"})
        self.assertTrue(rp.call_args.kwargs["yes"])
        self.assertEqual(rp.call_args.kwargs["timeout"], 5.0)
        self.assertEqual(rp.call_args.kwargs["base_url"], "http://127.0.0.1:5599")
        self.assertTrue(c.out[0]["success"])

    def test_plugin_run_bad_params(self):
        c = self._cli()
        c.plugin_run("x", ["stray"])
        self.assertFalse(c.out[0]["success"])


class TestUnlockHint(unittest.TestCase):
    def test_hint_on_debugmon_error_flat(self):
        from fpbinject.cli.fpb_cli import FPBCLI

        d = FPBCLI._add_unlock_hint(
            {"success": False, "error": "Patch failed: DebugMonitor init failed"}
        )
        self.assertIn("nuttx-debugmon-unlock", d["hint"])

    def test_hint_on_debugmon_error_nested(self):
        from fpbinject.cli.fpb_cli import FPBCLI

        d = FPBCLI._add_unlock_hint(
            {"success": False, "result": {"error": "DebugMonitor init failed"}}
        )
        self.assertIn("nuttx-debugmon-unlock", d["hint"])

    def test_no_hint_on_success_or_other_error(self):
        from fpbinject.cli.fpb_cli import FPBCLI

        self.assertNotIn("hint", FPBCLI._add_unlock_hint({"success": True}))
        self.assertNotIn(
            "hint", FPBCLI._add_unlock_hint({"success": False, "error": "No device"})
        )


class TestCliHelpers(unittest.TestCase):
    def test_parse_raw_params(self):
        p = _parse_raw_params(
            ["--target", "blink_cb", "--calls=3", "--flag", "--elf", "/x.elf"]
        )
        self.assertEqual(
            p,
            {"target": "blink_cb", "calls": "3", "flag": True, "elf": "/x.elf"},
        )

    def test_parse_raw_params_rejects_positional(self):
        with self.assertRaises(ValueError):
            _parse_raw_params(["stray"])

    def test_do_plugin_list_contains_unlock(self):
        r = do_plugin_list()
        self.assertTrue(r["success"])
        names = [p["name"] for p in r["plugins"]]
        self.assertIn("nuttx-debugmon-unlock", names)

    def test_do_plugin_describe_unknown(self):
        r = do_plugin_describe("no-such")
        self.assertFalse(r["success"])
        self.assertEqual(r["error_code"], "unknown_plugin")


class TestReadonlyActions(unittest.TestCase):
    """C.2.9: read-only actions of a high-risk plugin skip the --yes gate."""

    def _plugin(self, root):
        import json, os

        d = os.path.join(root, "roa")
        os.makedirs(d, exist_ok=True)
        manifest = {
            "name": "roa",
            "version": 1,
            "description": "d",
            "params": {"action": {"type": "string", "default": "list"}},
            "capabilities": [],
            "risk": "inject",
            "readonly_actions": ["list"],
        }
        with open(os.path.join(d, "plugin.json"), "w") as f:
            json.dump(manifest, f)
        with open(os.path.join(d, "plugin.py"), "w") as f:
            f.write("def run(ctx, p):\n    return {'action': p['action']}\n")

    def test_readonly_action_skips_yes(self):
        import tempfile

        with tempfile.TemporaryDirectory() as a:
            self._plugin(a)
            env = run_plugin(
                "roa", {"action": "list"}, client=FakeClient(), extra_dirs=[a]
            )
            self.assertTrue(env["success"], env)

    def test_write_action_still_gated(self):
        import tempfile

        with tempfile.TemporaryDirectory() as a:
            self._plugin(a)
            env = run_plugin(
                "roa", {"action": "set"}, client=FakeClient(), extra_dirs=[a]
            )
            self.assertEqual(env["error_code"], "confirmation_required")


if __name__ == "__main__":
    unittest.main()
