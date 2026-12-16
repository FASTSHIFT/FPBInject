#!/usr/bin/env python3
"""Additional tests for cli/fpb_cli.py (connection executor, serial I/O, dispatch)."""

import contextlib
import io
import json
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.cli.connection_plan import ConnectionMode, ConnectionPlan  # noqa: E402
from fpbinject.cli.fpb_cli import (  # noqa: E402
    DEFAULT_SERVER_URL,
    FPBCLI,
    FPBCLIError,
    ProxyAuthError,
    main,
)

MOD = "fpbinject.cli.fpb_cli"
PORT = "/dev/ttyUSB0"


class FakeSerial:
    """Minimal serial stand-in that serves queued byte chunks."""

    def __init__(self, chunks=()):
        self.chunks = list(chunks)
        self.idle_polls = 0  # in_waiting reports 0 this many times first
        self.polls = 0
        self.written = []
        self.flushed = 0

    @property
    def in_waiting(self):
        self.polls += 1
        if self.idle_polls > 0:
            self.idle_polls -= 1
            return 0
        return len(self.chunks[0]) if self.chunks else 0

    def read(self, n):
        return self.chunks.pop(0)

    def write(self, data):
        self.written.append(data)

    def flush(self):
        self.flushed += 1

    def close(self):
        pass


class CliTestCase(unittest.TestCase):
    """Base class: an offline FPBCLI plus a helper to capture its JSON output."""

    def setUp(self):
        self.cli = FPBCLI()
        self.addCleanup(self.cli.cleanup)
        sleeper = patch("time.sleep")
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def capture(self, func, *args, **kwargs):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            func(*args, **kwargs)
        return json.loads(buf.getvalue())

    def use_direct_serial(self, chunks=()):
        ser = FakeSerial(chunks)
        self.cli._device_state.ser = ser
        self.cli._device_state.connected = True
        return ser


class TestLegacyPlan(unittest.TestCase):
    def test_port_without_server_url_targets_default_local_server(self):
        plan = FPBCLI._legacy_kwargs_to_plan(
            direct=False, server_url=None, token="tok", port=PORT, baudrate=57600
        )
        self.assertIs(plan.mode, ConnectionMode.LOCAL_PROXY)
        self.assertEqual(plan.server_url, DEFAULT_SERVER_URL)
        self.assertEqual(plan.token, "tok")
        self.assertEqual(plan.serial_port, PORT)
        self.assertEqual(plan.baudrate, 57600)
        self.assertTrue(plan.allow_launch)
        self.assertTrue(plan.allow_direct_fallback)
        self.assertEqual(plan.source, "legacy-local-default")

    def test_constructor_attaches_to_running_default_server(self):
        proxy = MagicMock()
        proxy.is_server_running.return_value = True
        proxy.is_device_connected.return_value = True
        with patch(f"{MOD}.ServerProxy", return_value=proxy) as proxy_cls:
            cli = FPBCLI(port=PORT, token="tok")
        self.addCleanup(cli.cleanup)
        proxy_cls.assert_called_once_with(base_url=DEFAULT_SERVER_URL, token="tok")
        self.assertIs(cli._proxy, proxy)
        self.assertTrue(cli._device_state.connected)


