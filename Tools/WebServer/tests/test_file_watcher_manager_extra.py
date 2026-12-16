#!/usr/bin/env python3
"""Additional tests for services/file_watcher_manager.py (error and progress paths)."""

import os
import sys
import tempfile
import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.core.state import DeviceState, state  # noqa: E402
from fpbinject.services import file_watcher_manager as fwm  # noqa: E402

GEN = "fpbinject.core.patch_generator.PatchGenerator"
GET_FPB = "fpbinject.routes.get_fpb_inject"
WORKER = "fpbinject.services.device_worker.run_in_device_worker"


class SyncThread:
    """threading.Thread stand-in that runs the target inline on start()."""

    def __init__(self, target=None, daemon=None, **kwargs):
        self._target = target

    def start(self):
        self._target()


def _run_inline(device, func, timeout=5.0):
    func()
    return True


def _fpb_with_session():
    fpb = Mock()

    @contextmanager
    def _fl_session():
        try:
            yield fpb
        finally:
            fpb.exit_fl_mode()

    fpb.fl_session.side_effect = _fl_session
    return fpb


class WatcherTestCase(unittest.TestCase):
    def setUp(self):
        state.device = DeviceState()
        state.file_watcher = None
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(setattr, fwm, "_elf_watcher", None)
        self.elf = os.path.join(self.tmp.name, "app.elf")
        with open(self.elf, "wb") as f:
            f.write(b"\x7fELF")


class TestElfWatcherHelpers(WatcherTestCase):
    def test_stop_clears_watcher_even_when_stop_fails(self):
        fwm._elf_watcher = Mock()
        with patch(
            "fpbinject.services.file_watcher.stop_watching",
            side_effect=RuntimeError("observer dead"),
        ) as stop:
            fwm.stop_elf_watcher()
        stop.assert_called_once()
        self.assertIsNone(fwm._elf_watcher)

    def test_check_changed_tolerates_stat_failure(self):
        state.device.elf_path = self.elf
        state.device.elf_file_mtime = 10.0
        state.device.elf_file_changed = False
        with patch.object(os.path, "getmtime", side_effect=OSError("gone")):
            result = fwm.check_elf_file_changed()
        self.assertEqual(result, {"changed": False, "elf_path": self.elf})

    def test_check_changed_detects_newer_mtime(self):
        state.device.elf_path = self.elf
        state.device.elf_file_mtime = os.path.getmtime(self.elf) - 100
        result = fwm.check_elf_file_changed()
        self.assertTrue(result["changed"])
        self.assertTrue(state.device.elf_file_changed)

    def test_acknowledge_tolerates_stat_failure_and_clears_flag(self):
        state.device.elf_path = self.elf
        state.device.elf_file_changed = True
        state.device.elf_file_mtime = 42.0
        with patch.object(os.path, "getmtime", side_effect=OSError("gone")):
            fwm.acknowledge_elf_change()
        self.assertFalse(state.device.elf_file_changed)
        self.assertEqual(state.device.elf_file_mtime, 42.0)

    def test_acknowledge_refreshes_mtime_and_clears_ghidra_cache(self):
        state.device.elf_path = self.elf
        state.device.elf_file_changed = True
        with patch("fpbinject.core.elf_utils.clear_ghidra_cache") as clear:
            fwm.acknowledge_elf_change()
        clear.assert_called_once_with()
        self.assertEqual(state.device.elf_file_mtime, os.path.getmtime(self.elf))

    def test_acknowledge_without_elf_utils_is_silent(self):
        state.device.elf_file_changed = True
        with patch.dict(sys.modules, {"fpbinject.core.elf_utils": None}):
            fwm.acknowledge_elf_change()
        self.assertFalse(state.device.elf_file_changed)

    def test_change_callback_survives_vanished_file(self):
        state.device.elf_path = self.elf
        state.device.elf_file_mtime = 1.0
        with patch.object(os.path, "getmtime", side_effect=OSError("gone")):
            fwm._on_elf_file_change(self.elf, "modified")
        self.assertTrue(state.device.elf_file_changed)
        self.assertEqual(state.device.elf_file_mtime, 1.0)

    def test_change_callback_ignores_other_files(self):
        state.device.elf_path = self.elf
        fwm._on_elf_file_change(os.path.join(self.tmp.name, "other.elf"), "modified")
        self.assertFalse(state.device.elf_file_changed)


