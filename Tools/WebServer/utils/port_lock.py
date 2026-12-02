#!/usr/bin/env python3

# MIT License
# Copyright (c) 2025 - 2026 _VIFEXTech

"""
Serial port lock utility for FPBInject.

Provides file-based locking to prevent multiple processes from
accessing the same serial port simultaneously.
"""

import hashlib
import logging
import os
import sys
import tempfile

logger = logging.getLogger(__name__)

# Lock directory
_LOCK_DIR = os.path.join(tempfile.gettempdir(), "fpbinject-locks")


def _canonical_port(port: str) -> str:
    """Resolve symlinks so aliases of one device share a lock.

    e.g. /dev/serial/by-id/usb-XYZ and /dev/ttyUSB0 are the same device. Names
    that do not exist as a path (COM3, a device not plugged in yet) are kept
    as given, so Windows port names stay independent of the working directory.
    """
    try:
        if os.path.exists(port):
            return os.path.realpath(port)
    except (OSError, ValueError):
        pass
    return port


def _lock_path_for_port(port: str) -> str:
    """Get the lock file path for a given serial port."""
    port_hash = hashlib.md5(_canonical_port(port).encode()).hexdigest()[:8]
    return os.path.join(_LOCK_DIR, f"fpbinject-{port_hash}.lock")


def find_serial_port_users(port: str) -> list:
    """List other processes that currently have the serial device open.

    Opening a tty twice succeeds silently on Linux (pyserial does not take an
    exclusive lock by default), and the two readers then steal bytes from each
    other. This looks for such holders by scanning /proc/*/fd, the same way
    get_port_owner() finds the owner of a TCP port.

    Returns a list of {"pid", "name", "cmdline"} dicts, excluding this
    process. Linux only: elsewhere, or when the device does not exist, the
    list is empty. Processes whose /proc entry is not readable (other users,
    without root) cannot be seen.
    """
    if not sys.platform.startswith("linux"):
        return []

    try:
        if not os.path.exists(port):
            return []
        target = os.path.realpath(port)
    except (OSError, ValueError):
        return []

    me = os.getpid()
    users = []
    try:
        entries = os.listdir("/proc")
    except OSError:
        return []

    for entry in entries:
        if not entry.isdigit() or int(entry) == me:
            continue
        fd_dir = f"/proc/{entry}/fd"
        try:
            fds = os.listdir(fd_dir)
        except OSError:  # exited, or not ours to read
            continue
        for fd in fds:
            try:
                if os.path.realpath(os.readlink(f"{fd_dir}/{fd}")) != target:
                    continue
            except OSError:
                continue
            name, cmdline = "unknown", ""
            try:
                with open(f"/proc/{entry}/comm") as f:
                    name = f.read().strip() or name
                with open(f"/proc/{entry}/cmdline") as f:
                    cmdline = f.read().replace("\x00", " ").strip()
            except OSError:
                pass
            users.append({"pid": int(entry), "name": name, "cmdline": cmdline})
            break
    return users


def describe_port_users(users: list) -> str:
    """Format find_serial_port_users() results for an error message."""
    parts = []
    for u in users[:3]:
        label = f"{u['name']} (PID {u['pid']})"
        if u["cmdline"]:
            label += f": {u['cmdline'][:80]}"
        parts.append(label)
    if len(users) > 3:
        parts.append(f"and {len(users) - 3} more")
    return ", ".join(parts)


class PortLock:
    """File-based lock for serial port exclusive access.

    Uses fcntl (Unix) or msvcrt (Windows) for advisory file locking.
    The lock is automatically released when the file descriptor is closed
    or the process exits.
    """

    def __init__(self, port: str):
        self._port = port
        self._lock_path = _lock_path_for_port(port)
        self._lock_fd = None

    @property
    def port(self) -> str:
        return self._port

    def same_port(self, port: str) -> bool:
        """True if ``port`` is the device this lock guards (aliases included)."""
        return self._lock_path == _lock_path_for_port(port)

    def acquire(self) -> bool:
        """Try to acquire the lock. Returns True on success, False if held."""
        try:
            os.makedirs(_LOCK_DIR, exist_ok=True)
        except OSError as e:
            logger.warning(f"Cannot create lock dir {_LOCK_DIR}: {e}")
            return True  # Fail open: allow operation if lock dir is broken

        try:
            # "a+", not "w": opening must not truncate. A failed attempt would
            # otherwise erase the PID the current owner wrote into the file.
            self._lock_fd = open(self._lock_path, "a+")
            self._lock_fd.seek(0)  # msvcrt locks from the current position
        except OSError as e:
            logger.warning(f"Cannot create lock file {self._lock_path}: {e}")
            return True  # Fail open: allow operation if lock dir is broken

        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(self._lock_fd.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

            # Write owner info (we hold the lock, so replacing it is safe)
            self._lock_fd.seek(0)
            self._lock_fd.truncate()
            self._lock_fd.write(f"{os.getpid()}\n")
            self._lock_fd.flush()
            logger.debug(f"Acquired port lock for {self._port}")
            return True

        except (BlockingIOError, OSError):
            # Lock held by another process
            owner = self.get_owner_pid()
            logger.debug(f"Port lock for {self._port} held by PID {owner}")
            self._lock_fd.close()
            self._lock_fd = None
            return False

    def release(self):
        """Release the lock."""
        if self._lock_fd is None:
            return

        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(self._lock_fd.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._lock_fd, fcntl.LOCK_UN)
        except OSError:
            pass

        try:
            self._lock_fd.close()
        except OSError:
            pass
        self._lock_fd = None

        try:
            os.unlink(self._lock_path)
        except OSError:
            pass

        logger.debug(f"Released port lock for {self._port}")

    def is_locked(self) -> bool:
        """Check if the port is locked by another process (non-destructive)."""
        if not os.path.exists(self._lock_path):
            return False

        try:
            fd = open(self._lock_path, "a+")  # never truncate the owner's PID
            fd.seek(0)
        except OSError:
            return True

        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(fd.fileno(), msvcrt.LK_NBLCK, 1)
                msvcrt.locking(fd.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fd, fcntl.LOCK_UN)
            fd.close()
            return False  # Was able to lock → not held
        except (BlockingIOError, OSError):
            fd.close()
            return True  # Could not lock → held by someone

    def get_owner_pid(self) -> str:
        """Read the PID of the lock owner from the lock file."""
        try:
            with open(self._lock_path, "r") as f:
                return f.read().strip()
        except (OSError, ValueError):
            return "unknown"

    def __enter__(self):
        if not self.acquire():
            raise PortLockError(
                f"Serial port {self._port} is locked by another process "
                f"(PID: {self.get_owner_pid()})"
            )
        return self

    def __exit__(self, *args):
        self.release()

    def __del__(self):
        self.release()


class PortLockError(Exception):
    """Raised when a port lock cannot be acquired."""

    pass


def acquire_port_lock(port: str):
    """Acquire the cross-process lock for ``port``.

    Returns ``(lock, None)`` on success, or ``(None, error)`` where ``error``
    is a ``[device_busy] ...`` string naming the owner PID, in the format the
    connect route and the UI already understand.
    """
    lock = PortLock(port)
    if lock.acquire():
        return lock, None
    return None, (
        f"[device_busy] Serial port {port} is already in use by another "
        f"FPBInject process (PID {lock.get_owner_pid()})"
    )