class TestConnectLocal(unittest.TestCase):
    def _cli(self, plan, proxy, verbose=False):
        with patch(f"{MOD}.ServerProxy", return_value=proxy):
            cli = FPBCLI(verbose=verbose, plan=plan)
        self.addCleanup(cli.cleanup)
        return cli

    def _plan(self, **kw):
        base = dict(
            mode=ConnectionMode.LOCAL_PROXY,
            server_url="http://127.0.0.1:5500",
            serial_port=PORT,
            baudrate=115200,
            allow_launch=True,
            allow_direct_fallback=True,
        )
        base.update(kw)
        return ConnectionPlan(**base)

    def test_verbose_attach_to_running_server_logs_url(self):
        proxy = MagicMock()
        proxy.is_server_running.return_value = True
        proxy.is_device_connected.return_value = False
        proxy.connect.return_value = {"success": True}
        with self.assertLogs(level="INFO") as logs:
            cli = self._cli(self._plan(), proxy, verbose=True)
        proxy.connect.assert_called_once_with(PORT, 115200)
        self.assertTrue(cli._device_state.connected)
        self.assertTrue(any("http://127.0.0.1:5500" in m for m in logs.output))

    def test_auto_launch_success_attaches_and_logs(self):
        proxy = MagicMock()
        proxy.is_server_running.return_value = False
        proxy.launch_server.return_value = True
        proxy.is_device_connected.return_value = True
        with self.assertLogs(level="INFO") as logs:
            cli = self._cli(self._plan(), proxy, verbose=True)
        proxy.launch_server.assert_called_once_with()
        self.assertIs(cli._proxy, proxy)
        self.assertTrue(cli._device_state.connected)
        joined = "\n".join(logs.output)
        self.assertIn("auto-launching", joined)
        self.assertIn("WebServer launched", joined)

    def test_launch_failure_falls_back_to_direct_serial(self):
        proxy = MagicMock()
        proxy.is_server_running.return_value = False
        proxy.launch_server.return_value = False
        with patch.object(FPBCLI, "_direct_connect") as direct:
            with self.assertLogs(level="WARNING") as logs:
                cli = self._cli(self._plan(), proxy, verbose=True)
        direct.assert_called_once_with(PORT, 115200)
        self.assertIsNone(cli._proxy)
        self.assertTrue(any("falling back to direct" in m for m in logs.output))

    def test_no_launch_and_no_fallback_stays_unconnected(self):
        proxy = MagicMock()
        proxy.is_server_running.return_value = False
        plan = self._plan(allow_launch=False, allow_direct_fallback=False)
        with patch.object(FPBCLI, "_direct_connect") as direct:
            cli = self._cli(plan, proxy)
        direct.assert_not_called()
        proxy.launch_server.assert_not_called()
        self.assertIsNone(cli._proxy)

    def test_failure_with_cache_handle_invalidates_it(self):
        proxy = MagicMock()
        proxy.is_server_running.return_value = True
        proxy.is_device_connected.side_effect = ProxyAuthError("bad token")
        plan = self._plan(cache_handle="handle-1")
        with patch(f"{MOD}.invalidate_cached_handle") as invalidate:
            with patch(f"{MOD}.ServerProxy", return_value=proxy):
                with self.assertRaises(FPBCLIError) as ctx:
                    FPBCLI(plan=plan)
        self.assertIn("bad token", str(ctx.exception))
        invalidate.assert_called_once_with("handle-1")

    def test_failure_without_cache_handle_does_not_invalidate(self):
        proxy = MagicMock()
        proxy.is_server_running.return_value = True
        proxy.is_device_connected.side_effect = ProxyAuthError("bad token")
        with patch(f"{MOD}.invalidate_cached_handle") as invalidate:
            with patch(f"{MOD}.ServerProxy", return_value=proxy):
                with self.assertRaises(FPBCLIError):
                    FPBCLI(plan=self._plan())
        invalidate.assert_not_called()


