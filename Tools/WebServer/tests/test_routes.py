#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Routes API tests
"""

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import Mock, MagicMock, patch, mock_open

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from flask import Flask  # noqa: E402
import fpbinject.routes as routes  # noqa: E402
from fpbinject.core.state import DeviceState, state  # noqa: E402


def mock_run_in_device_worker(device, func, timeout=5.0):
    """Mock run_in_device_worker that executes func synchronously."""
    func()
    return True


class TestRoutesBase(unittest.TestCase):
    """Routes test base class"""

    def setUp(self):
        """Set up test environment"""
        self.app = Flask(__name__)
        self.app.config["TESTING"] = True

        # Reset global state
        routes._fpb_inject = None

        # Create test state
        self.original_device = state.device
        state.device = DeviceState()
        # /api/connect keeps its port lock on the global state; start clean
        self.original_port_lock = getattr(state, "port_lock", None)
        state.port_lock = None
        state.symbols = {}
        state.symbols_loaded = False

        # Register routes
        routes.register_routes(self.app)

        self.client = self.app.test_client()

        # Patch run_in_device_worker for FPB routes to execute synchronously
        self.worker_patcher = patch(
            "fpbinject.app.routes.fpb.run_in_device_worker",
            side_effect=mock_run_in_device_worker,
        )
        self.mock_worker = self.worker_patcher.start()

    def tearDown(self):
        """Clean up test environment"""
        self.worker_patcher.stop()
        state.device = self.original_device
        state.port_lock = self.original_port_lock
        state.symbols = {}
        state.symbols_loaded = False
        routes._fpb_inject = None


class TestIndexRoute(TestRoutesBase):
    """Index route tests"""

    @patch("fpbinject.routes.render_template")
    def test_index(self, mock_render):
        """Test index page"""
        mock_render.return_value = "<html>Test</html>"

        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        mock_render.assert_called_once_with("index.html")


class TestPortsAPI(TestRoutesBase):
    """Ports API tests"""

    @patch("fpbinject.fpb_inject.scan_serial_ports")
    def test_get_ports(self, mock_scan):
        """Test getting ports list"""
        mock_scan.return_value = [
            {"port": "/dev/ttyUSB0", "description": "USB Serial"},
            {"port": "/dev/ttyUSB1", "description": "USB Serial 2"},
        ]

        response = self.client.get("/api/ports")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(len(data["ports"]), 2)

    @patch("fpbinject.fpb_inject.scan_serial_ports")
    def test_get_ports_empty(self, mock_scan):
        """Test no available ports"""
        mock_scan.return_value = []

        response = self.client.get("/api/ports")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(data["ports"], [])


class TestConnectAPI(TestRoutesBase):
    """Connect API tests"""

    @patch("fpbinject.app.routes.connection.start_worker")
    @patch("fpbinject.app.routes.connection.run_in_device_worker")
    def test_connect_no_port(self, mock_run, mock_start):
        """Test connect without specifying port"""
        response = self.client.post(
            "/api/connect", data=json.dumps({}), content_type="application/json"
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("Port not specified", data["error"])

    @patch(
        "fpbinject.app.routes.connection.acquire_port_lock",
        return_value=(MagicMock(), None),
    )
    @patch("fpbinject.app.routes.connection.start_worker")
    @patch("fpbinject.app.routes.connection.run_in_device_worker")
    def test_connect_timeout(self, mock_run, mock_start, mock_lock):
        """Test connection timeout"""
        mock_run.return_value = False

        response = self.client.post(
            "/api/connect",
            data=json.dumps({"port": "/dev/ttyUSB0"}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("timeout", data["error"].lower())


BUSY_BY_FPB = (
    "[device_busy] Serial port /dev/ttyUSB0 is already in use by another "
    "FPBInject process (PID 4242)"
)
BUSY_BY_TOOL = (
    "[device_busy] Serial port /dev/ttyUSB0 is already in use by minicom (PID 77)"
)


class TestConnectPortLock(TestRoutesBase):
    """/api/connect locks the port first and refuses ports that are in use."""

    def setUp(self):
        super().setUp()
        for target, kwargs in (
            ("fpbinject.app.routes.connection.start_worker", {}),
            (
                "fpbinject.app.routes.connection.run_in_device_worker",
                {"side_effect": mock_run_in_device_worker},
            ),
        ):
            p = patch(target, **kwargs)
            setattr(self, "m_" + target.rsplit(".", 1)[1], p.start())
            self.addCleanup(p.stop)
        p = patch("fpbinject.fpb_inject.serial_open")
        self.m_open = p.start()
        self.addCleanup(p.stop)
        p = patch("fpbinject.app.routes.connection.acquire_port_lock")
        self.m_lock = p.start()
        self.addCleanup(p.stop)

    def _connect(self, port="/dev/ttyUSB0"):
        resp = self.client.post("/api/connect", json={"port": port, "baudrate": 115200})
        return json.loads(resp.data)

    @staticmethod
    def _lock(same_port=True):
        lock = MagicMock()
        lock.same_port.return_value = same_port
        return lock

    def test_refused_when_locked_by_another_fpbinject_process(self):
        self.m_lock.return_value = (None, BUSY_BY_FPB)

        data = self._connect()

        self.assertFalse(data["success"])
        self.assertEqual(data["error_code"], "device_busy")
        self.assertIn("PID 4242", data["error"])
        # nothing was touched: no worker, no serial open
        self.m_start_worker.assert_not_called()
        self.m_run_in_device_worker.assert_not_called()
        self.m_open.assert_not_called()
        self.assertIsNone(state.device.ser)
        self.assertIsNone(state.port_lock)

    def test_refused_when_another_program_has_the_port_open(self):
        lock = self._lock()
        self.m_lock.return_value = (lock, None)
        self.m_open.return_value = (None, BUSY_BY_TOOL)

        data = self._connect()

        self.assertFalse(data["success"])
        self.assertEqual(data["error_code"], "device_busy")
        self.assertIn("minicom (PID 77)", data["error"])
        self.assertIsNone(state.device.ser)
        # the lock taken for this attempt is given back
        lock.release.assert_called_once()
        self.assertIsNone(state.port_lock)

    def test_success_keeps_the_lock(self):
        lock = self._lock()
        self.m_lock.return_value = (lock, None)
        self.m_open.return_value = (Mock(), None)

        data = self._connect()

        self.assertTrue(data["success"])
        self.assertIs(state.port_lock, lock)
        lock.release.assert_not_called()

    def test_connect_timeout_releases_the_lock(self):
        lock = self._lock()
        self.m_lock.return_value = (lock, None)
        self.m_run_in_device_worker.side_effect = None
        self.m_run_in_device_worker.return_value = False

        data = self._connect()

        self.assertEqual(data["error_code"], "timeout")
        lock.release.assert_called_once()
        self.assertIsNone(state.port_lock)

    def test_reconnecting_the_same_port_reuses_the_lock(self):
        lock = self._lock(same_port=True)
        self.m_lock.return_value = (lock, None)
        self.m_open.return_value = (Mock(), None)
        self.assertTrue(self._connect()["success"])

        # a second lock would conflict with our own first one
        self.m_lock.side_effect = AssertionError("lock must be reused")
        self.assertTrue(self._connect()["success"])

        self.assertIs(state.port_lock, lock)
        lock.release.assert_not_called()

    def test_failed_reconnect_keeps_the_existing_lock(self):
        lock = self._lock(same_port=True)
        self.m_lock.return_value = (lock, None)
        self.m_open.return_value = (Mock(), None)
        self.assertTrue(self._connect()["success"])

        self.m_open.return_value = (None, BUSY_BY_TOOL)
        self.assertFalse(self._connect()["success"])

        lock.release.assert_not_called()
        self.assertIs(state.port_lock, lock)

    def test_switching_port_releases_the_previous_lock(self):
        first = self._lock(same_port=False)
        second = self._lock()
        self.m_lock.side_effect = [(first, None), (second, None)]
        self.m_open.return_value = (Mock(), None)

        self.assertTrue(self._connect("/dev/ttyUSB0")["success"])
        self.assertTrue(self._connect("/dev/ttyUSB1")["success"])

        first.release.assert_called_once()
        second.release.assert_not_called()
        self.assertIs(state.port_lock, second)

    def test_refused_switch_keeps_the_current_connection_lock(self):
        first = self._lock(same_port=False)
        self.m_lock.return_value = (first, None)
        self.m_open.return_value = (Mock(), None)
        self.assertTrue(self._connect("/dev/ttyUSB0")["success"])

        self.m_lock.return_value = (None, BUSY_BY_FPB)
        data = self._connect("/dev/ttyUSB1")

        self.assertFalse(data["success"])
        first.release.assert_not_called()
        self.assertIs(state.port_lock, first)


class TestDisconnectAPI(TestRoutesBase):
    """Disconnect API tests"""

    @patch("fpbinject.app.routes.connection.run_in_device_worker")
    @patch("fpbinject.app.routes.connection.stop_worker")
    def test_disconnect(self, mock_stop, mock_run):
        """Test disconnect"""
        mock_run.return_value = True

        response = self.client.post("/api/disconnect")
        data = json.loads(response.data)

        self.assertTrue(data["success"])


class TestStatusAPI(TestRoutesBase):
    """Status API tests"""

    def test_get_status(self):
        """Test getting status"""
        state.device.port = "/dev/ttyUSB0"
        state.device.baudrate = 115200

        response = self.client.get("/api/status")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertFalse(data["connected"])
        self.assertEqual(data["port"], "/dev/ttyUSB0")


class TestRoutesFPB(TestRoutesBase):
    """FPB related route tests"""

    @patch("fpbinject.routes.get_fpb_inject")
    def test_fpb_ping(self, mock_get_fpb):
        """Test Ping"""
        mock_fpb = Mock()
        mock_fpb.ping.return_value = (True, "pong")
        mock_get_fpb.return_value = mock_fpb

        response = self.client.post("/api/fpb/ping")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(data["message"], "pong")

    @patch("fpbinject.routes.get_fpb_inject")
    def test_fpb_info(self, mock_get_fpb):
        """Test Info"""
        mock_fpb = Mock()
        mock_fpb.info.return_value = ({"chip": "ESP32"}, "")
        mock_get_fpb.return_value = mock_fpb

        response = self.client.get("/api/fpb/info")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(data["info"]["chip"], "ESP32")

    @patch("fpbinject.routes.get_fpb_inject")
    def test_fpb_inject(self, mock_get_fpb):
        """Test Inject"""
        mock_fpb = Mock()
        mock_fpb.inject.return_value = (True, {"time": 100})
        mock_get_fpb.return_value = mock_fpb

        payload = {
            "source_content": "void f(){}",
            "target_func": "main",
        }
        response = self.client.post("/api/fpb/inject", json=payload)
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        # The op auto-enters fl mode; the shared runner guarantees the exit.
        mock_fpb.exit_fl_mode.assert_called()

    @patch("fpbinject.routes.get_fpb_inject")
    def test_fpb_inject_missing_params(self, mock_get_fpb):
        """Test Inject missing parameters"""
        response = self.client.post("/api/fpb/inject", json={})
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not provided", data["error"])

    def test_api_config(self):
        """Test configuration update"""
        payload = {
            "port": "/dev/ttyTest",
            "baudrate": 9600,
            "patch_mode": "debugmon",
            "upload_chunk_size": 128,
            "download_chunk_size": 1024,
            "serial_tx_fragment_size": 16,
            "serial_tx_fragment_delay": 0.01,
        }
        response = self.client.post("/api/config", json=payload)
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(state.device.port, "/dev/ttyTest")
        self.assertEqual(state.device.baudrate, 9600)
        self.assertEqual(state.device.patch_mode, "debugmon")
        self.assertEqual(state.device.upload_chunk_size, 128)
        self.assertEqual(state.device.serial_tx_fragment_size, 16)
        self.assertEqual(state.device.serial_tx_fragment_delay, 0.01)

    def test_patch_template(self):
        """Test getting patch template"""
        response = self.client.get("/api/patch/template")
        data = json.loads(response.data)
        self.assertTrue(data["success"])
        self.assertIn("content", data)

    def test_get_status_all_fields(self):
        """Test getting all status fields"""
        response = self.client.get("/api/status")
        data = json.loads(response.data)

        # Verify all required fields exist
        required_fields = [
            "success",
            "connected",
            "port",
            "baudrate",
            "elf_path",
            "toolchain_path",
            "compile_commands_path",
            "watch_dirs",
            "patch_mode",
            "upload_chunk_size",
            "auto_connect",
            "auto_compile",
            "inject_active",
        ]

        for field in required_fields:
            self.assertIn(field, data)


class TestConfigAPI(TestRoutesBase):
    """Configuration API tests"""

    def test_get_config_schema(self):
        """Test GET config schema endpoint"""
        response = self.client.get("/api/config/schema")
        self.assertEqual(response.status_code, 200)

        data = json.loads(response.data)
        self.assertIn("schema", data)
        self.assertIn("groups", data)
        self.assertIn("group_order", data)

        # Schema should be a list
        self.assertIsInstance(data["schema"], list)
        self.assertGreater(len(data["schema"]), 0)

        # Each item should have required fields
        for item in data["schema"]:
            self.assertIn("key", item)
            self.assertIn("label", item)
            self.assertIn("group", item)
            self.assertIn("config_type", item)
            self.assertIn("default", item)

        # Groups should include expected groups
        self.assertIn("project", data["groups"])
        self.assertIn("transfer", data["groups"])

        # Connection should not be in group_order (not shown in sidebar)
        self.assertNotIn("connection", data["group_order"])

    def test_get_config_includes_transfer_max_retries(self):
        """Test GET config includes transfer_max_retries"""
        state.device.transfer_max_retries = 20
        response = self.client.get("/api/config")
        data = json.loads(response.data)

        self.assertIn("transfer_max_retries", data)
        self.assertEqual(data["transfer_max_retries"], 20)

    def test_update_port(self):
        """Test updating port"""
        response = self.client.post(
            "/api/config",
            data=json.dumps({"port": "/dev/ttyUSB1"}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(state.device.port, "/dev/ttyUSB1")

    def test_update_baudrate(self):
        """Test updating baudrate"""
        response = self.client.post(
            "/api/config",
            data=json.dumps({"baudrate": 921600}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(state.device.baudrate, 921600)

    def test_update_patch_mode(self):
        """Test updating patch mode"""
        response = self.client.post(
            "/api/config",
            data=json.dumps({"patch_mode": "jump"}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(state.device.patch_mode, "jump")

    def test_update_upload_chunk_size(self):
        """Test updating upload chunk size"""
        response = self.client.post(
            "/api/config",
            data=json.dumps({"upload_chunk_size": 512}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(state.device.upload_chunk_size, 512)

    def test_update_transfer_max_retries(self):
        """Test updating transfer max retries"""
        response = self.client.post(
            "/api/config",
            data=json.dumps({"transfer_max_retries": 15}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(state.device.transfer_max_retries, 15)

    def test_update_auto_compile(self):
        """Test updating auto compile setting"""
        response = self.client.post(
            "/api/config",
            data=json.dumps({"auto_compile": True}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertTrue(state.device.auto_compile)

    @patch("fpbinject.services.file_watcher_manager.restart_file_watcher")
    def test_update_watch_dirs(self, mock_restart):
        """Test updating watch directories"""
        response = self.client.post(
            "/api/config",
            data=json.dumps({"watch_dirs": ["/tmp/test1", "/tmp/test2"]}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(state.device.watch_dirs, ["/tmp/test1", "/tmp/test2"])
        mock_restart.assert_called_once()

    def test_update_elf_path_nonexistent(self):
        """Test updating nonexistent ELF path"""
        response = self.client.post(
            "/api/config",
            data=json.dumps({"elf_path": "/nonexistent/file.elf"}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(state.device.elf_path, "/nonexistent/file.elf")

    @patch("fpbinject.routes.get_fpb_inject")
    def test_update_toolchain_path(self, mock_get_fpb):
        """Test updating toolchain path"""
        mock_fpb = Mock()
        mock_get_fpb.return_value = mock_fpb

        response = self.client.post(
            "/api/config",
            data=json.dumps({"toolchain_path": "/opt/gcc-arm"}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        mock_fpb.set_toolchain_path.assert_called_with("/opt/gcc-arm")

    def test_update_ghidra_path(self):
        """Test updating Ghidra path"""
        response = self.client.post(
            "/api/config",
            data=json.dumps({"ghidra_path": "/opt/ghidra_11.0"}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(state.device.ghidra_path, "/opt/ghidra_11.0")

    def test_get_config_includes_ghidra_path(self):
        """Test GET config includes ghidra_path"""
        state.device.ghidra_path = "/home/user/ghidra"
        response = self.client.get("/api/config")
        data = json.loads(response.data)

        self.assertIn("ghidra_path", data)
        self.assertEqual(data["ghidra_path"], "/home/user/ghidra")

    def test_update_transfer_max_retries_setting(self):
        """Test updating transfer_max_retries setting (replaces old verify_crc test)"""
        response = self.client.post(
            "/api/config",
            data=json.dumps({"transfer_max_retries": 20}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(state.device.transfer_max_retries, 20)

    def test_get_config_includes_upload_chunk_size(self):
        """Test GET config includes upload_chunk_size"""
        state.device.upload_chunk_size = 256
        response = self.client.get("/api/config")
        data = json.loads(response.data)

        self.assertIn("upload_chunk_size", data)
        self.assertEqual(data["upload_chunk_size"], 256)

    def test_update_enable_decompile(self):
        """Test updating enable_decompile setting"""
        response = self.client.post(
            "/api/config",
            data=json.dumps({"enable_decompile": True}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertTrue(state.device.enable_decompile)

    def test_get_config_includes_enable_decompile(self):
        """Test GET config includes enable_decompile"""
        state.device.enable_decompile = True
        response = self.client.get("/api/config")
        data = json.loads(response.data)

        self.assertIn("enable_decompile", data)
        self.assertTrue(data["enable_decompile"])


class TestFPBPingAPI(TestRoutesBase):
    """FPB Ping API tests"""

    @patch("fpbinject.routes.get_fpb_inject")
    def test_ping_success(self, mock_get_fpb):
        """Test ping success"""
        mock_fpb = Mock()
        mock_fpb.ping.return_value = (True, "Pong!")
        mock_get_fpb.return_value = mock_fpb

        response = self.client.post("/api/fpb/ping")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(data["message"], "Pong!")

    @patch("fpbinject.routes.get_fpb_inject")
    def test_ping_failure(self, mock_get_fpb):
        """Test ping failure"""
        mock_fpb = Mock()
        mock_fpb.ping.return_value = (False, "Timeout")
        mock_get_fpb.return_value = mock_fpb

        response = self.client.post("/api/fpb/ping")
        data = json.loads(response.data)

        self.assertFalse(data["success"])


class TestFPBTestSerialAPI(TestRoutesBase):
    """FPB Test Serial API tests"""

    @patch("fpbinject.routes.get_fpb_inject")
    def test_serial_success(self, mock_get_fpb):
        """Test serial throughput test success"""
        mock_fpb = Mock()
        mock_fpb.test_serial_throughput.return_value = {
            "success": True,
            "max_working_size": 256,
            "failed_size": 512,
            "tests": [
                {"size": 16, "passed": True, "response_time_ms": 5.2},
                {"size": 32, "passed": True, "response_time_ms": 6.1},
                {"size": 64, "passed": True, "response_time_ms": 8.3},
                {"size": 128, "passed": True, "response_time_ms": 12.5},
                {"size": 256, "passed": True, "response_time_ms": 20.1},
                {"size": 512, "passed": False, "error": "No response (timeout)"},
            ],
            "recommended_upload_chunk_size": 192,
            "recommended_download_chunk_size": 2048,
            "fragment_needed": False,
            "phases": {
                "fragment": {"needed": False},
                "upload": {"max_working_size": 256, "failed_size": 512},
                "download": {
                    "max_working_size": 2412,
                    "failed_size": 0,
                    "skipped": False,
                },
            },
        }
        mock_fpb.enter_fl_mode = Mock()
        mock_fpb.exit_fl_mode = Mock()
        mock_get_fpb.return_value = mock_fpb

        response = self.client.post(
            "/api/fpb/test-serial",
            data=json.dumps({"start_size": 16, "max_size": 512}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(data["max_working_size"], 256)
        self.assertEqual(data["failed_size"], 512)
        self.assertEqual(data["recommended_upload_chunk_size"], 192)
        self.assertIn("recommended_download_chunk_size", data)
        self.assertEqual(len(data["tests"]), 6)

    @patch("fpbinject.routes.get_fpb_inject")
    def test_serial_all_pass(self, mock_get_fpb):
        """Test serial throughput when all sizes pass"""
        mock_fpb = Mock()
        mock_fpb.test_serial_throughput.return_value = {
            "success": True,
            "max_working_size": 4096,
            "failed_size": 0,
            "tests": [
                {"size": 16, "passed": True},
                {"size": 32, "passed": True},
            ],
            "recommended_upload_chunk_size": 3072,
            "recommended_download_chunk_size": 4096,
            "fragment_needed": False,
            "phases": {},
        }
        mock_fpb.enter_fl_mode = Mock()
        mock_fpb.exit_fl_mode = Mock()
        mock_get_fpb.return_value = mock_fpb

        response = self.client.post(
            "/api/fpb/test-serial",
            data=json.dumps({}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(data["failed_size"], 0)

    @patch("fpbinject.routes.get_fpb_inject")
    def test_serial_not_connected(self, mock_get_fpb):
        """Test serial throughput when not connected"""
        mock_fpb = Mock()
        mock_fpb.test_serial_throughput.return_value = {
            "success": False,
            "error": "Serial port not connected",
            "max_working_size": 0,
            "failed_size": 0,
            "tests": [],
            "recommended_upload_chunk_size": 64,
            "recommended_download_chunk_size": 1024,
            "fragment_needed": False,
        }
        mock_fpb.enter_fl_mode = Mock()
        mock_fpb.exit_fl_mode = Mock()
        mock_get_fpb.return_value = mock_fpb

        response = self.client.post(
            "/api/fpb/test-serial",
            data=json.dumps({}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not connected", data.get("error", ""))


class TestFPBInfoAPI(TestRoutesBase):
    """FPB Info API tests"""

    @patch("fpbinject.routes.get_fpb_inject")
    def test_info_success(self, mock_get_fpb):
        """Test getting device info success"""
        mock_fpb = Mock()
        mock_fpb.info.return_value = ({"fpb": 4, "version": "1.0"}, None)
        mock_get_fpb.return_value = mock_fpb

        response = self.client.get("/api/fpb/info")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(data["info"]["fpb"], 4)

    @patch("fpbinject.routes.get_fpb_inject")
    def test_info_error(self, mock_get_fpb):
        """Test getting device info failure"""
        mock_fpb = Mock()
        mock_fpb.info.return_value = (None, "Device not responding")
        mock_get_fpb.return_value = mock_fpb

        response = self.client.get("/api/fpb/info")
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not responding", data["error"])


class TestFPBUnpatchAPI(TestRoutesBase):
    """FPB Unpatch API tests"""

    @patch("fpbinject.routes.get_fpb_inject")
    def test_unpatch_success(self, mock_get_fpb):
        """Test unpatch success"""
        mock_fpb = Mock()
        mock_fpb.unpatch.return_value = (True, "OK")
        mock_get_fpb.return_value = mock_fpb

        state.device.inject_active = True

        response = self.client.post(
            "/api/fpb/unpatch",
            data=json.dumps({"all": True}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertFalse(state.device.inject_active)

    @patch("fpbinject.routes.get_fpb_inject")
    def test_unpatch_single_slot(self, mock_get_fpb):
        """Test unpatch single slot"""
        mock_fpb = Mock()
        mock_fpb.unpatch.return_value = (True, "OK")
        mock_get_fpb.return_value = mock_fpb

        state.device.inject_active = True

        response = self.client.post(
            "/api/fpb/unpatch",
            data=json.dumps({"comp": 0}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        # Single slot unpatch should not clear inject_active
        self.assertTrue(state.device.inject_active)

    @patch("fpbinject.routes.get_fpb_inject")
    def test_unpatch_failure(self, mock_get_fpb):
        """Test unpatch failure"""
        mock_fpb = Mock()
        mock_fpb.unpatch.return_value = (False, "Error")
        mock_get_fpb.return_value = mock_fpb

        response = self.client.post("/api/fpb/unpatch")
        data = json.loads(response.data)

        self.assertFalse(data["success"])


class TestDecompileAPI(TestRoutesBase):
    """Decompile API tests"""

    def test_decompile_no_func(self):
        """Test decompile without function name"""
        response = self.client.get("/api/symbols/decompile")
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not specified", data["error"])

    def test_decompile_no_elf(self):
        """Test decompile without ELF file"""
        response = self.client.get("/api/symbols/decompile?func=test_func")
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("ELF", data["error"])

    @patch("fpbinject.routes.get_fpb_inject")
    def test_decompile_ghidra_not_configured(self, mock_get_fpb):
        """Test decompile when Ghidra is not configured"""
        mock_fpb = Mock()
        mock_fpb.decompile_function.return_value = (False, "GHIDRA_NOT_CONFIGURED")
        mock_get_fpb.return_value = mock_fpb

        with tempfile.NamedTemporaryFile(suffix=".elf", delete=False) as f:
            elf_path = f.name

        try:
            state.device.elf_path = elf_path

            response = self.client.get("/api/symbols/decompile?func=test_func")
            data = json.loads(response.data)

            self.assertFalse(data["success"])
            self.assertEqual(data["error"], "GHIDRA_NOT_CONFIGURED")
        finally:
            os.unlink(elf_path)

    @patch("fpbinject.routes.get_fpb_inject")
    def test_decompile_success(self, mock_get_fpb):
        """Test successful decompilation"""
        mock_fpb = Mock()
        mock_fpb.decompile_function.return_value = (
            True,
            "// Decompiled\nvoid test_func(void) {\n    return;\n}",
        )
        mock_get_fpb.return_value = mock_fpb

        with tempfile.NamedTemporaryFile(suffix=".elf", delete=False) as f:
            elf_path = f.name

        try:
            state.device.elf_path = elf_path

            response = self.client.get("/api/symbols/decompile?func=test_func")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertIn("decompiled", data)
            self.assertIn("test_func", data["decompiled"])
        finally:
            os.unlink(elf_path)

    @patch("fpbinject.routes.get_fpb_inject")
    def test_decompile_function_not_found(self, mock_get_fpb):
        """Test decompile when function not found"""
        mock_fpb = Mock()
        mock_fpb.decompile_function.return_value = (
            False,
            "Function 'nonexistent' not found in ELF",
        )
        mock_get_fpb.return_value = mock_fpb

        with tempfile.NamedTemporaryFile(suffix=".elf", delete=False) as f:
            elf_path = f.name

        try:
            state.device.elf_path = elf_path

            response = self.client.get("/api/symbols/decompile?func=nonexistent")
            data = json.loads(response.data)

            self.assertFalse(data["success"])
            self.assertIn("not found", data["error"])
        finally:
            os.unlink(elf_path)


class TestFPBInjectAPI(TestRoutesBase):
    """FPB Inject API tests"""

    @patch("fpbinject.routes.get_fpb_inject")
    def test_inject_no_source(self, mock_get_fpb):
        """Test inject without source"""
        response = self.client.post(
            "/api/fpb/inject",
            data=json.dumps({"target_func": "main"}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("Source content", data["error"])

    @patch("fpbinject.routes.get_fpb_inject")
    def test_inject_no_target(self, mock_get_fpb):
        """Test inject without target function"""
        response = self.client.post(
            "/api/fpb/inject",
            data=json.dumps({"source_content": "int test() { return 1; }"}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("Target function", data["error"])

    @patch("fpbinject.routes.get_fpb_inject")
    def test_inject_success(self, mock_get_fpb):
        """Test inject success"""
        mock_fpb = Mock()
        mock_fpb.inject.return_value = (True, {"message": "Injection successful"})
        mock_fpb.enter_fl_mode = Mock()
        mock_fpb.exit_fl_mode = Mock()
        mock_get_fpb.return_value = mock_fpb

        response = self.client.post(
            "/api/fpb/inject",
            data=json.dumps(
                {
                    "source_content": "/* FPB_INJECT */\\nint test_func() { return 1; }",
                    "target_func": "original_func",
                    "inject_func": "test_func",
                }
            ),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        # The op auto-enters fl mode; the shared runner guarantees the exit.
        mock_fpb.exit_fl_mode.assert_called_once()


class TestGetFPBInject(unittest.TestCase):
    """get_fpb_inject function tests"""

    def setUp(self):
        routes._fpb_inject = None
        self.original_device = state.device
        state.device = DeviceState()

    def tearDown(self):
        routes._fpb_inject = None
        state.device = self.original_device

    @patch("fpbinject.routes.FPBInject")
    def test_get_fpb_inject_creates_instance(self, mock_class):
        """Test creating FPBInject instance"""
        mock_instance = Mock()
        mock_class.return_value = mock_instance

        result = routes.get_fpb_inject()

        self.assertEqual(result, mock_instance)
        mock_class.assert_called_once()

    @patch("fpbinject.routes.FPBInject")
    def test_get_fpb_inject_returns_existing(self, mock_class):
        """Test returning existing instance"""
        mock_instance = Mock()
        mock_class.return_value = mock_instance

        result1 = routes.get_fpb_inject()
        result2 = routes.get_fpb_inject()

        self.assertEqual(result1, result2)
        mock_class.assert_called_once()

    @patch("fpbinject.routes.FPBInject")
    def test_get_fpb_inject_with_toolchain(self, mock_class):
        """Test creating with toolchain path"""
        mock_instance = Mock()
        mock_class.return_value = mock_instance
        state.device.toolchain_path = "/opt/toolchain"

        routes.get_fpb_inject()

        mock_instance.set_toolchain_path.assert_called_with("/opt/toolchain")


class TestRoutesExtended(TestRoutesBase):
    """Routes extended tests"""

    def test_symbols_reload(self):
        """Test symbol reloading clears cache"""
        state.device.elf_path = "/tmp/test.elf"

        with patch("os.path.exists", return_value=True):
            response = self.client.post("/api/symbols/reload")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertEqual(data["count"], 0)

    def test_symbols_reload_no_elf(self):
        """Test reloading without ELF file"""
        state.device.elf_path = ""

        response = self.client.post("/api/symbols/reload")
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not found", data["error"])

    def test_get_symbols_with_query(self):
        """Test getting symbols with search criteria"""
        state.symbols = {
            "main": {"addr": 0x08000000, "sym_type": "function"},
            "test_func": {"addr": 0x08001000, "sym_type": "function"},
            "helper": {"addr": 0x08002000, "sym_type": "function"},
        }
        state.symbols_loaded = True

        response = self.client.get("/api/symbols?q=test&limit=10")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(data["filtered"], 1)

    def test_get_symbols_search_by_address(self):
        """Test searching symbols by address (0x prefix)"""
        state.symbols = {
            "test_func": {"addr": 0x08001000, "sym_type": "function"},
            "other_func": {"addr": 0x08002000, "sym_type": "function"},
            "helper": {"addr": 0x08003000, "sym_type": "function"},
        }
        state.symbols_loaded = True
        with tempfile.NamedTemporaryFile(suffix=".elf", delete=False) as f:
            state.device.elf_path = f.name
        try:
            # Search by exact address with 0x prefix
            response = self.client.get("/api/symbols/search?q=0x08001000")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertEqual(data["filtered"], 1)
            self.assertEqual(data["symbols"][0]["name"], "test_func")
        finally:
            os.unlink(state.device.elf_path)

    def test_get_symbols_search_by_address_partial(self):
        """Test searching symbols by partial address"""
        state.symbols = {
            "test_func": {"addr": 0x08001000, "sym_type": "function"},
            "other_func": {"addr": 0x08002000, "sym_type": "function"},
            "helper": {"addr": 0x08003000, "sym_type": "function"},
        }
        state.symbols_loaded = True
        with tempfile.NamedTemporaryFile(suffix=".elf", delete=False) as f:
            state.device.elf_path = f.name
        try:
            # Search by partial hex (without 0x prefix)
            response = self.client.get("/api/symbols/search?q=08001")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertEqual(data["filtered"], 1)
            self.assertEqual(data["symbols"][0]["name"], "test_func")
        finally:
            os.unlink(state.device.elf_path)

    def test_patch_source_get(self):
        """Test getting patch source"""
        state.device.patch_source_content = "// test code"

        response = self.client.get("/api/patch/source")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertIn("test code", data["content"])

    def test_patch_source_set(self):
        """Test setting patch source"""
        response = self.client.post(
            "/api/patch/source",
            json={"content": "// new code"},
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(state.device.patch_source_content, "// new code")

    def test_patch_source_set_no_content(self):
        """Test setting empty content"""
        response = self.client.post(
            "/api/patch/source",
            json={},
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not provided", data["error"])

    @patch("fpbinject.routes.get_fpb_inject")
    def test_fpb_info_error(self, mock_get_fpb):
        """Test getting device info failure"""
        mock_fpb = Mock()
        mock_fpb.info.return_value = (None, "Device error")
        mock_get_fpb.return_value = mock_fpb

        response = self.client.get("/api/fpb/info")
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("Device error", data["error"])

    def test_watch_status(self):
        """Test getting file watcher status"""
        response = self.client.get("/api/watch/status")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertIn("watching", data)
        self.assertIn("watch_dirs", data)

    @patch("fpbinject.core.patch_generator.PatchGenerator")
    def test_auto_generate_patch_no_file(self, mock_gen_class):
        """Test auto generating patch without file path"""
        response = self.client.post("/api/patch/auto_generate", json={})
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not provided", data["error"])

    @patch("fpbinject.core.patch_generator.PatchGenerator")
    def test_auto_generate_patch_file_not_found(self, mock_gen_class):
        """Test auto generating patch when file not found"""
        response = self.client.post(
            "/api/patch/auto_generate", json={"file_path": "/nonexistent/file.c"}
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not found", data["error"])

    @patch("fpbinject.core.patch_generator.PatchGenerator")
    def test_auto_generate_patch_no_markers(self, mock_gen_class):
        """Test auto generating patch with no markers"""
        mock_gen = Mock()
        mock_gen.generate_patch.return_value = ("", [])
        mock_gen_class.return_value = mock_gen

        with patch("os.path.exists", return_value=True):
            response = self.client.post(
                "/api/patch/auto_generate", json={"file_path": "/tmp/test.c"}
            )
            data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(data["marked_functions"], [])

    @patch("fpbinject.core.patch_generator.PatchGenerator")
    def test_auto_generate_patch_success(self, mock_gen_class):
        """Test auto generating patch success"""
        mock_gen = Mock()
        mock_gen.generate_patch.return_value = ("// patch code", ["func1", "func2"])
        mock_gen_class.return_value = mock_gen

        with patch("os.path.exists", return_value=True):
            response = self.client.post(
                "/api/patch/auto_generate", json={"file_path": "/tmp/test.c"}
            )
            data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(len(data["marked_functions"]), 2)
        self.assertIn("inject_func1", data["injected_functions"])

    @patch("fpbinject.core.patch_generator.PatchGenerator")
    def test_detect_markers_no_file(self, mock_gen_class):
        """Test detecting markers without file"""
        response = self.client.post("/api/patch/detect_markers", json={})
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not provided", data["error"])

    @patch("fpbinject.core.patch_generator.PatchGenerator")
    @patch(
        "builtins.open", mock_open(read_data="/* FPB_INJECT */\nvoid func1(void) {}")
    )
    def test_detect_markers_success(self, mock_gen_class):
        """Test detecting markers success"""
        mock_gen = Mock()
        mock_gen.find_marked_functions.return_value = ["func1"]
        mock_gen_class.return_value = mock_gen

        with patch("os.path.exists", return_value=True):
            response = self.client.post(
                "/api/patch/detect_markers", json={"file_path": "/tmp/test.c"}
            )
            data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(data["marked_functions"], ["func1"])

    def test_status_with_connected_serial(self):
        """Test status with connected serial"""
        mock_serial = Mock()
        mock_serial.isOpen.return_value = True
        state.device.ser = mock_serial

        response = self.client.get("/api/status")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertTrue(data["connected"])

    def test_status_serial_exception(self):
        """Test status with serial exception"""
        mock_serial = Mock()
        mock_serial.isOpen.side_effect = Exception("Port error")
        state.device.ser = mock_serial

        response = self.client.get("/api/status")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertFalse(data["connected"])

    @patch(
        "fpbinject.app.routes.connection.acquire_port_lock",
        return_value=(MagicMock(), None),
    )
    @patch("fpbinject.app.routes.connection.start_worker")
    @patch("fpbinject.app.routes.connection.run_in_device_worker")
    @patch("fpbinject.fpb_inject.serial_open")
    def test_connect_success(self, mock_serial_open, mock_run, mock_start, mock_lock):
        """Test connect success"""
        mock_serial = Mock()
        mock_serial_open.return_value = (mock_serial, None)

        def run_func(device, func, timeout=None):
            func()
            return True

        mock_run.side_effect = run_func

        response = self.client.post(
            "/api/connect", json={"port": "/dev/ttyUSB0", "baudrate": 115200}
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(data["port"], "/dev/ttyUSB0")

    @patch("fpbinject.routes.get_fpb_inject")
    def test_config_update_elf_path_exists(self, mock_get_fpb):
        """Test updating existing ELF path"""
        mock_fpb = Mock()
        mock_fpb.get_symbols.return_value = {"main": 0x08000000}
        mock_get_fpb.return_value = mock_fpb

        with tempfile.NamedTemporaryFile(suffix=".elf", delete=False) as f:
            elf_path = f.name

        try:
            response = self.client.post("/api/config", json={"elf_path": elf_path})
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertEqual(state.device.elf_path, elf_path)
            # Symbols are now lazy-loaded on first access, not on config change
            self.assertFalse(state.symbols_loaded)
        finally:
            os.unlink(elf_path)

    def test_config_update_compile_commands_path(self):
        """Test updating compile_commands path"""
        response = self.client.post(
            "/api/config", json={"compile_commands_path": "/tmp/compile_commands.json"}
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(
            state.device.compile_commands_path, "/tmp/compile_commands.json"
        )


class TestBuildTimeVerification(TestRoutesBase):
    """Build time verification API tests"""

    @patch("fpbinject.routes.get_fpb_inject")
    def test_fpb_info_build_time_match(self, mock_get_fpb):
        """Test info with matching build times"""
        mock_fpb = Mock()
        mock_fpb.info.return_value = (
            {
                "ok": True,
                "build_time": "Jan 29 2026 14:30:00",
                "slots": [],
            },
            "",
        )
        mock_fpb.get_elf_build_time.return_value = "Jan 29 2026 14:30:00"
        mock_fpb.get_symbols.return_value = {}
        mock_get_fpb.return_value = mock_fpb

        # Set ELF path
        with tempfile.NamedTemporaryFile(delete=False, suffix=".elf") as f:
            state.device.elf_path = f.name

        try:
            response = self.client.get("/api/fpb/info")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertFalse(data.get("build_time_mismatch", False))
            self.assertEqual(data.get("device_build_time"), "Jan 29 2026 14:30:00")
            self.assertEqual(data.get("elf_build_time"), "Jan 29 2026 14:30:00")
        finally:
            os.unlink(state.device.elf_path)

    @patch("fpbinject.routes.get_fpb_inject")
    def test_fpb_info_build_time_mismatch(self, mock_get_fpb):
        """Test info with mismatched build times"""
        mock_fpb = Mock()
        mock_fpb.info.return_value = (
            {
                "ok": True,
                "build_time": "Jan 29 2026 14:30:00",
                "slots": [],
            },
            "",
        )
        # Different build time in ELF
        mock_fpb.get_elf_build_time.return_value = "Jan 28 2026 10:00:00"
        mock_fpb.get_symbols.return_value = {}
        mock_get_fpb.return_value = mock_fpb

        with tempfile.NamedTemporaryFile(delete=False, suffix=".elf") as f:
            state.device.elf_path = f.name

        try:
            response = self.client.get("/api/fpb/info")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertTrue(data.get("build_time_mismatch", False))
            self.assertEqual(data.get("device_build_time"), "Jan 29 2026 14:30:00")
            self.assertEqual(data.get("elf_build_time"), "Jan 28 2026 10:00:00")
        finally:
            os.unlink(state.device.elf_path)

    @patch("fpbinject.routes.get_fpb_inject")
    def test_fpb_info_no_device_build_time(self, mock_get_fpb):
        """Test info when device doesn't report build time (old firmware)"""
        mock_fpb = Mock()
        mock_fpb.info.return_value = (
            {
                "ok": True,
                "slots": [],
                # No build_time field
            },
            "",
        )
        mock_fpb.get_elf_build_time.return_value = "Jan 29 2026 14:30:00"
        mock_fpb.get_symbols.return_value = {}
        mock_get_fpb.return_value = mock_fpb

        with tempfile.NamedTemporaryFile(delete=False, suffix=".elf") as f:
            state.device.elf_path = f.name

        try:
            response = self.client.get("/api/fpb/info")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            # No mismatch if device doesn't report build time
            self.assertFalse(data.get("build_time_mismatch", False))
            self.assertIsNone(data.get("device_build_time"))
        finally:
            os.unlink(state.device.elf_path)

    @patch("fpbinject.routes.get_fpb_inject")
    def test_fpb_info_no_elf_build_time(self, mock_get_fpb):
        """Test info when ELF doesn't contain build time"""
        mock_fpb = Mock()
        mock_fpb.info.return_value = (
            {
                "ok": True,
                "build_time": "Jan 29 2026 14:30:00",
                "slots": [],
            },
            "",
        )
        mock_fpb.get_elf_build_time.return_value = None
        mock_fpb.get_symbols.return_value = {}
        mock_get_fpb.return_value = mock_fpb

        with tempfile.NamedTemporaryFile(delete=False, suffix=".elf") as f:
            state.device.elf_path = f.name

        try:
            response = self.client.get("/api/fpb/info")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            # No mismatch if ELF doesn't have build time
            self.assertFalse(data.get("build_time_mismatch", False))
            self.assertEqual(data.get("device_build_time"), "Jan 29 2026 14:30:00")
            self.assertIsNone(data.get("elf_build_time"))
        finally:
            os.unlink(state.device.elf_path)

    @patch("fpbinject.routes.get_fpb_inject")
    def test_fpb_info_no_elf_path(self, mock_get_fpb):
        """Test info when no ELF path is configured"""
        mock_fpb = Mock()
        mock_fpb.info.return_value = (
            {
                "ok": True,
                "build_time": "Jan 29 2026 14:30:00",
                "slots": [],
            },
            "",
        )
        mock_fpb.get_symbols.return_value = {}
        mock_get_fpb.return_value = mock_fpb

        state.device.elf_path = ""

        response = self.client.get("/api/fpb/info")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertFalse(data.get("build_time_mismatch", False))
        self.assertIsNone(data.get("elf_build_time"))


