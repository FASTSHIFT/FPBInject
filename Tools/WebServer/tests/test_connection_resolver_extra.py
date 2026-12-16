#!/usr/bin/env python3
"""Additional tests for cli/connection_resolver.py (probes, fallbacks, discover)."""

import argparse
import contextlib
import http.server
import io
import json
import os
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.cli import connection_resolver as cr  # noqa: E402
from fpbinject.cli.connection_plan import CommandPolicy, ConnectionMode  # noqa: E402
from fpbinject.cli.discover import FPBServer  # noqa: E402
from fpbinject.cli.errors import FPBCLIError  # noqa: E402

MOD = "fpbinject.cli.connection_resolver"


def make_server(host="192.0.2.20", port=5500, **kw):
    fields = dict(
        name=f"srv-{host}-{port}",
        host=host,
        port=port,
        version="1.2.3",
        auth="token",
        device="/dev/ttyUSB0",
        path="/api",
        url=f"http://{host}:{port}",
        id=f"fpb:{host}-{port}",
        handle=f"{host}:{port}",
    )
    fields.update(kw)
    return FPBServer(**fields)


def make_args(**kw):
    defaults = dict(
        command="info",
        command_policy=CommandPolicy.DEVICE,
        server=None,
        server_url_legacy=None,
        no_discovery=False,
        token=None,
        port=None,
        baudrate=115200,
        direct=False,
        verbose=False,
    )
    defaults.update(kw)
    return argparse.Namespace(**defaults)


class _StatusHandler(http.server.BaseHTTPRequestHandler):
    code = 200

    def do_GET(self):
        self.send_response(type(self).code)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


class TestIsLocalUrl(unittest.TestCase):
    def test_malformed_ipv6_url_is_not_local(self):
        self.assertFalse(cr._is_local_url("http://[::1"))

    def test_probe_failure_falls_back_to_literal_loopback(self):
        with patch(
            "fpbinject.cli.discover._is_loopback",
            side_effect=RuntimeError("resolver down"),
        ):
            self.assertTrue(cr._is_local_url("http://127.0.0.1:5500"))
            self.assertFalse(cr._is_local_url("http://192.0.2.5:5500"))


class TestLocalhostStatusProbe(unittest.TestCase):
    def _serve(self, code):
        handler = type("H", (_StatusHandler,), {"code": code})
        server = http.server.HTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    def test_ok_response_means_reachable(self):
        port = self._serve(200)
        self.assertTrue(cr._localhost_status_ok(port, timeout=2.0))

    def test_error_status_means_unreachable(self):
        port = self._serve(404)
        self.assertFalse(cr._localhost_status_ok(port, timeout=2.0))

    def test_closed_port_means_unreachable(self):
        server = http.server.HTTPServer(("127.0.0.1", 0), _StatusHandler)
        port = server.server_address[1]
        server.server_close()
        self.assertFalse(cr._localhost_status_ok(port, timeout=0.5))


class TestHandleResolution(unittest.TestCase):
    def test_zeroconf_missing_is_reported(self):
        with patch(f"{MOD}.discover_sync_by_handle", None):
            with self.assertRaises(FPBCLIError) as ctx:
                cr._resolve_handle_to_url("lab-host", source="-s flag")
        message = str(ctx.exception)
        self.assertIn("zeroconf not installed", message)
        self.assertIn("-s flag 'lab-host'", message)

    def test_url_values_bypass_discovery(self):
        with patch(f"{MOD}.discover_sync_by_handle") as browse:
            self.assertEqual(
                cr._resolve_handle_to_url("http://192.0.2.9:5500", source="-s flag"),
                "http://192.0.2.9:5500",
            )
        browse.assert_not_called()


