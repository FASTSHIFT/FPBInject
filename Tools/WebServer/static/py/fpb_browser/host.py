# MIT License
# Copyright (c) 2025 - 2026 _VIFEXTech
"""Python side of the worker's JavaScript bridge.

The worker registers a JavaScript module ``fpb_host`` (py-runtime.mjs) with:

- ``waiter(ms)``: ``{promise, wake()}``; the promise resolves true when
  ``wake()`` is called, false after ``ms`` milliseconds (never if ``ms < 0``).
  ``wake()`` returns false when the promise already settled.
- ``spawn(fn)``: run ``fn`` as a new task (``callPromising``), soon.
- ``call(name, args)``: ask the page (main thread) to do ``name``; returns a
  promise of the result. Used for the serial port, the port list and the
  log file, which belong to the page.
- ``post(name, args)``: the same without waiting for an answer.
- ``rx(link)``: the receive buffer of an open serial link (``size``,
  ``take(n)``, ``wait(ms)``, ``closed``).
- ``elf``: the ELF reader facade (ws-elf-api.js).
"""

from pyodide.ffi import create_proxy, run_sync, to_js


class HostError(RuntimeError):
    """The page could not do what was asked; the message says why."""


class Host:
    def __init__(self, js_host):
        self.js = js_host

    def waiter(self, ms):
        return self.js.waiter(ms)

    def spawn(self, fn):
        proxy = create_proxy(fn)
        self.js.spawn(proxy)

    def call(self, name, *args):
        """Run ``name`` in the page and return its result as Python data."""
        try:
            result = run_sync(
                self.js.call(name, to_js(list(args), dict_converter=_obj))
            )
        except Exception as e:  # JsException: the page threw
            raise HostError(_js_message(e)) from None
        return result.to_py() if hasattr(result, "to_py") else result

    def post(self, name, *args):
        self.js.post(name, to_js(list(args), dict_converter=_obj))

    def rx(self, link):
        return self.js.rx(link)

    @property
    def elf(self):
        return self.js.elf


def _obj(entries):
    from js import Object

    return Object.fromEntries(entries)


def _js_message(e):
    text = str(e)
    # "Error: message" from a JavaScript Error
    for prefix in ("Error: ", "JsException: Error: "):
        if text.startswith(prefix):
            return text[len(prefix) :]
    return text
