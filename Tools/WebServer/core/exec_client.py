#!/usr/bin/env python3

# MIT License
# Copyright (c) 2025 - 2026 _VIFEXTech

"""
Reliable remote command execution over the fl protocol (the ``exec`` command).

Wire format (see docs/exec-command-design.md)::

    request : fl -c exec -d <base64(cmd)> --seq 0x<id16> [--timeout <ms>] -r 0x<crc>
    query   : fl -c exec --seq 0x<id16> -r 0x<crc>          (never executes)
    response:
        [FLEXEC] seq=<id> crc=0x<crc>                       (command starting)
        <command stdout / stderr>
        [FLOK] EXEC seq=<id> ret=<n> crc=0x<crc>
        [FLEND]

``--timeout`` is only sent when the caller asked for one; the device treats a
missing value as 0 (no limit requested), which is also what the CRC covers.

CRC-16 (little-endian integers, init 0xFFFF):

    request : seq(i32) + timeout(u32) + len(u32) + command bytes
    start   : seq(i32)
    result  : seq(i32) + ret(i32)

Why this is not built on ``FPBProtocol.send_cmd``: send_cmd resends the whole
command when it does not see a response, which would run a non-idempotent
command twice. Here a resend is only done while the device has provably not
started the command (no start line seen); once the start line is seen the
request is never resent, and a damaged result line is recovered with a
read-only query instead.
"""

import base64
import codecs
import logging
import re
import secrets
import struct
import time
from typing import List, Optional

from fpbinject.core.config_schema import DEFAULT_TRANSFER_MAX_RETRIES
from fpbinject.core.fl_markers import (
    MARK_END,
    MARK_ERR,
    MARK_EXEC,
    MARK_OK,
    RESULT_ALT,
)
from fpbinject.core.serial_protocol import FPBProtocolError, LogDirection
from fpbinject.core.state import tool_log
from fpbinject.utils.crc import crc16_update

logger = logging.getLogger(__name__)


# Largest --timeout the device accepts (C int, milliseconds)
MAX_TIMEOUT_MS = 2**31 - 1
# seq is a 16-bit id sent as 0x%04X to keep the request line short. The device
# only remembers the last one, so a new request must not reuse it: see
# _new_seq() and the re-roll in _execute().
SEQ_SPACE = 2**16
# Seconds to wait for a command when the caller gives no timeout. Not sent to
# the device.
DEFAULT_WAIT_S = 10.0
# New ids tried when the device answers a first transmission with a replay
MAX_SEQ_REROLLS = 4

# Same ceiling as the transfer_max_retries config item
MAX_RETRIES_LIMIT = 20
DEFAULT_MAX_OUTPUT = 256 * 1024
# A single output line longer than this is flushed even without a newline
MAX_PENDING_LINE = 64 * 1024

# After a valid result line, wait this long for the closing [FLEND] only
RESULT_GRACE_S = 0.3
POLL_INTERVAL_S = 0.002

# error_code values reported to callers
ERR_NOT_SUPPORTED = "not_supported"
ERR_DEVICE_SUSPECT = "device_suspect"
ERR_REQUEST_FAILED = "request_failed"
ERR_UNKNOWN_STATE = "unknown_state"
ERR_SPAWN_FAILED = "spawn_failed"
ERR_DEVICE_ERROR = "device_error"
ERR_BUSY = "busy"

_START_RE = re.compile(
    re.escape(MARK_EXEC) + r" seq=(-?\d+) crc=0x([0-9A-Fa-f]{4})\s*$"
)
_RESULT_RE = re.compile(
    "(" + RESULT_ALT + r") EXEC seq=(-?\d+) ret=(-?\d+) crc=0x([0-9A-Fa-f]{4})"
    r"(?P<replay> replay=1)?(?: spawn failed)?\s*$"
)
_NO_RECORD_RE = re.compile(re.escape(MARK_ERR) + r" EXEC seq=(-?\d+) no record\s*$")
_MARKER_RE = re.compile(RESULT_ALT)

# Device replies that mean "the request was damaged in transit and nothing was
# executed", so the whole request may safely be sent again.
_RETRIABLE_ERRORS = ("CRC mismatch", "Invalid base64", "Invalid arguments")