class TestRefreshHandleCache(unittest.TestCase):
    def test_single_match_updates_cache(self):
        srv = make_server()
        with patch(f"{MOD}.discover_sync_by_handle", return_value=[srv]) as browse:
            with patch("fpbinject.cli.handle_cache.store") as store:
                cr._refresh_handle_cache(srv.handle)
        browse.assert_called_once_with(srv.handle, timeout=1.5)
        store.assert_called_once_with(srv.handle, url=srv.url, server_id=srv.id)

    def test_no_match_drops_stale_entry(self):
        with patch(f"{MOD}.discover_sync_by_handle", return_value=[]):
            with patch("fpbinject.cli.handle_cache.invalidate") as invalidate:
                with patch("fpbinject.cli.handle_cache.store") as store:
                    cr._refresh_handle_cache("192.0.2.20:5500")
        invalidate.assert_called_once_with("192.0.2.20:5500")
        store.assert_not_called()

    def test_ambiguous_match_leaves_cache_untouched(self):
        servers = [make_server(), make_server(name="other", id="fpb:other")]
        with patch(f"{MOD}.discover_sync_by_handle", return_value=servers):
            with patch("fpbinject.cli.handle_cache.invalidate") as invalidate:
                with patch("fpbinject.cli.handle_cache.store") as store:
                    cr._refresh_handle_cache("192.0.2.20:5500")
        invalidate.assert_not_called()
        store.assert_not_called()

    def test_discovery_error_is_swallowed(self):
        with patch(f"{MOD}.discover_sync_by_handle", side_effect=OSError("no net")):
            with patch("fpbinject.cli.handle_cache.invalidate") as invalidate:
                cr._refresh_handle_cache("192.0.2.20:5500")
        invalidate.assert_not_called()

    def test_public_invalidate_hook_forwards_to_cache(self):
        with patch("fpbinject.cli.handle_cache.invalidate") as invalidate:
            cr.invalidate_cached_handle("192.0.2.20:5500")
        invalidate.assert_called_once_with("192.0.2.20:5500")


class ResolverEnv(unittest.TestCase):
    """Clean environment plus no local servers / no localhost server."""

    def setUp(self):
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for key in ("FPB_SERVER", "FPB_SERVER_URL"):
            os.environ.pop(key, None)
        for p in (
            patch(f"{MOD}.list_cli_servers", return_value=[]),
            patch(f"{MOD}._localhost_status_ok", return_value=False),
        ):
            p.start()
            self.addCleanup(p.stop)

    def run_resolver(self, func, *args):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            result = func(*args)
        return result, err.getvalue()


class TestResolveConnectionPlanBranches(ResolverEnv):
    def test_legacy_env_url_warns_when_verbose(self):
        os.environ["FPB_SERVER_URL"] = "http://192.0.2.30:5500"
        plan, err = self.run_resolver(
            cr.resolve_connection_plan, make_args(verbose=True, port="/dev/ttyUSB0")
        )
        self.assertIn("FPB_SERVER_URL is deprecated", err)
        self.assertIs(plan.mode, ConnectionMode.REMOTE_PROXY)
        self.assertEqual(plan.server_url, "http://192.0.2.30:5500")
        self.assertEqual(plan.source, "legacy-env")
        self.assertEqual(plan.serial_port, "/dev/ttyUSB0")

    def test_legacy_env_url_is_silent_by_default(self):
        os.environ["FPB_SERVER_URL"] = "http://192.0.2.30:5500"
        _, err = self.run_resolver(cr.resolve_connection_plan, make_args())
        self.assertEqual(err, "")

    def test_single_mdns_result_is_announced_when_verbose(self):
        srv = make_server()
        with patch(f"{MOD}.discover_sync", return_value=[srv]):
            plan, err = self.run_resolver(
                cr.resolve_connection_plan, make_args(verbose=True)
            )
        self.assertIn(f"Using discovered server {srv.url} (version=1.2.3)", err)
        self.assertEqual(plan.server_url, srv.url)
        self.assertEqual(plan.source, "mdns")

    def test_discovery_unavailable_falls_back_to_localhost(self):
        with patch(f"{MOD}.discover_sync", None):
            plan, _ = self.run_resolver(cr.resolve_connection_plan, make_args())
        self.assertEqual(plan.server_url, cr.DEFAULT_SERVER_URL)
        self.assertEqual(plan.source, "localhost-fallback")


