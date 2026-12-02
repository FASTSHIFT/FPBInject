#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FPB Inject module tests
"""

import os
import sys
import time
import unittest
import tempfile
import json
import subprocess
from unittest.mock import Mock, patch, MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.fpb_inject import (  # noqa: E402
    FPBInject,
    FPBInjectError,
    scan_serial_ports,
    serial_open,
)
from fpbinject.utils.crc import crc16  # noqa: E402
from fpbinject.core.state import DeviceState  # noqa: E402


class TestCRC16(unittest.TestCase):
    """CRC16 tests"""

    def test_crc16_empty(self):
        """Test empty data"""
        result = crc16(b"")
        self.assertIsInstance(result, int)

    def test_crc16_known_value(self):
        """Test known value"""
        # CRC16-CCITT for "123456789" should be 0x29B1
        data = b"123456789"
        result = crc16(data)
        self.assertEqual(result, 0x29B1)

    def test_crc16_single_byte(self):
        """Test single byte"""
        result = crc16(b"\x00")
        self.assertIsInstance(result, int)
        self.assertGreaterEqual(result, 0)
        self.assertLessEqual(result, 0xFFFF)

    def test_crc16_consistency(self):
        """Test consistency"""
        data = b"test data for crc"
        result1 = crc16(data)
        result2 = crc16(data)
        self.assertEqual(result1, result2)


class TestScanSerialPorts(unittest.TestCase):
    """Scan serial ports tests"""

    def test_scan_returns_list(self):
        """Test returns list"""
        ports = scan_serial_ports()
        self.assertIsInstance(ports, list)

    def test_scan_port_format(self):
        """Test port format"""
        ports = scan_serial_ports()
        for port in ports:
            self.assertIn("device", port)
            self.assertIn("description", port)


class TestSerialOpen(unittest.TestCase):
    """Serial port open tests"""

    def setUp(self):
        # A real /dev/ttyUSB0 on the dev machine may be held by a running
        # server; the busy check would then refuse this mocked open.
        patcher = patch(
            "fpbinject.utils.serial.find_serial_port_users", return_value=[]
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_open_invalid_port(self):
        """Test opening invalid port"""
        ser, error = serial_open("/dev/nonexistent_port_12345", 115200, 1)

        self.assertIsNone(ser)
        self.assertIsNotNone(error)

    @patch("fpbinject.utils.serial.serial.Serial")
    def test_open_success(self, mock_serial):
        """Test successful open"""
        mock_instance = Mock()
        mock_serial.return_value = mock_instance

        ser, error = serial_open("/dev/ttyUSB0", 115200, 1)

        self.assertIsNone(error)
        self.assertIsNotNone(ser)


class TestFPBInject(unittest.TestCase):
    """FPBInject class tests"""

    def setUp(self):
        self.device = DeviceState()
        self.fpb = FPBInject(self.device)

    def test_init(self):
        """Test initialization"""
        self.assertEqual(self.fpb.device, self.device)
        self.assertIsNone(self.fpb._toolchain_path)

    def test_set_toolchain_path_valid(self):
        """Test setting valid toolchain path"""
        # Use an existing directory
        path = "/tmp"
        self.fpb.set_toolchain_path(path)

        self.assertEqual(self.fpb._toolchain_path, path)

    def test_set_toolchain_path_invalid(self):
        """Test setting invalid toolchain path"""
        self.fpb.set_toolchain_path("/nonexistent/path")

        self.assertIsNone(self.fpb._toolchain_path)

    def test_set_toolchain_path_empty(self):
        """Test setting empty path"""
        self.fpb._toolchain_path = "/some/path"
        self.fpb.set_toolchain_path("")

        self.assertIsNone(self.fpb._toolchain_path)

    def test_get_tool_path_with_toolchain(self):
        """Test getting tool path with toolchain"""
        import tempfile
        import os

        # Create temporary directory and fake tool
        with tempfile.TemporaryDirectory() as tmpdir:
            tool_path = os.path.join(tmpdir, "arm-none-eabi-gcc")
            with open(tool_path, "w") as f:
                f.write("#!/bin/bash\necho test")

            self.fpb.set_toolchain_path(tmpdir)
            result = self.fpb.get_tool_path("arm-none-eabi-gcc")

            self.assertEqual(result, tool_path)

    def test_get_tool_path_without_toolchain(self):
        """Test returning tool name when no toolchain path"""
        self.fpb._toolchain_path = None

        result = self.fpb.get_tool_path("arm-none-eabi-gcc")

        self.assertEqual(result, "arm-none-eabi-gcc")

    def test_get_subprocess_env_with_toolchain(self):
        """Test getting subprocess environment with toolchain"""
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            self.fpb._toolchain_path = tmpdir

            env = self.fpb._get_subprocess_env()

            self.assertIn("PATH", env)
            self.assertTrue(env["PATH"].startswith(tmpdir + ":"))

    def test_get_subprocess_env_without_toolchain(self):
        """Test getting subprocess environment without toolchain"""
        self.fpb._toolchain_path = None

        env = self.fpb._get_subprocess_env()

        self.assertIn("PATH", env)

    def test_parse_response_ok(self):
        """Test parsing OK response"""
        resp = "[FLOK] Operation successful"

        result = self.fpb._parse_response(resp)

        self.assertTrue(result["ok"])
        self.assertEqual(result["msg"], "Operation successful")

    def test_parse_response_err(self):
        """Test parsing ERR response"""
        resp = "[FLERR] Something went wrong"

        result = self.fpb._parse_response(resp)

        self.assertFalse(result["ok"])
        self.assertEqual(result["msg"], "Something went wrong")

    def test_parse_response_multiline(self):
        """Test parsing multiline response"""
        resp = """Info line 1
Info line 2
[FLOK] Done
fl>"""

        result = self.fpb._parse_response(resp)

        self.assertTrue(result["ok"])
        self.assertEqual(result["msg"], "Done")

    def test_parse_response_with_ansi(self):
        """Test parsing response with ANSI escape sequences"""
        resp = "\x1b[0m[FLOK] Success\x1b[K"

        result = self.fpb._parse_response(resp)

        self.assertTrue(result["ok"])

    def test_parse_response_with_prompt(self):
        """Test parsing response with prompt"""
        resp = """[FLOK] Success
