#!/usr/bin/env python3
"""Tests for app/guard.py (Host and Origin checks, no CORS)."""

import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject import main  # noqa: E402
from fpbinject.app.guard import _hostname  # noqa: E402


class TestGuard(unittest.TestCase):
    def setUp(self):
        self.app = main.create_app()
        self.client = self.app.test_client()

    def get(self, path="/api/status", host="localhost:5500", **headers):
        return self.client.get(path, base_url=f"http://{host}", headers=headers)

    def post(self, path="/api/status", host="localhost:5500", **headers):
        return self.client.post(
            path, base_url=f"http://{host}", json={}, headers=headers
        )

    def assertRefused(self, resp):
        self.assertEqual(resp.status_code, 403)
        self.assertNotIn("Access-Control-Allow-Origin", resp.headers)

    # Host (DNS rebinding)
    def test_loopback_hosts_allowed(self):
        for host in ("localhost:5500", "127.0.0.1:5500", "[::1]:5500", "LOCALHOST"):
            self.assertNotEqual(self.get(host=host).status_code, 403, host)

    def test_foreign_host_refused_for_local_peer(self):
        for host in ("evil.example:5500", "evil.example", "localhost.evil.example"):
            self.assertRefused(self.get(host=host))
            self.assertRefused(self.get("/", host=host))

    def test_allowed_hosts_env(self):
        with patch.dict(os.environ, {"FPBINJECT_ALLOWED_HOSTS": "dev.lan, Proxy"}):
            self.assertNotEqual(self.get(host="dev.lan:80").status_code, 403)
            self.assertNotEqual(self.get(host="proxy").status_code, 403)
            self.assertRefused(self.get(host="other.lan"))

    def test_listed_host_is_accepted_as_origin(self):
        # a proxy that rewrites Host to localhost: the page's origin is the
        # public name, which the user listed
        with patch.dict(os.environ, {"FPBINJECT_ALLOWED_HOSTS": "ide.example"}):
            self.assertNotEqual(
                self.post(Origin="https://ide.example").status_code, 403
            )
            self.assertRefused(self.post(Origin="https://evil.example"))
            self.assertRefused(self.post(Origin="https://ide.example.evil.example"))

    def test_loopback_names_are_not_trusted_as_origin(self):
        # another local page (other port) is not the page this server serves
        self.assertRefused(self.post(Origin="http://127.0.0.1:8080"))

    def test_foreign_host_not_checked_for_remote_peer(self):
        # token auth covers remote peers; the Host check is for the loopback one
        resp = self.client.get(
            "/api/status",
            base_url="http://192.168.1.5:5500",
            environ_overrides={"REMOTE_ADDR": "192.168.1.9"},
        )
        self.assertNotEqual(resp.status_code, 403)

    # Origin / Sec-Fetch-Site
    def test_cross_origin_refused(self):
        self.assertRefused(self.get(Origin="http://evil.example"))
        self.assertRefused(self.get(Origin="null"))
        self.assertRefused(self.post(Origin="http://evil.example:5500"))
        self.assertRefused(self.post(Origin="http://localhost:5501"))

    def test_preflight_refused(self):
        resp = self.client.options(
            "/api/status",
            headers={
                "Origin": "http://evil.example",
                "Access-Control-Request-Method": "POST",
            },
        )
        self.assertRefused(resp)

    def test_same_origin_allowed(self):
        self.assertNotEqual(self.get(Origin="http://localhost:5500").status_code, 403)
        self.assertNotEqual(self.post(Origin="http://localhost:5500").status_code, 403)
        for site in ("same-origin", "none"):
            self.assertNotEqual(
                self.get(**{"Sec-Fetch-Site": site}).status_code, 403, site
            )

    def test_sec_fetch_site_cross_refused(self):
        for site in ("cross-site", "same-site"):
            self.assertRefused(self.get(**{"Sec-Fetch-Site": site}))

    def test_clients_without_headers_allowed(self):
        # CLI, SDK and curl send neither Origin nor Sec-Fetch-Site
        self.assertNotEqual(self.get().status_code, 403)
        self.assertNotEqual(self.post().status_code, 403)

    def test_cross_site_navigation_to_page_allowed(self):
        # a link from another site opens the page; it only reads it
        resp = self.get("/", **{"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(resp.status_code, 200)

    def test_cross_site_post_to_page_refused(self):
        self.assertRefused(self.post("/", Origin="http://evil.example"))

    def test_no_cors_headers(self):
        resp = self.get(Origin="http://evil.example")
        self.assertNotIn("Access-Control-Allow-Origin", resp.headers)


class TestHostname(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(_hostname("Localhost:5500"), "localhost")
        self.assertEqual(_hostname("[::1]:5500"), "::1")
        self.assertEqual(_hostname("127.0.0.1"), "127.0.0.1")
        self.assertEqual(_hostname(""), "")
        self.assertEqual(_hostname("[bad"), "")


if __name__ == "__main__":
    unittest.main()


class TestSecurityHeaders(unittest.TestCase):
    def test_headers_without_token_auth(self):
        # --no-auth mode: init_auth is not called, the headers still apply
        app = main.create_app()
        resp = app.test_client().get("/")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "SAMEORIGIN")
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        csp = resp.headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'self'", csp)
        self.assertNotIn("jsdelivr", csp)

    def test_headers_on_refused_request(self):
        app = main.create_app()
        resp = app.test_client().get("/api/status", headers={"Origin": "http://x.test"})
        self.assertEqual(resp.status_code, 403)
        self.assertIn("Content-Security-Policy", resp.headers)

    def test_headers_added_once(self):
        app = main.create_app(auth_token="tok")
        resp = app.test_client().get("/")
        self.assertEqual(len(resp.headers.getlist("Content-Security-Policy")), 1)
