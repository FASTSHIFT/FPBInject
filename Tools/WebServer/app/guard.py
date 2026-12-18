#!/usr/bin/env python3

# MIT License
# Copyright (c) 2025 - 2026 _VIFEXTech

"""
Request guard for FPBInject Web Server: keeps web pages out of the API.

Requests from the local machine skip token auth, and the API can set tool
paths, compile, run GDB and write to the device. A page the user has open in
another tab must not be able to use that. Two checks run before any route:

- Host: a request that comes from the loopback address must name a loopback
  host (``localhost``, ``127.0.0.1``, ``[::1]``). A page on an attacker's
  domain that was re-pointed to 127.0.0.1 (DNS rebinding) still sends its
  own name in ``Host``. Extra names (a reverse proxy on the same machine)
  can be added with ``FPBINJECT_ALLOWED_HOSTS`` (comma separated).
- Origin: a request to ``/api/`` or one that is not GET/HEAD must not come
  from another origin. Browsers add ``Origin`` to cross-origin fetch and to
  every POST, and ``Sec-Fetch-Site`` to everything. The CLI, the SDK and
  curl send neither.

There is no CORS: nothing but the page this server serves calls the API from
a browser.
"""

import logging
import os
from urllib.parse import urlsplit

from flask import Response, jsonify, request

logger = logging.getLogger(__name__)

LOOPBACK_ADDRS = frozenset(("127.0.0.1", "::1"))
LOOPBACK_HOSTS = frozenset(("localhost", "127.0.0.1", "::1"))

_SAFE_METHODS = frozenset(("GET", "HEAD"))
_SAME_SITE_VALUES = frozenset(("same-origin", "none"))


def _allowed_hosts():
    extra = os.environ.get("FPBINJECT_ALLOWED_HOSTS", "")
    names = {h.strip().lower() for h in extra.split(",") if h.strip()}
    return LOOPBACK_HOSTS | names


def _hostname(host_header: str):
    """Host name of a ``Host`` header value (port and IPv6 brackets removed)."""
    try:
        return (urlsplit("//" + host_header).hostname or "").lower()
    except ValueError:
        return ""


def _forbidden(reason: str):
    logger.warning(
        f"Request refused ({reason}): {request.method} {request.path} "
        f"host={request.host!r} origin={request.headers.get('Origin')!r}"
    )
    if request.path.startswith("/api/"):
        resp = jsonify({"success": False, "error": "Forbidden"})
        resp.status_code = 403
    else:
        resp = Response("Forbidden", status=403, content_type="text/plain")
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _cross_origin() -> bool:
    origin = request.headers.get("Origin")
    if origin is not None:
        # "null" (sandboxed frame, file://) never equals the page's origin
        try:
            netloc = urlsplit(origin).netloc.lower()
        except ValueError:
            return True
        if netloc != request.host.lower():
            return True
    site = request.headers.get("Sec-Fetch-Site")
    return site is not None and site.lower() not in _SAME_SITE_VALUES


def init_request_guard(app):
    """Register the Host and Origin checks. Call before ``init_auth``."""

    @app.before_request
    def guard_request():
        if request.remote_addr in LOOPBACK_ADDRS:
            if _hostname(request.host) not in _allowed_hosts():
                return _forbidden("host")
        if request.path.startswith("/api/") or request.method not in _SAFE_METHODS:
            if _cross_origin():
                return _forbidden("cross-origin")
        return None