fl>"""

        result = self.fpb._parse_response(resp)

        self.assertTrue(result["ok"])

    def test_parse_response_error_keyword(self):
        """Test parsing response containing error keyword"""
        resp = "An error occurred during processing"

        result = self.fpb._parse_response(resp)

        self.assertFalse(result["ok"])

    def test_parse_response_empty(self):
        """Test parsing empty response"""
        result = self.fpb._parse_response("")

        self.assertTrue(result["ok"])  # Empty response is considered success

    def test_ping_not_connected(self):
        """Test ping when not connected"""
        self.device.ser = None

        success, msg = self.fpb.ping()

        self.assertFalse(success)

    def test_info_not_connected(self):
        """Test getting info when not connected"""
        self.device.ser = None

        info, error = self.fpb.info()

        self.assertIsNone(info)
        self.assertIsNotNone(error)

    def test_alloc_not_connected(self):
        """Test alloc when not connected"""
        self.device.ser = None

        addr, error = self.fpb.alloc(1024)

        self.assertIsNone(addr)

    def test_unpatch_all_not_connected(self):
        """Test unpatch all when not connected"""
        self.device.ser = None

        success, msg = self.fpb.unpatch(all=True)

        self.assertFalse(success)

    def test_patch_not_connected(self):
        """Test patch when not connected"""
        self.device.ser = None

        success, msg = self.fpb.patch(0, 0x20000000, 0x20001000)

        self.assertFalse(success)

    def test_tpatch_not_connected(self):
        """Test tpatch when not connected"""
        self.device.ser = None

        success, msg = self.fpb.tpatch(0, 0x20000000, 0x20001000)

        self.assertFalse(success)

    def test_dpatch_not_connected(self):
        """Test dpatch when not connected"""
        self.device.ser = None

        success, msg = self.fpb.dpatch(0, 0x20000000, 0x20001000)

        self.assertFalse(success)

    def test_unpatch_not_connected(self):
        """Test unpatch when not connected"""
        self.device.ser = None

        success, msg = self.fpb.unpatch(0)

        self.assertFalse(success)

    def test_log_raw(self):
        """Test raw log recording with serial echo enabled"""
        from fpbinject.core.serial_protocol import LogDirection

        self.device.serial_echo_enabled = True
        self.fpb._log_raw(LogDirection.TX, "test command")

        self.assertEqual(len(self.device.raw_serial_log), 1)
        self.assertEqual(self.device.raw_serial_log[0]["data"], "test command")

    def test_log_raw_tx_disabled_by_default(self):
        """Test TX not logged when serial_echo_enabled is False (default)"""
        from fpbinject.core.serial_protocol import LogDirection

        self.device.serial_echo_enabled = False
        self.fpb._log_raw(LogDirection.TX, "test command")

        self.assertEqual(len(self.device.raw_serial_log), 0)

    def test_log_raw_rx_always_logged(self):
        """Test RX is always logged regardless of serial_echo_enabled"""
        from fpbinject.core.serial_protocol import LogDirection

        self.device.serial_echo_enabled = False
        self.fpb._log_raw(LogDirection.RX, "response data")

        self.assertEqual(len(self.device.raw_serial_log), 1)
        self.assertEqual(self.device.raw_serial_log[0]["data"], "response data")

    def test_log_raw_empty(self):
        """Test empty data not recorded"""
        from fpbinject.core.serial_protocol import LogDirection

        self.device.serial_echo_enabled = True
        self.fpb._log_raw(LogDirection.TX, "")

        self.assertEqual(len(self.device.raw_serial_log), 0)

    def test_log_raw_limit(self):
        """Test log size limit"""
        from fpbinject.core.serial_protocol import LogDirection

        self.device.raw_log_max_size = 10
        self.device.serial_echo_enabled = True

        for i in range(20):
            self.fpb._log_raw(LogDirection.TX, f"msg{i}")

        self.assertEqual(len(self.device.raw_serial_log), 10)


class TestFPBInjectWithMockSerial(unittest.TestCase):
    """FPBInject tests with mock serial port"""

    def setUp(self):
        self.device = DeviceState()
        self.device.ser = Mock()
        self.device.ser.in_waiting = 0
        self.device.ser.isOpen.return_value = True
        self.fpb = FPBInject(self.device)
        # The mode probe has its own tests (test_fl_mode.py): pretend it ran
        self.fpb._protocol._mode_ser = self.device.ser

    def test_exit_fl_mode(self):
        """Not in fl mode -> exit is a no-op success."""
        result = self.fpb.exit_fl_mode(timeout=0.1)

        self.assertTrue(result)

    def test_send_cmd(self):
        """Test sending command"""

        def mock_read(n):
            self.device.ser.in_waiting = 0
            return b"[FLOK] Pong\n"

        self.device.ser.read.side_effect = mock_read
        self.device.ser.in_waiting = 10

        # Directly call internal method
        result = self.fpb._send_cmd("--cmd ping", timeout=0.1)

        self.assertIn("OK", result)

    def test_send_cmd_with_flend_marker(self):
        """Test sending command with [FLEND] marker for fast response"""

        def mock_read(n):
            self.device.ser.in_waiting = 0
            return b"[FLOK] Pong\n[FLEND]\n"

        self.device.ser.read.side_effect = mock_read
        self.device.ser.in_waiting = 20

        result = self.fpb._send_cmd("--cmd ping", timeout=0.1)

        self.assertIn("FLOK", result)
        self.assertNotIn("FLEND", result)  # FLEND should be stripped

    def test_send_cmd_flend_after_flok(self):
        """Test [FLEND] arriving after [FLOK] in separate read"""
        call_count = [0]

        def mock_read(n):
            call_count[0] += 1
            if call_count[0] == 1:
                return b"[FLOK] Success"
            elif call_count[0] == 2:
                return b"\n[FLEND]\n"
            return b""

        def mock_in_waiting():
            if call_count[0] == 0:
                return 14
            elif call_count[0] == 1:
                return 9
            return 0

        self.device.ser.read.side_effect = mock_read
        type(self.device.ser).in_waiting = property(lambda x: mock_in_waiting())

        result = self.fpb._send_cmd("--cmd test", timeout=0.1)

        self.assertIn("FLOK", result)
        self.assertNotIn("FLEND", result)

    def test_send_cmd_no_response_marker_retry(self):
        """Test retry when no [FLOK]/[FLERR] marker in response"""
        call_count = [0]

        def mock_read(n):
            call_count[0] += 1
            if call_count[0] <= 2:
                return b"some garbage data"
            return b"[FLOK] Success\n[FLEND]\n"

        def mock_in_waiting():
            if call_count[0] < 3:
                return 17
            return 25

        self.device.ser.read.side_effect = mock_read
        type(self.device.ser).in_waiting = property(lambda x: mock_in_waiting())

        result = self.fpb._send_cmd("--cmd test", timeout=0.1, max_retries=3)

        self.assertIn("FLOK", result)

    def test_send_cmd_incomplete_response_detected(self):
        """Test that incomplete response is detected and logged"""

        # Response with log pattern after [FLOK] is considered incomplete
        def mock_read(n):
            self.device.ser.in_waiting = 0
            return b"[FLOK] Data [I] some log"

        self.device.ser.read.side_effect = mock_read
        self.device.ser.in_waiting = 24

        # Use -c info command which triggers incomplete check
        # With max_retries=0, it should return the incomplete response
        result = self.fpb._send_cmd("-c info", timeout=0.1, max_retries=0)

        # The response should still be returned even if incomplete
        self.assertIn("FLOK", result)


class TestFPBInjectCompile(unittest.TestCase):
    """FPBInject compilation related tests"""

    def setUp(self):
        self.device = DeviceState()
        self.fpb = FPBInject(self.device)

    def test_parse_compile_commands_not_found(self):
        """Test parsing nonexistent compile_commands.json"""
        result = self.fpb.parse_compile_commands("/nonexistent/path.json")

        self.assertIsNone(result)

    def test_inject_no_elf(self):
        """Test injection when no ELF file"""
        self.device.elf_path = ""

        success, result = self.fpb.inject("void foo() {}", "target")

        self.assertFalse(success)
        self.assertIn("error", result)


class TestFPBInjectError(unittest.TestCase):
    """FPBInjectError exception tests"""

    def test_exception_message(self):
        """Test exception message"""
        try:
            raise FPBInjectError("Test error message")
        except FPBInjectError as e:
            self.assertEqual(str(e), "Test error message")

    def test_exception_inheritance(self):
        """Test exception inheritance"""
        self.assertTrue(issubclass(FPBInjectError, Exception))


class TestFPBInjectCoverage(unittest.TestCase):
    """FPBInject class tests (extended coverage)"""

    def setUp(self):
        self.device = DeviceState()
        self.device.ser = Mock()
        self.device.ser.isOpen.return_value = True
        self.device.upload_chunk_size = 48  # Set fixed upload_chunk_size for testing
        self.fpb = FPBInject(self.device)

    def test_send_cmd_write_error(self):
        """Test send command write error"""
        self.device.ser.write.side_effect = Exception("Write Error")

        with self.assertRaises(Exception):  # _send_cmd doesn't catch exception
            self.fpb._send_cmd("test")

    def test_send_cmd_read_error(self):
        """Test send command read error"""

        # send_cmd calls write then read
        # Mock ser.read to raise exception
        def mock_read(size=None):
            raise Exception("Read Error")

        self.device.ser.in_waiting = 5
        self.device.ser.read.side_effect = mock_read

        with self.assertRaises(Exception):
            self.fpb._send_cmd("test")

    def test_parse_compile_commands(self):
        """Test parsing compile_commands.json"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "command": "arm-none-eabi-gcc -c main.c -o main.o -I/inc -DDEBUG",
                        "file": "main.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            self.assertEqual(result["compiler"], "arm-none-eabi-gcc")
            self.assertIn("/inc", result["includes"])
            self.assertIn("DEBUG", result["defines"])

        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_complex(self):
        """Test parsing complex compile commands"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "command": "/usr/bin/gcc -c -I/a -I /b -D A -DB -isystem /sys -o out.o main.c -mcpu=cortex-m4 -Os",
                        "file": "main.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            self.assertIn("/a", result["includes"])
            self.assertIn("/b", result["includes"])
            self.assertIn("/sys", result["includes"])
            self.assertIn("A", result["defines"])
            self.assertIn("B", result["defines"])
            self.assertIn("-mcpu=cortex-m4", result["cflags"])
            self.assertIn("-Os", result["cflags"])

        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_malformed(self):
        """Test parsing malformed json"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            f.write("Not JSON")
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNone(result)
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_empty(self):
        """Test empty JSON list"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump([], f)
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNone(result)
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_with_arguments_array(self):
        """Test parsing compile_commands.json with 'arguments' array format (bear)"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "arguments": [
                            "arm-none-eabi-gcc",
                            "-c",
                            "main.c",
                            "-o",
                            "main.o",
                            "-I/inc",
                            "-DDEBUG",
                        ],
                        "file": "main.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            self.assertEqual(result["compiler"], "arm-none-eabi-gcc")
            self.assertIn("/inc", result["includes"])
            self.assertIn("DEBUG", result["defines"])
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_with_arguments_complex(self):
        """Test parsing complex compile commands with 'arguments' array"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "arguments": [
                            "/usr/bin/gcc",
                            "-c",
                            "-I/a",
                            "-I",
                            "/b",
                            "-D",
                            "A",
                            "-DB",
                            "-isystem",
                            "/sys",
                            "-o",
                            "out.o",
                            "main.c",
                            "-mcpu=cortex-m4",
                            "-Os",
                        ],
                        "file": "main.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            self.assertIn("/a", result["includes"])
            self.assertIn("/b", result["includes"])
            self.assertIn("/sys", result["includes"])
            self.assertIn("A", result["defines"])
            self.assertIn("B", result["defines"])
            self.assertIn("-mcpu=cortex-m4", result["cflags"])
            self.assertIn("-Os", result["cflags"])
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_arguments_invalid_type(self):
        """Test parsing with invalid 'arguments' field (not array)"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "arguments": "invalid string instead of array",
                        "file": "main.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNone(result)
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_no_command_no_arguments(self):
        """Test parsing entry with neither 'command' nor 'arguments'"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "file": "main.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNone(result)
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_invalid_json_type(self):
        """Test parsing with invalid JSON structure (dict instead of list)"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                {
                    "directory": "/tmp",
                    "command": "gcc main.c",
                    "file": "main.c",
                },
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNone(result)
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_arguments_with_defines_and_includes(self):
        """Test arguments array with -D and -I flags"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "arguments": [
                            "arm-none-eabi-gcc",
                            "-D",
                            "NUTTX",
                            "-DVERSION=123",
                            "-I/inc",
                            "-I",
                            "/sys/inc",
                            "-c",
                            "test.c",
                            "-o",
                            "test.o",
                        ],
                        "file": "test.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            self.assertIn("NUTTX", result["defines"])
            self.assertIn("VERSION=123", result["defines"])
            self.assertIn("/inc", result["includes"])
            self.assertIn("/sys/inc", result["includes"])
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_arguments_with_fpb_flags(self):
        """Test arguments array with FPBInject specific flags"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "arguments": [
                            "arm-none-eabi-gcc",
                            "-D__NuttX__",
                            "-DFL_NUTTX_BUF_SIZE=1024",
                            "-DFL_NUTTX_LINE_SIZE=256",
                            "-DFL_FILE_USE_POSIX=1",
                            "-c",
                            "test.c",
                        ],
                        "file": "test.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            self.assertIn("__NuttX__", result["defines"])
            self.assertIn("FL_NUTTX_BUF_SIZE=1024", result["defines"])
            self.assertIn("FL_NUTTX_LINE_SIZE=256", result["defines"])
            self.assertIn("FL_FILE_USE_POSIX=1", result["defines"])
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_mixed_entry_fallback(self):
        """Test fallback to first valid C entry when target not found"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "command": "arm-none-eabi-gcc -c other.c -I/inc -DOTHER",
                        "file": "other.c",
                    },
                    {
                        "directory": "/tmp",
                        "arguments": [
                            "arm-none-eabi-gcc",
                            "-c",
                            "fallback.c",
                            "-I/fallback",
                            "-DFALLBACK",
                        ],
                        "file": "fallback.c",
                    },
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(
                cmd_path, source_file="nonexistent.c"
            )
            self.assertIsNotNone(result)
            # Should use first valid entry as fallback
            self.assertEqual(result["compiler"], "arm-none-eabi-gcc")
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_arguments_empty_array(self):
        """Test parsing with empty 'arguments' array"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "arguments": [],
                        "file": "main.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNone(result)
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_arguments_with_undefine(self):
        """Test parsing with -U undefine flags"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "arguments": [
                            "arm-none-eabi-gcc",
                            "-c",
                            "test.c",
                            "-DSET_VALUE",
                            "-U",
                            "UNSET_VALUE",
                            "-UOLD_MACRO",
                        ],
                        "file": "test.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            self.assertIn("SET_VALUE", result["defines"])
            # Verify -U flags are in cflags (not defines)
            self.assertIn("-U", result["cflags"])
            self.assertIn("UNSET_VALUE", result["cflags"])
            self.assertIn("-UOLD_MACRO", result["cflags"])
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_arguments_with_arch_flags(self):
        """Test parsing with architecture flags"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "arguments": [
                            "arm-none-eabi-gcc",
                            "-c",
                            "test.c",
                            "-mthumb",
                            "-mcpu=cortex-m4",
                            "-mtune=cortex-m4",
                            "-march=armv7e-m",
                            "-mfpu=fpv4-sp-d16",
                            "-mfloat-abi=hard",
                        ],
                        "file": "test.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            # All architecture flags should be in cflags
            self.assertIn("-mthumb", result["cflags"])
            self.assertIn("-mcpu=cortex-m4", result["cflags"])
            self.assertIn("-mtune=cortex-m4", result["cflags"])
            self.assertIn("-march=armv7e-m", result["cflags"])
            self.assertIn("-mfpu=fpv4-sp-d16", result["cflags"])
            self.assertIn("-mfloat-abi=hard", result["cflags"])
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_arguments_with_section_flags(self):
        """Test parsing with section flags"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "arguments": [
                            "arm-none-eabi-gcc",
                            "-c",
                            "test.c",
                            "-ffunction-sections",
                            "-fdata-sections",
                            "-fno-common",
                            "-nostdlib",
                        ],
                        "file": "test.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            self.assertIn("-ffunction-sections", result["cflags"])
            self.assertIn("-fdata-sections", result["cflags"])
            self.assertIn("-fno-common", result["cflags"])
            self.assertIn("-nostdlib", result["cflags"])
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_arguments_preserves_command_format(self):
        """Test that command format in result contains compiler info"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "arguments": [
                            "/usr/bin/arm-none-eabi-gcc",
                            "-c",
                            "test.c",
                        ],
                        "file": "test.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            # Verify compiler path is extracted correctly
            self.assertEqual(result["compiler"], "/usr/bin/arm-none-eabi-gcc")
            # Verify objcopy is derived from compiler
            self.assertIn("objcopy", result["objcopy"])
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_command_string_with_spaces_in_paths(self):
        """Test parsing command string with spaces in file paths"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "command": 'arm-none-eabi-gcc -c "/path with spaces/main.c" -I"/inc with spaces" -o main.o',
                        "file": "main.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            self.assertEqual(result["compiler"], "arm-none-eabi-gcc")
            self.assertIn("/inc with spaces", result["includes"])
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_with_multiple_dash_i_flags(self):
        """Test parsing with separate -I flags"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "arguments": [
                            "gcc",
                            "-c",
                            "test.c",
                            "-I",
                            "/path1",
                            "-I",
                            "/path2",
                            "-I",
                            "/path3",
                        ],
                        "file": "test.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            self.assertIn("/path1", result["includes"])
            self.assertIn("/path2", result["includes"])
            self.assertIn("/path3", result["includes"])
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_with_dash_o_flag(self):
        """Test that -o output flag is properly skipped"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "arguments": [
                            "gcc",
                            "-c",
                            "test.c",
                            "-o",
                            "/very/long/path/to/output/test.o",
                        ],
                        "file": "test.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            # Output path should not appear in result
            self.assertNotIn("/very/long/path/to/output/test.o", str(result))
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_skip_assembly_files(self):
        """Test that assembly files are skipped in fallback"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "command": "arm-none-eabi-gcc -c startup.S -D__ASSEMBLY__ -o startup.o",
                        "file": "startup.S",
                    },
                    {
                        "directory": "/tmp",
                        "command": "arm-none-eabi-gcc -c main.c -DMAIN -o main.o",
                        "file": "main.c",
                    },
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(
                cmd_path, source_file="nonexistent.c"
            )
            self.assertIsNotNone(result)
            # Should fallback to main.c, not startup.S
            self.assertIn("MAIN", result["defines"])
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_invalid_dict_entry(self):
        """Test that non-dict entries are skipped"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    "invalid string entry",
                    None,
                    {
                        "directory": "/tmp",
                        "command": "arm-none-eabi-gcc -c main.c -o main.o",
                        "file": "main.c",
                    },
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            self.assertEqual(result["compiler"], "arm-none-eabi-gcc")
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_no_assembly_flag_fallback(self):
        """Test fallback when no C files without assembly flag"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "command": "arm-none-eabi-gcc -c test.c __ASSEMBLY__ -o test.o",
                        "file": "test.c",
                    },
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(
                cmd_path, source_file="nonexistent.c"
            )
            # Should return None since no valid C file found (marked as assembly)
            self.assertIsNone(result)
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_with_param_flag(self):
        """Test parsing with --param flags"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "arguments": [
                            "gcc",
                            "-c",
                            "test.c",
                            "--param",
                            "min-pagesize=0",
                            "-o",
                            "test.o",
                        ],
                        "file": "test.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            # --param and its value should be skipped
            self.assertNotIn("--param", str(result["cflags"]))
            self.assertNotIn("min-pagesize=0", str(result["cflags"]))
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_with_wa_flags(self):
        """Test parsing with -Wa assembler flags"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "arguments": [
                            "gcc",
                            "-c",
                            "test.c",
                            "-Wa,-mthumb",
                            "-Wa,-mimplicit-it=always",
                            "-o",
                            "test.o",
                        ],
                        "file": "test.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            # -Wa flags should be skipped
            for flag in result["cflags"]:
                self.assertFalse(flag.startswith("-Wa,"))
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_with_source_file_match(self):
        """Test exact source file matching"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "command": "gcc -c file1.c -DFILE1 -o file1.o",
                        "file": "/tmp/file1.c",
                    },
                    {
                        "directory": "/tmp",
                        "command": "gcc -c file2.c -DFILE2 -o file2.o",
                        "file": "/tmp/file2.c",
                    },
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(
                cmd_path, source_file="/tmp/file2.c"
            )
            self.assertIsNotNone(result)
            # Should match file2.c exactly
            self.assertIn("FILE2", result["defines"])
            self.assertNotIn("FILE1", result["defines"])
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_json_decode_error(self):
        """Test handling of JSON decode error"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            f.write("{invalid json content")
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNone(result)
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_file_read_error(self):
        """Test handling of file read error"""
        # Use a path that will cause permission error or doesn't exist
        result = self.fpb.parse_compile_commands(
            "/root/forbidden/compile_commands.json"
        )
        self.assertIsNone(result)

    def test_parse_compile_commands_relative_path_fallback(self):
        """Test fallback to relative path matching"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/home/user/project",
                        "command": "gcc -c src/module/test.c -DMODULE -o test.o",
                        "file": "/home/user/project/src/module/test.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            # Request a file in same directory tree but with different path
            result = self.fpb.parse_compile_commands(
                cmd_path, source_file="/home/user/project/src/module/other.c"
            )
            self.assertIsNotNone(result)
            # Should find the related file in same directory tree
            self.assertIn("MODULE", result["defines"])
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_with_optimization_flag(self):
        """Test that optimization flags are handled"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "arguments": [
                            "gcc",
                            "-c",
                            "test.c",
                            "-O2",
                        ],
                        "file": "test.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            # -Os should be added if not present, but -O2 may be ignored/handled
            self.assertIn("-Os", result["cflags"])
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_objcopy_derivation(self):
        """Test that objcopy path is correctly derived from compiler"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "command": "/path/to/arm-none-eabi-gcc -c test.c -o test.o",
                        "file": "test.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            # Verify objcopy is correctly derived
            self.assertIn("objcopy", result["objcopy"])
            self.assertEqual(result["compiler"], "/path/to/arm-none-eabi-gcc")
        finally:
            os.remove(cmd_path)

    def test_parse_compile_commands_idempotent_defines(self):
        """Test that duplicate defines are removed"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                [
                    {
                        "directory": "/tmp",
                        "arguments": [
                            "gcc",
                            "-c",
                            "test.c",
                            "-DDEBUG",
                            "-DDEBUG",
                            "-DDEBUG",
                        ],
                        "file": "test.c",
                    }
                ],
                f,
            )
            cmd_path = f.name

        try:
            result = self.fpb.parse_compile_commands(cmd_path)
            self.assertIsNotNone(result)
            # DEBUG should only appear once
            self.assertEqual(result["defines"].count("DEBUG"), 1)
        finally:
            os.remove(cmd_path)

    def test_upload_success(self):
        """Test upload success"""
        self.fpb._protocol.send_cmd = Mock(return_value="[FLOK]")

        data = b"\x01" * 100
        success, result = self.fpb.upload(data, 0x20000000)

        self.assertTrue(success)
        self.assertEqual(result["bytes"], 100)
        # 100 bytes / 48 bytes per chunk = 2.08, rounded up = 3 chunks
        self.assertEqual(result["chunks"], 3)

    def test_upload_fail(self):
        """Test upload failure"""
        self.fpb._protocol.send_cmd = Mock(return_value="[FLERR] Write error")

        data = b"\x01" * 10
        success, result = self.fpb.upload(data, 0x20000000)

        self.assertFalse(success)
        self.assertIn("Write error", result["error"])

    def test_upload_callback(self):
        """Test upload callback"""
        self.fpb._protocol.send_cmd = Mock(return_value="[FLOK]")
        callback = Mock()

        data = b"\x01" * 100
        self.fpb.upload(data, 0x20000000, progress_callback=callback)

        self.assertEqual(callback.call_count, 3)

    def test_inject_no_symbols(self):
        """Test injection when target symbol not found"""
        with tempfile.NamedTemporaryFile(delete=False) as f:
            self.device.elf_path = f.name

        try:
            with patch.object(self.fpb, "_resolve_symbol_addr") as mock_resolve:
                mock_resolve.return_value = None  # Symbol not found

                success, result = self.fpb.inject("source", "target_func")

                self.assertFalse(success)
                self.assertIn("not found in ELF", result["error"])
        finally:
            if os.path.exists(self.device.elf_path):
                os.remove(self.device.elf_path)

    @patch("fpbinject.fpb_inject.FPBInject.compile_inject")
    def test_inject_compile_fail(self, mock_compile):
        """Test injection when compilation step fails"""
        with tempfile.NamedTemporaryFile(delete=False) as f:
            self.device.elf_path = f.name

        try:
            with (
                patch.object(self.fpb, "_resolve_symbol_addr") as mock_resolve,
                patch.object(self.fpb, "info") as mock_info,
                patch.object(self.fpb, "find_slot_for_target") as mock_find_slot,
            ):

                mock_resolve.return_value = 0x08000000
                mock_info.return_value = ({"base": 0x20000000}, "")
                mock_find_slot.return_value = (
                    0,
                    False,
                )  # Return slot 0, no unpatch needed

                mock_compile.return_value = (None, None, "Compile Error")

                success, result = self.fpb.inject("source", "target_func")

                self.assertFalse(success)
                self.assertIn("Compile Error", result["error"])
        finally:
            if os.path.exists(self.device.elf_path):
                os.remove(self.device.elf_path)

    @patch("fpbinject.fpb_inject.FPBInject.compile_inject")
    @patch("fpbinject.fpb_inject.FPBInject.unpatch")
    @patch("fpbinject.fpb_inject.FPBInject.upload")
    @patch("fpbinject.fpb_inject.FPBInject.tpatch")
    def test_inject_success_flow(
        self, mock_tpatch, mock_upload, mock_unpatch, mock_compile
    ):
        """Test injection success flow"""
        with tempfile.NamedTemporaryFile(delete=False) as f:
            self.device.elf_path = f.name

        try:
            with (
                patch.object(self.fpb, "_resolve_symbol_addr") as mock_resolve,
                patch.object(self.fpb, "info") as mock_info,
                patch.object(self.fpb, "alloc") as mock_alloc,
                patch.object(self.fpb, "find_slot_for_target") as mock_find_slot,
            ):

                mock_resolve.return_value = 0x08000000
                mock_info.return_value = ({"used": 0}, "")
                mock_alloc.return_value = (0x20000000, "")
                mock_find_slot.return_value = (
                    0,
                    False,
                )  # Return slot 0, no unpatch needed

                # compile_inject called twice for dynamic allocation
                # First for size calculation, second for actual address
                mock_compile.side_effect = [
                    (b"\x01\x02", {}, ""),  # First compilation
                    (
                        b"\x01\x02",
                        {"inject_target_func": 0x20000000},
                        "",
                    ),  # Second compilation
                ]

                mock_upload.return_value = (True, {"time": 0.1})
                mock_tpatch.return_value = (True, "")

                success, result = self.fpb.inject(
                    "source",
                    "target_func",
                    inject_func="inject_target_func",
                    patch_mode="trampoline",
                )

                self.assertTrue(success)
                self.assertEqual(mock_compile.call_count, 2)
                mock_alloc.assert_called()
                mock_upload.assert_called()
                mock_tpatch.assert_called()
        finally:
            if os.path.exists(self.device.elf_path):
                os.remove(self.device.elf_path)

    @patch("fpbinject.fpb_inject.FPBInject.compile_inject")
    def test_inject_dynamic_allocation(self, mock_compile):
        """Test dynamic allocation injection"""
        with tempfile.NamedTemporaryFile(delete=False) as f:
            self.device.elf_path = f.name

        try:
            with (
                patch.object(self.fpb, "_resolve_symbol_addr") as mock_resolve,
                patch.object(self.fpb, "info") as mock_info,
                patch.object(self.fpb, "alloc") as mock_alloc,
                patch.object(self.fpb, "find_slot_for_target") as mock_find_slot,
                patch.object(self.fpb, "upload") as mock_upload,
                patch.object(self.fpb, "tpatch") as mock_tpatch,
            ):

                mock_resolve.return_value = 0x08000000
                # info returns used memory
                mock_info.return_value = (
                    {"used": 0},
                    "",
                )
                mock_find_slot.return_value = (
                    0,
                    False,
                )  # Return slot 0, no unpatch needed

                mock_alloc.return_value = (0x20001000, "")
                mock_upload.return_value = (True, {})
                mock_tpatch.return_value = (True, "")

                # First compilation for size
                # Second compilation for address
                mock_compile.side_effect = [
                    (b"\x00" * 100, {}, ""),  # 1st
                    (b"\x00" * 100, {"inject_target_func": 0x20001000}, ""),  # 2nd
                ]

                success, result = self.fpb.inject("source", "target_func")

                self.assertTrue(success)
                mock_alloc.assert_called()
                self.assertEqual(mock_compile.call_count, 2)
        finally:
            if os.path.exists(self.device.elf_path):
                os.remove(self.device.elf_path)

    @patch("fpbinject.fpb_inject.FPBInject.compile_inject")
    def test_inject_finds_function_by_exact_name(self, mock_compile):
        """Test inject finds function by exact target name (new design - no inject_ prefix)"""
        with tempfile.NamedTemporaryFile(delete=False) as f:
            self.device.elf_path = f.name

        try:
            with (
                patch.object(self.fpb, "_resolve_symbol_addr") as mock_resolve,
                patch.object(self.fpb, "info") as mock_info,
                patch.object(self.fpb, "alloc") as mock_alloc,
                patch.object(self.fpb, "find_slot_for_target") as mock_find_slot,
                patch.object(self.fpb, "upload") as mock_upload,
                patch.object(self.fpb, "tpatch") as mock_tpatch,
            ):

                mock_resolve.return_value = 0x08000100
                mock_info.return_value = ({"used": 0}, "")
                mock_alloc.return_value = (0x20001000, "")
                mock_find_slot.return_value = (0, False)
                mock_upload.return_value = (True, {})
                mock_tpatch.return_value = (True, "")

                # New design: function name is preserved, not renamed to inject_xxx
                mock_compile.side_effect = [
                    (b"\x00" * 50, {}, ""),
                    (b"\x00" * 50, {"digitalWrite": 0x20001000}, ""),
                ]

                success, result = self.fpb.inject("source", "digitalWrite")

                self.assertTrue(success)
                self.assertEqual(result["inject_func"], "digitalWrite")
        finally:
            if os.path.exists(self.device.elf_path):
                os.remove(self.device.elf_path)

    @patch("fpbinject.fpb_inject.FPBInject.compile_inject")
    def test_inject_no_fpb_marked_function_error(self, mock_compile):
        """Test inject returns error when no FPB_INJECT marked function found"""
        with tempfile.NamedTemporaryFile(delete=False) as f:
            self.device.elf_path = f.name

        try:
            with (
                patch.object(self.fpb, "_resolve_symbol_addr") as mock_resolve,
                patch.object(self.fpb, "info") as mock_info,
                patch.object(self.fpb, "alloc") as mock_alloc,
                patch.object(self.fpb, "find_slot_for_target") as mock_find_slot,
            ):

                mock_resolve.return_value = 0x08000100
                mock_info.return_value = ({"used": 0}, "")
                mock_alloc.return_value = (0x20001000, "")
                mock_find_slot.return_value = (0, False)

                # Compilation returns no symbols (no FPB_INJECT functions)
                mock_compile.side_effect = [
                    (b"\x00" * 50, {}, ""),
                    (b"\x00" * 50, {}, ""),  # Empty symbols
                ]

                success, result = self.fpb.inject("source", "target_func")

                self.assertFalse(success)
                self.assertIn("No FPB_INJECT marked function", result["error"])
        finally:
            if os.path.exists(self.device.elf_path):
                os.remove(self.device.elf_path)

    @patch("fpbinject.fpb_inject.FPBInject.compile_inject")
    def test_inject_fallback_to_first_symbol(self, mock_compile):
        """Test inject uses first symbol as fallback when no exact match"""
        with tempfile.NamedTemporaryFile(delete=False) as f:
            self.device.elf_path = f.name

        try:
            with (
                patch.object(self.fpb, "_resolve_symbol_addr") as mock_resolve,
                patch.object(self.fpb, "info") as mock_info,
                patch.object(self.fpb, "alloc") as mock_alloc,
                patch.object(self.fpb, "find_slot_for_target") as mock_find_slot,
                patch.object(self.fpb, "upload") as mock_upload,
                patch.object(self.fpb, "tpatch") as mock_tpatch,
            ):

                mock_resolve.return_value = 0x08000100
                mock_info.return_value = ({"used": 0}, "")
                mock_alloc.return_value = (0x20001000, "")
                mock_find_slot.return_value = (0, False)
                mock_upload.return_value = (True, {})
                mock_tpatch.return_value = (True, "")

                # Function name doesn't match target, but use fallback
                mock_compile.side_effect = [
                    (b"\x00" * 50, {}, ""),
                    (b"\x00" * 50, {"patched_func": 0x20001000}, ""),
                ]

                success, result = self.fpb.inject("source", "some_func")

                self.assertTrue(success)
                self.assertEqual(result["inject_func"], "patched_func")
        finally:
            if os.path.exists(self.device.elf_path):
                os.remove(self.device.elf_path)


