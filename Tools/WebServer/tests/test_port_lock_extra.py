#!/usr/bin/env python3
"""Additional tests for utils/port_lock.py (fail-open and cleanup error paths)."""

import fcntl
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.utils import port_lock  # noqa: E402
from fpbinject.utils.port_lock import (  # noqa: E402
    PortLock,
    find_serial_port_users,
)

MOD = "fpbinject.utils.port_lock"


class IsolatedLockDir(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.join(tmp.name, "locks")
        patcher = patch.object(port_lock, "_LOCK_DIR", self.dir)
        patcher.start()
        self.addCleanup(patcher.stop)


class TestCanonicalPort(unittest.TestCase):
    def test_stat_failure_keeps_name_as_given(self):
        with patch("os.path.exists", side_effect=OSError("io error")):
            self.assertEqual(port_lock._canonical_port("/dev/ttyUSB0"), "/dev/ttyUSB0")

    def test_embedded_nul_keeps_name_as_given(self):
        with patch("os.path.exists", side_effect=ValueError("embedded null byte")):
            self.assertEqual(port_lock._canonical_port("bad\x00name"), "bad\x00name")


class TestFindSerialPortUsersErrors(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dev = os.path.join(tmp.name, "ttyFAKE0")
        with open(self.dev, "w") as f:
            f.write("")

    def _listdir(self, path):
        return ["4242"] if path == "/proc" else ["3"]

    def test_stat_failure_on_device_returns_empty(self):
        with patch("os.path.exists", side_effect=OSError("io error")):
            self.assertEqual(find_serial_port_users(self.dev), [])

    def test_dangling_fd_links_are_skipped(self):
        with patch("os.listdir", side_effect=self._listdir):
            with patch("os.readlink", side_effect=OSError("vanished")):
                self.assertEqual(find_serial_port_users(self.dev), [])

    def test_holder_with_unreadable_comm_is_reported_as_unknown(self):
        real_open = open

        def fake_open(path, *args, **kwargs):
            if str(path).startswith("/proc/4242/"):
                raise PermissionError(13, "denied")
            return real_open(path, *args, **kwargs)

        with patch("os.listdir", side_effect=self._listdir):
            with patch("os.readlink", return_value=self.dev):
                with patch("builtins.open", side_effect=fake_open):
                    users = find_serial_port_users(self.dev)
        self.assertEqual(users, [{"pid": 4242, "name": "unknown", "cmdline": ""}])


class TestAcquireFailOpen(IsolatedLockDir):
    def test_lock_file_that_cannot_be_opened_fails_open(self):
        lock = PortLock("/dev/ttyUSB-extra-1")
        os.makedirs(lock._lock_path)  # a directory where the lock file belongs
        with self.assertLogs(MOD, level="WARNING") as logs:
            self.assertTrue(lock.acquire())
        self.assertTrue(any("Cannot create lock file" in m for m in logs.output))
        self.assertIsNone(lock._lock_fd)

    def test_unusable_lock_dir_fails_open(self):
        lock = PortLock("/dev/ttyUSB-extra-2")
        with patch("os.makedirs", side_effect=OSError("read-only fs")):
            with self.assertLogs(MOD, level="WARNING") as logs:
                self.assertTrue(lock.acquire())
        self.assertTrue(any("Cannot create lock dir" in m for m in logs.output))


class TestReleaseErrors(IsolatedLockDir):
    def test_release_survives_every_cleanup_failure(self):
        lock = PortLock("/dev/ttyUSB-extra-3")
        fd = MagicMock()
        fd.close.side_effect = OSError("close failed")
        lock._lock_fd = fd
        with patch("fcntl.flock", side_effect=OSError("unlock failed")) as flock:
            with patch("os.unlink", side_effect=OSError("unlink failed")) as unlink:
                lock.release()
        flock.assert_called_once_with(fd, fcntl.LOCK_UN)
        fd.close.assert_called_once_with()
        unlink.assert_called_once_with(lock._lock_path)
        self.assertIsNone(lock._lock_fd)

    def test_release_removes_lock_file(self):
        lock = PortLock("/dev/ttyUSB-extra-4")
        self.assertTrue(lock.acquire())
        self.assertTrue(os.path.exists(lock._lock_path))
        lock.release()
        self.assertFalse(os.path.exists(lock._lock_path))


class TestIsLocked(IsolatedLockDir):
    def test_missing_lock_file_means_free(self):
        self.assertFalse(PortLock("/dev/ttyUSB-extra-5").is_locked())

    def test_unheld_lock_file_means_free_and_is_not_removed(self):
        lock = PortLock("/dev/ttyUSB-extra-6")
        os.makedirs(self.dir)
        with open(lock._lock_path, "w") as f:
            f.write("12345\n")
        self.assertFalse(lock.is_locked())
        with open(lock._lock_path) as f:
            self.assertEqual(f.read(), "12345\n")

    def test_unopenable_lock_file_counts_as_locked(self):
        lock = PortLock("/dev/ttyUSB-extra-7")
        os.makedirs(lock._lock_path)
        self.assertTrue(lock.is_locked())

    def test_held_lock_is_reported(self):
        holder = PortLock("/dev/ttyUSB-extra-8")
        self.assertTrue(holder.acquire())
        self.addCleanup(holder.release)
        self.assertTrue(PortLock("/dev/ttyUSB-extra-8").is_locked())


if __name__ == "__main__":
    unittest.main()