class TestConnectRemote(unittest.TestCase):
    URL = "http://192.0.2.10:5500"

    def _plan(self, **kw):
        base = dict(
            mode=ConnectionMode.REMOTE_PROXY, server_url=self.URL, baudrate=115200
        )
        base.update(kw)
        return ConnectionPlan(**base)

    def test_unsuccessful_status_without_port_leaves_cli_offline(self):
        proxy = MagicMock()
        proxy.get_status.return_value = {"success": False}
        with patch(f"{MOD}.ServerProxy", return_value=proxy):
            cli = FPBCLI(plan=self._plan())
        self.addCleanup(cli.cleanup)
        self.assertIsNone(cli._proxy)
        proxy.is_device_connected.assert_not_called()

    def test_unsuccessful_status_with_port_is_an_error(self):
        proxy = MagicMock()
        proxy.get_status.return_value = {"success": False}
        with patch(f"{MOD}.ServerProxy", return_value=proxy):
            with self.assertRaises(FPBCLIError) as ctx:
                FPBCLI(plan=self._plan(serial_port=PORT))
        self.assertIn(self.URL, str(ctx.exception))

    def test_verbose_success_logs_remote_url(self):
        proxy = MagicMock()
        proxy.get_status.return_value = {"success": True}
        proxy.is_device_connected.return_value = True
        with patch(f"{MOD}.ServerProxy", return_value=proxy):
            with self.assertLogs(level="INFO") as logs:
                cli = FPBCLI(verbose=True, plan=self._plan())
        self.addCleanup(cli.cleanup)
        self.assertIs(cli._proxy, proxy)
        self.assertTrue(any("remote WebServer proxy" in m for m in logs.output))

    def test_cache_handle_invalidated_when_unreachable(self):
        proxy = MagicMock()
        proxy.get_status.side_effect = OSError("refused")
        plan = self._plan(serial_port=PORT, cache_handle="h2")
        with patch(f"{MOD}.invalidate_cached_handle") as invalidate:
            with patch(f"{MOD}.ServerProxy", return_value=proxy):
                with self.assertRaises(FPBCLIError):
                    FPBCLI(plan=plan)
        invalidate.assert_called_once_with("h2")


class TestDirectConnect(unittest.TestCase):
    def test_verbose_direct_connect_logs_port(self):
        lock = MagicMock()
        lock.acquire.return_value = True
        plan = ConnectionPlan(mode=ConnectionMode.DIRECT, serial_port=PORT)
        with patch(f"{MOD}.PortLock", return_value=lock) as lock_cls:
            with patch(f"{MOD}.DeviceState.connect", return_value=True) as connect:
                with self.assertLogs(level="INFO") as logs:
                    cli = FPBCLI(verbose=True, plan=plan)
        self.addCleanup(cli._device_state.disconnect)
        lock_cls.assert_called_once_with(PORT)
        connect.assert_called_once_with(PORT, 115200)
        self.assertIs(cli._port_lock, lock)
        self.assertTrue(any(f"Connected to {PORT}" in m for m in logs.output))

    def test_locked_port_reports_owner_pid(self):
        lock = MagicMock()
        lock.acquire.return_value = False
        lock.get_owner_pid.return_value = 4242
        plan = ConnectionPlan(mode=ConnectionMode.DIRECT, serial_port=PORT)
        with patch(f"{MOD}.PortLock", return_value=lock):
            with self.assertRaises(FPBCLIError) as ctx:
                FPBCLI(plan=plan)
        self.assertIn("4242", str(ctx.exception))


class TestGetSymbols(CliTestCase):
    SYMS = {
        "gpio_init": {"addr": 0x100, "sym_type": "function"},
        "main": {"addr": 0x200, "sym_type": "function"},
        "GPIO_state": 0x300,
        "uart_buf": {"addr": 0x400},
    }

    def test_lists_sorted_with_types_and_legacy_int_format(self):
        with patch.object(self.cli._fpb, "get_symbols", return_value=self.SYMS) as gs:
            out = self.capture(self.cli.get_symbols, "/tmp/app.elf")
        gs.assert_called_once_with("/tmp/app.elf")
        self.assertTrue(out["success"])
        self.assertEqual(out["count"], 4)
        self.assertEqual(out["total"], 4)
        names = [s["name"] for s in out["symbols"]]
        self.assertEqual(names, sorted(self.SYMS))
        by_name = {s["name"]: s for s in out["symbols"]}
        self.assertEqual(
            by_name["GPIO_state"],
            {"name": "GPIO_state", "addr": "0x300", "type": "other"},
        )
        self.assertEqual(by_name["main"]["type"], "function")
        self.assertEqual(by_name["uart_buf"]["type"], "other")

    def test_pattern_is_case_insensitive_and_limit_truncates(self):
        with patch.object(self.cli._fpb, "get_symbols", return_value=self.SYMS):
            out = self.capture(self.cli.get_symbols, "/tmp/app.elf", "gpio", 1)
        self.assertEqual(out["total"], 2)
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["symbols"][0]["name"], "GPIO_state")

    def test_failure_is_reported_as_json_error(self):
        with patch.object(self.cli._fpb, "get_symbols", side_effect=OSError("no nm")):
            out = self.capture(self.cli.get_symbols, "/tmp/app.elf")
        self.assertFalse(out["success"])
        self.assertEqual(out["error"], "Get symbols failed: no nm")