class TestFPBInjectCommands(unittest.TestCase):
    """FPBInject command tests (extended coverage)"""

    def setUp(self):
        self.device = DeviceState()
        self.device.ser = Mock()
        self.device.ser.isOpen.return_value = True
        self.device.ser.in_waiting = 0
        self.fpb = FPBInject(self.device)

    def test_ping_success(self):
        """Test ping success"""
        self.fpb._protocol.send_cmd = Mock(return_value="[FLOK] Pong")

        success, msg = self.fpb.ping()

        self.assertTrue(success)

    def test_ping_failure(self):
        """Test ping failure"""
        self.fpb._protocol.send_cmd = Mock(return_value="[FLERR] No response")

        success, msg = self.fpb.ping()

        self.assertFalse(success)

    def test_info_success(self):
        """Test info success"""
        self.fpb._protocol.send_cmd = Mock(
            return_value="FPBInject v1.0\nBuild: Jan 30 2026 10:00:00\nUsed: 100\nSlots: 0/6\n[FLOK] Info complete"
        )

        info, error = self.fpb.info()

        self.assertIsNotNone(info)
        self.assertEqual(info["used"], 100)
        self.assertEqual(info["build_time"], "Jan 30 2026 10:00:00")

    def test_info_failure(self):
        """Test info failure"""
        self.fpb._protocol.send_cmd = Mock(return_value="[FLERR] Device not ready")

        info, error = self.fpb.info()

        self.assertIsNone(info)
        self.assertIn("Device not ready", error)

    def test_alloc_success(self):
        """Test alloc success"""
        # alloc response format: "[FLOK] Allocated buffer at 0x20001000"
        self.fpb._protocol.send_cmd = Mock(
            return_value="[FLOK] Allocated buffer at 0x20001000"
        )

        addr, error = self.fpb.alloc(1024)

        self.assertEqual(addr, 0x20001000)
        self.assertEqual(error, "")

    def test_alloc_failure(self):
        """Test alloc failure"""
        self.fpb._protocol.send_cmd = Mock(return_value="[FLERR] Out of memory")

        addr, error = self.fpb.alloc(1024)

        self.assertIsNone(addr)

    def test_unpatch_all_success(self):
        """Test unpatch all success"""
        self.fpb._protocol.send_cmd = Mock(return_value="[FLOK] Cleared")

        success, msg = self.fpb.unpatch(all=True)

        self.assertTrue(success)

    def test_patch_success(self):
        """Test patch success"""
        self.fpb._protocol.send_cmd = Mock(return_value="[FLOK] Patched")

        success, msg = self.fpb.patch(0, 0x08000000, 0x20001000)

        self.assertTrue(success)

    def test_tpatch_success(self):
        """Test tpatch success"""
        self.fpb._protocol.send_cmd = Mock(return_value="[FLOK] Trampoline patched")

        success, msg = self.fpb.tpatch(0, 0x08000000, 0x20001000)

        self.assertTrue(success)

    def test_dpatch_success(self):
        """Test dpatch success"""
        self.fpb._protocol.send_cmd = Mock(return_value="[FLOK] DebugMonitor patched")

        success, msg = self.fpb.dpatch(0, 0x08000000, 0x20001000)

        self.assertTrue(success)

    def test_unpatch_success(self):
        """Test unpatch success"""
        self.fpb._protocol.send_cmd = Mock(return_value="[FLOK] Unpatched")

        success, msg = self.fpb.unpatch(0)

        self.assertTrue(success)

    def _serve_once(self, payload: bytes):
        """Answer the ``q`` with ``payload`` once, then go idle.

        The reply is withheld until the ``q`` has been written, so the initial
        stale-prompt flush (_read_pending) sees an empty buffer and only the
        exit drain observes the payload. Mirrors a device that stays silent
        until asked, then answers and falls quiet.
        """
        state = {"probed": False, "served": False}

        def mock_write(data, *a, **k):
            if b"q\n" in data:
                state["probed"] = True
            return len(data)

        def mock_in_waiting():
            if state["probed"] and not state["served"]:
                return len(payload)
            return 0

        def mock_read(size=None):
            if state["probed"] and not state["served"]:
                state["served"] = True
                return payload
            return b""

        self.device.ser.write.side_effect = mock_write
        type(self.device.ser).in_waiting = property(lambda s: mock_in_waiting())
        self.device.ser.read.side_effect = mock_read

    def test_exit_fl_mode_exit_marker_confirms(self):
        """The firmware's [FLEXIT] marker confirms the exit, regardless of nsh
        prompt/wording."""
        self.fpb._protocol._in_fl_mode = True
        self._serve_once(b"q\r\n[FLEXIT]\r\nnsh> ")

        result = self.fpb.exit_fl_mode(timeout=0.1)

        self.assertTrue(result)
        self.assertFalse(self.fpb._protocol._in_fl_mode)

    def test_exit_fl_mode_marker_wins_over_missing_shell_wording(self):
        """With [FLEXIT] present, exit is confirmed even without a
        'command not found' (e.g. nsh has an echo builtin / different wording)."""
        self.fpb._protocol._in_fl_mode = True
        self._serve_once(b"[FLEXIT]\r\nap> ")

        result = self.fpb.exit_fl_mode(timeout=0.1)

        self.assertTrue(result)
        self.assertFalse(self.fpb._protocol._in_fl_mode)

    def test_exit_fl_mode_command_not_found_means_already_at_shell(self):
        """Host and device had drifted apart (the device was already at the
        shell): the shell rejecting 'q' settles the flag, no failure."""
        self.fpb._protocol._in_fl_mode = True
        self._serve_once(b"q\r\nnsh: q: command not found\r\nnsh> ")

        result = self.fpb.exit_fl_mode(timeout=0.1)

        self.assertTrue(result)
        self.assertFalse(self.fpb._protocol._in_fl_mode)

    def test_exit_fl_mode_echoed_token_alone_is_not_success(self):
        """Serial echo bounces 'q' back, so the token alone must NOT be read
        as success -- only [FLEXIT] (or the shell's rejection) decides."""
        self.fpb._protocol._in_fl_mode = True
        self._serve_once(b"q\r\n")

        result = self.fpb.exit_fl_mode(timeout=0.05)

        self.assertFalse(result)
        self.assertTrue(self.fpb._protocol._in_fl_mode)

    def test_exit_fl_mode_sends_q_and_no_probe(self):
        """Exit sends just 'q'; the old bogus 'fldet' probe is gone."""
        self.fpb._protocol._in_fl_mode = True
        self._serve_once(b"q\r\n[FLEXIT]\r\nnsh> ")

        self.fpb.exit_fl_mode(timeout=0.1)

        writes = b"".join(c.args[0] for c in self.device.ser.write.call_args_list)
        self.assertEqual(writes, b"q\n")

    def test_exit_fl_mode_error(self):
        """A write exception during exit is reported as failure."""
        self.fpb._protocol._in_fl_mode = True
        self.device.ser.write.side_effect = Exception("Write error")

        result = self.fpb.exit_fl_mode(timeout=0.1)

        self.assertFalse(result)

    def test_exit_fl_mode_empty_reply_is_not_success(self):
        """The core bug: a heavily-lossy link returns nothing. Absence of a
        reply must NOT be read as success -- we may still be stuck in fl."""
        self.fpb._protocol._in_fl_mode = True
        self.device.ser.in_waiting = 0
        self.device.ser.read.return_value = b""

        result = self.fpb.exit_fl_mode(timeout=0.05)

        self.assertFalse(result)
        # Must not falsely clear the flag on an unconfirmed exit.
        self.assertTrue(self.fpb._protocol._in_fl_mode)

    def test_exit_fl_mode_garbage_reply_is_not_success(self):
        """A non-empty reply with neither [FLEXIT] nor 'command not found'
        is unconfirmed -> failure."""
        self.fpb._protocol._in_fl_mode = True
        self.device.ser.in_waiting = 16
        self.device.ser.read.return_value = b"[INFO] random log line\r\n"

        result = self.fpb.exit_fl_mode(timeout=0.05)

        self.assertFalse(result)
        self.assertTrue(self.fpb._protocol._in_fl_mode)

    def test_exit_fl_mode_returns_fast_on_idle(self):
        """A confirming reply that then goes idle returns before the timeout."""
        self.fpb._protocol._in_fl_mode = True
        self._serve_once(b"q\r\n[FLEXIT]\r\nnsh> ")

        start = time.time()
        result = self.fpb.exit_fl_mode(timeout=5.0)
        elapsed = time.time() - start

        self.assertTrue(result)
        self.assertLess(elapsed, 1.0)

    def test_exit_fl_mode_not_in_mode_is_noop(self):
        """When not in fl mode, exit is a no-op success and sends nothing."""
        self.fpb._protocol._in_fl_mode = False
        self.device.ser.write.reset_mock()

        result = self.fpb.exit_fl_mode(timeout=0.1)

        self.assertTrue(result)
        self.device.ser.write.assert_not_called()

    def test_fl_session_exits_on_normal_exit(self):
        """fl_session returns the device to the shell when the block ends."""
        self.fpb.exit_fl_mode = Mock(return_value=True)
        with self.fpb.fl_session() as f:
            self.assertIs(f, self.fpb)
        self.fpb.exit_fl_mode.assert_called_once()

    def test_fl_session_exits_on_exception(self):
        """fl_session still exits fl mode if the block raises."""
        self.fpb.exit_fl_mode = Mock(return_value=True)
        with self.assertRaises(ValueError):
            with self.fpb.fl_session():
                raise ValueError("boom")
        self.fpb.exit_fl_mode.assert_called_once()