class ExecArgumentError(ValueError):
    """Raised for invalid exec arguments (nothing is sent to the device)."""


# ---------------------------------------------------------------------------
# Pure helpers (also used by tests and the SDK to compute budgets)
# ---------------------------------------------------------------------------
def request_crc(seq: int, timeout_ms: int, cmd: bytes) -> int:
    """CRC of an exec request: seq + timeout + len + command bytes."""
    crc = crc16_update(0xFFFF, struct.pack("<iII", seq, timeout_ms, len(cmd)))
    return crc16_update(crc, cmd) if cmd else crc


def start_crc(seq: int) -> int:
    """CRC carried by the ``[FLEXEC]`` start line."""
    return crc16_update(0xFFFF, struct.pack("<i", seq))


def result_crc(seq: int, ret: int) -> int:
    """CRC carried by the ``EXEC ... ret=`` result line."""
    return crc16_update(0xFFFF, struct.pack("<ii", seq, ret))


def default_max_retries(device) -> int:
    """Resend budget used when the caller does not give one.

    Shares the ``transfer_max_retries`` setting with file transfer (CLI
    ``--transfer-max-retries`` / config), so one knob tunes how hard the tool
    fights a lossy serial link.
    """
    value = getattr(device, "transfer_max_retries", None)
    if isinstance(value, bool) or not isinstance(value, int):
        return DEFAULT_TRANSFER_MAX_RETRIES
    return max(0, min(value, MAX_RETRIES_LIMIT))


def worst_case_seconds(
    timeout: Optional[float], ack_timeout: float, max_retries: int
) -> float:
    """Upper bound on how long one exec call can take.

    Callers that put a time limit around the call (the HTTP route's worker
    window, the SDK's HTTP client) must allow at least this long, otherwise
    they give up while the client is still legitimately waiting. Covers the
    liveness probe, every resend, the command's own wait and the result
    recovery queries.
    """
    attempts = max_retries + 1
    wait = DEFAULT_WAIT_S if timeout is None else timeout
    return wait + 2.0 * (ack_timeout + 0.5) * attempts + 15.0


def validate_args(cmd, timeout, ack_timeout, max_retries):
    """Validate user supplied arguments.

    ``timeout`` may be None (not given): nothing is sent to the device for it
    and the caller waits DEFAULT_WAIT_S.

    Returns:
        (command bytes, timeout in milliseconds, 0 when not given)

    Raises:
        ExecArgumentError: if anything is out of range.
    """
    if not isinstance(cmd, str) or not cmd.strip():
        raise ExecArgumentError("cmd must be a non-empty string")
    if "\x00" in cmd:
        raise ExecArgumentError("cmd must not contain NUL characters")

    checked = [("ack_timeout", ack_timeout)]
    if timeout is not None:
        checked.insert(0, ("timeout", timeout))
    for name, value in checked:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ExecArgumentError(f"{name} must be a number")
        if not value > 0:
            raise ExecArgumentError(f"{name} must be greater than 0")

    timeout_ms = 0
    if timeout is not None:
        timeout_ms = int(round(timeout * 1000))
        if timeout_ms < 1 or timeout_ms > MAX_TIMEOUT_MS:
            raise ExecArgumentError(
                f"timeout out of range (max {MAX_TIMEOUT_MS // 1000} seconds)"
            )

    if (
        isinstance(max_retries, bool)
        or not isinstance(max_retries, int)
        or not 0 <= max_retries <= MAX_RETRIES_LIMIT
    ):
        raise ExecArgumentError(f"max_retries must be an integer 0-{MAX_RETRIES_LIMIT}")

    return cmd.encode("utf-8"), timeout_ms


# ---------------------------------------------------------------------------
# Response parser
# ---------------------------------------------------------------------------
class _Result:
    """A result line addressed to our request."""

    def __init__(self, ok: bool, ret: int, crc_ok: bool, replay: bool):
        self.ok = ok
        self.ret = ret
        self.crc_ok = crc_ok
        self.replay = replay


