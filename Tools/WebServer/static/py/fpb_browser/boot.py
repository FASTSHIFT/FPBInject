# MIT License
# Copyright (c) 2025 - 2026 _VIFEXTech
"""Start the FPBInject WebServer inside the browser's Python worker.

``start(js_host, config_path)`` prepares Pyodide for the server code and
builds its Flask app; ``handle(request)`` answers one page request through
that app (WSGI), sending the status, the body chunks and the end back to the
page as they come, so streamed (SSE) replies arrive live.

What changes for the browser, and nothing else:

- threads become tasks (green.py), pyserial talks to Web Serial
  (serial_port.py), nm/GDB become the JavaScript ELF reader (elf.py);
- the log file goes to a file the user picks in the page;
- packages that need the host (file watching, mDNS) are empty stand-ins,
  and the check for other users of the serial port is skipped (the browser
  hands a port to one page only).
"""

import importlib.machinery
import logging
import sys
import threading
import traceback
import types

from fpb_browser import elf, green, serial_port
from fpb_browser.host import Host, HostError

_log = logging.getLogger(__name__)
_app = None
_host = None
_ids = iter(range(1, 1 << 62))

# Imported by the server but only used for host features hidden in the page
STUBBED = (
    "watchdog",
    "zeroconf",
    "ifaddr",
    "tree_sitter",
    "tree_sitter_c",
    "pygdbmi",
)


class _Stub(types.ModuleType):
    """Any attribute is another stub; calling one returns a stub."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _Stub(f"{self.__name__}.{name}")

    def __call__(self, *args, **kwargs):
        return _Stub(f"{self.__name__}()")

    def __mro_entries__(self, bases):
        return (object,)


class _StubFinder:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in STUBBED:
            return importlib.machinery.ModuleSpec(name, self, is_package=True)
        return None

    def create_module(self, spec):
        return _Stub(spec.name)

    def exec_module(self, module):
        pass


class PageLogRecorder:
    """services/log_recorder.py's recorder, writing to a file in the page.

    The page picks the file (File System Access API, or a download) and
    adds the time stamps; lines arrive here already split and cleaned by
    DeviceWorker._add_raw_serial_log.
    """

    def __init__(self, host):
        self._host = host
        self._enabled = False
        self._path = ""

    def start(self, path, append=True, timestamp=True):
        if self._enabled:
            return False, "Already recording"
        try:
            ok, error, name = self._host.call(
                "logfile.start", path, bool(append), bool(timestamp)
            )
        except HostError as e:
            return False, str(e)
        if ok:
            self._enabled, self._path = True, name
        return bool(ok), error or ""

    def stop(self):
        if not self._enabled:
            return False, "Not recording"
        self._enabled, self._path = False, ""
        try:
            ok, error = self._host.call("logfile.stop")
        except HostError as e:
            return False, str(e)
        return bool(ok), error or ""

    def write(self, message):
        if self._enabled:
            self._host.post("logfile.write", f"{message}\n")

    @property
    def enabled(self):
        return self._enabled

    @property
    def path(self):
        return self._path


# Settings that mean something without a host: how the serial line is
# driven, the log file (picked in the page) and the look of the page. The
# rest (ELF path, toolchain, watch directories, Ghidra, GDB port) is for the
# server; the ELF is opened in the SYMBOLS panel instead.
WEBSERIAL_CONFIG_KEYS = (
    "upload_chunk_size",
    "download_chunk_size",
    "serial_tx_fragment_size",
    "serial_tx_fragment_delay",
    "transfer_max_retries",
    "wakeup_shell_cnt",
    "log_file_path",
    "log_file_enabled",
    "log_file_append",
    "log_file_timestamp",
    "serial_echo_enabled",
    "ui_theme",
    "ui_language",
)


def _limit_schema(config_schema):
    """Show only WEBSERIAL_CONFIG_KEYS in the settings panel."""
    full_schema = config_schema.get_schema_as_dict

    def get_schema_as_dict():
        full = full_schema()
        items = [i for i in full["schema"] if i["key"] in WEBSERIAL_CONFIG_KEYS]
        used = {i["group"] for i in items}
        return {
            "schema": items,
            "groups": full["groups"],
            "group_order": [g for g in full["group_order"] if g in used],
        }

    config_schema.get_schema_as_dict = get_schema_as_dict


def start(js_host, config_path):
    """Patch the runtime, import the server and build its app."""
    global _app, _host
    _host = Host(js_host)
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    green.install(_host)
    serial_port.install(_host)
    sys.meta_path.insert(0, _StubFinder())

    from fpbinject.core import config_schema
    from fpbinject.core.state import state
    from fpbinject.services import log_recorder
    from fpbinject.utils import serial as serial_utils

    elf.install(js_host.elf)
    serial_utils.find_serial_port_users = lambda port: []
    log_recorder.log_recorder = PageLogRecorder(_host)
    _limit_schema(config_schema)
    state.configure(config_path)
    state.first_launch = False  # no first-run tutorial in the browser build

    from fpbinject.app import create_app

    _app = create_app()
    _log.info("FPBInject WebServer ready in the browser")
    return True


def handle(req):
    """Answer one request: ``req`` = {id, method, path, query, headers, body}.

    Runs as its own task, with its own thread identity, like a request
    thread of the real server.
    """
    from pyodide.ffi import to_js
    from werkzeug.test import EnvironBuilder

    js = _host.js
    rid = req.id
    thread = threading.Thread(name=f"request-{next(_ids)}")
    ident = green.enter_task(thread)
    try:
        body = req.body.to_bytes() if req.body is not None else b""
        headers = [tuple(h) for h in req.headers.to_py()]
        environ = EnvironBuilder(
            path=req.path,
            method=req.method,
            query_string=req.query,
            headers=headers,
            data=body,
            environ_base={"REMOTE_ADDR": "127.0.0.1"},
        ).get_environ()

        def start_response(status, response_headers, exc_info=None):
            js.head(rid, int(status.split(" ", 1)[0]), to_js(response_headers))

        result = _app(environ, start_response)
        try:
            for chunk in result:
                if js.aborted(rid):
                    break
                if chunk:
                    js.chunk(rid, to_js(chunk))
        finally:
            close = getattr(result, "close", None)
            if close:
                close()
        js.end(rid)
    except Exception:
        _log.error(
            "Request %s %s failed:\n%s", req.method, req.path, traceback.format_exc()
        )
        js.fail(rid, traceback.format_exc(limit=3))
    finally:
        green.leave_task(ident)
