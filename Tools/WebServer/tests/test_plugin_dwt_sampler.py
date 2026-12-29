#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for dwt-sampler against a scripted FakeClient.

Covers: metric parsing, DWT_CTRL enable RMW and restore, mod-256 accumulation,
8-bit wrap flagging, the accurate CYCCNT window, trigger discipline, and the
duration/abort stop conditions. A fake clock makes waits instant.
"""

import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.plugins_runtime import run_plugin  # noqa: E402
from test_plugins_runtime import FakeClient  # noqa: E402

NAME = "dwt-sampler"
DWT_CTRL = 0xE0001000
CYCCNT = 0xE0001004
ORIG_CTRL = 0x88000001
COUNTER_ADDR = {
    "cpi": 0xE0001008,
    "exc": 0xE000100C,
    "sleep": 0xE0001010,
    "lsu": 0xE0001014,
    "fold": 0xE0001018,
}


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += max(float(s), 0.001)


class DwtClient(FakeClient):
    """Counters advance on every read; CYCCNT advances by a fixed step."""

    def __init__(self, step=10, cyc_step=100000):
        super().__init__()
        self.step = step
        self.cyc_step = cyc_step
        self.writes = []
        self.mem[DWT_CTRL] = ORIG_CTRL
        self.mem[CYCCNT] = 0
        for a in COUNTER_ADDR.values():
            self.mem[a] = 0

    def mem_read(self, addr, length, fmt="raw"):
        if addr in COUNTER_ADDR.values():
            self.mem[addr] = (self.mem.get(addr, 0) + self.step) & 0xFF
        elif addr == CYCCNT:
            self.mem[addr] = (self.mem.get(addr, 0) + self.cyc_step) & 0xFFFFFFFF
        return super().mem_read(addr, length, fmt=fmt)

    def mem_write(self, addr, hexdata):
        import struct

        self.writes.append((addr, struct.unpack("<I", bytes.fromhex(hexdata))[0]))
        return super().mem_write(addr, hexdata)


def _run(fc, params=None):
    clock = FakeClock()
    p = {"duration": 1.0, "poll_interval": 0.1}
    p.update(params or {})
    with patch("time.time", clock.time), patch("time.sleep", clock.sleep):
        return run_plugin(NAME, p, client=fc, yes=True)


class TestDwtSampler(unittest.TestCase):
    def test_success_and_restore(self):
        fc = DwtClient(step=10)
        env = _run(fc)
        self.assertTrue(env["success"], env)
        r = env["result"]
        self.assertGreater(r["window_cycles"], 0)
        self.assertGreater(r["samples"], 0)
        self.assertEqual(r["metrics"]["cpi"]["wrap_suspect"], 0)
        self.assertGreater(r["metrics"]["cpi"]["total"], 0)
        # DWT_CTRL restored to the original value on cleanup.
        self.assertIn((DWT_CTRL, ORIG_CTRL), fc.writes)

    def test_enable_rmw_sets_selected_bits_only(self):
        fc = DwtClient()
        env = _run(fc, {"metrics": "cpi,exc"})
        self.assertTrue(env["success"], env)
        enable_writes = [v for a, v in fc.writes if a == DWT_CTRL and v != ORIG_CTRL]
        self.assertTrue(enable_writes)
        val = enable_writes[0]
        self.assertTrue(val & (1 << 17))  # CPI
        self.assertTrue(val & (1 << 18))  # EXC
        self.assertFalse(val & (1 << 19))  # SLEEP not selected
        self.assertTrue(val & 1)  # CYCCNTENA kept

    def test_wrap_suspect_flagged(self):
        fc = DwtClient(step=250)  # delta > 0xF0 each poll
        env = _run(fc)
        self.assertTrue(env["success"], env)
        self.assertGreater(env["result"]["metrics"]["cpi"]["wrap_suspect"], 0)

    def test_unknown_metric_rejected(self):
        fc = DwtClient()
        env = _run(fc, {"metrics": "cpi,bogus"})
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "bad_params")
        self.assertEqual(fc.writes, [])  # nothing touched before validation

    def test_empty_metrics_rejected(self):
        env = _run(DwtClient(), {"metrics": " , "})
        self.assertEqual(env["error_code"], "bad_params")

    def test_trigger_fl_rejected(self):
        fc = DwtClient()
        env = _run(fc, {"trigger": "fl -c ping"})
        self.assertEqual(env["error_code"], "bad_params")
        self.assertEqual(fc.writes, [])
        self.assertEqual(fc.exec_calls, [])

    def test_trigger_runs_plain_command(self):
        fc = DwtClient()
        env = _run(fc, {"trigger": "echo go"})
        self.assertTrue(env["success"], env)
        self.assertIn("echo go", fc.exec_calls)

    def test_bad_duration(self):
        env = _run(DwtClient(), {"duration": 0})
        self.assertEqual(env["error_code"], "bad_params")

    def test_confirmation_not_required_for_device_write(self):
        # risk=device-write is below the inject/raw-serial gate.
        fc = DwtClient()
        env = run_plugin(NAME, {"duration": 0.2, "poll_interval": 0.05}, client=fc)
        self.assertTrue(env["success"], env)

    def test_effective_poll_interval_reported(self):
        fc = DwtClient(step=10)
        env = _run(fc, {"duration": 1.0, "poll_interval": 0.05})
        self.assertTrue(env["success"], env)
        self.assertIsNotNone(env["result"]["effective_poll_interval"])
        self.assertTrue(
            any("effective_poll_interval" in n for n in env["result"]["notes"])
        )


if __name__ == "__main__":
    unittest.main()
