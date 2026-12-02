#!/usr/bin/env python3
"""Tests for core/serial_resync.py (the echo barrier).

A command line can be cut short on its way into the shell, which then keeps a
half-typed line. The barrier's own ``echo`` line is glued onto it and answered
with an error reply instead of the ECHO reply:

    <barrier line, echoed>
    error: <the glued line did not parse>
    MARK_ERR <text>
    MARK_END

The barrier only accepts the ECHO reply. It must not sit out the whole
ROUND_TIMEOUT when a complete (error) reply to its line has already arrived.
"""

import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))

from fpbinject.core import serial_resync  # noqa: E402
from fpbinject.core.fl_markers import MARK_END, MARK_ERR, MARK_OK  # noqa: E402
from fpbinject.core.serial_protocol import FPBProtocol, LogDirection  # noqa: E402
from fpbinject.core.state import DeviceState  # noqa: E402
from fpbinject.utils.crc import crc16  # noqa: E402

PROMPT = "fl> "
# Unrelated output the shell prints between and around replies
LOG_LINE = "00:00:00.000 I app: heartbeat\r\n"


def glued_error_reply(echo):
    """What the shell sends back when the barrier line was glued to a stub."""
    return (
        f"{echo}\r\n"
        "error: bad option value\r\n"
        f"{MARK_ERR} Invalid arguments\r\n"
        f"{MARK_END}\r\n"
        f"{PROMPT}"
    )


def echo_ok_reply(line):
    """The reply a healthy shell gives to ``fl -c echo -d <token>``."""
    token = line.rsplit(" ", 1)[1]
    crc = crc16(token.encode("ascii"))
    return (
        f"{line}\r\n"
        f"{MARK_OK} ECHO {len(token) // 2} Bytes, CRC 0x{crc:04X}\r\n"
        f"{MARK_END}\r\n"
        f"{PROMPT}"
    )


class FakeShellSerial:
    """A serial port whose device answers each written line via ``script``.

    ``script(n, line)`` returns the text the device sends back for the n-th
    barrier line written (n counts from 1), or None for silence.
    """

    def __init__(self, script):
        self.script = script
        self.rx = ""
        self.lines = []
        self._pending = ""

    @property
    def in_waiting(self):
        return len(self.rx)

    def read(self, n=1):
        data, self.rx = self.rx[:n], self.rx[n:]
        return data.encode()

    def write(self, data):
        self._pending += data.decode()
        while "\n" in self._pending:
            line, self._pending = self._pending.split("\n", 1)
            if not line.startswith("fl -c echo"):
                continue
            self.lines.append(line)
            reply = self.script(len(self.lines), line)
            if reply:
                self.rx += reply

    def flush(self):
        pass

    def reset_input_buffer(self):
        self.rx = ""


def make_proto(script):
    device = DeviceState()
    device.ser = FakeShellSerial(script)
    return FPBProtocol(device)


class TestResyncBarrier(unittest.TestCase):
    def setUp(self):
        # keep the tests quick while preserving the ratio to the real round
        p = patch.object(serial_resync, "ROUND_TIMEOUT", 1.0)
        p.start()
        self.addCleanup(p.stop)

    def run_barrier(self, script, total_timeout=5.0):
        proto = make_proto(script)
        t0 = time.time()
        ok = serial_resync.resync_barrier(
            proto, total_timeout, LogDirection.TX, LogDirection.RX
        )
        return ok, time.time() - t0, proto.device.ser

    def test_healthy_shell_answers_the_first_round(self):
        ok, elapsed, ser = self.run_barrier(lambda n, line: echo_ok_reply(line))
        self.assertTrue(ok)
        self.assertEqual(len(ser.lines), 1)
        self.assertLess(elapsed, 0.5)

    def test_stale_reply_before_the_barrier_is_dropped(self):
        """A late reply of an earlier command is not mistaken for the barrier."""

        def script(n, line):
            stale = f"{MARK_OK} READ 4 bytes crc=0x0000 data=AAAAAA==\r\n{MARK_END}\r\n"
            return stale + echo_ok_reply(line)

        ok, elapsed, ser = self.run_barrier(script)
        self.assertTrue(ok)
        self.assertEqual(len(ser.lines), 1)

    def test_error_reply_to_a_glued_line_ends_the_round_at_once(self):
        def script(n, line):
            if n == 1:  # glued onto a half-typed line
                return LOG_LINE + glued_error_reply(line)
            return echo_ok_reply(line)

        ok, elapsed, ser = self.run_barrier(script)

        self.assertTrue(ok)
        self.assertEqual(len(ser.lines), 2)
        # it used to sit out all of ROUND_TIMEOUT (1.0 s here) before round 2
        self.assertLess(elapsed, 0.5, f"barrier waited {elapsed:.2f}s")

    def test_error_reply_is_found_with_other_output_around_the_echo(self):
        def script(n, line):
            if n == 1:
                return LOG_LINE * 3 + glued_error_reply(line) + LOG_LINE
            return LOG_LINE + echo_ok_reply(line)

        ok, elapsed, ser = self.run_barrier(script)
        self.assertTrue(ok)
        self.assertLess(elapsed, 0.5)

    def test_complete_reply_before_the_echo_does_not_end_the_round(self):
        """MARK_END seen before our own line was echoed belongs to someone else.

        The barrier still gets its ECHO reply in the same round.
        """

        def script(n, line):
            stale = f"{MARK_OK} SEEK 100\r\n{MARK_END}\r\n{PROMPT}"
            return stale + echo_ok_reply(line)

        ok, elapsed, ser = self.run_barrier(script)
        self.assertTrue(ok)
        self.assertEqual(len(ser.lines), 1)

    def test_silent_device_still_waits_out_the_round_and_fails(self):
        """No reply at all: unchanged behaviour, bounded by total_timeout."""
        ok, elapsed, ser = self.run_barrier(lambda n, line: None, total_timeout=1.2)
        self.assertFalse(ok)
        self.assertGreaterEqual(elapsed, 1.0)
        self.assertLess(elapsed, 2.5)

    def test_no_echo_and_no_barrier_reply_is_not_cut_short(self):
        """Without an echoed line there is nothing to anchor on: keep waiting."""

        def script(n, line):
            # an unrelated complete reply, our line never echoed
            return f"{MARK_ERR} Invalid arguments\r\n{MARK_END}\r\n"

        ok, elapsed, ser = self.run_barrier(script, total_timeout=1.2)
        self.assertFalse(ok)
        # one round only (the 1.0 s round runs into the 1.2 s deadline); cutting
        # it short would send barrier after barrier
        self.assertLessEqual(len(ser.lines), 2)

    def test_round_tokens_are_fresh(self):
        seen = []

        def script(n, line):
            seen.append(line)
            if n < 3:
                return LOG_LINE + glued_error_reply(line)
            return echo_ok_reply(line)

        ok, elapsed, ser = self.run_barrier(script)
        self.assertTrue(ok)
        self.assertEqual(len(set(seen)), 3)
        self.assertLess(elapsed, 1.0)


if __name__ == "__main__":
    unittest.main()
