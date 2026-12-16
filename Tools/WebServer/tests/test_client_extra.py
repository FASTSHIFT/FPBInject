#!/usr/bin/env python3
"""Additional tests for the SDK facade (client.py): delegation and error paths."""

import os
import sys
import tempfile
import types
import unittest
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject import (  # noqa: E402
    Client,
    DiscoveredServer,
    FPBError,
    ServerUnavailable,
)

PORT = "/dev/ttyUSB0"


def make_direct_client(toolchain_path=None):
    """Build a direct-mode Client with serial open and PortLock stubbed out."""
    fake_lock = MagicMock()
    fake_lock.acquire.return_value = True
    with patch("fpbinject.utils.port_lock.PortLock", return_value=fake_lock):
        with patch("fpbinject.cli.fpb_cli.DeviceState") as state_cls:
            state = MagicMock()
            state.connected = True
            state.upload_chunk_size = 96
            state.download_chunk_size = 768
            state.transfer_max_retries = 4
            state_cls.return_value = state
            with patch("fpbinject.fpb_inject.FPBInject") as fpb_cls:
                fpb = MagicMock()

                @contextmanager
                def _fl_session():
                    try:
                        yield fpb
                    finally:
                        fpb.exit_fl_mode()

                fpb.fl_session.side_effect = _fl_session
                fpb_cls.return_value = fpb
                client = Client.direct(PORT, toolchain_path=toolchain_path)
    return client, fpb, state, fake_lock


def make_proxy_client():
    client = Client("http://127.0.0.1:5500")
    client._proxy = MagicMock()
    return client


class TestDiscoveryHelpers(unittest.TestCase):
    def test_discovered_server_repr_contains_handle_and_url(self):
        srv = DiscoveredServer("n", "h", 5500, "http://h:5500", "1", "none", "h:5500")
        text = repr(srv)
        self.assertIn("h:5500", text)
        self.assertIn("http://h:5500", text)

    def test_discover_with_unknown_handle_names_the_handle(self):
        srv = DiscoveredServer("n", "h", 5500, "http://h:5500", "1", "none", "h:5500")
        with patch.object(Client, "list_servers", return_value=[srv]):
            with self.assertRaises(ServerUnavailable) as ctx:
                Client.discover(handle="other:1")
        self.assertIn("other:1", str(ctx.exception))

    def test_list_servers_maps_fields_and_defaults(self):
        found = [
            types.SimpleNamespace(
                name="lab",
                host="192.0.2.7",
                port=5600,
                url="http://192.0.2.7:5600",
                version="2.1",
                auth="token",
                handle="192.0.2.7:5600",
            ),
            types.SimpleNamespace(url="http://bare"),
        ]
        with patch("fpbinject.cli.discover.discover_sync", return_value=found) as ds:
            servers = Client.list_servers(timeout=0.5)
        ds.assert_called_once_with(timeout=0.5)
        self.assertEqual(len(servers), 2)
        first, second = servers
        self.assertEqual(
            (first.name, first.host, first.port, first.url, first.version, first.auth),
            ("lab", "192.0.2.7", 5600, "http://192.0.2.7:5600", "2.1", "token"),
        )
        self.assertEqual(first.handle, "192.0.2.7:5600")
        self.assertEqual(
            (second.name, second.host, second.port, second.handle), ("", "", 0, "")
        )
        self.assertEqual(second.url, "http://bare")

    def test_list_servers_without_discovery_module_returns_empty(self):
        with patch.dict(sys.modules, {"fpbinject.cli.discover": None}):
            self.assertEqual(Client.list_servers(), [])


class TestClose(unittest.TestCase):
    def test_close_swallows_cleanup_errors_and_clears_lock(self):
        client = Client.offline()
        client._device_state = MagicMock()
        client._device_state.disconnect.side_effect = OSError("already closed")
        lock = MagicMock()
        lock.release.side_effect = OSError("not owner")
        client._port_lock = lock
        client.close()
        client._device_state.disconnect.assert_called_once_with()
        lock.release.assert_called_once_with()
        self.assertIsNone(client._port_lock)


class TestDirectToolchain(unittest.TestCase):
    def test_toolchain_path_is_applied_to_state_and_fpb(self):
        client, fpb, state, _ = make_direct_client(toolchain_path="/opt/tc/bin")
        self.assertEqual(state.toolchain_path, "/opt/tc/bin")
        fpb.set_toolchain_path.assert_called_once_with("/opt/tc/bin")
        self.assertTrue(client.connected)

    def test_no_toolchain_path_skips_setter(self):
        _, fpb, _, _ = make_direct_client()
        fpb.set_toolchain_path.assert_not_called()

    def test_file_transfer_uses_device_state_tuning(self):
        client, fpb, _, _ = make_direct_client()
        with patch("fpbinject.core.file_transfer.FileTransfer") as ft_cls:
            result = client._ft()
        self.assertIs(result, ft_cls.return_value)
        ft_cls.assert_called_once_with(
            fpb, upload_chunk_size=96, download_chunk_size=768, max_retries=4
        )