class AutoInjectCase(WatcherTestCase):
    """Runs _trigger_auto_inject synchronously with mocked collaborators."""

    def setUp(self):
        super().setUp()
        self.src = os.path.join(self.tmp.name, "patch.c")
        with open(self.src, "w") as f:
            f.write("void fn_a(void) {}\n")
        fake_threading = Mock()
        fake_threading.Thread = SyncThread
        for p in (
            patch.object(fwm, "threading", fake_threading),
            patch(WORKER, side_effect=_run_inline),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.gen = Mock()
        self.fpb = _fpb_with_session()
        for p in (
            patch(GEN, return_value=self.gen),
            patch(GET_FPB, return_value=self.fpb),
        ):
            p.start()
            self.addCleanup(p.stop)

    def device(self):
        return state.device


class TestAutoUnpatchFailures(AutoInjectCase):
    def setUp(self):
        super().setUp()
        self.gen.generate_patch_inplace.return_value = (None, [])
        self.device().inject_active = True
        self.device().last_inject_target = "fn_a"

    def test_unpatch_rejected_by_device(self):
        self.fpb.unpatch.return_value = (False, "slot busy")
        fwm._trigger_auto_inject(self.src)
        dev = self.device()
        self.assertEqual(
            dev.auto_inject_message, "Failed to clear injection: slot busy"
        )
        self.assertTrue(dev.inject_active)
        self.assertNotEqual(dev.auto_inject_status, "success")
        self.fpb.exit_fl_mode.assert_called_once_with()

    def test_unpatch_exception_is_reported(self):
        self.fpb.unpatch.side_effect = RuntimeError("serial dropped")
        fwm._trigger_auto_inject(self.src)
        dev = self.device()
        self.assertEqual(
            dev.auto_inject_message, "Failed to clear injection: serial dropped"
        )
        self.assertTrue(dev.inject_active)

    def test_worker_timeout_is_reported(self):
        with patch(WORKER, return_value=False):
            fwm._trigger_auto_inject(self.src)
        dev = self.device()
        self.assertEqual(
            dev.auto_inject_message, "Failed to clear injection: DeviceWorker timeout"
        )
        self.assertTrue(dev.inject_active)
        self.fpb.unpatch.assert_not_called()


class TestAutoInjectProgress(AutoInjectCase):
    def setUp(self):
        super().setUp()
        self.gen.generate_patch_inplace.return_value = (self.src, [1])
        self.device().ser = Mock()
        self.device().ser.isOpen.return_value = True
        self.clock = [1000.0]
        fake_time = Mock()
        fake_time.time.side_effect = lambda: self.clock[0]
        patcher = patch.object(fwm, "time", fake_time)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_progress_callback_computes_speed_eta_and_progress(self):
        seen = []

        def inject_multi(**kwargs):
            progress = kwargs["progress_callback"]
            progress(100, 400)
            seen.append(self._snapshot())
            self.clock[0] += 2.0
            progress(200, 400)
            seen.append(self._snapshot())
            self.clock[0] += 0.05
            progress(300, 400)
            seen.append(self._snapshot())
            return True, {"successful_count": 1, "total_count": 1, "injections": []}

        self.fpb.inject_multi.side_effect = inject_multi
        fwm._trigger_auto_inject(self.src)
        # first call: no elapsed time yet -> speed 0, eta 0
        self.assertEqual(seen[0], (60 + 25.0 * 0.35, 0.0, 0.0))
        # second call: 100 bytes after the first report, 2 s later, 200 bytes left
        self.assertEqual(seen[1], (60 + 50.0 * 0.35, 50.0, 4.0))
        # third call: interval < 0.1 s -> average since the first report (200 B / 2.05 s)
        speed = round(200 / 2.05, 1)
        eta = round(100 / speed, 1)
        self.assertEqual(seen[2], (60 + 75.0 * 0.35, speed, eta))
        self.assertEqual(self.device().auto_inject_status, "success")

    def test_speed_uses_bytes_since_previous_sample(self):
        seen = []

        def inject_multi(**kwargs):
            progress = kwargs["progress_callback"]
            progress(100, 400)
            self.clock[0] += 2.0
            progress(200, 400)
            self.clock[0] += 1.0
            progress(350, 400)
            seen.append(self._snapshot())
            return True, {"successful_count": 1, "total_count": 1, "injections": []}

        self.fpb.inject_multi.side_effect = inject_multi
        fwm._trigger_auto_inject(self.src)
        # 150 bytes in the last 1 s; 50 bytes remain
        self.assertEqual(seen[0], (60 + 87.5 * 0.35, 150.0, 0.3))

    def test_slow_upload_still_reports_eta(self):
        seen = []

        def inject_multi(**kwargs):
            progress = kwargs["progress_callback"]
            progress(1, 400)
            self.clock[0] += 2.0
            progress(5, 400)
            seen.append(self._snapshot())
            return True, {"successful_count": 1, "total_count": 1, "injections": []}

        self.fpb.inject_multi.side_effect = inject_multi
        fwm._trigger_auto_inject(self.src)
        # 4 bytes in 2 s; 395 bytes are left
        self.assertEqual(seen[0][1:], (2.0, 197.5))

    def _snapshot(self):
        d = self.device()
        return (d.auto_inject_progress, d.auto_inject_speed, d.auto_inject_eta)

    def test_status_callback_tracks_function_and_resets_upload_state(self):
        seen = []

        def inject_multi(**kwargs):
            progress, status = kwargs["progress_callback"], kwargs["status_callback"]
            progress(100, 200)
            self.clock[0] += 1.0
            status({"stage": "injecting", "name": "fn_a", "index": 0, "total": 2})
            d = self.device()
            seen.append(
                (
                    d.auto_inject_status,
                    d.auto_inject_message,
                    d.auto_inject_inject_name,
                    d.auto_inject_inject_index,
                    d.auto_inject_inject_total,
                )
            )
            # upload tracking restarts: first callback again reports speed 0
            progress(500_000, 1_000_000)
            seen.append(self.device().auto_inject_speed)
            status({"stage": "compiling", "name": "ignored"})
            seen.append(self.device().auto_inject_inject_name)
            return True, {"successful_count": 1, "total_count": 1, "injections": []}

        self.fpb.inject_multi.side_effect = inject_multi
        fwm._trigger_auto_inject(self.src)
        self.assertEqual(
            seen[0], ("injecting", "Injecting fn_a (1/2)...", "fn_a", 0, 2)
        )
        self.assertEqual(seen[1], 0.0)
        self.assertEqual(seen[2], "fn_a")

    def test_cancel_during_upload_marks_status_cancelled(self):
        from fpbinject.app.routes.fpb import _inject_cancelled

        self.addCleanup(_inject_cancelled.clear)

        def inject_multi(**kwargs):
            _inject_cancelled.set()
            kwargs["progress_callback"](10, 100)
            self.fail("progress callback must abort the upload")

        self.fpb.inject_multi.side_effect = inject_multi
        fwm._trigger_auto_inject(self.src)
        dev = self.device()
        self.assertEqual(dev.auto_inject_status, "cancelled")
        self.assertEqual(dev.auto_inject_message, "Injection cancelled by user")
        self.assertEqual(dev.auto_inject_progress, 0)
        self.fpb.exit_fl_mode.assert_called_once_with()
        self.assertFalse(dev.inject_active)

    def test_failed_injection_lists_first_three_errors(self):
        self.fpb.inject_multi.return_value = (
            False,
            {"error": "ignored", "errors": ["e1", "e2", "e3", "e4"]},
        )
        fwm._trigger_auto_inject(self.src)
        dev = self.device()
        self.assertEqual(dev.auto_inject_status, "failed")
        self.assertEqual(dev.auto_inject_message, "Injection failed: e1; e2; e3")
        self.assertEqual(dev.auto_inject_progress, 0)


if __name__ == "__main__":
    unittest.main()