class TestDecompileFunction(unittest.TestCase):
    """Decompile function tests"""

    def setUp(self):
        self.device = DeviceState()
        self.fpb = FPBInject(self.device)

    def test_decompile_ghidra_not_configured(self):
        """Test decompile when Ghidra is not configured"""
        # Mock device without ghidra_path
        self.fpb.device.ghidra_path = None

        success, msg = self.fpb.decompile_function("/tmp/test.elf", "test_func")

        # Should return GHIDRA_NOT_CONFIGURED since ghidra_path is not set
        self.assertFalse(success)
        self.assertEqual(msg, "GHIDRA_NOT_CONFIGURED")

    @patch("fpbinject.fpb_inject.FPBInject.decompile_function")
    def test_decompile_success_mock(self, mock_decompile):
        """Test successful decompile with mock"""
        mock_decompile.return_value = (
            True,
            "// Decompiled\nvoid test_func(void) { }",
        )

        success, result = mock_decompile("/tmp/test.elf", "test_func")

        self.assertTrue(success)
        self.assertIn("test_func", result)

    @patch("fpbinject.fpb_inject.FPBInject.decompile_function")
    def test_decompile_function_not_found(self, mock_decompile):
        """Test decompile when function not found"""
        mock_decompile.return_value = (
            False,
            "Function 'unknown' not found in ELF",
        )

        success, result = mock_decompile("/tmp/test.elf", "unknown")

        self.assertFalse(success)
        self.assertIn("not found", result)