class TestDoctor(CliTestCase):
    def test_proxy_probe_produces_suggestions_and_apply_command(self):
        proxy = MagicMock()
        proxy.test_serial.return_value = {
            "success": True,
            "recommended_upload_chunk_size": 128,
            "recommended_download_chunk_size": 1024,
        }
        self.cli._proxy = proxy
        out = self.capture(self.cli.doctor, 32, 256, 1.5, 4)
        proxy.test_serial.assert_called_once_with(32, 256, 1.5, 4, 1.0)
        self.assertTrue(out["success"])
        self.assertEqual(
            out["apply_command"], "--upload-chunk-size 128 --download-chunk-size 1024"
        )
        self.assertEqual(
            out["hint"], "re-run your transfer with: " + out["apply_command"]
        )
        self.assertEqual(len(out["suggestions"]), 2)

    def test_healthy_probe_has_no_suggestions(self):
        proxy = MagicMock()
        proxy.test_serial.return_value = {"success": True}
        self.cli._proxy = proxy
        out = self.capture(self.cli.doctor)
        self.assertEqual(out["suggestions"], [])
        self.assertEqual(out["apply_command"], "")
        self.assertEqual(out["hint"], "serial looks healthy; no tuning needed")

    def test_probe_exception_becomes_error(self):
        proxy = MagicMock()
        proxy.test_serial.side_effect = RuntimeError("link down")
        self.cli._proxy = proxy
        out = self.capture(self.cli.doctor)
        self.assertFalse(out["success"])
        self.assertEqual(out["error"], "doctor failed: link down")


class TestSerialSend(CliTestCase):
    def test_proxy_mode_reads_back_response_after_delay(self):
        proxy = MagicMock()
        proxy.serial_send.return_value = {"success": True}
        proxy.serial_read.return_value = {"raw_data": "  OK\r\n"}
        self.cli._proxy = proxy
        with patch("time.sleep") as sleep:
            out = self.capture(self.cli.serial_send, "help", True, 0.5)
        sleep.assert_called_once_with(0.5)
        proxy.serial_send.assert_called_once_with("help")
        proxy.serial_read.assert_called_once_with(raw_since=0)
        self.assertEqual(out["response"], "OK")

    def test_proxy_mode_without_read_skips_readback(self):
        proxy = MagicMock()
        proxy.serial_send.return_value = {"success": True}
        self.cli._proxy = proxy
        out = self.capture(self.cli.serial_send, "help", False)
        proxy.serial_read.assert_not_called()
        self.assertNotIn("response", out)

    def test_direct_mode_writes_line_and_collects_response(self):
        ser = self.use_direct_serial([b"he", b"llo\r\n"])
        out = self.capture(self.cli.serial_send, "ping", True, 1.0)
        self.assertEqual(ser.written, [b"ping\n"])
        self.assertEqual(ser.flushed, 1)
        self.assertEqual(out, {"success": True, "sent": "ping", "response": "hello"})

    def test_direct_mode_no_read_returns_empty_response(self):
        ser = self.use_direct_serial([b"ignored"])
        out = self.capture(self.cli.serial_send, "ping", False)
        self.assertEqual(ser.written, [b"ping\n"])
        self.assertEqual(out["response"], "")

    def test_direct_mode_silent_device_times_out_with_empty_response(self):
        self.use_direct_serial([])
        out = self.capture(self.cli.serial_send, "ping", True, 0.02)
        self.assertTrue(out["success"])
        self.assertEqual(out["response"], "")

    def test_requires_connected_device(self):
        out = self.capture(self.cli.serial_send, "ping")
        self.assertFalse(out["success"])
        self.assertIn("No device connected", out["error"])