class TestFilesAPI(TestRoutesBase):
    """Files API tests"""

    def test_browse_home_directory(self):
        """Test browsing home directory"""
        response = self.client.get("/api/browse?path=~")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(data["type"], "directory")
        self.assertIn("items", data)

    def test_browse_nonexistent_path(self):
        """Test browsing non-existent path"""
        response = self.client.get("/api/browse?path=/nonexistent/path/12345")
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not found", data["error"].lower())

    def test_browse_file_path(self):
        """Test browsing a file path returns file info"""
        with tempfile.NamedTemporaryFile(delete=False) as f:
            temp_path = f.name

        try:
            response = self.client.get(f"/api/browse?path={temp_path}")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertEqual(data["type"], "file")
            self.assertEqual(data["path"], temp_path)
        finally:
            os.unlink(temp_path)

    def test_browse_with_filter(self):
        """Test browsing with file extension filter"""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create test files
            open(os.path.join(tmpdir, "test.c"), "w").close()
            open(os.path.join(tmpdir, "test.h"), "w").close()
            open(os.path.join(tmpdir, "test.txt"), "w").close()

            response = self.client.get(f"/api/browse?path={tmpdir}&filter=.c,.h")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            # Should only include .c and .h files
            file_names = [item["name"] for item in data["items"]]
            self.assertIn("test.c", file_names)
            self.assertIn("test.h", file_names)
            self.assertNotIn("test.txt", file_names)

    def test_browse_hidden_files_excluded(self):
        """Test that hidden files are excluded"""
        with tempfile.TemporaryDirectory() as tmpdir:
            open(os.path.join(tmpdir, ".hidden"), "w").close()
            open(os.path.join(tmpdir, "visible"), "w").close()

            response = self.client.get(f"/api/browse?path={tmpdir}")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            file_names = [item["name"] for item in data["items"]]
            self.assertNotIn(".hidden", file_names)
            self.assertIn("visible", file_names)

    def test_file_write_no_path(self):
        """Test file write without path"""
        response = self.client.post(
            "/api/file/write",
            data=json.dumps({"content": "test"}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not specified", data["error"].lower())

    def test_file_write_success(self):
        """Test successful file write"""
        # Use home directory which is always allowed
        home = os.path.expanduser("~")
        file_path = os.path.join(home, ".fpb_test_write.txt")

        try:
            response = self.client.post(
                "/api/file/write",
                data=json.dumps({"path": file_path, "content": "test content"}),
                content_type="application/json",
            )
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertTrue(os.path.exists(file_path))
            with open(file_path) as f:
                self.assertEqual(f.read(), "test content")
        finally:
            if os.path.exists(file_path):
                os.unlink(file_path)

    def test_file_write_creates_directory(self):
        """Test file write creates parent directory"""
        # Use home directory which is always allowed
        home = os.path.expanduser("~")
        subdir = os.path.join(home, ".fpb_test_subdir")
        file_path = os.path.join(subdir, "test.txt")

        try:
            response = self.client.post(
                "/api/file/write",
                data=json.dumps({"path": file_path, "content": "test"}),
                content_type="application/json",
            )
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertTrue(os.path.exists(file_path))
        finally:
            if os.path.exists(file_path):
                os.unlink(file_path)
            if os.path.exists(subdir):
                os.rmdir(subdir)

    def test_file_write_with_tilde(self):
        """Test file write with ~ path expansion"""
        # Create a file in home directory (use temp for safety)
        home = os.path.expanduser("~")
        file_path = os.path.join(home, ".fpb_test_temp.txt")

        try:
            response = self.client.post(
                "/api/file/write",
                data=json.dumps({"path": file_path, "content": "test"}),
                content_type="application/json",
            )
            data = json.loads(response.data)

            self.assertTrue(data["success"])
        finally:
            if os.path.exists(file_path):
                os.unlink(file_path)


class TestLogsAPI(TestRoutesBase):
    """Logs API tests"""

    def test_get_log_empty(self):
        """Test getting empty log"""
        response = self.client.get("/api/log")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(data["logs"], [])

    def test_get_log_with_entries(self):
        """Test getting log with entries"""
        state.device.serial_log = [
            {"id": 0, "data": "test1"},
            {"id": 1, "data": "test2"},
        ]
        state.device.log_next_id = 2

        response = self.client.get("/api/log")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(len(data["logs"]), 2)
        self.assertEqual(data["next_index"], 2)

    def test_get_log_since(self):
        """Test getting log since specific id"""
        state.device.serial_log = [
            {"id": 0, "data": "test1"},
            {"id": 1, "data": "test2"},
            {"id": 2, "data": "test3"},
        ]
        state.device.log_next_id = 3

        response = self.client.get("/api/log?since=1")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(len(data["logs"]), 2)  # id 1 and 2

    def test_clear_log(self):
        """Test clearing log"""
        state.device.serial_log = [{"id": 0, "data": "test"}]
        state.device.log_next_id = 1

        response = self.client.post("/api/log/clear")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(state.device.serial_log, [])
        self.assertEqual(state.device.log_next_id, 0)

    def test_get_raw_log(self):
        """Test getting raw serial log"""
        state.device.raw_serial_log = [
            {"id": 0, "dir": "TX", "data": "test"},
        ]
        state.device.raw_log_next_id = 1

        response = self.client.get("/api/raw_log")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(len(data["logs"]), 1)

    def test_clear_raw_log(self):
        """Test clearing raw log"""
        state.device.raw_serial_log = [{"id": 0, "data": "test"}]
        state.device.raw_log_next_id = 1

        response = self.client.post("/api/raw_log/clear")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(state.device.raw_serial_log, [])

    def test_get_logs_combined(self):
        """Test getting combined logs"""
        state.device.tool_log = [{"id": 0, "message": "tool msg"}]
        state.device.tool_log_next_id = 1
        state.device.raw_serial_log = [{"id": 0, "data": "raw data"}]
        state.device.raw_log_next_id = 1

        response = self.client.get("/api/logs")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertIn("tool_logs", data)
        self.assertIn("raw_data", data)

    def test_serial_read_window_default_bounded(self):
        """/api/serial/read must cap output at max_bytes, never dump backlog."""
        # 10 KB backlog across 100 entries.
        state.device.raw_serial_log = [{"id": i, "data": "x" * 100} for i in range(100)]
        state.device.raw_log_next_id = 100

        response = self.client.get("/api/serial/read?tail=4096&max_bytes=4096")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertLessEqual(data["returned_bytes"], 4096)
        self.assertTrue(data["truncated"])  # older data exists
        self.assertEqual(data["next"], 100)

    def test_serial_read_window_paging_reports_pending(self):
        """since-based paging returns a bounded page and reports pending."""
        state.device.raw_serial_log = [{"id": i, "data": "y" * 100} for i in range(10)]
        state.device.raw_log_next_id = 10

        response = self.client.get("/api/serial/read?since=0&max_bytes=250")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertLessEqual(data["returned_bytes"], 250)
        self.assertGreater(data["pending_bytes"], 0)
        self.assertGreater(data["next"], 0)

    def test_serial_read_window_drop(self):
        """drop returns no data and advances the cursor to the end."""
        state.device.raw_serial_log = [{"id": i, "data": "z" * 50} for i in range(5)]
        state.device.raw_log_next_id = 5

        response = self.client.get("/api/serial/read?drop=1")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(data["data"], "")
        self.assertEqual(data["next"], 5)

    def test_serial_read_window_overflow_flag(self):
        """A since older than the oldest retained id flags buffer_overflowed."""
        state.device.raw_serial_log = [{"id": i, "data": "d"} for i in range(100, 110)]
        state.device.raw_log_next_id = 110

        response = self.client.get("/api/serial/read?since=5&max_bytes=1000")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertTrue(data["buffer_overflowed"])

    def test_serial_read_window_grep_filters_before_budget(self):
        """?grep=... keeps only matching entries; non-matches don't count."""
        state.device.raw_serial_log = [
            {"id": 0, "data": "boot: idle\n"},
            {"id": 1, "data": "PANIC: null deref\n"},
            {"id": 2, "data": "boot: ok\n"},
            {"id": 3, "data": "assert: overflow\n"},
        ]
        state.device.raw_log_next_id = 4

        response = self.client.get(
            "/api/serial/read?tail=4096&max_bytes=4096&grep=PANIC%7Cassert"
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertIn("PANIC", data["data"])
        self.assertIn("assert", data["data"])
        self.assertNotIn("boot:", data["data"])

    def test_serial_read_window_grep_invalid_regex(self):
        """Invalid regex returns a structured error, not a 500."""
        state.device.raw_serial_log = [{"id": 0, "data": "hi\n"}]
        state.device.raw_log_next_id = 1

        response = self.client.get("/api/serial/read?tail=4096&grep=%5Bunclosed")
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.data)

        # success flips to false when the pattern is invalid so JSON callers
        # can branch on it; the error text tells the human what went wrong.
        self.assertFalse(data["success"])
        self.assertTrue(data.get("invalid_grep"))
        self.assertIn("invalid grep pattern", data.get("error", ""))
        self.assertEqual(data["data"], "")

    def test_serial_send_no_data(self):
        """Test serial send without data"""
        response = self.client.post(
            "/api/serial/send",
            data=json.dumps({}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("No data", data["error"])

    def test_serial_send_no_port(self):
        """Test serial send without port open"""
        state.device.ser = None

        response = self.client.post(
            "/api/serial/send",
            data=json.dumps({"data": "test"}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not opened", data["error"])

    def test_serial_send_no_worker(self):
        """Test serial send without worker running"""
        state.device.ser = Mock()
        state.device.worker = None

        response = self.client.post(
            "/api/serial/send",
            data=json.dumps({"data": "test"}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("Worker not running", data["error"])

    def test_serial_send_success(self):
        """Test successful serial send"""
        state.device.ser = Mock()
        mock_worker = Mock()
        mock_worker.is_running.return_value = True
        state.device.worker = mock_worker

        response = self.client.post(
            "/api/serial/send",
            data=json.dumps({"data": "test"}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        mock_worker.enqueue.assert_called_once_with("write", "test")

    def test_command_no_command(self):
        """Test command without command"""
        response = self.client.post(
            "/api/command",
            data=json.dumps({}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("Missing command", data["error"])

    def test_command_no_port(self):
        """Test command without port open"""
        state.device.ser = None

        response = self.client.post(
            "/api/command",
            data=json.dumps({"command": "test"}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not opened", data["error"])

    def test_command_success(self):
        """Test successful command"""
        state.device.ser = Mock()
        mock_worker = Mock()
        mock_worker.is_running.return_value = True
        state.device.worker = mock_worker

        response = self.client.post(
            "/api/command",
            data=json.dumps({"command": "test"}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        mock_worker.enqueue.assert_called_once_with("write", "test\n")

    def test_command_adds_newline(self):
        """Test command adds newline if missing"""
        state.device.ser = Mock()
        mock_worker = Mock()
        mock_worker.is_running.return_value = True
        state.device.worker = mock_worker

        self.client.post(
            "/api/command",
            data=json.dumps({"command": "test"}),
            content_type="application/json",
        )

        # Should add newline
        mock_worker.enqueue.assert_called_with("write", "test\n")

    def test_command_no_double_newline(self):
        """Test command doesn't add double newline"""
        state.device.ser = Mock()
        mock_worker = Mock()
        mock_worker.is_running.return_value = True
        state.device.worker = mock_worker

        self.client.post(
            "/api/command",
            data=json.dumps({"command": "test\n"}),
            content_type="application/json",
        )

        # Should not add another newline
        mock_worker.enqueue.assert_called_with("write", "test\n")


class TestSymbolsAPI(TestRoutesBase):
    """Symbols API tests"""

    def setUp(self):
        super().setUp()
        state.symbols = {}
        state.symbols_loaded = False

    @patch("fpbinject.routes.get_fpb_inject")
    def test_get_symbols_empty(self, mock_get_fpb):
        """Test getting symbols when none loaded"""
        mock_fpb = Mock()
        mock_fpb.get_symbols.return_value = {}
        mock_get_fpb.return_value = mock_fpb

        state.device.elf_path = ""

        response = self.client.get("/api/symbols")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(data["symbols"], [])

    def test_get_symbols_with_data(self):
        """Test getting symbols with data (nm-loaded dict format)"""
        state.symbols = {
            "func_a": {"addr": 0x08001000, "sym_type": "function"},
            "func_b": {"addr": 0x08002000, "sym_type": "function"},
        }
        state.symbols_loaded = True

        response = self.client.get("/api/symbols")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(len(data["symbols"]), 2)

    @patch("fpbinject.routes.get_fpb_inject")
    def test_get_symbols_with_query(self, mock_get_fpb):
        """Test getting symbols with search query"""
        state.symbols = {
            "gpio_init": {"addr": 0x08001000, "sym_type": "function"},
            "gpio_read": {"addr": 0x08002000, "sym_type": "function"},
            "uart_init": {"addr": 0x08003000, "sym_type": "function"},
        }
        state.symbols_loaded = True

        response = self.client.get("/api/symbols?q=gpio")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(data["filtered"], 2)

    def test_search_symbols_by_name(self):
        """Test searching symbols by name"""
        state.symbols = {
            "gpio_init": {"addr": 0x08001000, "sym_type": "function"},
            "gpio_read": {"addr": 0x08002000, "sym_type": "function"},
            "main": {"addr": 0x08000000, "sym_type": "function"},
        }
        state.symbols_loaded = True
        with tempfile.NamedTemporaryFile(suffix=".elf", delete=False) as f:
            state.device.elf_path = f.name
        try:
            response = self.client.get("/api/symbols/search?q=gpio")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertEqual(data["filtered"], 2)
        finally:
            os.unlink(state.device.elf_path)

    def test_search_symbols_by_address(self):
        """Test searching symbols by address"""
        state.symbols = {
            "func_a": {"addr": 0x08001000, "sym_type": "function"},
            "func_b": {"addr": 0x08002000, "sym_type": "function"},
        }
        state.symbols_loaded = True
        with tempfile.NamedTemporaryFile(suffix=".elf", delete=False) as f:
            state.device.elf_path = f.name
        try:
            response = self.client.get("/api/symbols/search?q=0x08001")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertEqual(data["filtered"], 1)
        finally:
            os.unlink(state.device.elf_path)

    @patch("fpbinject.routes.get_fpb_inject")
    def test_search_symbols_no_elf(self, mock_get_fpb):
        """Test searching symbols without ELF file"""
        state.symbols_loaded = False
        state.device.elf_path = ""

        response = self.client.get("/api/symbols/search?q=test")
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not found", data["error"].lower())

    def test_reload_symbols_success(self):
        """Test reloading symbols (GDB-only: clears cache, returns count=0)"""
        with tempfile.NamedTemporaryFile(suffix=".elf", delete=False) as f:
            state.device.elf_path = f.name

        try:
            response = self.client.post("/api/symbols/reload")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertEqual(data["count"], 0)
        finally:
            os.unlink(state.device.elf_path)

    def test_reload_symbols_no_elf(self):
        """Test reloading symbols without ELF file"""
        state.device.elf_path = ""

        response = self.client.post("/api/symbols/reload")
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not found", data["error"].lower())

    def test_get_signature_no_func(self):
        """Test getting signature without function name"""
        response = self.client.get("/api/symbols/signature")
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not specified", data["error"].lower())

    @patch("fpbinject.core.gdb_manager.is_gdb_available")
    def test_get_signature_found(self, mock_gdb_avail):
        """Test getting signature via GDB"""
        mock_gdb_avail.return_value = True
        mock_session = MagicMock()
        mock_session.get_function_signature.return_value = "void test_func(int, int)"
        state.gdb_session = mock_session
        try:
            response = self.client.get("/api/symbols/signature?func=test_func")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertIn("signature", data)
            self.assertEqual(data["source"], "gdb")
        finally:
            state.gdb_session = None

    @patch("fpbinject.core.gdb_manager.is_gdb_available")
    def test_get_signature_not_found(self, mock_gdb_avail):
        """Test getting signature when not found"""
        mock_gdb_avail.return_value = True
        mock_session = MagicMock()
        mock_session.get_function_signature.return_value = None
        state.gdb_session = mock_session
        try:
            response = self.client.get("/api/symbols/signature?func=nonexistent_func")
            data = json.loads(response.data)

            self.assertFalse(data["success"])
            self.assertIn("not found", data["error"].lower())
        finally:
            state.gdb_session = None

    def test_disasm_no_func(self):
        """Test disassembly without function name"""
        response = self.client.get("/api/symbols/disasm")
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not specified", data["error"].lower())

    def test_disasm_no_elf(self):
        """Test disassembly without ELF file"""
        state.device.elf_path = ""

        response = self.client.get("/api/symbols/disasm?func=test")
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not found", data["error"].lower())

    @patch("fpbinject.routes.get_fpb_inject")
    def test_disasm_success(self, mock_get_fpb):
        """Test successful disassembly"""
        mock_fpb = Mock()
        mock_fpb.disassemble_function.return_value = (True, "push {r4, lr}")
        mock_get_fpb.return_value = mock_fpb

        with tempfile.NamedTemporaryFile(suffix=".elf", delete=False) as f:
            state.device.elf_path = f.name

        try:
            response = self.client.get("/api/symbols/disasm?func=test")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertIn("disasm", data)
        finally:
            os.unlink(state.device.elf_path)

    @patch("fpbinject.routes.get_fpb_inject")
    def test_disasm_failure(self, mock_get_fpb):
        """Test disassembly failure"""
        mock_fpb = Mock()
        mock_fpb.disassemble_function.return_value = (False, "Function not found")
        mock_get_fpb.return_value = mock_fpb

        with tempfile.NamedTemporaryFile(suffix=".elf", delete=False) as f:
            state.device.elf_path = f.name

        try:
            response = self.client.get("/api/symbols/disasm?func=test")
            data = json.loads(response.data)

            self.assertFalse(data["success"])
        finally:
            os.unlink(state.device.elf_path)

    def test_decompile_no_func(self):
        """Test decompilation without function name"""
        response = self.client.get("/api/symbols/decompile")
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not specified", data["error"].lower())

    def test_decompile_no_elf(self):
        """Test decompilation without ELF file"""
        state.device.elf_path = ""

        response = self.client.get("/api/symbols/decompile?func=test")
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not found", data["error"].lower())

    @patch("fpbinject.routes.get_fpb_inject")
    def test_decompile_success(self, mock_get_fpb):
        """Test successful decompilation"""
        mock_fpb = Mock()
        mock_fpb.decompile_function.return_value = (True, "int test() { return 0; }")
        mock_get_fpb.return_value = mock_fpb

        with tempfile.NamedTemporaryFile(suffix=".elf", delete=False) as f:
            state.device.elf_path = f.name

        try:
            response = self.client.get("/api/symbols/decompile?func=test")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertIn("decompiled", data)
        finally:
            os.unlink(state.device.elf_path)


class TestPatchAPI(TestRoutesBase):
    """Patch API tests"""

    def test_get_patch_source_empty(self):
        """Test getting patch source when empty"""
        state.device.patch_source_content = ""
        state.device.patch_source_path = ""

        response = self.client.get("/api/patch/source")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertIn("content", data)

    def test_get_patch_source_with_content(self):
        """Test getting patch source with content"""
        state.device.patch_source_content = "/* FPB_INJECT */\nvoid test_func(void) {}"
        state.device.patch_source_path = ""

        response = self.client.get("/api/patch/source")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(data["content"], "/* FPB_INJECT */\nvoid test_func(void) {}")

    def test_get_patch_source_from_file(self):
        """Test getting patch source from file"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".c", delete=False) as f:
            f.write("/* FPB_INJECT */\nvoid from_file_func(void) {}")
            temp_path = f.name

        try:
            state.device.patch_source_path = temp_path

            response = self.client.get("/api/patch/source")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertIn("from_file_func", data["content"])
        finally:
            os.unlink(temp_path)

    def test_set_patch_source(self):
        """Test setting patch source"""
        response = self.client.post(
            "/api/patch/source",
            data=json.dumps({"content": "/* FPB_INJECT */\nvoid new_func(void) {}"}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(
            state.device.patch_source_content,
            "/* FPB_INJECT */\nvoid new_func(void) {}",
        )

    def test_set_patch_source_no_content(self):
        """Test setting patch source without content"""
        response = self.client.post(
            "/api/patch/source",
            data=json.dumps({}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not provided", data["error"].lower())

    def test_set_patch_source_save_to_file(self):
        """Test setting patch source and saving to file"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".c", delete=False) as f:
            temp_path = f.name

        try:
            state.device.patch_source_path = temp_path

            response = self.client.post(
                "/api/patch/source",
                data=json.dumps(
                    {
                        "content": "/* FPB_INJECT */\nvoid saved_func(void) {}",
                        "save_to_file": True,
                    }
                ),
                content_type="application/json",
            )
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            with open(temp_path) as f:
                self.assertIn("saved_func", f.read())
        finally:
            os.unlink(temp_path)

    def test_get_patch_template(self):
        """Test getting patch template"""
        response = self.client.get("/api/patch/template")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertIn("content", data)

    def test_auto_generate_patch_no_path(self):
        """Test auto generate patch without file path"""
        response = self.client.post(
            "/api/patch/auto_generate",
            data=json.dumps({}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not provided", data["error"].lower())

    def test_auto_generate_patch_file_not_found(self):
        """Test auto generate patch with non-existent file"""
        response = self.client.post(
            "/api/patch/auto_generate",
            data=json.dumps({"file_path": "/nonexistent/file.c"}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not found", data["error"].lower())

    @patch("fpbinject.core.patch_generator.PatchGenerator")
    def test_auto_generate_patch_no_markers(self, mock_gen_class):
        """Test auto generate patch with no markers"""
        mock_gen = Mock()
        mock_gen.generate_patch.return_value = ("", [])
        mock_gen_class.return_value = mock_gen

        with tempfile.NamedTemporaryFile(mode="w", suffix=".c", delete=False) as f:
            f.write("void test(void) {}")
            temp_path = f.name

        try:
            response = self.client.post(
                "/api/patch/auto_generate",
                data=json.dumps({"file_path": temp_path}),
                content_type="application/json",
            )
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertEqual(data["marked_functions"], [])
        finally:
            os.unlink(temp_path)

    @patch("fpbinject.core.patch_generator.PatchGenerator")
    def test_auto_generate_patch_success(self, mock_gen_class):
        """Test successful auto generate patch"""
        mock_gen = Mock()
        mock_gen.generate_patch.return_value = (
            "/* FPB_INJECT */\nvoid test_func(void) {}",
            ["test"],
        )
        mock_gen_class.return_value = mock_gen

        with tempfile.NamedTemporaryFile(mode="w", suffix=".c", delete=False) as f:
            f.write("/* FPB_INJECT */ void test(void) {}")
            temp_path = f.name

        try:
            response = self.client.post(
                "/api/patch/auto_generate",
                data=json.dumps({"file_path": temp_path}),
                content_type="application/json",
            )
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertEqual(data["marked_functions"], ["test"])
            self.assertIn("inject_test", data["injected_functions"])
        finally:
            os.unlink(temp_path)

    def test_detect_markers_no_path(self):
        """Test detect markers without file path"""
        response = self.client.post(
            "/api/patch/detect_markers",
            data=json.dumps({}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])

    def test_detect_markers_file_not_found(self):
        """Test detect markers with non-existent file"""
        response = self.client.post(
            "/api/patch/detect_markers",
            data=json.dumps({"file_path": "/nonexistent/file.c"}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])

    @patch("fpbinject.core.patch_generator.PatchGenerator")
    def test_detect_markers_success(self, mock_gen_class):
        """Test successful detect markers"""
        mock_gen = Mock()
        mock_gen.find_marked_functions.return_value = ["func1", "func2"]
        mock_gen_class.return_value = mock_gen

        with tempfile.NamedTemporaryFile(mode="w", suffix=".c", delete=False) as f:
            f.write("/* FPB_INJECT */ void func1(void) {}")
            temp_path = f.name

        try:
            response = self.client.post(
                "/api/patch/detect_markers",
                data=json.dumps({"file_path": temp_path}),
                content_type="application/json",
            )
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertEqual(data["count"], 2)
        finally:
            os.unlink(temp_path)

    def test_patch_preview_no_content(self):
        """Test patch preview without content"""
        response = self.client.post(
            "/api/patch/preview",
            data=json.dumps({}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not provided", data["error"].lower())

    def test_patch_preview_no_elf(self):
        """Test patch preview without ELF file"""
        state.device.elf_path = ""

        response = self.client.post(
            "/api/patch/preview",
            data=json.dumps(
                {"source_content": "/* FPB_INJECT */\nvoid test_func(void) {}"}
            ),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not found", data["error"].lower())


class TestWatchAPI(TestRoutesBase):
    """Watch API tests"""

    def test_watch_status(self):
        """Test getting watch status"""
        state.device.watch_dirs = ["/tmp/test"]
        state.device.auto_compile = True

        response = self.client.get("/api/watch/status")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertIn("watching", data)
        self.assertIn("watch_dirs", data)
        self.assertTrue(data["auto_compile"])

    @patch("fpbinject.services.file_watcher_manager.start_file_watcher")
    def test_watch_start_success(self, mock_start):
        """Test starting file watcher"""
        mock_start.return_value = True

        response = self.client.post(
            "/api/watch/start",
            data=json.dumps({"dirs": ["/tmp/test"]}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        mock_start.assert_called_once()

    @patch("fpbinject.services.file_watcher_manager.start_file_watcher")
    def test_watch_start_no_dirs(self, mock_start):
        """Test starting file watcher without directories"""
        state.device.watch_dirs = []

        response = self.client.post(
            "/api/watch/start",
            data=json.dumps({}),
            content_type="application/json",
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("No directories", data["error"])

    @patch("fpbinject.services.file_watcher_manager.stop_file_watcher")
    def test_watch_stop(self, mock_stop):
        """Test stopping file watcher"""
        response = self.client.post("/api/watch/stop")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        mock_stop.assert_called_once()

    def test_watch_clear(self):
        """Test clearing pending changes"""
        state.add_pending_change("/tmp/test.c", "modified")

        response = self.client.post("/api/watch/clear")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(len(state.get_pending_changes()), 0)

    def test_auto_inject_status(self):
        """Test getting auto inject status"""
        state.device.auto_inject_status = "compiling"
        state.device.auto_inject_message = "Compiling..."
        state.device.auto_inject_progress = 50

        response = self.client.get("/api/watch/auto_inject_status")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(data["status"], "compiling")
        self.assertEqual(data["progress"], 50)

    def test_auto_inject_reset(self):
        """Test resetting auto inject status"""
        state.device.auto_inject_status = "success"
        state.device.auto_inject_progress = 100

        response = self.client.post("/api/watch/auto_inject_reset")
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        self.assertEqual(state.device.auto_inject_status, "idle")
        self.assertEqual(state.device.auto_inject_progress, 0)

    def test_autoinject_trigger_no_file_path(self):
        """Test autoinject trigger without file path"""
        response = self.client.post("/api/autoinject/trigger", json={})
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("required", data["error"])

    def test_autoinject_trigger_file_not_found(self):
        """Test autoinject trigger with nonexistent file"""
        response = self.client.post(
            "/api/autoinject/trigger", json={"file_path": "/nonexistent/file.c"}
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not found", data["error"])

    @patch("fpbinject.services.file_watcher_manager._trigger_auto_inject")
    def test_autoinject_trigger_success(self, mock_trigger):
        """Test autoinject trigger success"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".c", delete=False) as f:
            f.write("/* FPB_INJECT */ void test() {}")
            file_path = f.name

        try:
            response = self.client.post(
                "/api/autoinject/trigger", json={"file_path": file_path}
            )
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            mock_trigger.assert_called_once_with(file_path)
        finally:
            os.unlink(file_path)


class TestPatchRoutesExtended(TestRoutesBase):
    """Extended patch routes tests"""

    def test_get_patch_source_from_file(self):
        """Test getting patch source from file"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".c", delete=False) as f:
            f.write("// patch content from file")
            state.device.patch_source_path = f.name

        try:
            response = self.client.get("/api/patch/source")
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertIn("patch content from file", data["content"])
        finally:
            os.unlink(state.device.patch_source_path)
            state.device.patch_source_path = ""

    def test_set_patch_source_save_to_file(self):
        """Test saving patch source to file"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".c", delete=False) as f:
            state.device.patch_source_path = f.name

        try:
            response = self.client.post(
                "/api/patch/source",
                json={"content": "// new content", "save_to_file": True},
            )
            data = json.loads(response.data)

            self.assertTrue(data["success"])

            with open(state.device.patch_source_path, "r") as f:
                saved = f.read()
            self.assertEqual(saved, "// new content")
        finally:
            os.unlink(state.device.patch_source_path)
            state.device.patch_source_path = ""

    @patch("fpbinject.core.patch_generator.PatchGenerator")
    def test_auto_generate_patch_success(self, mock_gen_class):
        """Test auto generating patch successfully"""
        mock_gen = Mock()
        mock_gen.generate_patch.return_value = (
            "/* FPB_INJECT */\nvoid test_func() {}",
            ["test"],
        )
        mock_gen_class.return_value = mock_gen

        with tempfile.NamedTemporaryFile(mode="w", suffix=".c", delete=False) as f:
            f.write("/* FPB_INJECT */ void test() {}")
            file_path = f.name

        try:
            response = self.client.post(
                "/api/patch/auto_generate", json={"file_path": file_path}
            )
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertEqual(data["marked_functions"], ["test"])
            self.assertEqual(data["injected_functions"], ["inject_test"])
        finally:
            os.unlink(file_path)

    @patch("fpbinject.core.patch_generator.PatchGenerator")
    def test_auto_generate_patch_no_markers(self, mock_gen_class):
        """Test auto generating patch with no markers"""
        mock_gen = Mock()
        mock_gen.generate_patch.return_value = ("", [])
        mock_gen_class.return_value = mock_gen

        with tempfile.NamedTemporaryFile(mode="w", suffix=".c", delete=False) as f:
            f.write("void test() {}")
            file_path = f.name

        try:
            response = self.client.post(
                "/api/patch/auto_generate", json={"file_path": file_path}
            )
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertEqual(data["marked_functions"], [])
        finally:
            os.unlink(file_path)

    @patch("fpbinject.core.patch_generator.PatchGenerator")
    def test_detect_markers_success(self, mock_gen_class):
        """Test detecting markers successfully"""
        mock_gen = Mock()
        mock_gen.find_marked_functions.return_value = ["func1", "func2"]
        mock_gen_class.return_value = mock_gen

        with tempfile.NamedTemporaryFile(mode="w", suffix=".c", delete=False) as f:
            f.write(
                "/* FPB_INJECT */ void func1() {}\n/* FPB_INJECT */ void func2() {}"
            )
            file_path = f.name

        try:
            response = self.client.post(
                "/api/patch/detect_markers", json={"file_path": file_path}
            )
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertEqual(data["count"], 2)
        finally:
            os.unlink(file_path)

    def test_detect_markers_no_file(self):
        """Test detecting markers without file path"""
        response = self.client.post("/api/patch/detect_markers", json={})
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not provided", data["error"])

    def test_detect_markers_file_not_found(self):
        """Test detecting markers with nonexistent file"""
        response = self.client.post(
            "/api/patch/detect_markers", json={"file_path": "/nonexistent/file.c"}
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not found", data["error"])

    @patch("fpbinject.routes.get_fpb_inject")
    def test_patch_preview_success(self, mock_get_fpb):
        """Test patch preview success"""
        mock_fpb = Mock()
        mock_fpb.compile_inject.return_value = (
            b"\x00\x01\x02\x03",
            {"inject_test": 0x20000000},
            "",
        )
        mock_get_fpb.return_value = mock_fpb

        with tempfile.NamedTemporaryFile(suffix=".elf", delete=False) as f:
            state.device.elf_path = f.name

        try:
            response = self.client.post(
                "/api/patch/preview",
                json={"source_content": "/* FPB_INJECT */\nvoid test_func() {}"},
            )
            data = json.loads(response.data)

            self.assertTrue(data["success"])
            self.assertEqual(data["size"], 4)
            self.assertIn("preview", data)
        finally:
            os.unlink(state.device.elf_path)

    def test_patch_preview_no_source(self):
        """Test patch preview without source"""
        response = self.client.post("/api/patch/preview", json={})
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("not provided", data["error"])

    def test_patch_preview_no_elf(self):
        """Test patch preview without ELF"""
        state.device.elf_path = ""

        response = self.client.post(
            "/api/patch/preview", json={"source_content": "void test() {}"}
        )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertIn("ELF", data["error"])


class TestVSerialStartRoute(TestRoutesBase):
    """/api/vserial/start passes an explicit --symlink through to the service."""

    def _mark_connected(self):
        ser = Mock()
        ser.isOpen.return_value = True
        state.device.ser = ser

    def test_requires_connection(self):
        """No open serial port -> error, service not started."""
        state.device.ser = None
        response = self.client.post("/api/vserial/start", json={})
        data = json.loads(response.data)
        self.assertFalse(data["success"])
        self.assertIn("Connect to a serial port first", data["error"])

    @patch("fpbinject.services.virtual_serial.VirtualSerialService")
    def test_explicit_symlink_forwarded(self, mock_vs_cls):
        """A payload symlink reaches VirtualSerialService.start and is saved."""
        self._mark_connected()
        vs = mock_vs_cls.return_value
        vs.start.return_value = (True, None)
        vs.status.return_value = {
            "enabled": True,
            "slave": "/dev/pts/2",
            "symlink": "/tmp/fpb-custom01",
        }

        with patch.object(state, "save_config"):
            response = self.client.post(
                "/api/vserial/start", json={"symlink": "/tmp/fpb-custom01"}
            )
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        # The override must be forwarded verbatim (this was the bug: the route
        # ignored the payload and always used device.vserial_symlink).
        vs.start.assert_called_once_with(symlink="/tmp/fpb-custom01")
        self.assertEqual(data["symlink"], "/tmp/fpb-custom01")
        # And it should be persisted so restore/auto-connect reuses it.
        self.assertEqual(state.device.vserial_symlink, "/tmp/fpb-custom01")

    @patch("fpbinject.services.virtual_serial.VirtualSerialService")
    def test_no_symlink_falls_back_to_config(self, mock_vs_cls):
        """Without a payload symlink, the persisted config value is used."""
        self._mark_connected()
        state.device.vserial_symlink = "auto"
        vs = mock_vs_cls.return_value
        vs.start.return_value = (True, None)
        vs.status.return_value = {"enabled": True, "slave": "/dev/pts/2"}

        with patch.object(state, "save_config"):
            response = self.client.post("/api/vserial/start", json={})
        data = json.loads(response.data)

        self.assertTrue(data["success"])
        vs.start.assert_called_once_with(symlink="auto")
        # Config untouched when no override supplied.
        self.assertEqual(state.device.vserial_symlink, "auto")

    @patch("fpbinject.services.virtual_serial.VirtualSerialService")
    def test_start_failure_reported(self, mock_vs_cls):
        """When the service fails to start, the route returns the error and
        does not flip vserial_enable on."""
        self._mark_connected()
        state.device.vserial_enable = False
        vs = mock_vs_cls.return_value
        vs.start.return_value = (False, "openpty failed")

        with patch.object(state, "save_config") as mock_save:
            response = self.client.post(
                "/api/vserial/start", json={"symlink": "/tmp/x"}
            )
        data = json.loads(response.data)

        self.assertFalse(data["success"])
        self.assertEqual(data["error"], "openpty failed")
        self.assertFalse(state.device.vserial_enable)
        mock_save.assert_not_called()


class TestVSerialStatusStopRoutes(TestRoutesBase):
    """/api/vserial/status and /api/vserial/stop."""

    def test_status_when_never_started(self):
        """No service yet -> disabled status."""
        state.device.vserial = None
        response = self.client.get("/api/vserial/status")
        data = json.loads(response.data)
        self.assertTrue(data["success"])
        self.assertFalse(data["enabled"])
        self.assertIsNone(data["slave"])

    def test_status_reports_service_state(self):
        """An existing service's status is surfaced."""
        vs = Mock()
        vs.status.return_value = {
            "enabled": True,
            "slave": "/dev/pts/3",
            "symlink": "/tmp/fpb-ttyACM1",
        }
        state.device.vserial = vs
        response = self.client.get("/api/vserial/status")
        data = json.loads(response.data)
        self.assertTrue(data["success"])
        self.assertTrue(data["enabled"])
        self.assertEqual(data["symlink"], "/tmp/fpb-ttyACM1")

    def test_stop_disables_and_saves(self):
        """Stop tears down the service, clears the flag, persists config."""
        vs = Mock()
        state.device.vserial = vs
        state.device.vserial_enable = True
        with patch.object(state, "save_config") as mock_save:
            response = self.client.post("/api/vserial/stop", json={})
        data = json.loads(response.data)
        self.assertTrue(data["success"])
        vs.stop.assert_called_once()
        self.assertFalse(state.device.vserial_enable)
        mock_save.assert_called_once()

    def test_stop_when_not_running_is_safe(self):
        """Stopping with no service present does not error."""
        state.device.vserial = None
        with patch.object(state, "save_config"):
            response = self.client.post("/api/vserial/stop", json={})
        data = json.loads(response.data)
        self.assertTrue(data["success"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