class TestSerialThroughput(unittest.TestCase):
    """Serial throughput test cases"""

    def setUp(self):
        self.device = DeviceState()
        self.device.ser = Mock()
        self.device.ser.isOpen.return_value = True
        self.device.ser.in_waiting = 0
        self.device.ser.timeout = 1.0
        self.fpb = FPBInject(self.device)

    def test_test_serial_no_connection(self):
        """Test serial throughput without connection"""
        self.device.ser = None
        # Need to recreate protocol with None ser
        self.fpb._protocol.device = self.device

        result = self.fpb.test_serial_throughput()

        self.assertFalse(result["success"])
        self.assertIn("not connected", result.get("error", ""))
        self.assertEqual(result["max_working_size"], 0)

    def test_test_serial_all_pass(self):
        """Test serial throughput with all tests passing"""
        # Mock send_cmd to return [FLOK] without CRC (CRC check will be skipped)
        self.fpb._protocol.send_cmd = Mock(return_value="[FLOK] Echo received")

        result = self.fpb.test_serial_throughput(start_size=16, max_size=64)

        self.assertTrue(result["success"])
        self.assertGreater(result["max_working_size"], 0)
        self.assertGreater(len(result["tests"]), 0)

    def test_test_serial_partial_pass(self):
        """Throughput must accept fully-reliable sizes then stop at a failing one.

        With reliability sampling, a size is only accepted if it passes every
        trial. Here sizes up to 32B always succeed, but anything larger always
        fails, so the probe reports success and stops at the boundary. Probes
        are stubbed directly to isolate the upload phase from Phase 1/1.5.
        """
        proto = self.fpb._protocol

        def fake_probe_echo(size, timeout=2.0):
            passed = size <= 32
            return {
                "size": size,
                "passed": passed,
                "response_time_ms": 1.0 if passed else 0,
                "cmd_len": size * 2,
                "error": None if passed else "No response (timeout)",
            }

        # Fragmentation not needed; download unsupported (skipped).
        proto._phase_fragment_probe = lambda timeout=2.0: {"needed": False}
        proto._probe_echo = fake_probe_echo
        proto._probe_echoback = lambda size, timeout=3.0: {
            "size": size,
            "passed": False,
            "error": "Device returned error",
        }

        result = proto.test_serial_throughput(
            start_size=16, max_size=256, timeout=0.1, trials=4
        )

        # Stepping is 16 -> 22 -> 30 -> 42 (x1.4); 30 <= 32 passes, 42 fails.
        self.assertTrue(result["success"])
        self.assertEqual(result["max_working_size"], 30)
        self.assertGreater(len(result["tests"]), 0)
        # Every accepted size must have passed all of its trials.
        for t in result["tests"]:
            if t["passed"]:
                self.assertEqual(t["passes"], t["trials"])

    def test_test_serial_recommended_size(self):
        """Test that recommended chunk size is calculated correctly"""
        # Mock send_cmd to return [FLOK]
        self.fpb._protocol.send_cmd = Mock(return_value="[FLOK] Echo received")

        result = self.fpb.test_serial_throughput(start_size=16, max_size=128)

        self.assertTrue(result["success"])
        # Recommended should be 75% of max working size
        if result["max_working_size"] > 0:
            expected_min = 64  # Minimum recommended size
            self.assertGreaterEqual(
                result["recommended_upload_chunk_size"], expected_min
            )

    def test_test_serial_exception_handling(self):
        """Test serial throughput exception handling"""
        self.device.ser.write.side_effect = Exception("Serial write error")

        result = self.fpb.test_serial_throughput(start_size=16, max_size=32)

        # Should handle exception gracefully
        self.assertIn("tests", result)

    def test_intermittent_size_rejected_by_default(self):
        """A size that only passes intermittently must be rejected (rate 1.0).

        This is the core of the strengthened stress test: previously one lucky
        round-trip accepted a size. Now, with default min_success_rate=1.0,
        a ~50% flaky size at 16B fails the whole probe.
        """
        proto = self.fpb._protocol
        toggle = [0]

        def flaky_probe_echo(size, timeout=2.0):
            toggle[0] += 1
            passed = toggle[0] % 2 == 0  # ~50% success rate
            return {
                "size": size,
                "passed": passed,
                "response_time_ms": 1.0 if passed else 0,
                "cmd_len": size * 2,
                "error": None if passed else "No response (timeout)",
            }

        # Fragmentation not needed so we reach the (flaky) upload phase.
        proto._phase_fragment_probe = lambda timeout=2.0: {"needed": False}
        proto._probe_echo = flaky_probe_echo
        proto._probe_echoback = lambda size, timeout=3.0: {
            "size": size,
            "passed": False,
            "error": "Device returned error",
        }

        result = proto.test_serial_throughput(
            start_size=16, max_size=64, timeout=0.1, trials=8
        )

        # Smallest size is unreliable -> probe reports failure at 16B.
        self.assertFalse(result["success"])
        self.assertEqual(result["max_working_size"], 0)

    def test_probe_samples_multiple_trials(self):
        """Each accepted size must be sampled `trials` times, not once."""
        proto = self.fpb._protocol
        calls = [0]

        def counting_probe_echo(size, timeout=2.0):
            calls[0] += 1
            return {
                "size": size,
                "passed": True,
                "response_time_ms": 1.0,
                "cmd_len": size * 2,
                "error": None,
            }

        proto._phase_fragment_probe = lambda timeout=2.0: {"needed": False}
        proto._probe_echo = counting_probe_echo
        proto._probe_echoback = lambda size, timeout=3.0: {
            "size": size,
            "passed": False,
            "error": "Device returned error",
        }

        result = proto.test_serial_throughput(
            start_size=16, max_size=16, timeout=0.1, trials=6
        )

        self.assertTrue(result["success"])
        first = result["tests"][0]
        self.assertEqual(first["trials"], 6)
        self.assertEqual(first["passes"], 6)
        self.assertAlmostEqual(first["success_rate"], 1.0)
        # 16B..16B is a single size, sampled exactly 6 times.
        self.assertEqual(calls[0], 6)