class TestSerialReadDirect(CliTestCase):
    def test_returns_lines_and_counts(self):
        self.use_direct_serial([b"one\ntwo\n\nthree\n"])
        out = self.capture(self.cli.serial_read, 1.0, 2)
        self.assertTrue(out["success"])
        self.assertEqual(out["log"], ["two", "three"])
        self.assertEqual(out["log_count"], 2)
        self.assertFalse(out["truncated"])
        self.assertNotIn("hint", out)

    def test_waits_through_idle_polls_until_data_arrives(self):
        ser = self.use_direct_serial([b"late\n"])
        ser.idle_polls = 3
        out = self.capture(self.cli.serial_read, 1.0)
        self.assertEqual(out["log"], ["late"])

    def test_stops_polling_once_data_has_drained(self):
        ser = self.use_direct_serial([b"x\n"])
        self.capture(self.cli.serial_read, 5.0)
        # one poll that sees data, one that sees the drained buffer
        self.assertEqual(ser.polls, 3)

    def test_max_bytes_keeps_newest_data_and_adds_hint(self):
        self.use_direct_serial([b"AAAAAAAAAA\nnewer\n"])
        out = self.capture(self.cli.serial_read, 1.0, 50, 0, 7)
        self.assertTrue(out["truncated"])
        self.assertEqual(out["returned_bytes"], 7)
        self.assertTrue(out["new_data"].endswith("newer\n"))
        self.assertIn("--max-bytes", out["hint"])

    def test_grep_filters_lines(self):
        self.use_direct_serial([b"boot ok\nERR one\nERR two\ndone\n"])
        out = self.capture(self.cli.serial_read, 1.0, 50, 0, 4096, 0, False, "^ERR")
        self.assertEqual(out["log"], ["ERR one", "ERR two"])
        self.assertEqual(out["new_data"], "ERR one\nERR two")
        self.assertEqual(out["returned_bytes"], len("ERR one\nERR two"))

    def test_invalid_grep_pattern_is_reported(self):
        self.use_direct_serial([b"data\n"])
        out = self.capture(self.cli.serial_read, 1.0, 50, 0, 4096, 0, False, "(")
        self.assertFalse(out["success"])
        self.assertTrue(out["invalid_grep"])
        self.assertIn("invalid grep pattern", out["error"])

    def test_requires_connected_device(self):
        out = self.capture(self.cli.serial_read, 0.1)
        self.assertFalse(out["success"])
        self.assertIn("Serial read failed", out["error"])


class TestEmitSerialWindowHints(CliTestCase):
    def test_pending_bytes_hint_names_cursor(self):
        out = self.capture(
            self.cli._emit_serial_window,
            {"data": "x", "next": 77, "pending_bytes": 300},
        )
        self.assertEqual(out["pending_bytes"], 300)
        self.assertIn("300 bytes still buffered", out["hint"])
        self.assertIn("--since 77", out["hint"])

    def test_overflow_hint(self):
        out = self.capture(
            self.cli._emit_serial_window, {"data": "x", "buffer_overflowed": True}
        )
        self.assertIn("buffer overflowed", out["hint"])
        self.assertNotIn("still buffered", out["hint"])

    def test_hints_are_joined(self):
        out = self.capture(
            self.cli._emit_serial_window,
            {"pending_bytes": 5, "buffer_overflowed": True, "next": 1},
        )
        hint = out["hint"]
        self.assertTrue(hint.startswith("5 bytes still buffered"))
        self.assertIn("--drop; buffer overflowed", hint)

    def test_clean_window_has_no_hint(self):
        out = self.capture(self.cli._emit_serial_window, {"data": "x"})
        self.assertNotIn("hint", out)


