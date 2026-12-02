#!/usr/bin/env python3
"""
Test cases for utils/port_lock.py
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))

from fpbinject.utils.port_lock import (
    PortLock,
    PortLockError,
    acquire_port_lock,
    describe_port_users,
    find_serial_port_users,
    _lock_path_for_port,
    _LOCK_DIR,
)


class TestLockPathForPort(unittest.TestCase):
    """Test _lock_path_for_port helper."""

    def test_deterministic(self):
        """Same port always produces the same lock path."""
        p1 = _lock_path_for_port("/dev/ttyACM0")
        p2 = _lock_path_for_port("/dev/ttyACM0")
        self.assertEqual(p1, p2)

    def test_different_ports_different_paths(self):
        """Different ports produce different lock paths."""
        p1 = _lock_path_for_port("/dev/ttyACM0")
        p2 = _lock_path_for_port("/dev/ttyACM1")
        self.assertNotEqual(p1, p2)

    def test_path_in_lock_dir(self):
        """Lock path is under the expected directory."""
        p = _lock_path_for_port("COM3")
        self.assertTrue(p.startswith(_LOCK_DIR))

    def test_path_has_prefix(self):
        """Lock file name starts with fpbinject-."""
        p = _lock_path_for_port("/dev/ttyUSB0")
        basename = os.path.basename(p)
        self.assertTrue(basename.startswith("fpbinject-"))
        self.assertTrue(basename.endswith(".lock"))


class TestPortLockAcquireRelease(unittest.TestCase):
    """Test PortLock acquire/release lifecycle."""

    def test_acquire_and_release(self):
        """Basic acquire then release."""
        lock = PortLock("/dev/test-port-1")
        self.assertTrue(lock.acquire())
        lock.release()

    def test_double_release_safe(self):
        """Releasing twice should not raise."""
        lock = PortLock("/dev/test-port-2")
        lock.acquire()
        lock.release()
        lock.release()  # Should not raise

    def test_acquire_blocks_second(self):
        """Second acquire on same port should fail."""
        lock1 = PortLock("/dev/test-port-3")
        lock2 = PortLock("/dev/test-port-3")
        self.assertTrue(lock1.acquire())
        self.assertFalse(lock2.acquire())
        lock1.release()

    def test_acquire_after_release(self):
        """After release, another lock can acquire."""
        lock1 = PortLock("/dev/test-port-4")
        lock2 = PortLock("/dev/test-port-4")
        self.assertTrue(lock1.acquire())
        lock1.release()
        self.assertTrue(lock2.acquire())
        lock2.release()

    def test_different_ports_independent(self):
        """Locks on different ports don't interfere."""
        lock1 = PortLock("/dev/test-port-5a")
        lock2 = PortLock("/dev/test-port-5b")
        self.assertTrue(lock1.acquire())
        self.assertTrue(lock2.acquire())
        lock1.release()
        lock2.release()

    def test_port_property(self):
        """Port property returns the port string."""
        lock = PortLock("/dev/ttyACM0")
        self.assertEqual(lock.port, "/dev/ttyACM0")


class TestPortLockOwner(unittest.TestCase):
    """Test owner PID tracking."""

    def test_owner_pid_written(self):
        """Lock file contains the owner PID."""
        lock = PortLock("/dev/test-port-owner")
        lock.acquire()
        owner = lock.get_owner_pid()
        self.assertEqual(owner, str(os.getpid()))
        lock.release()

    def test_owner_pid_no_file(self):
        """get_owner_pid returns 'unknown' when no lock file."""
        lock = PortLock("/dev/nonexistent-port-xyz")
        self.assertEqual(lock.get_owner_pid(), "unknown")


class TestPortLockIsLocked(unittest.TestCase):
    """Test is_locked() probe."""

    def test_not_locked(self):
        """is_locked returns False when no lock held."""
        lock = PortLock("/dev/test-port-probe-1")
        self.assertFalse(lock.is_locked())

    def test_locked_by_self(self):
        """is_locked returns True when lock is held."""
        lock1 = PortLock("/dev/test-port-probe-2")
        lock1.acquire()
        lock2 = PortLock("/dev/test-port-probe-2")
        self.assertTrue(lock2.is_locked())
        lock1.release()


class TestPortLockContextManager(unittest.TestCase):
    """Test context manager protocol."""

    def test_context_manager_success(self):
        """Context manager acquires and releases."""
        with PortLock("/dev/test-port-ctx-1") as lock:
            self.assertIsNotNone(lock)
        # After exit, should be releasable
        lock2 = PortLock("/dev/test-port-ctx-1")
        self.assertTrue(lock2.acquire())
        lock2.release()

    def test_context_manager_conflict(self):
        """Context manager raises PortLockError on conflict."""
        lock1 = PortLock("/dev/test-port-ctx-2")
        lock1.acquire()
        with self.assertRaises(PortLockError) as ctx:
            with PortLock("/dev/test-port-ctx-2"):
                pass  # Should not reach here
        self.assertIn("locked", str(ctx.exception).lower())
        lock1.release()