class TestBuildTimeFeature(unittest.TestCase):
    """Build time verification feature tests"""

    def setUp(self):
        self.device = DeviceState()
        self.device.ser = Mock()
        self.device.ser.isOpen.return_value = True
        self.device.ser.in_waiting = 0
        self.fpb = FPBInject(self.device)

    def test_info_parse_build_time(self):
        """Test parsing build time from info response"""
        self.fpb._protocol.send_cmd = Mock(return_value="""FPBInject v1.0
Build: Jan 29 2026 14:30:00
Used: 100
Slots: 0/6
[FLOK] Info complete""")

        info, error = self.fpb.info()

        self.assertIsNotNone(info)
        self.assertEqual(info.get("build_time"), "Jan 29 2026 14:30:00")
        self.assertEqual(info["used"], 100)

    def test_info_no_build_time(self):
        """Test info response without build time (old firmware)"""
        self.fpb._protocol.send_cmd = Mock(return_value="""FPBInject v1.0
Used: 100
Slots: 0/6
[FLOK] Info complete""")

        info, error = self.fpb.info()

        self.assertIsNotNone(info)
        self.assertNotIn("build_time", info)

    def test_info_dynamic_mode_with_build_time(self):
        """Test info with build time and active slots"""
        self.fpb._protocol.send_cmd = Mock(return_value="""FPBInject v1.0
Build: Feb 15 2026 09:45:30
Used: 256
Slots: 2/6
Slot[0]: 0x08001000 -> 0x20001000, 128 bytes
Slot[1]: 0x08002000 -> 0x20001080, 64 bytes
[FLOK] Info complete""")

        info, error = self.fpb.info()

        self.assertIsNotNone(info)
        self.assertEqual(info.get("build_time"), "Feb 15 2026 09:45:30")
        self.assertEqual(info["used"], 256)
        self.assertEqual(len(info["slots"]), 2)

    def test_info_fpb_v2_eight_slots(self):
        """Test info with FPB v2 (8 slots support)"""
        self.fpb._protocol.send_cmd = Mock(return_value="""FPBInject v2.0
Build: Feb 24 2026 10:00:00
Used: 512
Slots: 4/8
Slot[0]: 0x08001000 -> 0x20001000, 128 bytes
Slot[1]: 0x08002000 -> 0x20001080, 64 bytes
Slot[2]: 0x08003000 -> 0x200010C0, 256 bytes
Slot[3]: 0x08004000 -> 0x200011C0, 64 bytes
[FLOK] Info complete""")

        info, error = self.fpb.info()

        self.assertIsNotNone(info)
        self.assertEqual(info.get("build_time"), "Feb 24 2026 10:00:00")
        self.assertEqual(info["used"], 512)
        self.assertEqual(info["active_slots"], 4)
        self.assertEqual(info["total_slots"], 8)
        self.assertEqual(len(info["slots"]), 4)
        # Verify slot 3 (ID=3) is parsed correctly
        slot3 = next((s for s in info["slots"] if s["id"] == 3), None)
        self.assertIsNotNone(slot3)
        self.assertEqual(slot3["orig_addr"], 0x08004000)
        self.assertEqual(slot3["target_addr"], 0x200011C0)

    @patch("subprocess.run")
    def test_get_elf_build_time_found(self, mock_run):
        """Test getting build time from ELF file"""
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = """
some_string
FPBInject v1.0
Jan 29 2026
14:30:00
other_string
"""
        mock_run.return_value = mock_result

        with tempfile.NamedTemporaryFile(delete=False) as f:
            elf_path = f.name

        try:
            result = self.fpb.get_elf_build_time(elf_path)

            self.assertIsNotNone(result)
            self.assertIn("Jan 29 2026", result)
            self.assertIn("14:30:00", result)
        finally:
            os.remove(elf_path)

    @patch("subprocess.run")
    def test_get_elf_build_time_not_found(self, mock_run):
        """Test getting build time when not present in ELF"""
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = """
random_string
no_date_here
another_line
"""
        mock_run.return_value = mock_result

        with tempfile.NamedTemporaryFile(delete=False) as f:
            elf_path = f.name

        try:
            result = self.fpb.get_elf_build_time(elf_path)

            self.assertIsNone(result)
        finally:
            os.remove(elf_path)

    def test_get_elf_build_time_file_not_exists(self):
        """Test getting build time from non-existent file"""
        result = self.fpb.get_elf_build_time("/nonexistent/path/to/elf")

        self.assertIsNone(result)

    def test_get_elf_build_time_none_path(self):
        """Test getting build time with None path"""
        result = self.fpb.get_elf_build_time(None)

        self.assertIsNone(result)

    @patch("subprocess.run")
    def test_get_elf_build_time_strings_error(self, mock_run):
        """Test getting build time when strings command fails"""
        mock_run.side_effect = Exception("strings command failed")

        with tempfile.NamedTemporaryFile(delete=False) as f:
            elf_path = f.name

        try:
            result = self.fpb.get_elf_build_time(elf_path)

            self.assertIsNone(result)
        finally:
            os.remove(elf_path)

    @patch("subprocess.run")
    def test_get_elf_build_time_with_fpbinject_marker(self, mock_run):
        """Test getting build time using FPBInject marker strategy"""
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = """
random_data
FPBInject v1.0
Mar 10 2026
16:20:45
more_data
"""
        mock_run.return_value = mock_result

        with tempfile.NamedTemporaryFile(delete=False) as f:
            elf_path = f.name

        try:
            result = self.fpb.get_elf_build_time(elf_path)

            self.assertIsNotNone(result)
            self.assertEqual(result, "Mar 10 2026 16:20:45")
        finally:
            os.remove(elf_path)

    @patch("subprocess.run")
    def test_get_elf_build_time_timeout(self, mock_run):
        """Test getting build time with timeout"""
        mock_run.side_effect = subprocess.TimeoutExpired("strings", 60)

        with tempfile.NamedTemporaryFile(delete=False) as f:
            elf_path = f.name

        try:
            result = self.fpb.get_elf_build_time(elf_path)

            self.assertIsNone(result)
        finally:
            os.remove(elf_path)


