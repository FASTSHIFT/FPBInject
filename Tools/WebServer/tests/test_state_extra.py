#!/usr/bin/env python3
"""Additional tests for core/state.py (logging handler and persistence failures)."""

import logging
import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.core import state as state_mod  # noqa: E402
from fpbinject.core.state import AppState, DeviceState, ToolLogHandler  # noqa: E402


def _record(msg="hello", level=logging.INFO):
    return logging.LogRecord("t", level, "", 0, msg, (), None)


class TestToolLogHandlerFailure(unittest.TestCase):
    def test_sink_failure_is_routed_to_handle_error(self):
        device = MagicMock()
        device.add_tool_log.side_effect = RuntimeError("log buffer closed")
        handler = ToolLogHandler(device)
        handler.setFormatter(logging.Formatter("%(message)s"))
        record = _record()
        with patch.object(handler, "handleError") as handle_error:
            handler.emit(record)
        handle_error.assert_called_once_with(record)

    def test_critical_maps_to_error_and_unknown_level_to_info(self):
        device = DeviceState()
        handler = ToolLogHandler(device, prefix="x")
        handler.setFormatter(logging.Formatter("%(message)s"))
        handler.emit(_record("boom", logging.CRITICAL))
        handler.emit(_record("odd", 25))
        self.assertEqual(device.tool_log[0]["message"], "[ERROR] x: boom")
        self.assertEqual(device.tool_log[1]["message"], "[INFO] x: odd")


class TestCallerName(unittest.TestCase):
    def test_frame_inspection_failure_yields_unknown(self):
        with patch("inspect.currentframe", side_effect=RuntimeError("no frames")):
            self.assertEqual(state_mod._get_caller_name(), "unknown")

    def test_depth_beyond_stack_yields_unknown(self):
        self.assertEqual(state_mod._get_caller_name(depth=10_000), "unknown")

    def test_returns_name_of_calling_function(self):
        def helper():
            return state_mod._get_caller_name(depth=1)

        self.assertEqual(helper(), "helper")


class TestSaveConfigFailure(unittest.TestCase):
    def test_unwritable_location_is_logged_not_raised(self):
        with tempfile.TemporaryDirectory() as d:
            blocker = os.path.join(d, "blocker")
            with open(blocker, "w") as f:
                f.write("file, not a directory")
            app_state = AppState()
            app_state.config_path = os.path.join(blocker, "sub", "config.json")
            with self.assertLogs("fpbinject.core.state", level="ERROR") as logs:
                app_state.save_config()
        self.assertTrue(any("Error saving config" in m for m in logs.output))
        self.assertFalse(os.path.exists(app_state.config_path))

    def test_in_memory_mode_writes_nothing(self):
        app_state = AppState()
        app_state.config_path = None
        log = logging.getLogger("fpbinject.core.state")
        with self.assertLogs(log, level="DEBUG") as logs:
            log.debug("sentinel")  # assertLogs needs at least one record
            with patch("builtins.open") as opened:
                app_state.save_config()
        opened.assert_not_called()
        self.assertEqual([r.getMessage() for r in logs.records], ["sentinel"])


if __name__ == "__main__":
    unittest.main()