class TestConnectDisconnectDirect(CliTestCase):
    def test_connect_when_already_connected(self):
        self.cli._device_state.connected = True
        with patch.object(self.cli, "_direct_connect") as direct:
            out = self.capture(self.cli.connect, PORT)
        direct.assert_not_called()
        self.assertEqual(out, {"success": True, "message": "Already connected"})

    def test_connect_opens_port_directly(self):
        with patch.object(self.cli, "_direct_connect") as direct:
            out = self.capture(self.cli.connect, PORT, 9600)
        direct.assert_called_once_with(PORT, 9600)
        self.assertEqual(out, {"success": True, "port": PORT})

    def test_connect_failure_is_reported(self):
        with patch.object(self.cli, "_direct_connect", side_effect=FPBCLIError("busy")):
            out = self.capture(self.cli.connect, PORT)
        self.assertFalse(out["success"])
        self.assertEqual(out["error"], "Connect failed: busy")

    def test_disconnect_releases_port_lock(self):
        lock = MagicMock()
        ser = MagicMock()
        self.cli._port_lock = lock
        self.cli._device_state.ser = ser
        self.cli._device_state.connected = True
        out = self.capture(self.cli.disconnect)
        self.assertEqual(out, {"success": True})
        ser.close.assert_called_once_with()
        lock.release.assert_called_once_with()
        self.assertIsNone(self.cli._port_lock)
        self.assertFalse(self.cli._device_state.connected)

    def test_disconnect_failure_is_reported(self):
        with patch.object(
            self.cli._device_state, "disconnect", side_effect=OSError("io error")
        ):
            out = self.capture(self.cli.disconnect)
        self.assertFalse(out["success"])
        self.assertEqual(out["error"], "Disconnect failed: io error")


class TestFormatting(unittest.TestCase):
    def test_fmt_speed_units(self):
        self.assertEqual(FPBCLI._fmt_speed(500), "  500 B/s")
        self.assertEqual(FPBCLI._fmt_speed(2048), "  2.0KB/s")
        self.assertEqual(FPBCLI._fmt_speed(3_000_000), " 3.00MB/s")

    def test_fmt_eta_ranges(self):
        self.assertEqual(FPBCLI._fmt_eta(-1), "  ?  ")
        self.assertEqual(FPBCLI._fmt_eta(float("nan")), "  ?  ")
        self.assertEqual(FPBCLI._fmt_eta(30), "  30s")
        self.assertEqual(FPBCLI._fmt_eta(120), " 2.0m")
        self.assertEqual(FPBCLI._fmt_eta(7200), " 2.0h")


class TestProgressPrinterAndCancel(CliTestCase):
    def test_duplicate_final_tick_is_suppressed(self):
        cb = self.cli._make_progress_printer()
        err = io.StringIO()
        with patch("sys.stderr", err):
            cb(100, 100)
            cb(100, 100)
        lines = [ln for ln in err.getvalue().splitlines() if ln.strip()]
        self.assertEqual(len(lines), 1)
        self.assertIn("100/100 B", lines[0])
        self.assertIn("done", lines[0])

    def test_quiet_mode_disables_printer(self):
        self.cli._quiet = True
        self.assertIsNone(self.cli._make_progress_printer())

    def test_cancel_without_proxy_is_noop(self):
        self.cli._proxy = None
        self.assertIsNone(self.cli._cancel_proxy_transfer())

    def test_cancel_forwards_to_proxy_and_swallows_errors(self):
        proxy = MagicMock()
        self.cli._proxy = proxy
        self.cli._cancel_proxy_transfer()
        proxy.transfer_cancel.assert_called_once_with()
        proxy.transfer_cancel.side_effect = OSError("gone")
        self.cli._cancel_proxy_transfer()
        self.assertEqual(proxy.transfer_cancel.call_count, 2)