class TestResolveServerUrl(ResolverEnv):
    def test_explicit_flag_wins(self):
        args = make_args(server_url="http://192.0.2.40:5500")
        self.assertEqual(cr.resolve_server_url(args), "http://192.0.2.40:5500")

    def test_env_var_used_when_no_flag(self):
        os.environ["FPB_SERVER_URL"] = "http://192.0.2.41:5500"
        self.assertEqual(cr.resolve_server_url(make_args()), "http://192.0.2.41:5500")

    def test_offline_commands_need_no_server(self):
        args = make_args(command_policy=CommandPolicy.OFFLINE)
        self.assertIsNone(cr.resolve_server_url(args))

    def test_no_discovery_flag_uses_default(self):
        self.assertEqual(
            cr.resolve_server_url(make_args(no_discovery=True)), cr.DEFAULT_SERVER_URL
        )

    def test_zeroconf_missing_uses_default(self):
        with patch(f"{MOD}.discover_sync", None):
            self.assertEqual(cr.resolve_server_url(make_args()), cr.DEFAULT_SERVER_URL)

    def test_no_servers_uses_default(self):
        with patch(f"{MOD}.discover_sync", return_value=[]):
            self.assertEqual(cr.resolve_server_url(make_args()), cr.DEFAULT_SERVER_URL)

    def test_single_server_announced_when_verbose(self):
        srv = make_server()
        with patch(f"{MOD}.discover_sync", return_value=[srv]):
            url, err = self.run_resolver(cr.resolve_server_url, make_args(verbose=True))
        self.assertEqual(url, srv.url)
        self.assertIn("Using discovered server", err)

    def test_single_server_quiet_by_default(self):
        srv = make_server()
        with patch(f"{MOD}.discover_sync", return_value=[srv]):
            url, err = self.run_resolver(cr.resolve_server_url, make_args())
        self.assertEqual(url, srv.url)
        self.assertEqual(err, "")

    def test_multiple_servers_exit_with_code_two(self):
        servers = [make_server(), make_server(host="192.0.2.21")]
        err = io.StringIO()
        with patch(f"{MOD}.discover_sync", return_value=servers):
            with contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit) as ctx:
                    cr.resolve_server_url(make_args())
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("-s 192.0.2.20:5500", err.getvalue())
        self.assertIn("-s 192.0.2.21:5500", err.getvalue())


class TestCmdDiscover(unittest.TestCase):
    def _run(self, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cr.cmd_discover(args)
        return code, out.getvalue(), err.getvalue()

    def test_without_zeroconf_text_mode(self):
        with patch(f"{MOD}.discover_sync", None):
            code, out, err = self._run(argparse.Namespace(json=False))
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("zeroconf not installed", err)

    def test_without_zeroconf_json_mode_prints_empty_list(self):
        with patch(f"{MOD}.discover_sync", None):
            code, out, _ = self._run(argparse.Namespace(json=True))
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out), [])

    def test_no_servers_found(self):
        with patch(f"{MOD}.discover_sync", return_value=[]) as browse:
            code, out, err = self._run(argparse.Namespace(json=False, timeout=0.5))
        browse.assert_called_once_with(timeout=0.5)
        self.assertEqual((code, out), (0, ""))
        self.assertIn("No FPBInject servers found.", err)

    def test_table_output_aligns_columns_and_fills_blanks(self):
        servers = [
            make_server(),
            make_server(host="192.0.2.21", auth="", device="", version=""),
        ]
        with patch(f"{MOD}.discover_sync", return_value=servers):
            code, out, _ = self._run(argparse.Namespace(json=False))
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual(len(lines), 3)
        self.assertEqual(
            lines[0].split(), ["HANDLE", "URL", "AUTH", "DEVICE", "VERSION"]
        )
        self.assertEqual(lines[2].split()[2:], ["?", "?", "?"])
        # columns start at the same offset on every row
        offset = lines[0].index("URL")
        self.assertEqual(lines[1].index("http://"), offset)
        self.assertEqual(lines[2].index("http://"), offset)

    def test_json_output_lists_all_fields(self):
        srv = make_server()
        with patch(f"{MOD}.discover_sync", return_value=[srv]):
            code, out, _ = self._run(argparse.Namespace(json=True, timeout=3.0))
        self.assertEqual(code, 0)
        (entry,) = json.loads(out)
        self.assertEqual(entry["handle"], srv.handle)
        self.assertEqual(entry["url"], srv.url)
        self.assertEqual(entry["id"], srv.id)
        self.assertEqual(entry["device"], "/dev/ttyUSB0")


if __name__ == "__main__":
    unittest.main()