class TestCompileInjectObjcopyError(unittest.TestCase):
    """Test compile_inject objcopy error handling"""

    def setUp(self):
        self.device = DeviceState()
        self.fpb = FPBInject(self.device)

    @patch("fpbinject.core.compiler.subprocess.run")
    @patch("fpbinject.core.compiler.parse_compile_commands")
    def test_objcopy_error_returns_error_message(self, mock_parse, mock_run):
        """Test that objcopy failure returns error message instead of raising exception"""
        # Setup mock compile config
        mock_parse.return_value = {
            "compiler": "arm-none-eabi-gcc",
            "objcopy": "arm-none-eabi-objcopy",
            "includes": [],
            "defines": [],
            "cflags": ["-mthumb", "-mcpu=cortex-m4"],
        }

        # Mock subprocess.run to simulate:
        # 1. Compile success
        # 2. Link success
        # 3. Objcopy failure (ELF has no sections)
        def run_side_effect(cmd, **kwargs):
            result = Mock()
            if "objcopy" in str(cmd):
                # Simulate objcopy error: ELF has no sections
                result.returncode = 1
                result.stderr = "error: the input file has no sections"
                result.stdout = ""
            else:
                # Compile and link succeed
                result.returncode = 0
                result.stderr = ""
                result.stdout = ""
            return result

        mock_run.side_effect = run_side_effect

        from fpbinject.core.compiler import compile_inject

        # Call compile_inject
        data, symbols, error = compile_inject(
            source_content="/* FPB_INJECT */\nvoid test_func(void) {}",
            base_addr=0x20001000,
            compile_commands_path="/fake/compile_commands.json",
        )

        # Should return error message, not raise exception
        self.assertIsNone(data)
        self.assertIsNone(symbols)
        self.assertIsNotNone(error)
        self.assertIn("Objcopy error", error)
        self.assertIn("no sections", error)

    @patch("fpbinject.core.compiler.subprocess.run")
    @patch("fpbinject.core.compiler.parse_compile_commands")
    def test_link_error_returns_error_message(self, mock_parse, mock_run):
        """Test that link failure returns error message"""
        mock_parse.return_value = {
            "compiler": "arm-none-eabi-gcc",
            "objcopy": "arm-none-eabi-objcopy",
            "includes": [],
            "defines": [],
            "cflags": ["-mthumb", "-mcpu=cortex-m4"],
        }

        def run_side_effect(cmd, **kwargs):
            result = Mock()
            # Check if this is the link command (has -nostartfiles)
            cmd_str = (
                " ".join(str(c) for c in cmd) if isinstance(cmd, list) else str(cmd)
            )
            if "-nostartfiles" in cmd_str:
                # Link fails
                result.returncode = 1
                result.stderr = "undefined reference to 'some_symbol'"
                result.stdout = ""
            else:
                # Compile succeeds
                result.returncode = 0
                result.stderr = ""
                result.stdout = ""
            return result

        mock_run.side_effect = run_side_effect

        from fpbinject.core.compiler import compile_inject

        data, symbols, error = compile_inject(
            source_content="/* FPB_INJECT */\nvoid test_func(void) {}",
            base_addr=0x20001000,
            compile_commands_path="/fake/compile_commands.json",
        )

        self.assertIsNone(data)
        self.assertIsNone(symbols)
        self.assertIsNotNone(error)
        self.assertIn("Link error", error)


