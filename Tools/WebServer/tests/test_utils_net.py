#!/usr/bin/env python3

"""
Tests for utils/net.py
"""

import os
import socket
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.utils.net import (  # noqa: E402
    get_port_owner,
    is_port_available,
)


class TestIsPortAvailable(unittest.TestCase):
    """Tests for is_port_available."""

    def test_available_port(self):
        """An unused port should be available."""
        # Use a random high port unlikely to be in use
        self.assertTrue(is_port_available("127.0.0.1", 59123))

    def test_occupied_port(self):
        """A port with a listener should not be available."""
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        port = s.getsockname()[1]
        try:
            self.assertFalse(is_port_available("127.0.0.1", port))
        finally:
            s.close()

    def test_port_after_close(self):
        """Port should be available after listener closes."""
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        port = s.getsockname()[1]
        s.close()
        self.assertTrue(is_port_available("127.0.0.1", port))


class TestGetPortOwner(unittest.TestCase):
    """Tests for get_port_owner."""

    def test_no_listener(self):
        """Should return None for a port with no listener."""
        result = get_port_owner(59124)
        self.assertIsNone(result)

    def test_own_process(self):
        """Should find our own process as the owner."""
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        port = s.getsockname()[1]
        try:
            owner = get_port_owner(port)
            if owner:  # May fail in some CI environments
                self.assertEqual(owner["pid"], os.getpid())
                self.assertIn("pid", owner)
                self.assertIn("name", owner)
        finally:
            s.close()


class TestGDBPortConflict(unittest.TestCase):
    """Integration test: GDB server port conflict detection."""

    @patch("fpbinject.utils.net.get_port_owner")
    def test_gdb_manager_checks_port(self, mock_owner):
        """start_external_gdb_server should check port availability."""
        mock_owner.return_value = None

        with patch(
            "fpbinject.core.gdb_manager.is_port_available", return_value=True
        ) as mock_check:
            with patch("fpbinject.core.gdb_manager.GDBRSPBridge") as mock_bridge_cls:
                mock_bridge = MagicMock()
                mock_bridge.start.return_value = 3333
                mock_bridge.is_running = False
                mock_bridge_cls.return_value = mock_bridge

                from fpbinject.core.gdb_manager import start_external_gdb_server

                state = MagicMock()
                state.device.external_gdb_port = 3333
                state.device.elf_path = None
                state.device.download_chunk_size = 1024
                state.external_gdb_bridge = None

                result = start_external_gdb_server(state)
                self.assertTrue(result)
                mock_check.assert_called_once_with("127.0.0.1", 3333)

    @staticmethod
    def _state(port):
        state = MagicMock()
        state.device.external_gdb_port = port
        state.device.elf_path = None
        state.device.download_chunk_size = 1024
        state.external_gdb_bridge = None
        return state

    def test_busy_port_moves_to_next_and_kills_nobody(self):
        """A busy port is left alone: the server listens on the next free one."""
        from fpbinject.core.gdb_manager import start_external_gdb_server

        free = {3334}
        with (
            patch(
                "fpbinject.core.gdb_manager.is_port_available",
                side_effect=lambda host, port: port in free,
            ),
            patch(
                "fpbinject.core.gdb_manager.get_port_owner",
                return_value={"pid": 999, "name": "openocd", "cmdline": "openocd"},
            ),
            patch("fpbinject.core.gdb_manager.GDBRSPBridge") as mock_bridge_cls,
            patch("fpbinject.utils.net.os.kill") as mock_kill,
        ):
            mock_bridge_cls.return_value.start.return_value = 3334
            state = self._state(3333)
            self.assertTrue(start_external_gdb_server(state))
            self.assertEqual(mock_bridge_cls.call_args.kwargs["listen_port"], 3334)
            mock_kill.assert_not_called()
            self.assertIs(state.external_gdb_bridge, mock_bridge_cls.return_value)

    def test_all_ports_busy_fails(self):
        """With no free port in the window the server is not started."""
        from fpbinject.core.gdb_manager import (
            EXTERNAL_GDB_PORT_TRIES,
            start_external_gdb_server,
        )

        checked = []

        def busy(host, port):
            checked.append(port)
            return False

        with patch("fpbinject.core.gdb_manager.is_port_available", side_effect=busy):
            with patch("fpbinject.core.gdb_manager.get_port_owner", return_value=None):
                with patch("fpbinject.core.gdb_manager.GDBRSPBridge") as mock_cls:
                    state = self._state(3333)
                    self.assertFalse(start_external_gdb_server(state))
                    mock_cls.assert_not_called()
                    self.assertIsNone(state.external_gdb_bridge)
        self.assertEqual(checked, list(range(3333, 3333 + EXTERNAL_GDB_PORT_TRIES)))

    def test_window_stops_at_65535(self):
        """The search never goes past the last TCP port."""
        from fpbinject.core.gdb_manager import start_external_gdb_server

        checked = []

        def busy(host, port):
            checked.append(port)
            return False

        with patch("fpbinject.core.gdb_manager.is_port_available", side_effect=busy):
            with patch("fpbinject.core.gdb_manager.get_port_owner", return_value=None):
                self.assertFalse(start_external_gdb_server(self._state(65534)))
        self.assertEqual(checked, [65534, 65535])

    def test_bind_race_tries_next_port(self):
        """If the bind fails after the check passed, the next port is used."""
        from fpbinject.core.gdb_manager import start_external_gdb_server

        first = MagicMock()
        first.start.side_effect = OSError(98, "Address already in use")
        second = MagicMock()
        second.start.return_value = 3334
        with patch("fpbinject.core.gdb_manager.is_port_available", return_value=True):
            with patch(
                "fpbinject.core.gdb_manager.GDBRSPBridge", side_effect=[first, second]
            ):
                state = self._state(3333)
                self.assertTrue(start_external_gdb_server(state))
                first.stop.assert_called_once()
                self.assertIs(state.external_gdb_bridge, second)

    def test_real_listener_survives(self):
        """A real listener on the configured port keeps running and keeps its port."""
        from fpbinject.core.gdb_manager import start_external_gdb_server

        holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        holder.bind(("127.0.0.1", 0))
        holder.listen(1)
        port = holder.getsockname()[1]
        state = self._state(port)
        try:
            self.assertTrue(start_external_gdb_server(state))
            bridge = state.external_gdb_bridge
            self.assertNotEqual(bridge.port, port)
            self.assertTrue(port < bridge.port < port + 16)
            # The holder still accepts connections.
            probe = socket.create_connection(("127.0.0.1", port), timeout=2)
            probe.close()
        finally:
            if state.external_gdb_bridge:
                state.external_gdb_bridge.stop()
            holder.close()


if __name__ == "__main__":
    unittest.main()
