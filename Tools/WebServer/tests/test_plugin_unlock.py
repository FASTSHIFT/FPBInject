#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for nuttx-debugmon-unlock against a scripted FakeClient.

Covers: idempotent probe-first, full unlock sequence, console recovery on
every failure path, probe verification, and no-ELF degradation.
"""

import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.plugins_runtime import run_plugin  # noqa: E402
from test_plugins_runtime import FakeClient  # noqa: E402

NAME = "nuttx-debugmon-unlock"
LOCKED = {"success": False, "error": "Patch failed: DebugMonitor init failed"}
OK_INJECT = {"success": True, "slot": 0}


def _unlock_client(responses=None, injects=None):
    fc = FakeClient()
    fc.inject_results = list(injects or [OK_INJECT])

    def respond(data):
        if data.startswith("cu -l"):
            fc.buffer += "cu: connected\r\n"
        elif data == "\r":
            fc.buffer += "tee> "
        elif data.startswith("mw "):
            fc.buffer += "  0xe000ee04 = 0x00000000 -> 0x00000001\r\n"

    fc.on_send = responses if responses is not None else respond
    return fc


def _run(fc, params=None):
    with (
        patch(
            "fpbinject.core.elf_utils.get_symbols",
            return_value={"fl_cmd_ping": {"addr": 0x08001001}},
        ),
        patch("fpbinject.core.elf_utils.get_symbol_candidates", return_value=[]),
        patch("time.sleep"),
    ):
        return run_plugin(NAME, params or {}, client=fc, yes=True)


class TestUnlock(unittest.TestCase):
    def test_already_unlocked_via_probe(self):
        fc = _unlock_client(injects=[OK_INJECT])
        env = _run(fc)
        self.assertTrue(env["success"], env)
        self.assertTrue(env["result"]["already_unlocked"])
        self.assertTrue(env["result"]["probe_verified"])
        # Never entered cu.
        self.assertFalse(any(s.startswith("cu ") for s in fc.sent))
        self.assertEqual(fc.unpatch_calls, [0])

    def test_full_unlock_flow(self):
        fc = _unlock_client(injects=[LOCKED, OK_INJECT])
        env = _run(fc)
        self.assertTrue(env["success"], env)
        r = env["result"]
        self.assertFalse(r["already_unlocked"])
        self.assertEqual(r["reg_before"], "0x0")
        self.assertEqual(r["reg_after"], "0x1")
        self.assertTrue(r["probe_verified"])
        # Entered cu, wrote the register, recovered with two Ctrl-C.
        self.assertTrue(any(s.startswith("cu -l /dev/ttyTEE") for s in fc.sent))
        self.assertTrue(any(s.startswith("mw e000ee04=00000001") for s in fc.sent))
        self.assertEqual(fc.sent.count("\x03"), 2)
        self.assertIn("echo fpb_unlock_ok", fc.exec_calls)

    def test_no_prompt_recovers_console(self):
        fc = _unlock_client(responses=lambda data: None, injects=[LOCKED])
        env = _run(fc, {"prompt_retries": 1})
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "no_prompt")
        # Recovery still ran: two Ctrl-C and an exec probe.
        self.assertEqual(fc.sent.count("\x03"), 2)
        self.assertTrue(any("echo fpb_console_ok" in c for c in fc.exec_calls))

    def test_register_echo_timeout_still_recovers(self):
        def respond(data):
            if data.startswith("cu -l"):
                fc.buffer += "cu: connected\r\n"
            elif data == "\r":
                fc.buffer += "tee> "
            # mw gets no echo -> wait_marker timeout

        fc = _unlock_client(responses=respond, injects=[LOCKED])
        env = _run(fc)
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "timeout")
        self.assertEqual(fc.sent.count("\x03"), 2)

    def test_probe_verify_failed(self):
        fc = _unlock_client(injects=[LOCKED, LOCKED])
        env = _run(fc)
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "verify_failed")

    def test_no_elf_skips_probe_but_unlocks(self):
        fc = _unlock_client(injects=[LOCKED])
        fc.status_result = {"elf_path": ""}
        env = _run(fc)
        self.assertTrue(env["success"], env)
        self.assertIsNone(env["result"]["probe_verified"])
        self.assertTrue(any(s.startswith("cu ") for s in fc.sent))

    def test_probe_disabled(self):
        fc = _unlock_client(injects=[])
        env = _run(fc, {"probe": False})
        self.assertTrue(env["success"], env)
        self.assertIsNone(env["result"]["probe_verified"])
        self.assertEqual(fc.unpatch_calls, [])

    def test_custom_register_and_value(self):
        fc = _unlock_client(injects=[LOCKED, OK_INJECT])

        def respond(data):
            if data.startswith("cu -l"):
                fc.buffer += "cu: connected\r\n"
            elif data == "\r":
                fc.buffer += "tee> "
            elif data.startswith("mw "):
                fc.buffer += "  0xe000ee08 = 0x00000000 -> 0x00000003\r\n"

        fc.on_send = respond
        env = _run(fc, {"reg": "0xE000EE08", "val": 3})
        self.assertTrue(env["success"], env)
        self.assertTrue(any(s.startswith("mw e000ee08=00000003") for s in fc.sent))
        self.assertEqual(env["result"]["reg_after"], "0x3")

    def test_confirmation_required_without_yes(self):
        fc = _unlock_client()
        env = run_plugin(NAME, {}, client=fc)
        self.assertEqual(env["error_code"], "confirmation_required")
        self.assertEqual(fc.sent, [])

    def test_no_prompt_includes_serial_tail(self):
        fc = _unlock_client(responses=lambda data: None, injects=[LOCKED])
        fc.buffer = "booting...\r\n"
        env = _run(fc, {"prompt_retries": 1})
        self.assertEqual(env["error_code"], "no_prompt")
        self.assertIn("serial_tail", env["result"])

    def test_leaves_fl_loop_before_cu(self):
        # Regression: at the fl> prompt cu is ignored; unlock must send q first.
        def respond(data):
            if data.startswith("q"):
                fc.buffer += "[FLEXIT]\r\n"
            elif data.startswith("cu -l"):
                fc.buffer += "cu: connected\r\n"
            elif data == "\r":
                fc.buffer += "tee> "
            elif data.startswith("mw "):
                fc.buffer += "  0xe000ee04 = 0x00000000 -> 0x00000001\r\n"

        fc = _unlock_client(responses=respond, injects=[LOCKED, OK_INJECT])
        env = _run(fc)
        self.assertTrue(env["success"], env)
        self.assertIn("q\r", fc.sent)
        qi = fc.sent.index("q\r")
        cui = next(i for i, x in enumerate(fc.sent) if x.startswith("cu -l"))
        self.assertLess(qi, cui)


if __name__ == "__main__":
    unittest.main()
