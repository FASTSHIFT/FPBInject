# MIT License
# Copyright (c) 2025 - 2026 _VIFEXTech
"""Threads for the browser build, where Pyodide has none.

The server code is written for threads (the device worker, transfer and
symbol read tasks, SSE queues). Here each thread runs as its own task with
stack switching (JSPI), so it can block in the middle of Python code:

- ``Thread.start()`` hands the thread body to JavaScript, which runs it with
  ``callPromising()`` on the next turn of the event loop.
- ``Lock`` waits by suspending the task on a JavaScript promise that the
  holder resolves when it releases the lock. ``RLock``, ``Condition``,
  ``Event``, ``Semaphore`` and ``queue.Queue`` are built on it, so they block
  the same way instead of spinning.
- ``get_ident()`` comes from a context variable, so every task has its own
  thread identity: RLock owners, ``current_thread()`` and the device
  worker's "am I the worker thread" check behave as with real threads.

Only one task runs at a time; a task gives the others a turn when it
blocks (a lock, ``time.sleep``, a serial read).
"""

import _thread
import collections
import contextvars
import itertools
import logging
import threading
import traceback

_log = logging.getLogger(__name__)
_ids = itertools.count(1 << 20)
_ident = contextvars.ContextVar("fpb_green_ident", default=None)
_host = None  # the worker's JavaScript bridge (fpb_host module)
_MAIN_IDENT = threading.main_thread().ident


def get_ident():
    """Identity of the running task (the main thread outside any task)."""
    value = _ident.get()
    return _MAIN_IDENT if value is None else value


class Lock:
    """A lock that suspends the waiting task until the holder releases it.

    ``release()`` hands the lock straight to the first waiter that is still
    waiting, so a waiter whose timeout fired meanwhile is skipped.
    """

    __slots__ = ("_held", "_waiters", "__weakref__")

    def __init__(self):
        self._held = False
        self._waiters = collections.deque()

    def acquire(self, blocking=True, timeout=-1):
        if not self._held:
            self._held = True
            return True
        if not blocking or timeout == 0:
            return False
        ms = -1 if timeout is None or timeout < 0 else max(1, int(timeout * 1000))
        waiter = _host.waiter(ms)
        self._waiters.append(waiter)
        if _wait(waiter.promise):
            return True  # handed over by release(): _held stays True
        try:
            self._waiters.remove(waiter)
        except ValueError:
            pass
        return False

    def release(self):
        if not self._held:
            raise RuntimeError("release unlocked lock")
        while self._waiters:
            if self._waiters.popleft().wake():
                return
        self._held = False

    def locked(self):
        return self._held

    def _at_fork_reinit(self):
        self._held = False
        self._waiters.clear()

    __enter__ = acquire

    def __exit__(self, *exc):
        self.release()

    def __repr__(self):
        return f"<fpb_browser.green.Lock {'locked' if self._held else 'unlocked'}>"


def _wait(promise):
    from pyodide.ffi import run_sync

    return bool(run_sync(promise))


def enter_task(thread):
    """Give the running task a new identity and register ``thread`` for it."""
    ident = next(_ids)
    _ident.set(ident)
    thread._ident = ident
    thread._native_id = ident
    with threading._active_limbo_lock:
        threading._active[ident] = thread
    return ident


def leave_task(ident):
    with threading._active_limbo_lock:
        threading._active.pop(ident, None)


def _run_thread(thread):
    ident = enter_task(thread)
    try:
        thread.run()
    except SystemExit:
        pass
    except BaseException:
        _log.error("Exception in thread %s:\n%s", thread.name, traceback.format_exc())
    finally:
        thread._fpb_done.set()
        leave_task(ident)


def _start(self):
    if not self._initialized:
        raise RuntimeError("thread.__init__() not called")
    if self._started.is_set():
        raise RuntimeError("threads can only be started once")
    self._fpb_done = threading.Event()
    # Alive from now on, as after a real start() (which waits for the thread)
    self._started.set()
    _host.spawn(lambda: _run_thread(self))


def _is_alive(self):
    done = getattr(self, "_fpb_done", None)
    return done is not None and not done.is_set()


def _join(self, timeout=None):
    if not self._started.is_set():
        raise RuntimeError("cannot join thread before it is started")
    if self is threading.current_thread():
        raise RuntimeError("cannot join current thread")
    done = getattr(self, "_fpb_done", None)
    if done is not None:
        done.wait(timeout)


def install(host):
    """Patch ``threading`` (and ``_thread``) before the server is imported."""
    global _host
    _host = host
    threading.get_ident = get_ident
    _thread.get_ident = get_ident
    threading._allocate_lock = Lock
    threading.Lock = Lock
    _thread.allocate_lock = Lock
    # RLock() then builds the Python RLock on the Lock above
    threading._CRLock = None
    threading.Thread.start = _start
    threading.Thread.is_alive = _is_alive
    threading.Thread.join = _join