class TestPortLockError(unittest.TestCase):
    """Test PortLockError exception."""

    def test_is_exception(self):
        self.assertTrue(issubclass(PortLockError, Exception))

    def test_message(self):
        err = PortLockError("test message")
        self.assertEqual(str(err), "test message")


class TestPortLockEdgeCases(unittest.TestCase):
    """Test edge cases and error handling."""

    def test_acquire_creates_lock_dir(self):
        """acquire() creates the lock directory if needed."""
        lock = PortLock("/dev/test-port-mkdir")
        self.assertTrue(lock.acquire())
        self.assertTrue(os.path.isdir(_LOCK_DIR))
        lock.release()

    @patch(
        "fpbinject.utils.port_lock.os.makedirs",
        side_effect=OSError("permission denied"),
    )
    def test_acquire_fails_open_on_dir_error(self, mock_makedirs):
        """If lock dir creation fails, acquire fails open (returns True)."""
        lock = PortLock("/dev/test-port-fail-open")
        # The open() call will also fail since dir doesn't exist,
        # but the function should handle it gracefully
        result = lock.acquire()
        # Should fail open (return True) to not block operations
        self.assertTrue(result)

    def test_del_releases(self):
        """__del__ releases the lock."""
        lock = PortLock("/dev/test-port-del")
        lock.acquire()
        del lock
        # After del, another lock should be acquirable
        lock2 = PortLock("/dev/test-port-del")
        self.assertTrue(lock2.acquire())
        lock2.release()


