#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for nuttx-breakpoint against a scripted FakeClient.

Covers the full set->wait->status->resume->remove lifecycle and the hard
safety invariants: remove must release a paused thread before unpatching,
a stuck inside counter must refuse unpatch and keep the session file,
console targets are rejected by default, signatures are never guessed,
usleep is mandatory, and the auto-resume timeout is rendered into the
wrapper. A fake clock replaces time.sleep/time.time so tests run fast.
"""

import json
import os
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.plugins_runtime import run_plugin  # noqa: E402
from test_plugins_runtime import FakeClient  # noqa: E402

NAME = "nuttx-breakpoint"
FLAGS = {
    "paused": 0x20001000,
    "resume": 0x20001004,
    "hits": 0x20001008,
    "inside": 0x2000100C,
    "stop": 0x20001010,
}
SYMS = {
    "blink_cb": {"addr": 0x08004121},
    "usleep": {"addr": 0x08005001},
    "fl_cmd_ping": {"addr": 0x08001001},
    "cmd_hello": {"addr": 0x08002001},
    "mystery_fn": {"addr": 0x08003001},
}


class FakeClock:
    """Deterministic clock: sleeping advances time instantly."""

    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += max(float(seconds), 0.01)


class BpClient(FakeClient):
    """FakeClient plus breakpoint-specific device scripting.

    - pending_hit: the next serial_read emits the BPADDR announcement and
      sets paused/hits/inside (simulates the first target hit);
    - release_on_resume: writing resume=1 clears paused/inside (the thread
      leaves the patch); disable it to simulate a stuck thread;
    - events: ordered log of mem writes, serial sends and unpatch calls so
      tests can assert the release-before-unpatch invariant.
    """

    def __init__(self):
        super().__init__()
        self.events = []
        self.injected = []
        self.pending_hit = False
        self.pending_announce_only = False
        self.release_on_resume = True
        self.sig = None  # None = default DWARF stub; "" = no signature
        self.last_slot = 0
        self.inject_results = [
            {"success": True, "slot": 0},
            {"success": True, "slot": 1},
        ]

        def respond(data):
            if data.startswith("fl -c "):
                self.buffer += "[FLOK] ENABLE\r\n[FLEND]\r\n"
            elif data.startswith("q"):
                self.buffer += "[FLEXIT]\r\n"

        self.on_send = respond

    def signature(self, elf, func):
        if self.sig is not None:
            return self.sig
        return "int %s(int)" % func

    def inject(self, target, source, elf=None, **kw):
        with open(source, "r", encoding="utf-8") as f:
            self.injected.append(f.read())
        r = super().inject(target, source, elf=elf, **kw)
        if r.get("success"):
            self.last_slot = r.get("slot", 0)
        return r

    def serial_read_window(self, drop=False, tail=0, max_bytes=4096, **kw):
        if tail:
            return {"data": self.buffer[-tail:], "next": len(self.buffer)}
        return {"next": len(self.buffer)}

    def mem_write(self, addr, hexdata):
        value = struct.unpack("<I", bytes.fromhex(hexdata))[0]
        self.events.append(("write", addr, value))
        r = super().mem_write(addr, hexdata)
        if addr == FLAGS["resume"] and value == 1 and self.release_on_resume:
            self.mem[FLAGS["paused"]] = 0
            self.mem[FLAGS["inside"]] = 0
        return r

    def serial_send(self, data):
        self.events.append(("send", data))
        return super().serial_send(data)

    def unpatch(self, comp=0, all=False):
        self.events.append(("unpatch", comp))
        return super().unpatch(comp=comp, all=all)

    def serial_read(self, since=0, timeout=1.0):
        if self.pending_hit or self.pending_announce_only:
            paused = self.pending_hit
            self.pending_hit = False
            self.pending_announce_only = False
            self.buffer += (
                "BPADDR slot=%u paused=0x%x resume=0x%x hits=0x%x inside=0x%x stop=0x%x\r\n"
                % (
                    self.last_slot,
                    FLAGS["paused"],
                    FLAGS["resume"],
                    FLAGS["hits"],
                    FLAGS["inside"],
                    FLAGS["stop"],
                )
            )
            if paused:
                self.mem[FLAGS["paused"]] = 1
                self.mem[FLAGS["hits"]] = self.mem.get(FLAGS["hits"], 0) + 1
                self.mem[FLAGS["inside"]] = 1
        return super().serial_read(since=since, timeout=timeout)


class TestBreakpoint(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        self.fc = BpClient()
        self.clock = FakeClock()
        for pt in (
            patch("fpbinject.core.elf_utils.get_symbols", return_value=SYMS),
            patch("fpbinject.core.elf_utils.get_symbol_candidates", return_value=[]),
            patch("time.time", self.clock.time),
            patch("time.sleep", self.clock.sleep),
        ):
            pt.start()
            self.addCleanup(pt.stop)

    def run_bp(self, params=None, yes=True):
        p = {"session_dir": self.dir}
        p.update(params or {})
        return run_plugin(NAME, p, client=self.fc, yes=yes)

    def sess_path(self, sid):
        return os.path.join(self.dir, sid + ".json")

    def read_sess(self, sid):
        with open(self.sess_path(sid), "r", encoding="utf-8") as f:
            return json.load(f)

    def do_set(self, **params):
        p = {"action": "set", "target": "blink_cb"}
        p.update(params)
        env = self.run_bp(p)
        self.assertTrue(env["success"], env)
        return env["result"]["id"]

    # -- lifecycle ---------------------------------------------------------

    def test_set_arms_and_persists(self):
        sid = self.do_set()
        self.assertTrue(sid.startswith("bp-"))
        self.assertEqual(len(sid), 11)
        sess = self.read_sess(sid)
        self.assertEqual(sess["state"], "armed")
        self.assertEqual(sess["target"], "blink_cb")
        self.assertEqual(sess["target_addr"], "0x8004120")
        self.assertEqual(sess["slot"], 0)
        self.assertEqual(sess["addrs"], {})  # announced on first hit only
        self.assertEqual(sess["auto_resume"], 30.0)
        self.assertIn("server_url", sess)
        self.assertIn("created_at", sess)
        src = self.fc.injected[0]
        self.assertIn("0x08004120u | 1u", src)  # ORIG, Thumb bit masked
        self.assertIn("0x08005000u | 1u", src)  # USLEEP, Thumb bit masked
        self.assertIn("waited < 30000u", src)  # default auto-resume
        self.assertIn("USLEEP(1000)", src)
        self.assertIn(
            "BPADDR slot=%u paused=0x%x resume=0x%x hits=0x%x inside=0x%x stop=0x%x",
            src,
        )
        self.assertIn('__attribute__((section(".fpb.text"), used))', src)

    def test_full_lifecycle(self):
        sid = self.do_set()
        self.fc.pending_hit = True
        env = self.run_bp({"action": "wait", "id": sid})
        self.assertTrue(env["success"], env)
        r = env["result"]
        self.assertEqual(r["state"], "paused")
        self.assertEqual(r["hits"], 1)
        self.assertEqual(r["paused_addr"], hex(FLAGS["paused"]))
        self.assertEqual(r["resume_addr"], hex(FLAGS["resume"]))
        self.assertEqual(self.read_sess(sid)["addrs"]["paused"], FLAGS["paused"])

        env = self.run_bp({"action": "status", "id": sid})
        self.assertTrue(env["success"], env)
        self.assertEqual(env["result"]["state"], "paused")
        self.assertEqual(env["result"]["paused"], 1)
        self.assertEqual(env["result"]["hits"], 1)
        self.assertEqual(env["result"]["inside"], 1)

        env = self.run_bp({"action": "resume", "id": sid})
        self.assertTrue(env["success"], env)
        self.assertEqual(env["result"]["state"], "resumed")
        self.assertEqual(env["result"]["hits"], 1)
        self.assertEqual(self.fc.mem[FLAGS["resume"]], 1)
        self.assertEqual(self.read_sess(sid)["state"], "resumed")

        env = self.run_bp({"action": "remove", "id": sid})
        self.assertTrue(env["success"], env)
        self.assertTrue(env["result"]["removed"])
        self.assertEqual(self.fc.unpatch_calls, [0])
        self.assertFalse(os.path.exists(self.sess_path(sid)))

    def test_status_before_hit_is_armed(self):
        sid = self.do_set()
        env = self.run_bp({"action": "status", "id": sid})
        self.assertTrue(env["success"], env)
        self.assertEqual(env["result"]["state"], "armed")
        self.assertNotIn("paused", env["result"])

    # -- hard safety invariants ---------------------------------------------

    def test_remove_while_paused_releases_before_unpatch(self):
        sid = self.do_set()
        self.fc.pending_hit = True
        env = self.run_bp({"action": "wait", "id": sid})
        self.assertTrue(env["success"], env)
        self.assertEqual(self.fc.mem[FLAGS["paused"]], 1)
        self.assertEqual(self.fc.mem[FLAGS["inside"]], 1)
        self.fc.events.clear()

        env = self.run_bp({"action": "remove", "id": sid})
        self.assertTrue(env["success"], env)
        writes = [e for e in self.fc.events if e[0] == "write"]
        # C.2.2 race fix: gate new hits (stop=1) FIRST, then release the paused
        # thread; writing resume before stop let a hot target re-pause.
        self.assertEqual(writes[0], ("write", FLAGS["stop"], 1))
        unpatch_idx = self.fc.events.index(("unpatch", 0))
        resume_idx = self.fc.events.index(("write", FLAGS["resume"], 1))
        stop_idx = self.fc.events.index(("write", FLAGS["stop"], 1))
        self.assertLess(stop_idx, resume_idx)
        self.assertLess(resume_idx, unpatch_idx)
        self.assertLess(stop_idx, unpatch_idx)
        self.assertFalse(os.path.exists(self.sess_path(sid)))

    def test_remove_unsafe_inside_keeps_session(self):
        sid = self.do_set()
        self.fc.pending_hit = True
        self.assertTrue(self.run_bp({"action": "wait", "id": sid})["success"])
        self.fc.release_on_resume = False  # thread never leaves the patch
        env = self.run_bp({"action": "remove", "id": sid})
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "unsafe_state")
        self.assertEqual(self.fc.unpatch_calls, [])  # never freed
        self.assertTrue(os.path.exists(self.sess_path(sid)))  # retryable
        # The forced release write still happened before the refusal.
        self.assertIn(("write", FLAGS["resume"], 1), self.fc.events)

    def test_remove_before_hit_unpatches_without_counter(self):
        sid = self.do_set()
        env = self.run_bp({"action": "remove", "id": sid})
        self.assertTrue(env["success"], env)
        self.assertTrue(env["result"]["removed"])
        self.assertEqual(self.fc.unpatch_calls, [0])
        self.assertFalse(any(e[0] == "write" for e in self.fc.events))
        self.assertFalse(os.path.exists(self.sess_path(sid)))

    def test_remove_catches_late_announcement(self):
        sid = self.do_set()
        self.fc.pending_hit = True  # hits while remove waits for BPADDR
        env = self.run_bp({"action": "remove", "id": sid})
        self.assertTrue(env["success"], env)
        self.assertIn(("write", FLAGS["resume"], 1), self.fc.events)
        self.assertEqual(self.fc.unpatch_calls, [0])

    # -- signature discipline -------------------------------------------------

    def test_console_target_rejected_by_default(self):
        env = self.run_bp({"action": "set", "target": "fl_cmd_ping"})
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "bad_params")
        self.assertIn("allow_console_target", env["error"])
        self.assertEqual(self.fc.injected, [])

    def test_console_target_allowed_with_override(self):
        env = self.run_bp(
            {
                "action": "set",
                "target": "fl_cmd_ping",
                "allow_console_target": True,
            }
        )
        self.assertTrue(env["success"], env)
        self.assertTrue(
            any(s["name"] == "console_target_warning" for s in env["steps"])
        )
        src = self.fc.injected[0]
        self.assertIn("int fl_cmd_ping(void *a, void *b)", src)
        self.assertIn("ORIG(a, b)", src)

    def test_cmd_builtin_three_arg_signature(self):
        env = self.run_bp({"action": "set", "target": "cmd_hello"})
        self.assertTrue(env["success"], env)
        src = self.fc.injected[0]
        self.assertIn("int cmd_hello(void *vtbl, int argc, char **argv)", src)
        self.assertIn("ORIG(vtbl, argc, argv)", src)

    def test_no_signature_rejected(self):
        self.fc.sig = ""  # DWARF has nothing for this target
        env = self.run_bp({"action": "set", "target": "mystery_fn"})
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "no_signature")
        self.assertEqual(self.fc.injected, [])

    def test_bare_name_dwarf_fallback_rejected(self):
        self.fc.sig = "mystery_fn"  # nm fallback: name only, no prototype
        env = self.run_bp({"action": "set", "target": "mystery_fn"})
        self.assertEqual(env["error_code"], "no_signature")
        self.fc.sig = "mystery_fn()"  # empty-parens fallback: still a guess
        env = self.run_bp({"action": "set", "target": "mystery_fn"})
        self.assertEqual(env["error_code"], "no_signature")

    def test_dwarf_other_function_rejected(self):
        self.fc.sig = "int other_fn(int)"  # substring match, wrong function
        env = self.run_bp({"action": "set", "target": "mystery_fn"})
        self.assertEqual(env["error_code"], "no_signature")

    def test_explicit_signature_void_and_named_params(self):
        env = self.run_bp(
            {
                "action": "set",
                "target": "mystery_fn",
                "signature": "void mystery_fn(char *buf, int len)",
            }
        )
        self.assertTrue(env["success"], env)
        src = self.fc.injected[0]
        self.assertIn("void mystery_fn(char *buf, int len)", src)
        self.assertIn("ORIG(buf, len);", src)
        self.assertIn("return;", src)
        self.assertNotIn("r = ORIG", src)

    def test_dwarf_unnamed_params_get_names(self):
        self.fc.sig = "int mystery_fn(int, char *)"
        env = self.run_bp({"action": "set", "target": "mystery_fn"})
        self.assertTrue(env["success"], env)
        src = self.fc.injected[0]
        self.assertIn("int mystery_fn(int a0, char * a1)", src)
        self.assertIn("ORIG(a0, a1)", src)

    def test_usleep_missing_rejected(self):
        syms = {k: v for k, v in SYMS.items() if k != "usleep"}
        with patch("fpbinject.core.elf_utils.get_symbols", return_value=syms):
            env = self.run_bp({"action": "set", "target": "blink_cb"})
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "symbol_not_found")
        self.assertIn("usleep", env["error"])
        self.assertEqual(self.fc.injected, [])

    def test_auto_resume_rendered_into_template(self):
        self.do_set(auto_resume=2.5)
        self.assertIn("waited < 2500u", self.fc.injected[0])

    # -- wait / resume edges ---------------------------------------------------

    def test_wait_timeout_no_hit(self):
        sid = self.do_set()
        env = self.run_bp({"action": "wait", "id": sid, "timeout": 2.0})
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "timeout")
        self.assertEqual(self.read_sess(sid)["state"], "armed")

    def test_wait_timeout_announced_but_never_paused(self):
        sid = self.do_set()
        self.fc.pending_announce_only = True
        env = self.run_bp({"action": "wait", "id": sid, "timeout": 2.0})
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "timeout")
        # Addresses were persisted even though the hit never paused.
        self.assertEqual(self.read_sess(sid)["addrs"]["resume"], FLAGS["resume"])

    def test_resume_before_hit_rejected(self):
        sid = self.do_set()
        env = self.run_bp({"action": "resume", "id": sid})
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "bad_params")

    def test_wait_finds_announcement_already_in_backlog(self):
        # The target hit between set and wait: BPADDR is already buffered.
        sid = self.do_set()
        self.fc.buffer += (
            "BPADDR slot=0 paused=0x%x resume=0x%x hits=0x%x inside=0x%x stop=0x%x\r\n"
            % (
                FLAGS["paused"],
                FLAGS["resume"],
                FLAGS["hits"],
                FLAGS["inside"],
                FLAGS["stop"],
            )
        )
        self.fc.mem[FLAGS["paused"]] = 1
        self.fc.mem[FLAGS["hits"]] = 1
        env = self.run_bp({"action": "wait", "id": sid})
        self.assertTrue(env["success"], env)
        self.assertEqual(env["result"]["state"], "paused")

    def test_wait_ignores_other_slot_announcement(self):
        self.do_set()  # slot 0
        sid2 = self.do_set(target="cmd_hello")  # slot 1
        self.fc.buffer += (
            "BPADDR slot=0 paused=0x%x resume=0x%x hits=0x%x inside=0x%x stop=0x%x\r\n"
            % (
                FLAGS["paused"],
                FLAGS["resume"],
                FLAGS["hits"],
                FLAGS["inside"],
                FLAGS["stop"],
            )
        )
        env = self.run_bp({"action": "wait", "id": sid2, "timeout": 1.0})
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "timeout")
        self.assertEqual(self.read_sess(sid2)["addrs"], {})

    def test_server_mismatch_rejected(self):
        self.fc.base_url = "http://127.0.0.1:5599"
        sid = self.do_set()
        self.fc.base_url = "http://127.0.0.1:5598"
        env = self.run_bp({"action": "status", "id": sid})
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "bad_params")
        self.assertIn("server", env["error"])

    # -- sessions / params -----------------------------------------------------

    def test_list_sessions(self):
        sid1 = self.do_set()
        sid2 = self.do_set(target="cmd_hello")
        env = self.run_bp({"action": "list"})
        self.assertTrue(env["success"], env)
        self.assertEqual(env["result"]["count"], 2)
        ids = {s["id"] for s in env["result"]["sessions"]}
        self.assertEqual(ids, {sid1, sid2})
        for s in env["result"]["sessions"]:
            self.assertEqual(s["state"], "armed")
            self.assertIn("target", s)
            self.assertIn("slot", s)

    def test_list_empty_dir(self):
        env = self.run_bp({"action": "list", "session_dir": self.dir + "/none"})
        self.assertTrue(env["success"], env)
        self.assertEqual(env["result"]["count"], 0)

    def test_bad_params(self):
        for params in (
            {"action": "bogus"},
            {"action": "set"},  # missing target
            {"action": "wait"},  # missing id
            {"action": "status", "id": "bp-00000000"},  # unknown session
            {"action": "resume", "id": "../../etc/passwd"},  # malformed id
            {"action": "set", "target": "blink_cb", "auto_resume": 0},
        ):
            env = self.run_bp(params)
            self.assertFalse(env["success"], params)
            self.assertEqual(env["error_code"], "bad_params", params)

    def test_confirmation_required_without_yes(self):
        env = self.run_bp({"action": "set", "target": "blink_cb"}, yes=False)
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "confirmation_required")
        self.assertEqual(self.fc.injected, [])

    # -- rectification (appendix C) -----------------------------------------

    def test_console_denylist_blocks_output_symbol(self):
        syms = dict(SYMS, my_printf={"addr": 0x08007001})
        with patch("fpbinject.core.elf_utils.get_symbols", return_value=syms):
            env = self.run_bp({"action": "set", "target": "my_printf"})
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "bad_params")
        self.assertEqual(env["result"].get("pattern"), "printf")
        self.assertEqual(self.fc.injected, [])

    def test_deny_targets_extension(self):
        syms = dict(SYMS, widget_fn={"addr": 0x08008001})
        with patch("fpbinject.core.elf_utils.get_symbols", return_value=syms):
            env = self.run_bp(
                {"action": "set", "target": "widget_fn", "deny_targets": "widget"}
            )
        self.assertEqual(env["error_code"], "bad_params")
        self.assertEqual(env["result"].get("pattern"), "widget")

    def test_allow_console_target_overrides_denylist(self):
        syms = dict(SYMS, my_printf={"addr": 0x08007001})
        with patch("fpbinject.core.elf_utils.get_symbols", return_value=syms):
            env = self.run_bp(
                {"action": "set", "target": "my_printf", "allow_console_target": True}
            )
        self.assertTrue(env["success"], env)
        self.assertTrue(
            any(s["name"] == "console_target_warning" for s in env["steps"])
        )

    def test_list_marks_stale_on_reboot(self):
        self.fc.info_result = {
            "info": {
                "ok": True,
                "exec": "enabled",
                "active_slots": 1,
                "total_slots": 8,
                "slots": [{"id": 0, "occupied": True}],
                "build_time": "A",
            },
            "device_build_time": "A",
        }
        sid = self.do_set()
        env = self.run_bp({"action": "list"})
        rec = next(s for s in env["result"]["sessions"] if s["id"] == sid)
        self.assertFalse(rec["stale"])  # boot matches, slot occupied
        self.fc.info_result["device_build_time"] = "B"  # device rebooted
        env = self.run_bp({"action": "list"})
        rec = next(s for s in env["result"]["sessions"] if s["id"] == sid)
        self.assertTrue(rec["stale"])

    def test_readonly_actions_skip_yes(self):
        for action in ({"action": "list"},):
            env = self.run_bp(action, yes=False)
            self.assertTrue(env["success"], env)


if __name__ == "__main__":
    unittest.main()