class TestProxyDelegation(unittest.TestCase):
    def test_test_serial(self):
        client = make_proxy_client()
        client._proxy.test_serial.return_value = {"success": True}
        self.assertEqual(client.test_serial(8, 64, 1.5), {"success": True})
        client._proxy.test_serial.assert_called_once_with(8, 64, 1.5)

    def test_inject_forwards_all_options(self):
        client = make_proxy_client()
        client._proxy.inject.return_value = {"success": True}
        out = client.inject(
            "target",
            "/tmp/patch.c",
            elf="/tmp/a.elf",
            compile_commands="/tmp/cc.json",
            patch_mode="debugmon",
            comp=2,
        )
        self.assertEqual(out, {"success": True})
        client._proxy.inject.assert_called_once_with(
            target_func="target",
            source_file="/tmp/patch.c",
            elf_path="/tmp/a.elf",
            compile_commands="/tmp/cc.json",
            patch_mode="debugmon",
            comp=2,
        )

    def test_mem_write_serial_send_serial_read(self):
        client = make_proxy_client()
        client.mem_write(0x20000000, "aabb")
        client._proxy.mem_write.assert_called_once_with(0x20000000, "aabb")
        client.serial_send("ping")
        client._proxy.serial_send.assert_called_once_with("ping")
        client.serial_read(since=12)
        client._proxy.serial_read.assert_called_once_with(12)

    def test_connect_and_disconnect_forward_to_server(self):
        client = make_proxy_client()
        client._proxy.connect.return_value = {"success": True}
        client._proxy.disconnect.return_value = {"success": True}
        self.assertTrue(client.connect(PORT, 9600)["success"])
        client._proxy.connect.assert_called_once_with(PORT, 9600)
        self.assertTrue(client.disconnect()["success"])
        client._proxy.disconnect.assert_called_once_with()


class TestDirectErrorPaths(unittest.TestCase):
    def test_inject_applies_compile_commands(self):
        client, fpb, state, _ = make_direct_client()
        fpb.inject.return_value = (True, "ok")
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "patch.c")
            with open(src, "w") as f:
                f.write("void f(void){}")
            out = client.inject("f", src, compile_commands="/tmp/cc.json")
        self.assertTrue(out["success"])
        self.assertEqual(state.compile_commands_path, "/tmp/cc.json")
        kwargs = fpb.inject.call_args[1]
        self.assertEqual(kwargs["target_func"], "f")
        self.assertEqual(kwargs["source_ext"], ".c")
        self.assertEqual(kwargs["source_content"], "void f(void){}")

    def test_mem_write_failure_raises_with_reason(self):
        client, fpb, _, _ = make_direct_client()
        fpb.write_memory.return_value = (False, "bus fault")
        with self.assertRaises(FPBError) as ctx:
            client.mem_write(0x20000000, "aa")
        self.assertEqual(str(ctx.exception), "Memory write failed: bus fault")
        fpb.write_memory.assert_called_once_with(0x20000000, b"\xaa")

    def test_mem_read_failure_raises_with_reason(self):
        client, fpb, _, _ = make_direct_client()
        fpb.read_memory.return_value = (None, "timeout")
        with self.assertRaises(FPBError) as ctx:
            client.mem_read(0x20000000, 4)
        self.assertEqual(str(ctx.exception), "Memory read failed: timeout")
        fpb.exit_fl_mode.assert_called_once_with()

    def test_file_operation_failures_carry_device_message(self):
        client, _, _, _ = make_direct_client()
        ft = MagicMock()
        ft.fremove.return_value = (False, "no such file")
        ft.fmkdir.return_value = (False, "exists")
        ft.frename.return_value = (False, "busy")
        ft.upload.return_value = (False, "crc mismatch")
        with patch.object(client, "_ft", return_value=ft):
            with self.assertRaises(FPBError) as ctx:
                client.file_remove("/a")
            self.assertEqual(str(ctx.exception), "Failed to remove: no such file")
            with self.assertRaises(FPBError) as ctx:
                client.file_mkdir("/d")
            self.assertEqual(str(ctx.exception), "Failed to mkdir: exists")
            with self.assertRaises(FPBError) as ctx:
                client.file_rename("/a", "/b")
            self.assertEqual(str(ctx.exception), "Failed to rename: busy")
            with tempfile.TemporaryDirectory() as d:
                src = os.path.join(d, "u.bin")
                with open(src, "wb") as f:
                    f.write(b"abc")
                with self.assertRaises(FPBError) as ctx:
                    client.file_upload(src, "/r.bin")
            self.assertEqual(str(ctx.exception), "Upload failed: crc mismatch")
        ft.upload.assert_called_once()
        self.assertEqual(ft.upload.call_args[0][0], b"abc")
        self.assertEqual(ft.upload.call_args[0][1], "/r.bin")


class TestDirectSerialRead(unittest.TestCase):
    class Serial:
        """Reports no data for ``idle`` polls, then serves one chunk."""

        def __init__(self, chunk, idle):
            self.chunk = chunk
            self.idle = idle
            self.polls = 0

        @property
        def in_waiting(self):
            self.polls += 1
            if self.idle > 0:
                self.idle -= 1
                return 0
            return len(self.chunk)

        def read(self, n):
            data, self.chunk = self.chunk, b""
            return data

    def test_waits_for_data_then_returns_after_drain(self):
        client, _, state, _ = make_direct_client()
        ser = self.Serial(b"hello", idle=2)
        state.ser = ser
        with patch("time.sleep") as sleep:
            out = client.serial_read(timeout=2.0)
        self.assertEqual(
            out, {"success": True, "raw_data": "hello", "new_data": "hello"}
        )
        # two idle sleeps (0.1s) plus the post-read pause (0.05s)
        delays = [c.args[0] for c in sleep.call_args_list]
        self.assertEqual(delays, [0.1, 0.1, 0.05])
        # data poll + read poll + drained poll after the idle ones
        self.assertEqual(ser.polls, 2 + 3)

    def test_silent_port_returns_empty_data_after_timeout(self):
        client, _, state, _ = make_direct_client()
        state.ser = self.Serial(b"", idle=10**6)
        with patch("time.sleep"):
            out = client.serial_read(timeout=0.02)
        self.assertEqual(out["raw_data"], "")
        self.assertTrue(out["success"])


if __name__ == "__main__":
    unittest.main()