class ExecResponseParser:
    """Incremental parser for the response to one exec request (or query).

    Feed it decoded serial text. It tolerates noise around the protocol lines
    (prompt, echo of the request, a command that did not end its output with a
    newline) and ignores lines belonging to other requests.
    """

    def __init__(self, seq: int, max_output: int = DEFAULT_MAX_OUTPUT):
        self.seq = seq
        self.max_output = max_output
        self.started = False  # a start line was seen (valid or not)
        self.result: Optional[_Result] = None
        self.no_record = False  # query answered "no record"
        self.frame_error = ""  # message of a response without EXEC result line
        self.complete = False  # closing [FLEND] seen
        self.truncated = False
        self._pending = ""
        self._lines: List[str] = []
        self._size = 0
        self._unterminated = False

    # -- public -----------------------------------------------------------
    @property
    def maybe_started(self) -> bool:
        """True once a start line, or the beginning of one, has arrived."""
        return self.started or MARK_EXEC in self._pending

    def feed(self, text: str) -> None:
        self._pending += text
        while "\n" in self._pending:
            line, self._pending = self._pending.split("\n", 1)
            self._line(line.rstrip("\r"))
        # Output without any newline must not grow without bound
        if len(self._pending) > MAX_PENDING_LINE:
            line, self._pending = self._pending, ""
            self._line(line)

    def output(self) -> str:
        """Command output captured between the start line and the result."""
        lines = self._lines
        if not self.started:
            # Start line lost: drop the echo of our own request and the noise.
            lines = [ln for ln in lines if " -c exec " not in ln]
        text = "\n".join(lines)
        if lines and not self._unterminated:
            text += "\n"
        return text

    # -- internals --------------------------------------------------------
    def _add_output(self, line: str) -> None:
        if self._size >= self.max_output:
            self.truncated = True
            return
        room = self.max_output - self._size
        if len(line) + 1 > room:
            line = line[:room]
            self.truncated = True
        self._lines.append(line)
        self._size += len(line) + 1

    def _line(self, line: str) -> None:
        if self.complete:
            return

        if MARK_END in line:
            # A stray [FLEND] (e.g. from the previous command) before anything
            # of ours has shown up is just noise.
            if self.started or self.result or self.frame_error or self.no_record:
                self.complete = True
            return

        if MARK_EXEC in line:
            self._start_line(line)
            return

        m = _RESULT_RE.search(line)
        if m:
            self._result_line(line, m)
            return

        m = _NO_RECORD_RE.search(line)
        if m:
            if int(m.group(1)) == self.seq:
                self.no_record = True
            return

        marker = _MARKER_RE.search(line)
        if marker:
            # A response line we do not understand. After our start line it is
            # most likely our own result line damaged in transit; before it, it
            # is the device's reply to a request that was rejected.
            if not self.started and not self.frame_error:
                self.frame_error = line[marker.start() :].strip()
            return

        self._unterminated = False
        self._add_output(line)

    def _start_line(self, line: str) -> None:
        if self.started:
            return
        m = _START_RE.search(line)
        if m:
            seq = int(m.group(1))
            if int(m.group(2), 16) == start_crc(seq) and seq != self.seq:
                return  # intact start line of another request: stale
        # Ours, or damaged: either way the device accepted a request, so assume
        # it started and never resend (a wrong guess only costs a retry).
        self.started = True
        self._lines = []
        self._size = 0
        self._unterminated = False

    def _result_line(self, line: str, m) -> None:
        seq = int(m.group(2))
        if seq != self.seq:
            return
        ret = int(m.group(3))
        prefix = line[: m.start()]
        if prefix:
            # The command did not end its output with a newline
            self._add_output(prefix)
            self._unterminated = True
        self.result = _Result(
            ok=m.group(1) == MARK_OK,
            ret=ret,
            crc_ok=int(m.group(4), 16) == result_crc(seq, ret),
            replay=m.group("replay") is not None,
        )