class TestLockPathAliases(unittest.TestCase):
    """Aliases of one device (e.g. /dev/serial/by-id/...) must share a lock."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dev = os.path.join(self.tmp.name, "ttyFAKE0")
        open(self.dev, "w").close()
        self.alias = os.path.join(self.tmp.name, "by-id-alias")
        os.symlink(self.dev, self.alias)

    def tearDown(self):
        self.tmp.cleanup()

    def test_symlink_shares_lock_path(self):
        self.assertEqual(_lock_path_for_port(self.dev), _lock_path_for_port(self.alias))

    def test_same_port_accepts_alias(self):
        lock = PortLock(self.dev)
        self.assertTrue(lock.same_port(self.alias))
        self.assertFalse(lock.same_port("/dev/some-other-port"))

    def test_alias_conflicts_with_real_path(self):
        first = PortLock(self.dev)
        self.assertTrue(first.acquire())
        second = PortLock(self.alias)
        try:
            self.assertFalse(second.acquire())
        finally:
            first.release()

    def test_nonexistent_port_name_kept_as_given(self):
        """COM3 and unplugged devices are not resolved against the cwd."""
        self.assertNotEqual(_lock_path_for_port("COM3"), _lock_path_for_port("COM4"))
        cwd = os.getcwd()
        try:
            os.chdir(self.tmp.name)
            in_other_cwd = _lock_path_for_port("COM3")
        finally:
            os.chdir(cwd)
        self.assertEqual(in_other_cwd, _lock_path_for_port("COM3"))


class TestAcquirePortLock(unittest.TestCase):
    def test_success(self):
        lock, error = acquire_port_lock("/dev/test-port-helper-ok")
        try:
            self.assertIsNone(error)
            self.assertIsInstance(lock, PortLock)
        finally:
            lock.release()

    def test_held_reports_owner_as_device_busy(self):
        holder = PortLock("/dev/test-port-helper-busy")
        self.assertTrue(holder.acquire())
        try:
            lock, error = acquire_port_lock("/dev/test-port-helper-busy")
        finally:
            holder.release()
        self.assertIsNone(lock)
        self.assertTrue(error.startswith("[device_busy] "))
        self.assertIn("/dev/test-port-helper-busy", error)
        self.assertIn(f"PID {os.getpid()}", error)


class TestOwnerPidSurvivesProbing(unittest.TestCase):
    """Looking at a held lock must not erase the PID of its owner."""

    PORT = "/dev/test-port-owner-pid"

    def test_failed_acquire_and_is_locked_keep_owner_pid(self):
        owner = PortLock(self.PORT)
        self.assertTrue(owner.acquire())
        try:
            self.assertFalse(PortLock(self.PORT).acquire())
            self.assertTrue(PortLock(self.PORT).is_locked())
            self.assertEqual(owner.get_owner_pid(), str(os.getpid()))
        finally:
            owner.release()

    def test_stale_pid_is_fully_replaced(self):
        """A leftover file from a dead process (longer PID) leaves no residue."""
        lock = PortLock(self.PORT)
        os.makedirs(_LOCK_DIR, exist_ok=True)
        with open(_lock_path_for_port(self.PORT), "w") as f:
            f.write("99999999999\n")
        try:
            self.assertTrue(lock.acquire())
            self.assertEqual(lock.get_owner_pid(), str(os.getpid()))
        finally:
            lock.release()


class TestDescribePortUsers(unittest.TestCase):
    def test_name_pid_and_command(self):
        text = describe_port_users(
            [{"pid": 42, "name": "minicom", "cmdline": "minicom -D /dev/ttyUSB0"}]
        )
        self.assertEqual(text, "minicom (PID 42): minicom -D /dev/ttyUSB0")

    def test_missing_command(self):
        text = describe_port_users([{"pid": 7, "name": "screen", "cmdline": ""}])
        self.assertEqual(text, "screen (PID 7)")

    def test_long_command_is_truncated(self):
        text = describe_port_users([{"pid": 1, "name": "x", "cmdline": "a" * 500}])
        self.assertLess(len(text), 120)

    def test_more_than_three_users_summarised(self):
        users = [{"pid": i, "name": f"p{i}", "cmdline": ""} for i in range(1, 6)]
        text = describe_port_users(users)
        self.assertIn("p3 (PID 3)", text)
        self.assertNotIn("p4", text)
        self.assertTrue(text.endswith("and 2 more"))


@unittest.skipUnless(sys.platform.startswith("linux"), "needs /proc")
class TestFindSerialPortUsers(unittest.TestCase):
    """Scans /proc/*/fd, using a pty as a stand-in for a serial device."""

    def setUp(self):
        self.master, self.slave = os.openpty()
        self.name = os.ttyname(self.slave)
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            p.kill()
            p.wait()
            p.stdout.close()
        os.close(self.master)
        os.close(self.slave)

    def _hold(self, path):
        """Start a process that keeps `path` open; returns once it has."""
        code = (
            "import sys, time; f = open(sys.argv[1], 'rb'); "
            "print('ready', flush=True); time.sleep(60)"
        )
        p = subprocess.Popen([sys.executable, "-c", code, path], stdout=subprocess.PIPE)
        self.assertEqual(p.stdout.readline().strip(), b"ready")
        self.procs.append(p)
        return p

    def test_own_process_is_not_reported(self):
        # this test process holds the pty slave open itself
        self.assertEqual(find_serial_port_users(self.name), [])

    def test_other_process_is_reported(self):
        p = self._hold(self.name)
        users = find_serial_port_users(self.name)
        self.assertEqual([u["pid"] for u in users], [p.pid])
        self.assertTrue(users[0]["name"])
        self.assertIn(self.name, users[0]["cmdline"])

    def test_found_through_symlink_alias(self):
        with tempfile.TemporaryDirectory() as d:
            alias = os.path.join(d, "by-id-alias")
            os.symlink(self.name, alias)
            p = self._hold(alias)
            self.assertEqual([u["pid"] for u in find_serial_port_users(alias)], [p.pid])
            self.assertEqual(
                [u["pid"] for u in find_serial_port_users(self.name)], [p.pid]
            )

    def test_free_again_after_holder_exits(self):
        p = self._hold(self.name)
        p.kill()
        p.wait()
        self.assertEqual(find_serial_port_users(self.name), [])

    def test_missing_device(self):
        self.assertEqual(find_serial_port_users("/dev/does-not-exist-fpb"), [])

    def test_unreadable_process_entries_are_skipped(self):
        """Other users' /proc/<pid>/fd cannot be listed; that must not raise."""
        p = self._hold(self.name)
        real_listdir = os.listdir

        def deny_fd_dirs(path="."):
            if str(path).startswith("/proc/") and str(path).endswith("/fd"):
                raise PermissionError(13, "denied")
            return real_listdir(path)

        with patch("fpbinject.utils.port_lock.os.listdir", side_effect=deny_fd_dirs):
            self.assertEqual(find_serial_port_users(self.name), [])
        self.assertEqual([u["pid"] for u in find_serial_port_users(self.name)], [p.pid])

    def test_proc_not_listable(self):
        with patch("fpbinject.utils.port_lock.os.listdir", side_effect=OSError("x")):
            self.assertEqual(find_serial_port_users(self.name), [])


class TestFindSerialPortUsersPlatform(unittest.TestCase):
    def test_not_linux_returns_empty(self):
        with patch("fpbinject.utils.port_lock.sys.platform", "win32"):
            self.assertEqual(find_serial_port_users("COM3"), [])


if __name__ == "__main__":
    unittest.main()