class TestMainDispatch(unittest.TestCase):
    """main() routing to FPBCLI methods and its startup error handling."""

    def setUp(self):
        plan = ConnectionPlan(mode=ConnectionMode.OFFLINE, source="test")
        p = patch(f"{MOD}.resolve_connection_plan", return_value=plan)
        p.start()
        self.addCleanup(p.stop)

    def _run(self, *argv):
        cli = MagicMock()
        with patch("sys.argv", ["fpb_cli.py", *argv]):
            with patch(f"{MOD}.FPBCLI", return_value=cli):
                main()
        return cli

    def test_get_symbols(self):
        cli = self._run("get-symbols", "/tmp/a.elf", "--filter", "gpio", "--limit", "5")
        cli.get_symbols.assert_called_once_with("/tmp/a.elf", "gpio", 5)

    def test_test_serial(self):
        cli = self._run(
            "test-serial", "--start-size", "8", "--max-size", "64",
            "--timeout", "1.5", "--trials", "3", "--min-success-rate", "0.5",
        )  # fmt: skip
        cli.test_serial.assert_called_once_with(8, 64, 1.5, 3, 0.5)

    def test_serial_send(self):
        cli = self._run("serial-send", "hello", "--no-read", "--timeout", "2")
        cli.serial_send.assert_called_once_with("hello", False, 2.0)

    def test_serial_read(self):
        cli = self._run(
            "serial-read", "--timeout", "0.5", "--lines", "7", "--since", "9",
            "--max-bytes", "100", "--tail", "50", "--drop", "--grep", "ERR",
        )  # fmt: skip
        cli.serial_read.assert_called_once_with(0.5, 7, 9, 100, 50, True, grep="ERR")

    def test_doctor(self):
        cli = self._run(
            "doctor", "--start-size", "4", "--max-size", "32", "--trials", "2"
        )
        cli.doctor.assert_called_once_with(4, 32, 2.0, 2)

    def test_connect_and_disconnect(self):
        cli = self._run("--port", PORT, "--baudrate", "9600", "connect")
        cli.connect.assert_called_once_with(PORT, 9600)
        cli = self._run("disconnect")
        cli.disconnect.assert_called_once_with()

    def test_vserial_commands(self):
        cli = self._run("vserial-start", "--symlink", "/tmp/vs0")
        cli.vserial_start.assert_called_once_with("/tmp/vs0")
        cli = self._run("vserial-stop")
        cli.vserial_stop.assert_called_once_with()
        cli = self._run("vserial-status")
        cli.vserial_status.assert_called_once_with()

    def test_discover_exits_with_command_status(self):
        with patch("sys.argv", ["fpb_cli.py", "discover"]):
            with patch(f"{MOD}.cmd_discover", return_value=3) as discover:
                with self.assertRaises(SystemExit) as ctx:
                    main()
        self.assertEqual(ctx.exception.code, 3)
        discover.assert_called_once()

    def test_connection_setup_error_exits_with_error_code(self):
        class Boom(FPBCLIError):
            exit_code = 7

        err = io.StringIO()
        with patch("sys.argv", ["fpb_cli.py", "info"]):
            with patch(f"{MOD}.FPBCLI", side_effect=Boom("cannot attach")):
                with patch("sys.stderr", err):
                    with self.assertRaises(SystemExit) as ctx:
                        main()
        self.assertEqual(ctx.exception.code, 7)
        self.assertIn("Error: cannot attach", err.getvalue())