# ---------------------------------------------------------------------------
# Receive side
#
# exec only adds to what is SENT. What comes back is never taken away from
# the normal receive path: nothing is flushed with reset_input_buffer() and
# nothing is logged in a different shape than the rest of the traffic.
# ---------------------------------------------------------------------------
class _SerialRx:
    """Receive side when nothing else reads the port (CLI / SDK direct mode)."""

    def __init__(self, protocol):
        self._protocol = protocol
        self._ser = protocol.device.ser
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")

    def mark(self) -> None:
        """Set aside whatever is pending: it belongs to earlier traffic.

        It is still written to the raw log, just not parsed as our response.
        """
        self.poll()

    def poll(self) -> str:
        n = self._ser.in_waiting
        if not n:
            return ""
        text = self._decoder.decode(self._ser.read(n))
        if text:
            # Exactly as received: no strip(), so line breaks and indentation
            # in the log are the device's own.
            self._protocol._log_raw(LogDirection.RX, text)
        return text


class _WorkerLogRx:
    """Receive side when the DeviceWorker owns the port (WebServer routes).

    The exec task occupies the worker thread, so the worker cannot run its
    normal RX polling. Reading the port here would bypass it (SERIAL panel,
    log file, virtual serial) and would need a flush to avoid stale bytes.
    Instead ask the worker to do its usual read-and-log step (pump_rx) and
    read the new entries back from the raw serial log.
    """

    def __init__(self, device, worker):
        self._device = device
        self._worker = worker
        self._cursor = device.raw_log_next_id

    def mark(self) -> None:
        """Start after everything already received."""
        self._worker.pump_rx()  # pending bytes go to the log as usual
        self._cursor = self._device.raw_log_next_id

    def poll(self) -> str:
        self._worker.pump_rx()
        fresh = []
        last_id = None
        for entry in reversed(self._device.raw_serial_log):
            if entry["id"] < self._cursor:
                break
            if last_id is None:
                last_id = entry["id"]
            fresh.append(entry["data"])
        if last_id is None:
            return ""
        self._cursor = last_id + 1
        return "".join(reversed(fresh))


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------
class ExecClient:
    """Runs a command on the device through the fl ``exec`` command."""

    def __init__(self, protocol):
        self.protocol = protocol
        self.device = protocol.device
        self._max_output = DEFAULT_MAX_OUTPUT
        self._rx = None
        self._seq = 0  # id of the request currently being worked on

    # -- public -----------------------------------------------------------
    def run(
        self,
        cmd: str,
        timeout: Optional[float] = None,
        ack_timeout: float = 1.0,
        max_retries: Optional[int] = None,
        max_output: int = DEFAULT_MAX_OUTPUT,
    ) -> dict:
        """Execute ``cmd`` on the device and return a result dict.

        ``timeout`` is how long to wait for the command. When it is None the
        wait is DEFAULT_WAIT_S and no ``--timeout`` is sent to the device.

        Keys: success, ret, output, replayed, started, output_truncated,
        elapsed_ms, error_code, error. Protocol-level outcomes (unknown state,
        suspect device, command too long, ...) are reported in the dict;
        ``ExecArgumentError`` is raised only for invalid arguments and
        ``FPBProtocolError`` when no serial port is open.
        """
        t0 = time.monotonic()
        self._max_output = max_output
        if max_retries is None:
            max_retries = default_max_retries(self.device)
        cmd_bytes, timeout_ms = validate_args(cmd, timeout, ack_timeout, max_retries)

        ser = self.device.ser
        if not ser:
            raise FPBProtocolError("Serial port not connected")

        wait = DEFAULT_WAIT_S if timeout is None else timeout

        # Learn once whether the device runs the fl loop (a no-op afterwards)
        self.protocol.ensure_mode()

        if self.protocol.exec_suspect_ser is ser and not self._probe_alive(ack_timeout):
            return self._fail(
                t0,
                ERR_DEVICE_SUSPECT,
                "A previous exec did not finish and the device does not answer. "
                "The command may still be running; wait for it to end or reset "
                "the device.",
            )
        self.protocol.exec_suspect_ser = None

        self._rx = self._make_rx()
        tool_log(self.device, "INFO", f"exec: {cmd}")
        outcome = self._execute(
            t0, ser, cmd_bytes, wait, timeout_ms, ack_timeout, max_retries
        )
        level = "SUCCESS" if outcome["success"] else "ERROR"
        detail = f"ret={outcome['ret']}" if outcome["success"] else outcome["error"]
        tool_log(self.device, level, f"exec seq=0x{self._seq:04X} done: {detail}")
        return outcome

    # -- request / retry loop ----------------------------------------------
    def _new_seq(self) -> int:
        """Random 16-bit request id that differs from the one used last.

        The device caches only its last seq and answers a repeated seq with the
        cached result instead of running the command. Skipping our own last
        id removes the collision within a session; a collision with an id from
        an earlier session is caught in _execute().
        """
        last = getattr(self.protocol, "exec_last_seq", None)
        seq = secrets.randbelow(SEQ_SPACE)
        while seq == last:
            seq = secrets.randbelow(SEQ_SPACE)
        return seq

    @staticmethod
    def _request_line(seq, cmd_bytes, timeout_ms) -> str:
        crc = request_crc(seq, timeout_ms, cmd_bytes)
        b64 = base64.b64encode(cmd_bytes).decode("ascii")
        timeout = f" --timeout {timeout_ms}" if timeout_ms else ""
        return f"fl -c exec -d {b64} --seq 0x{seq:04X}{timeout} -r 0x{crc:04X}"

    def _execute(
        self, t0, ser, cmd_bytes, wait, timeout_ms, ack_timeout, max_retries
    ) -> dict:
        seq = self._new_seq()
        line = self._request_line(seq, cmd_bytes, timeout_ms)
        self._seq = seq
        last_note = "no response from the device"
        # True once a transmission of the current id may have been executed
        # (no definite answer came back), so a later replay is genuine.
        may_have_run = False
        rerolls = 0
        attempt = 0

        while attempt <= max_retries:
            if attempt:
                logger.warning(f"exec seq=0x{seq:04X}: resend {attempt}/{max_retries}")
            parser = ExecResponseParser(seq, self._max_output)
            self.protocol.exec_last_seq = seq
            self._send(line)
            self._collect(parser, ack_timeout, wait)

            result = parser.result
            if (
                result is not None
                and result.crc_ok
                and result.replay
                and not may_have_run
                and not parser.started
                and rerolls < MAX_SEQ_REROLLS
            ):
                # The device already ran a request with this id although none
                # of our transmissions can have been executed: the new id
                # collided with the one cached from an earlier session and
                # nothing was run. Pick another id; this does not use up a
                # resend.
                rerolls += 1
                logger.info(f"exec seq=0x{seq:04X}: id already used, picking a new one")
                seq = self._new_seq()
                line = self._request_line(seq, cmd_bytes, timeout_ms)
                self._seq = seq
                continue

            if result is not None and result.crc_ok:
                return self._done(t0, parser, result)

            if result is not None or (parser.complete and parser.started):
                # The device ran the command (or at least started it) but the
                # result line is missing or damaged: ask for it again. A query
                # never executes anything.
                return self._recover(t0, ser, seq, parser, ack_timeout, max_retries)

            if parser.complete and parser.frame_error:
                msg = parser.frame_error
                if "No exec_cb" in msg:
                    return self._fail(
                        t0,
                        ERR_NOT_SUPPORTED,
                        "The device firmware has no exec support (exec_cb not set)",
                    )
                if any(text in msg for text in _RETRIABLE_ERRORS):
                    last_note = msg
                    attempt += 1
                    continue  # damaged in transit, nothing was executed
                return self._fail(t0, ERR_DEVICE_ERROR, msg)

            if parser.maybe_started:
                return self._unknown(t0, ser, parser, wait)

            last_note = "no response from the device"
            may_have_run = True
            attempt += 1

        return self._fail(
            t0,
            ERR_REQUEST_FAILED,
            f"Request not acknowledged after {max_retries + 1} attempt(s): {last_note}",
        )

    def _recover(self, t0, ser, seq, parser, ack_timeout, max_retries) -> dict:
        """Fetch the cached result of an executed request with a query."""
        q_crc = request_crc(seq, 0, b"")
        query = f"fl -c exec --seq 0x{seq:04X} -r 0x{q_crc:04X}"
        wait = max(ack_timeout, 0.5)

        for _ in range(max_retries + 1):
            q = ExecResponseParser(seq)
            self._send(query)
            self._collect(q, wait, wait)
            if q.result is not None and q.result.crc_ok:
                return self._done(t0, parser, q.result, replayed=True)
            if q.no_record:
                break

        return self._unknown(
            t0,
            ser,
            parser,
            None,
            "The command ran but its result could not be recovered",
        )

    # -- serial I/O ---------------------------------------------------------
    def _make_rx(self):
        worker = getattr(self.device, "worker", None)
        if (
            worker is not None
            and callable(getattr(worker, "pump_rx", None))
            and worker.is_worker_thread() is True
        ):
            return _WorkerLogRx(self.device, worker)
        return _SerialRx(self.protocol)

    def _send(self, line: str) -> None:
        """Send one request line. This is the only thing exec adds to the port."""
        # Log first: the echo is an entry of its own and must stay before the
        # point where the response starts.
        self.protocol._log_raw(LogDirection.TX, line)
        self._rx.mark()
        self.protocol._write_line(line)
        self.protocol.mark_in_fl()

    def _collect(self, parser, ack_timeout: float, run_timeout: float) -> None:
        """Read until the response is complete or a deadline passes.

        Phase one waits ``ack_timeout`` for the device to answer. As soon as a
        start line shows up the deadline moves to ``run_timeout`` from then on.
        """
        deadline = time.monotonic() + ack_timeout
        running = False
        grace = False

        while time.monotonic() < deadline:
            text = self._rx.poll()
            if not text:
                time.sleep(POLL_INTERVAL_S)
                continue

            parser.feed(text)
            if parser.complete:
                return

            now = time.monotonic()
            if parser.maybe_started and not running:
                running = True
                deadline = now + run_timeout
            if parser.result is not None and not grace:
                # The result line is in; only the closing [FLEND] is outstanding
                grace = True
                deadline = min(deadline, now + RESULT_GRACE_S)

    def _probe_alive(self, wait: float) -> bool:
        """Check that the device answers again (ping).

        ``FPBProtocol.ping`` is not usable here: it reports success for an
        empty reply.
        """
        try:
            resp = self.protocol.send_cmd(
                "-c ping",
                timeout=max(wait, 0.5),
                max_retries=0,
            )
        except Exception as e:
            logger.debug(f"exec: liveness probe failed: {e}")
            return False
        return MARK_OK in resp

    # -- result builders ----------------------------------------------------
    def _result(self, t0, success, ret=None, output="", **kw) -> dict:
        return {
            "success": success,
            "ret": ret,
            "output": output,
            "replayed": kw.get("replayed", False),
            "started": kw.get("started", False),
            "output_truncated": kw.get("truncated", False),
            "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 1),
            "error_code": kw.get("error_code", ""),
            "error": kw.get("error", ""),
        }

    def _done(self, t0, parser, result, replayed=None) -> dict:
        replayed = result.replay if replayed is None else replayed
        if result.ok:
            return self._result(
                t0,
                True,
                ret=result.ret,
                output=parser.output(),
                replayed=replayed,
                started=True,
                truncated=parser.truncated,
            )
        return self._result(
            t0,
            False,
            ret=result.ret,
            output=parser.output(),
            replayed=replayed,
            started=True,
            truncated=parser.truncated,
            error_code=ERR_SPAWN_FAILED,
            error=(
                "The device could not start the command "
                f"(errno {-result.ret} on the device)"
            ),
        )

    def _fail(self, t0, code: str, message: str) -> dict:
        return self._result(t0, False, error_code=code, error=message)

    def _unknown(self, t0, ser, parser, timeout, note: str = "") -> dict:
        """The device never reported an outcome: remember it and say so."""
        self.protocol.exec_suspect_ser = ser
        waited = f" within {timeout:g}s" if timeout else ""
        detail = note or f"The command did not finish{waited}"
        return self._result(
            t0,
            False,
            output=parser.output(),
            started=parser.maybe_started,
            truncated=parser.truncated,
            error_code=ERR_UNKNOWN_STATE,
            error=(
                f"{detail}. It may still be running or may have finished; the "
                "device has no exec timeout, so wait for it to end or reset the device."
            ),
        )
