# MIT License
# Copyright (c) 2025 - 2026 _VIFEXTech
"""A stand-in for pyserial, over the page's Web Serial port.

``install()`` puts modules ``serial``, ``serial.tools`` and
``serial.tools.list_ports`` in ``sys.modules`` with the part of pyserial the
WebServer uses (utils/serial.py, the protocol and transfer code):
``Serial`` (open, read, write, in_waiting, flush, reset_*, close),
``SerialException``, the parity and stop-bit constants and ``comports()``.

The port itself belongs to the page (the Web Serial API needs the user's
choice there). Opening, writing and closing are calls to the page; received
bytes are pushed into a buffer in the worker that ``read()`` takes from, so
reading needs no round trip. A port that goes away (unplugged) makes reads
and writes raise ``SerialException``, as pyserial does.
"""

import sys
import time
import types

from fpb_browser.host import HostError

PARITY_NONE, PARITY_EVEN, PARITY_ODD, PARITY_MARK, PARITY_SPACE = "NEOMS"
STOPBITS_ONE, STOPBITS_ONE_POINT_FIVE, STOPBITS_TWO = 1, 1.5, 2
_PARITY_NAMES = {"N": "none", "E": "even", "O": "odd", "M": "mark", "S": "space"}

_host = None


class SerialException(IOError):
    """Same name and base as pyserial's."""


class SerialTimeoutException(SerialException):
    pass


class Serial:
    def __init__(
        self,
        port=None,
        baudrate=9600,
        bytesize=8,
        parity=PARITY_NONE,
        stopbits=STOPBITS_ONE,
        timeout=None,
        xonxoff=False,
        rtscts=False,
        write_timeout=None,
        dsrdtr=False,
        **_ignored,
    ):
        self.port = port
        self.baudrate = baudrate
        self.bytesize = bytesize
        self.parity = parity
        self.stopbits = stopbits
        self.timeout = timeout
        self.xonxoff = xonxoff
        self.rtscts = rtscts
        self.dsrdtr = dsrdtr
        self.write_timeout = write_timeout
        self.dtr = False
        self.rts = False
        self._link = None
        self._rx = None
        if port is not None:
            self.open()

    # ---- lifecycle ----

    def open(self):
        if self._link is not None:
            raise SerialException("Port is already open.")
        if self.xonxoff or self.dsrdtr:
            raise SerialException(
                "Flow control xonxoff/dsrdtr is not supported by Web Serial"
            )
        try:
            self._link = _host.call(
                "serial.open",
                {
                    "port": self.port,
                    "baudrate": self.baudrate,
                    "data_bits": self.bytesize,
                    "parity": _PARITY_NAMES.get(self.parity, self.parity),
                    "stop_bits": self.stopbits,
                    "flow_control": "rtscts" if self.rtscts else "none",
                    "dtr_on_connect": bool(self.dtr),
                    "rts_on_connect": bool(self.rts),
                },
            )
        except HostError as e:
            raise SerialException(str(e)) from None
        self._rx = _host.rx(self._link)

    @property
    def is_open(self):
        return self._link is not None and not self._rx.closed

    def isOpen(self):
        return self.is_open

    def close(self):
        link, self._link = self._link, None
        if link is not None:
            try:
                _host.call("serial.close", link)
            except HostError:
                pass

    def _check(self):
        if self._link is None:
            raise SerialException("Attempting to use a port that is not open")
        if self._rx.closed:
            raise SerialException(
                "device reports readiness to read but returned no data "
                "(device disconnected or multiple access on port?)"
            )

    # ---- I/O ----

    @property
    def in_waiting(self):
        self._check()
        return self._rx.size

    def read(self, size=1):
        self._check()
        out = bytearray()
        end = None if self.timeout is None else time.monotonic() + self.timeout
        while len(out) < size:
            chunk = self._rx.take(size - len(out))
            if chunk.length:
                out += chunk.to_bytes()
                continue
            if self._rx.closed:
                if out:
                    break
                self._check()
            left = None if end is None else end - time.monotonic()
            if left is not None and left <= 0:
                break
            from pyodide.ffi import run_sync

            run_sync(self._rx.wait(-1 if left is None else int(left * 1000) + 1))
        return bytes(out)

    def write(self, data):
        self._check()
        data = bytes(data)
        try:
            _host.call("serial.write", self._link, data)
        except HostError as e:
            if "timeout" in str(e).lower():
                raise SerialTimeoutException("Write timeout") from None
            raise SerialException(str(e)) from None
        return len(data)

    def flush(self):
        pass

    def reset_input_buffer(self):
        if self._rx is not None:
            self._rx.clear()

    def reset_output_buffer(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class ListPortInfo:
    """What ``comports()`` gives per port; the device is the page's port name."""

    def __init__(self, device, description=""):
        self.device = device
        self.name = device
        self.description = description or device
        self.hwid = "n/a"
        self.vid = self.pid = None
        self.serial_number = self.location = None
        self.manufacturer = self.product = self.interface = None

    def __iter__(self):
        return iter((self.device, self.description, self.hwid))


def comports(include_links=False):
    """Ports the browser lets this page use (Web Serial getPorts())."""
    try:
        ports = _host.call("serial.ports")
    except HostError:
        return []
    return [ListPortInfo(p["device"], p.get("description", "")) for p in ports]


def install(host):
    global _host
    _host = host
    serial = types.ModuleType("serial")
    serial.__path__ = []
    for name in (
        "Serial",
        "SerialException",
        "SerialTimeoutException",
        "PARITY_NONE",
        "PARITY_EVEN",
        "PARITY_ODD",
        "PARITY_MARK",
        "PARITY_SPACE",
        "STOPBITS_ONE",
        "STOPBITS_ONE_POINT_FIVE",
        "STOPBITS_TWO",
    ):
        setattr(serial, name, globals()[name])
    serial.VERSION = "3.5-webserial"
    tools = types.ModuleType("serial.tools")
    tools.__path__ = []
    list_ports = types.ModuleType("serial.tools.list_ports")
    list_ports.comports = comports
    list_ports.ListPortInfo = ListPortInfo
    tools.list_ports = list_ports
    serial.tools = tools
    sys.modules.update(
        {
            "serial": serial,
            "serial.tools": tools,
            "serial.tools.list_ports": list_ports,
        }
    )
