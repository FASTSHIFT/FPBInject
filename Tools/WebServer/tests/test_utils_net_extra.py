#!/usr/bin/env python3
"""Additional tests for utils/net.py (get_port_owner fallbacks)."""

import io
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.utils.net import get_port_owner  # noqa: E402

REAL_OPEN = open
PORT = 51234  # 0xC822


def make_open(files):
    """open() replacement: serve ``files`` (path -> text or Exception), else real."""

    def fake_open(path, *args, **kwargs):
        if path in files:
            content = files[path]
            if isinstance(content, Exception):
                raise content
            return io.StringIO(content)
        return REAL_OPEN(path, *args, **kwargs)

    return fake_open


class TestLsofFallback(unittest.TestCase):
    def _owner(self, files, lsof):
        files = dict(files)
        files.setdefault("/proc/net/tcp", OSError("no procfs"))
        with patch("builtins.open", side_effect=make_open(files)):
            with patch("subprocess.check_output", **lsof) as check:
                owner = get_port_owner(PORT)
        return owner, check

    def test_lsof_pid_is_described_from_procfs(self):
        owner, check = self._owner(
            {
                "/proc/4321/cmdline": "server\x00--port\x005500\x00",
                "/proc/4321/comm": "server\n",
            },
            {"return_value": b"4321\n"},
        )
        self.assertEqual(
            owner, {"pid": 4321, "name": "server", "cmdline": "server --port 5500"}
        )
        self.assertEqual(check.call_args[0][0], ["lsof", "-ti", f":{PORT}"])

    def test_first_pid_wins_when_lsof_lists_several(self):
        owner, _ = self._owner(
            {
                "/proc/11/cmdline": "a\x00",
                "/proc/11/comm": "a\n",
            },
            {"return_value": b"11\n22\n"},
        )
        self.assertEqual(owner["pid"], 11)

    def test_unreadable_procfs_entry_reports_unknown_process(self):
        owner, _ = self._owner(
            {"/proc/77/cmdline": OSError("gone")}, {"return_value": b"77\n"}
        )
        self.assertEqual(owner, {"pid": 77, "name": "unknown", "cmdline": "unknown"})

    def test_lsof_missing_returns_none(self):
        owner, _ = self._owner({}, {"side_effect": FileNotFoundError("lsof")})
        self.assertIsNone(owner)

    def test_lsof_timeout_returns_none(self):
        owner, _ = self._owner(
            {}, {"side_effect": subprocess.TimeoutExpired(cmd="lsof", timeout=3)}
        )
        self.assertIsNone(owner)

    def test_lsof_garbage_output_returns_none(self):
        owner, _ = self._owner({}, {"return_value": b"not-a-pid\n"})
        self.assertIsNone(owner)


class TestProcNetTcpParsing(unittest.TestCase):
    TCP = (
        "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt"
        "   uid  timeout inode\n"
        "   0: 0100007F:C822 00000000:0000 0A\n"
        "   0: 0100007F:C822 00000000:0000 0A 00000000:00000000 00:00000000 "
        "00000000  1000        0 99999 1 0000000000000000 100 0 0 10 0\n"
    )

    def test_listener_without_visible_owner_falls_through_to_lsof(self):
        files = {"/proc/net/tcp": self.TCP}
        with patch("builtins.open", side_effect=make_open(files)):
            with patch("os.listdir", return_value=["not-a-pid"]):
                with patch(
                    "subprocess.check_output", side_effect=FileNotFoundError("lsof")
                ) as lsof:
                    self.assertIsNone(get_port_owner(PORT))
        lsof.assert_called_once()

    def test_short_lines_are_ignored_and_matching_socket_is_resolved(self):
        files = {
            "/proc/net/tcp": self.TCP,
            "/proc/555/cmdline": "daemon\x00-v\x00",
            "/proc/555/comm": "daemon\n",
        }

        def listdir(path):
            return ["555"] if path == "/proc" else ["3"]

        with patch("builtins.open", side_effect=make_open(files)):
            with patch("os.listdir", side_effect=listdir):
                with patch("os.readlink", return_value="socket:[99999]"):
                    owner = get_port_owner(PORT)
        self.assertEqual(owner, {"pid": 555, "name": "daemon", "cmdline": "daemon -v"})


if __name__ == "__main__":
    unittest.main()