class TestFailureExitCode(unittest.TestCase):
    """A printed result with "success": false makes the process exit 1."""

    def test_output_json_records_only_explicit_failures(self):
        cli = FPBCLI()
        self.addCleanup(cli.cleanup)
        self.assertFalse(cli.had_failure)
        with contextlib.redirect_stdout(io.StringIO()):
            cli.output_json({"success": True})
            cli.output_json({"entries": []})  # no "success" key
            cli.output_json({"success": None})
        self.assertFalse(cli.had_failure)
        with contextlib.redirect_stdout(io.StringIO()):
            cli.output_json({"success": False, "error": "x"})
        self.assertTrue(cli.had_failure)

    def test_output_error_counts_as_failure(self):
        cli = FPBCLI()
        self.addCleanup(cli.cleanup)
        with contextlib.redirect_stdout(io.StringIO()):
            cli.output_error("boom")
        self.assertTrue(cli.had_failure)

    def _run(self, argv, printed):
        """Run main() with a real FPBCLI whose file-stat prints ``printed``."""
        cli = FPBCLI()
        self.addCleanup(cli.cleanup)
        cli.file_stat = lambda path: cli.output_json(printed)
        with patch("sys.argv", ["fpb_cli.py"] + argv):
            with patch(f"{MOD}.FPBCLI", return_value=cli):
                with contextlib.redirect_stdout(io.StringIO()):
                    main()

    def test_failed_result_exits_1(self):
        with self.assertRaises(SystemExit) as ctx:
            self._run(["file-stat", "/data/x"], {"success": False, "error": "no"})
        self.assertEqual(ctx.exception.code, 1)

    def test_successful_result_returns_normally(self):
        self._run(["file-stat", "/data/x"], {"success": True, "size": 3})

    def test_cleanup_runs_when_exiting_on_failure(self):
        cli = FPBCLI()
        cli.file_stat = lambda path: cli.output_json({"success": False})
        cli.cleanup = MagicMock()
        with patch("sys.argv", ["fpb_cli.py", "file-stat", "/x"]):
            with patch(f"{MOD}.FPBCLI", return_value=cli):
                with contextlib.redirect_stdout(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        main()
        cli.cleanup.assert_called_once_with()


class TestServerUnreachableMessage(unittest.TestCase):
    URL = "http://127.0.0.1:5999"

    def _cli(self, plan, proxy):
        with patch(f"{MOD}.ServerProxy", return_value=proxy):
            cli = FPBCLI(plan=plan)
        self.addCleanup(cli.cleanup)
        return cli

    def _plan(self, **kw):
        base = dict(
            mode=ConnectionMode.LOCAL_PROXY,
            server_url=self.URL,
            serial_port=None,
            baudrate=115200,
            allow_launch=False,
            allow_direct_fallback=False,
        )
        base.update(kw)
        return ConnectionPlan(**base)

    def test_unreachable_server_is_named_in_the_error(self):
        proxy = MagicMock()
        proxy.is_server_running.return_value = False
        cli = self._cli(self._plan(), proxy)
        with self.assertRaises(FPBCLIError) as ctx:
            cli._require_device()
        msg = str(ctx.exception)
        self.assertIn(self.URL, msg)
        self.assertIn("not reachable", msg)
        self.assertIn("No device connected", msg)

    def test_offline_plan_keeps_the_port_hint(self):
        cli = FPBCLI()
        self.addCleanup(cli.cleanup)
        with self.assertRaises(FPBCLIError) as ctx:
            cli._require_device()
        self.assertIn("Use --port", str(ctx.exception))
        self.assertNotIn("not reachable", str(ctx.exception))

    def test_server_up_without_device_is_not_reported_as_unreachable(self):
        proxy = MagicMock()
        proxy.is_server_running.return_value = True
        proxy.is_device_connected.return_value = False
        cli = self._cli(self._plan(), proxy)
        self.assertIsNone(cli._unreachable_url)
        cli._require_device()  # a proxy is attached: no error here

    def test_launched_server_clears_the_flag(self):
        proxy = MagicMock()
        proxy.is_server_running.return_value = False
        proxy.launch_server.return_value = True
        proxy.is_device_connected.return_value = True
        plan = self._plan(serial_port=PORT, allow_launch=True)
        cli = self._cli(plan, proxy)
        self.assertIsNone(cli._unreachable_url)

    def test_direct_fallback_clears_the_flag(self):
        proxy = MagicMock()
        proxy.is_server_running.return_value = False
        proxy.launch_server.return_value = False
        plan = self._plan(
            serial_port=PORT, allow_launch=True, allow_direct_fallback=True
        )
        with patch.object(FPBCLI, "_direct_connect"):
            cli = self._cli(plan, proxy)
        self.assertIsNone(cli._unreachable_url)

    def test_failed_launch_without_fallback_still_names_the_server(self):
        proxy = MagicMock()
        proxy.is_server_running.return_value = False
        proxy.launch_server.return_value = False
        plan = self._plan(serial_port=PORT, allow_launch=True)
        cli = self._cli(plan, proxy)
        with self.assertRaises(FPBCLIError) as ctx:
            cli._require_device()
        self.assertIn(self.URL, str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
