"""PluginContext: the only surface a plugin uses to touch the device.

Wraps the Client SDK with the safety contracts from the design doc:
safe_unpatch (never free a patch while a thread is inside it), symbol
disambiguation, serial cursor helpers and the fl one-shot discipline.
"""

import json
import re
import struct
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from fpbinject.plugins_runtime.errors import PluginError
from fpbinject.utils.crc import crc16_update


class PluginContext:
    def __init__(
        self, client, params: Dict[str, Any], stream=None, timeout: float = 0.0
    ):
        self.client = client
        self.params = params
        self.stream = stream if stream is not None else sys.stderr
        self.steps: List[dict] = []
        self.cleanups: List[Callable[[], None]] = []
        self._t0 = time.time()
        self._deadline = self._t0 + timeout if timeout > 0 else None
        self._abort = False
        self._elf_path: Optional[str] = params.get("elf") or None

    # -- progress / lifecycle -------------------------------------------

    def step(self, name: str, **kv) -> None:
        rec = {"name": name, "t_ms": int((time.time() - self._t0) * 1000)}
        rec.update(kv)
        self.steps.append(rec)
        try:
            self.stream.write(json.dumps({"step": rec}, ensure_ascii=False) + "\n")
            self.stream.flush()
        except (OSError, ValueError):
            pass

    def on_cleanup(self, fn: Callable[[], None]) -> None:
        self.cleanups.append(fn)

    def abort(self) -> None:
        self._abort = True

    def check_abort(self) -> None:
        if self._abort:
            raise PluginError("aborted", "Plugin aborted")
        if self._deadline is not None and time.time() > self._deadline:
            raise PluginError("timeout", "Plugin overall timeout exceeded")

    # -- device basics ---------------------------------------------------

    def info(self) -> dict:
        return self.client.info()

    def exec_cmd(self, cmd: str, timeout: float = 10.0) -> dict:
        self.check_abort()
        r = self.client.exec_cmd(cmd, timeout=timeout)
        if not r.get("success"):
            raise PluginError(
                "device_error",
                r.get("error") or "exec failed",
                error_code=r.get("error_code", ""),
                cmd=cmd,
            )
        return r

    def rd32(self, addr: int) -> int:
        self.check_abort()
        r = self.client.mem_read(addr, 4, fmt="raw")
        if not r.get("success"):
            raise PluginError(
                "device_error", r.get("error", "mem-read failed"), addr=hex(addr)
            )
        return struct.unpack("<I", bytes.fromhex(r["data"]))[0]

    def wr32(self, addr: int, value: int) -> None:
        self.check_abort()
        r = self.client.mem_write(addr, struct.pack("<I", value & 0xFFFFFFFF).hex())
        if not r.get("success"):
            raise PluginError(
                "device_error", r.get("error", "mem-write failed"), addr=hex(addr)
            )

    # -- symbols / ELF ----------------------------------------------------

    @property
    def elf_path(self) -> str:
        if not self._elf_path:
            try:
                status = self.client.status()
            except Exception:
                status = {}
            self._elf_path = status.get("elf_path") or ""
        if not self._elf_path:
            raise PluginError("no_elf", "No ELF configured (server elf_path or --elf)")
        return self._elf_path

    def resolve_symbol(self, spec: str) -> Dict[str, Any]:
        """Resolve ``name`` or ``name@0xADDR`` to a unique function address.

        Ambiguous names raise with the candidate list so an AI caller can
        retry with name@0xADDR. The Thumb bit is masked off the result.
        """
        from fpbinject.core import elf_utils

        m = re.match(r"^(.+)@0x([0-9a-fA-F]+)$", spec)
        name = m.group(1) if m else spec
        want = int(m.group(2), 16) & ~1 if m else None
        elf = self.elf_path
        cands = elf_utils.get_symbol_candidates(elf, name)
        if cands:
            if want is not None:
                for c in cands:
                    if (c["addr"] & ~1) == want:
                        return {"name": name, "addr": c["addr"] & ~1}
                raise PluginError(
                    "bad_params",
                    f"Address {hex(want)} is not one of the candidates for {name!r}",
                    candidates=[_fmt_cand(c) for c in cands],
                )
            raise PluginError(
                "ambiguous_symbol",
                f"{name!r} matches {len(cands)} functions; use name@0xADDR",
                candidates=[_fmt_cand(c) for c in cands],
            )
        syms = elf_utils.get_symbols(elf)
        if name in syms:
            info = syms[name]
            addr = info["addr"] if isinstance(info, dict) else int(info)
            addr &= ~1
            if want is not None and want != addr:
                raise PluginError(
                    "bad_params",
                    f"{name!r} is at {hex(addr)}, not {hex(want)}",
                )
            return {"name": name, "addr": addr}
        if want is not None:
            return {"name": name, "addr": want}
        raise PluginError("symbol_not_found", f"{name!r} not found in ELF")

    def signature(self, func: str) -> Optional[str]:
        try:
            return self.client.signature(self.elf_path, func)
        except Exception:
            return None

    # -- serial helpers ----------------------------------------------------

    def serial_cursor(self) -> int:
        try:
            r = self.client.serial_read_window(drop=True)
        except Exception as e:
            raise PluginError("needs_server", f"Serial windowing needs a server: {e}")
        return r.get("next", 0)

    def serial_send_raw(self, data: str) -> None:
        self.check_abort()
        self.client.serial_send(data)

    def wait_marker(
        self, pattern: str, timeout: float, since: Optional[int] = None
    ) -> Tuple[re.Match, int]:
        """Poll incremental serial output until pattern matches.

        Returns (match, cursor). Raises PluginError('timeout') on expiry.
        """
        cur = self.serial_cursor() if since is None else since
        rx = re.compile(pattern)
        buf = ""
        end = time.time() + timeout
        while time.time() < end:
            self.check_abort()
            r = self.client.serial_read(since=cur, timeout=0.5)
            buf += r.get("raw_data", "")
            cur = r.get("raw_next", cur)
            m = rx.search(buf)
            if m:
                return m, cur
            time.sleep(0.1)
        raise PluginError("timeout", f"Marker {pattern!r} not seen in {timeout}s")

    def fl_oneshot(
        self, cmd: str, timeout: float = 5.0, expect_reply: bool = True
    ) -> str:
        """Run one fl command the way the host protocol does.

        Never launch fl through exec: this port always enters the interactive
        loop, which would hang flexec and trip the watchdog. Send the command
        raw, collect the reply up to [FLEND], then leave the loop with q.

        expect_reply=False is for commands whose handler may print nothing
        (e.g. a null-ORIG calibration wrapper replaces the responder): skip
        the [FLEND] wait and rely on the [FLEXIT] exit marker instead.
        """
        cur = self.serial_cursor()
        self.serial_send_raw("fl -c " + cmd + "\r")
        if expect_reply:
            try:
                _, cur = self.wait_marker(r"\[FLEND\]", timeout, since=cur)
            finally:
                self.serial_send_raw("q\r")
                try:
                    self.wait_marker(r"\[FLEXIT\]", 2.0, since=cur)
                except PluginError:
                    pass
        else:
            time.sleep(0.3)
            self.serial_send_raw("q\r")
            try:
                self.wait_marker(r"\[FLEXIT\]", 2.0, since=cur)
            except PluginError:
                pass
        return ""

    # -- injection ----------------------------------------------------------

    def inject(self, target: str, source_path: str) -> dict:
        self.check_abort()
        r = self.client.inject(target, source_path, elf=self._elf_path or None)
        if not r.get("success"):
            raise PluginError(
                "inject_failed",
                r.get("error", "inject failed"),
                candidates=r.get("candidates"),
            )
        self.step("inject", slot=r.get("slot"), target=target)
        return r

    def safe_unpatch(
        self,
        slot: int,
        inside_addr: Optional[int] = None,
        timeout: float = 10.0,
        grace: float = 0.3,
        disable_first: bool = False,
        stop_addr: Optional[int] = None,
        release_addr: Optional[int] = None,
        diag_addrs: Optional[Dict[str, int]] = None,
    ) -> dict:
        """Unpatch only when no thread can be inside the patch code.

        Hard invariant (device-verified): freeing a patch while a thread
        executes inside it panics the device. With ``inside_addr`` (the
        wrapper's entry/exit counter) we wait for it to read 0 continuously
        for ``grace`` seconds. ``disable_first`` gates new hits via the fl
        enable command before draining.

        ``stop_addr`` is the reliable gate for hot-path wrappers: the host
        sets the wrapper's stop flag, and new hits take a pass-through path
        that disables the comparator and does NOT re-enable it (a plain fl
        enable disable is undone by the wrapper's own slot-on after ORIG --
        device-verified). Inside-counter accounting still covers stop-path
        calls, so the drain stays sound.

        ``release_addr`` is re-written to 1 during the drain whenever a thread
        is still inside, so a hot-path target that re-pauses after a resume
        cannot wedge the drain (device-verified race). ``diag_addrs`` are
        snapshot into the unsafe_state error for diagnosis/auto-recovery.
        """
        if stop_addr is not None:
            self.wr32(stop_addr, 1)
        if disable_first:
            try:
                # The fl enable command is CRC-guarded (comp + enable words);
                # without -r the device rejects it and hits keep coming.
                crc = crc16_update(0xFFFF, struct.pack("<II", slot, 0))
                self.fl_oneshot(f"enable --comp {slot} --enable 0 -r 0x{crc:04X}")
            except PluginError:
                pass
        if inside_addr is not None:
            end = time.time() + timeout
            stable_since: Optional[float] = None
            drained = False
            while time.time() < end:
                self.check_abort()
                inside_now = self.rd32(inside_addr)
                if inside_now != 0 and release_addr is not None:
                    # Keep releasing any thread that re-entered the pause loop.
                    self.wr32(release_addr, 1)
                if inside_now == 0:
                    now = time.time()
                    if stable_since is None:
                        stable_since = now
                    elif now - stable_since >= grace:
                        drained = True
                        break
                else:
                    stable_since = None
                time.sleep(0.05)
            if not drained:
                details = {"slot": slot, "inside": self.rd32(inside_addr)}
                if diag_addrs:
                    for name, addr in diag_addrs.items():
                        try:
                            details[name] = self.rd32(addr)
                        except PluginError:
                            details[name] = None
                raise PluginError(
                    "unsafe_state",
                    "A thread may still be inside the patch; refusing to unpatch",
                    **details,
                )
        else:
            time.sleep(grace)
        r = self.client.unpatch(comp=slot)
        if not r.get("success"):
            raise PluginError(
                "device_error", r.get("error", "unpatch failed"), slot=slot
            )
        self.step("unpatch", slot=slot)
        return r


def _fmt_cand(c: dict) -> dict:
    return {
        "name": c.get("name", ""),
        "addr": hex(c["addr"]),
        "nm_type": c.get("nm_type", ""),
    }