class TestInjectMulti(unittest.TestCase):
    """Test inject_multi function with new design (no inject_ prefix)"""

    def setUp(self):
        self.device = DeviceState()
        self.device.ser = Mock()
        self.device.ser.isOpen.return_value = True
        self.device.ser.in_waiting = 0
        self.fpb = FPBInject(self.device)

    @patch("fpbinject.fpb_inject.FPBInject.compile_inject")
    def test_inject_multi_finds_functions_without_prefix(self, mock_compile):
        """Test inject_multi finds functions by original name (no inject_ prefix)"""
        with tempfile.NamedTemporaryFile(delete=False) as f:
            self.device.elf_path = f.name

        try:
            with (
                patch.object(self.fpb, "_resolve_symbol_addr") as mock_resolve,
                patch.object(self.fpb, "inject") as mock_inject,
            ):

                # _resolve_symbol_addr returns address for known functions
                def resolve_side_effect(name):
                    addrs = {
                        "digitalWrite": 0x08000100,
                        "analogWrite": 0x08000200,
                    }
                    return addrs.get(name)

                mock_resolve.side_effect = resolve_side_effect

                # Compiled patch has these symbols (same names, no prefix)
                mock_compile.return_value = (
                    b"\x00" * 100,
                    {"digitalWrite": 0x20001000, "analogWrite": 0x20001050},
                    "",
                )

                mock_inject.return_value = (True, {"slot": 0})

                success, result = self.fpb.inject_multi("source")

                self.assertTrue(success)
                # Should call inject twice, once for each function
                self.assertEqual(mock_inject.call_count, 2)
        finally:
            if os.path.exists(self.device.elf_path):
                os.remove(self.device.elf_path)

    @patch("fpbinject.fpb_inject.FPBInject.compile_inject")
    def test_inject_multi_no_symbols_error(self, mock_compile):
        """Test inject_multi returns error when no functions compiled"""
        with tempfile.NamedTemporaryFile(delete=False) as f:
            self.device.elf_path = f.name

        try:
            # No symbols in compiled code
            mock_compile.return_value = (b"\x00" * 100, {}, "")

            success, result = self.fpb.inject_multi("source")

            self.assertFalse(success)
            self.assertIn("No FPB_INJECT marked functions", result["error"])
        finally:
            if os.path.exists(self.device.elf_path):
                os.remove(self.device.elf_path)

    @patch("fpbinject.fpb_inject.FPBInject.compile_inject")
    def test_inject_multi_target_not_in_elf(self, mock_compile):
        """Test inject_multi handles function not found in ELF"""
        with tempfile.NamedTemporaryFile(delete=False) as f:
            self.device.elf_path = f.name

        try:
            with patch.object(self.fpb, "_resolve_symbol_addr") as mock_resolve:

                # Function not found in ELF
                mock_resolve.return_value = None

                # Compiled patch has this function
                mock_compile.return_value = (
                    b"\x00" * 100,
                    {"nonexistent_func": 0x20001000},
                    "",
                )

                success, result = self.fpb.inject_multi("source")

                # Should fail because target not found
                self.assertFalse(success)
                self.assertIn("No valid injection targets", result["error"])
        finally:
            if os.path.exists(self.device.elf_path):
                os.remove(self.device.elf_path)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestFPBv2ModeEnforcement(unittest.TestCase):
    """Test FPB v2 forces DebugMonitor mode"""

    def setUp(self):
        self.device = DeviceState()
        self.device.ser = Mock()
        self.device.ser.isOpen.return_value = True
        self.device.ser.in_waiting = 0
        self.fpb = FPBInject(self.device)

    @patch.object(FPBInject, "upload", return_value=(True, {"time": 0.1}))
    @patch.object(FPBInject, "find_slot_for_target", return_value=(0, False))
    @patch.object(FPBInject, "dpatch", return_value=(True, "OK"))
    @patch.object(FPBInject, "tpatch", return_value=(True, "OK"))
    def test_v2_forces_debugmon_from_trampoline(
        self, mock_tpatch, mock_dpatch, mock_find, mock_upload
    ):
        """FPB v2 should force debugmon even when trampoline requested"""
        self.device.device_info = {"fpb_version": 2}
        success, _ = self.fpb.inject_single(
            target_addr=0x08000100,
            inject_addr=0x20001000,
            inject_name="test_func",
            data=b"\x00" * 64,
            align_offset=0,
            patch_mode="trampoline",
            comp=-1,
        )
        self.assertTrue(success)
        mock_dpatch.assert_called_once()
        mock_tpatch.assert_not_called()

    @patch.object(FPBInject, "upload", return_value=(True, {"time": 0.1}))
    @patch.object(FPBInject, "find_slot_for_target", return_value=(0, False))
    @patch.object(FPBInject, "dpatch", return_value=(True, "OK"))
    @patch.object(FPBInject, "patch", return_value=(True, "OK"))
    def test_v2_forces_debugmon_from_direct(
        self, mock_patch, mock_dpatch, mock_find, mock_upload
    ):
        """FPB v2 should force debugmon even when direct requested"""
        self.device.device_info = {"fpb_version": 2}
        success, _ = self.fpb.inject_single(
            target_addr=0x08000100,
            inject_addr=0x20001000,
            inject_name="test_func",
            data=b"\x00" * 64,
            align_offset=0,
            patch_mode="direct",
            comp=-1,
        )
        self.assertTrue(success)
        mock_dpatch.assert_called_once()
        mock_patch.assert_not_called()

    @patch.object(FPBInject, "upload", return_value=(True, {"time": 0.1}))
    @patch.object(FPBInject, "find_slot_for_target", return_value=(0, False))
    @patch.object(FPBInject, "tpatch", return_value=(True, "OK"))
    def test_v1_allows_trampoline(self, mock_tpatch, mock_find, mock_upload):
        """FPB v1 should allow trampoline mode"""
        self.device.device_info = {"fpb_version": 1}
        success, _ = self.fpb.inject_single(
            target_addr=0x08000100,
            inject_addr=0x20001000,
            inject_name="test_func",
            data=b"\x00" * 64,
            align_offset=0,
            patch_mode="trampoline",
            comp=-1,
        )
        self.assertTrue(success)
        mock_tpatch.assert_called_once()

    @patch.object(FPBInject, "upload", return_value=(True, {"time": 0.1}))
    @patch.object(FPBInject, "find_slot_for_target", return_value=(0, False))
    @patch.object(FPBInject, "tpatch", return_value=(True, "OK"))
    def test_no_device_info_allows_trampoline(
        self, mock_tpatch, mock_find, mock_upload
    ):
        """No device_info should default to v1 and allow trampoline"""
        self.device.device_info = None
        success, _ = self.fpb.inject_single(
            target_addr=0x08000100,
            inject_addr=0x20001000,
            inject_name="test_func",
            data=b"\x00" * 64,
            align_offset=0,
            patch_mode="trampoline",
            comp=-1,
        )
        self.assertTrue(success)
        mock_tpatch.assert_called_once()

    def test_effective_patch_mode(self):
        """Only FPB v2+ is switched, and only away from non-debugmon modes"""
        eff = self.fpb._effective_patch_mode
        for mode in ("trampoline", "direct"):
            self.device.device_info = {"fpb_version": 2}
            self.assertEqual(eff(mode), "debugmon")
            self.device.device_info = {"fpb_version": 1}
            self.assertEqual(eff(mode), mode)
        self.device.device_info = {"fpb_version": 2}
        self.assertEqual(eff("debugmon"), "debugmon")
        self.device.device_info = None
        self.assertEqual(eff("trampoline"), "trampoline")

    def test_effective_patch_mode_prefers_fresh_info(self):
        """A fresh info dict wins over a stale cached device_info"""
        self.device.device_info = {"fpb_version": 1}
        self.assertEqual(
            self.fpb._effective_patch_mode("trampoline", {"fpb_version": 2}),
            "debugmon",
        )

    def _run_inject(self, info, patch_mode):
        """Run the real inject() with the device side mocked out."""
        with tempfile.NamedTemporaryFile(suffix=".elf") as elf:
            self.device.elf_path = elf.name
            with (
                patch.object(self.fpb, "_resolve_symbol_addr", return_value=0x08000100),
                patch.object(self.fpb, "info", return_value=(info, "")),
                patch.object(self.fpb, "alloc", return_value=(0x20000000, "")),
                patch.object(self.fpb, "find_slot_for_target", return_value=(0, False)),
                patch.object(
                    self.fpb,
                    "compile_inject",
                    side_effect=[
                        (b"\x00" * 8, {}, ""),
                        (b"\x00" * 8, {"target_func": 0x20000000}, ""),
                    ],
                ),
                patch.object(self.fpb, "upload", return_value=(True, {"time": 0.1})),
                patch.object(self.fpb, "patch", return_value=(True, "")) as m_patch,
                patch.object(self.fpb, "tpatch", return_value=(True, "")) as m_tpatch,
                patch.object(self.fpb, "dpatch", return_value=(True, "")) as m_dpatch,
            ):
                success, result = self.fpb.inject(
                    "source", "target_func", patch_mode=patch_mode
                )
        return success, result, m_patch, m_tpatch, m_dpatch

    def test_inject_v2_forces_debugmon_from_trampoline(self):
        """inject() on FPB v2 must use dpatch and report the switch"""
        success, result, m_patch, m_tpatch, m_dpatch = self._run_inject(
            {"fpb_version": 2}, "trampoline"
        )
        self.assertTrue(success)
        m_dpatch.assert_called_once()
        m_tpatch.assert_not_called()
        m_patch.assert_not_called()
        self.assertEqual(result["patch_mode"], "debugmon")
        self.assertEqual(result["patch_mode_requested"], "trampoline")

    def test_inject_v2_forces_debugmon_from_direct(self):
        success, result, m_patch, m_tpatch, m_dpatch = self._run_inject(
            {"fpb_version": 2}, "direct"
        )
        self.assertTrue(success)
        m_dpatch.assert_called_once()
        m_tpatch.assert_not_called()
        m_patch.assert_not_called()
        self.assertEqual(result["patch_mode_requested"], "direct")

    def test_inject_v2_debugmon_not_reported_as_switched(self):
        success, result, _, _, m_dpatch = self._run_inject(
            {"fpb_version": 2}, "debugmon"
        )
        self.assertTrue(success)
        m_dpatch.assert_called_once()
        self.assertEqual(result["patch_mode"], "debugmon")
        self.assertNotIn("patch_mode_requested", result)

    def test_inject_v1_keeps_requested_mode(self):
        success, result, m_patch, m_tpatch, m_dpatch = self._run_inject(
            {"fpb_version": 1}, "trampoline"
        )
        self.assertTrue(success)
        m_tpatch.assert_called_once()
        m_dpatch.assert_not_called()
        m_patch.assert_not_called()
        self.assertEqual(result["patch_mode"], "trampoline")
        self.assertNotIn("patch_mode_requested", result)

    def test_inject_uses_fresh_info_over_stale_device_info(self):
        """device_info is only refreshed when slots change; inject() must not rely on it"""
        self.device.device_info = {"fpb_version": 1}
        success, result, _, m_tpatch, m_dpatch = self._run_inject(
            {"fpb_version": 2}, "trampoline"
        )
        self.assertTrue(success)
        m_dpatch.assert_called_once()
        m_tpatch.assert_not_called()

    def test_inject_multi_reports_effective_mode(self):
        """inject_multi's summary shows the mode actually used on FPB v2"""
        self.device.device_info = {"fpb_version": 2}
        with tempfile.NamedTemporaryFile(suffix=".elf") as elf:
            self.device.elf_path = elf.name
            with (
                patch.object(self.fpb, "_resolve_symbol_addr", return_value=0x08000100),
                patch.object(
                    self.fpb,
                    "compile_inject",
                    return_value=(b"\x00" * 8, {"digitalWrite": 0x20001000}, ""),
                ),
                patch.object(self.fpb, "inject", return_value=(True, {"slot": 0})),
            ):
                success, result = self.fpb.inject_multi(
                    "source", patch_mode="trampoline"
                )
        self.assertTrue(success)
        self.assertEqual(result["patch_mode"], "debugmon")


class TestResolveSymbolAddr(unittest.TestCase):
    """Tests for _resolve_symbol_addr with nm-first strategy."""

    def setUp(self):
        self.device = DeviceState()
        self.fpb = FPBInject(self.device)

    def test_resolve_via_nm_fast_path(self):
        """Symbol found via nm should not invoke GDB."""
        with tempfile.NamedTemporaryFile(suffix=".elf", delete=False) as f:
            self.device.elf_path = f.name

        try:
            fake_symbols = {
                "lv_obj_create": {"addr": 0x2C2DD780, "sym_type": "function"},
            }
            with patch.object(self.fpb, "_get_elf_symbols", return_value=fake_symbols):
                addr = self.fpb._resolve_symbol_addr("lv_obj_create")
                self.assertEqual(addr, 0x2C2DD780)
        finally:
            os.remove(self.device.elf_path)

    @patch("fpbinject.fpb_inject.elf_utils.get_symbols")
    def test_resolve_via_nm_cache_invalidation(self, mock_get_symbols):
        """Cache should be invalidated when ELF mtime changes."""
        with tempfile.NamedTemporaryFile(suffix=".elf", delete=False) as f:
            self.device.elf_path = f.name

        try:
            mock_get_symbols.return_value = {
                "func_a": {"addr": 0x1000, "sym_type": "function"},
            }

            # First call: cache miss -> calls get_symbols
            addr = self.fpb._resolve_symbol_addr("func_a")
            self.assertEqual(addr, 0x1000)
            self.assertEqual(mock_get_symbols.call_count, 1)

            # Second call: cache hit -> no additional get_symbols call
            addr = self.fpb._resolve_symbol_addr("func_a")
            self.assertEqual(addr, 0x1000)
            self.assertEqual(mock_get_symbols.call_count, 1)

            # Touch file to change mtime -> cache invalidated
            import time

            time.sleep(0.05)
            os.utime(self.device.elf_path, None)

            mock_get_symbols.return_value = {
                "func_a": {"addr": 0x2000, "sym_type": "function"},
            }

            addr = self.fpb._resolve_symbol_addr("func_a")
            self.assertEqual(addr, 0x2000)
            self.assertEqual(mock_get_symbols.call_count, 2)
        finally:
            os.remove(self.device.elf_path)

    def test_resolve_falls_back_to_gdb(self):
        """Symbol not in nm output should fall back to GDB."""
        with tempfile.NamedTemporaryFile(suffix=".elf", delete=False) as f:
            self.device.elf_path = f.name

        try:
            with (
                patch.object(self.fpb, "_get_elf_symbols", return_value={}),
                patch("fpbinject.core.gdb_manager.is_gdb_available", return_value=True),
                patch("fpbinject.core.state.state") as mock_state,
            ):
                mock_session = Mock()
                mock_session.lookup_symbol.return_value = {"addr": 0x3000}
                mock_state.gdb_session = mock_session

                addr = self.fpb._resolve_symbol_addr("hidden_sym")
                self.assertEqual(addr, 0x3000)
                mock_session.lookup_symbol.assert_called_once_with("hidden_sym")
        finally:
            os.remove(self.device.elf_path)

    def test_resolve_no_elf_no_gdb(self):
        """No ELF and no GDB should return None."""
        self.device.elf_path = None

        with (
            patch("fpbinject.core.gdb_manager.is_gdb_available", return_value=False),
            patch("fpbinject.core.state.state"),
        ):
            addr = self.fpb._resolve_symbol_addr("any_sym")
            self.assertIsNone(addr)

    def test_get_elf_symbols_no_elf(self):
        """_get_elf_symbols with no elf_path returns empty dict."""
        self.device.elf_path = None
        self.assertEqual(self.fpb._get_elf_symbols(), {})

    def test_get_elf_symbols_missing_file(self):
        """_get_elf_symbols with non-existent file returns empty dict."""
        self.device.elf_path = "/nonexistent/path.elf"
        self.assertEqual(self.fpb._get_elf_symbols(), {})
