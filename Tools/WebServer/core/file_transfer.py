#!/usr/bin/env python3

# MIT License
# Copyright (c) 2025 - 2026 _VIFEXTech

"""
File transfer module for FPBInject Web Server.

Provides file upload/download functionality between PC and embedded device
via serial port using the func_loader file transfer protocol.
"""

import base64
import logging
import re
import struct
from typing import Callable, Optional, Tuple, List, Dict, Any

from fpbinject.core.config_schema import (
    DEFAULT_DOWNLOAD_CHUNK_SIZE,
    DEFAULT_TRANSFER_MAX_RETRIES,
    DEFAULT_UPLOAD_CHUNK_SIZE,
)
from fpbinject.core.fl_markers import MARK_ERR, MARK_OK
from fpbinject.utils.crc import crc16, crc16_update

logger = logging.getLogger(__name__)

# Download repair: compare per segment, then per piece of a differing segment,
# and read again only the pieces that differ
REPAIR_SEGMENT = 32 * 1024
REPAIR_PIECE = 2 * 1024
REPAIR_ROUNDS = 3


def _sanitize_path(path: str) -> str:
    """Validate a path for the fl command line.

    The device tokenizer (fl_stream_parse_line) only understands ``"..."``
    quoting -- it strips quotes and splits on unquoted whitespace, with NO
    backslash escaping. Consequently:

    - CR/LF would break the line protocol.
    - A double quote cannot be represented unambiguously (there is no escape
      mechanism on the device), so paths containing ``"`` are rejected rather
      than silently corrupted. Escaping it here (e.g. ``\\"``) does not help:
      the device keeps the backslash and mis-toggles quote state, which then
      fails the CRC-over-path check.

    Returns the path unchanged (no mutation) when valid; raises ValueError
    otherwise. Not mutating the path keeps the CRC input identical to what the
    device parses.
    """
    if "\r" in path or "\n" in path:
        raise ValueError("Path contains control characters")
    if '"' in path:
        raise ValueError(
            "Path contains a double quote, which the device cannot represent"
        )
    return path


def _format_path_arg(path: str) -> str:
    """Format a path argument for the fl command line.

    Wrap in double quotes when the path contains any character the device
    tokenizer treats as a separator (space or tab); otherwise pass it bare.
    The device strips the wrapping quotes, recovering the exact path.
    """
    if " " in path or "\t" in path:
        return f'"{path}"'
    return path


class FileTransfer:
    """File transfer handler for device communication."""

    # Aliases of the schema defaults (single source of truth: config_schema).
    DEFAULT_UPLOAD_CHUNK_SIZE = DEFAULT_UPLOAD_CHUNK_SIZE
    DEFAULT_DOWNLOAD_CHUNK_SIZE = DEFAULT_DOWNLOAD_CHUNK_SIZE
    DEFAULT_MAX_RETRIES = DEFAULT_TRANSFER_MAX_RETRIES

    # Longest wait for the reply to one command. A reply normally arrives in
    # milliseconds; the wait only matters when the command was lost on its way
    # to the device, and then all of it is dead time. Long enough for a reply
    # of about 1 KB on a link down to 19200 baud, plus margin.
    DEFAULT_CMD_TIMEOUT = 1.0

    # Extra wait for a reply whose size is known: this many times the time it
    # needs on the wire (8N1 = 10 bits per byte). The base wait above absorbs
    # latency and jitter; this part only grows on a slow link or a big reply.
    REPLY_WIRE_MARGIN = 2.0
    # An fread reply is the chunk in base64 plus the echoed command line and
    # the "[FLOK] FREAD <n> bytes crc=0x.... data=" ... "[FLEND]" framing.
    FREAD_REPLY_OVERHEAD = 96

    def __init__(
        self,
        fpb_inject,
        upload_chunk_size: int = DEFAULT_UPLOAD_CHUNK_SIZE,
        download_chunk_size: int = DEFAULT_DOWNLOAD_CHUNK_SIZE,
        max_retries: int = DEFAULT_MAX_RETRIES,
        log_callback: Callable[[str], None] = None,
    ):
        """
        Initialize file transfer handler.

        Args:
            fpb_inject: FPBInject instance for device communication
            upload_chunk_size: Size of data chunks for upload
                (default: config_schema.DEFAULT_UPLOAD_CHUNK_SIZE)
            download_chunk_size: Size of data chunks for download
                (default: config_schema.DEFAULT_DOWNLOAD_CHUNK_SIZE)
            max_retries: Maximum retry attempts for transfer
                (default: config_schema.DEFAULT_TRANSFER_MAX_RETRIES)
            log_callback: Optional callback for logging transfer events to UI
        """
        self.fpb = fpb_inject
        self.upload_chunk_size = upload_chunk_size
        self.download_chunk_size = download_chunk_size
        self.max_retries = max_retries
        self.log_callback = log_callback

        # A reply may be missing or late: see _send_cmd / FPBProtocol.resync
        self._desync = False
        self._resyncs = 0

        # Transfer statistics
        self.stats = {
            "total_chunks": 0,
            "retry_count": 0,
            "crc_errors": 0,
            "timeout_errors": 0,
            "other_errors": 0,
        }

    def _log(self, message: str):
        """Log message to both logger and UI callback."""
        logger.info(message)
        if self.log_callback:
            self.log_callback(message)

    def reset_stats(self):
        """Reset transfer statistics."""
        self.stats = {
            "total_chunks": 0,
            "retry_count": 0,
            "crc_errors": 0,
            "timeout_errors": 0,
            "other_errors": 0,
        }

    def get_stats(self) -> dict:
        """Get transfer statistics including packet loss rate."""
        stats = self.stats.copy()
        total = stats["total_chunks"]
        retries = stats["retry_count"]
        if total > 0:
            # Packet loss rate = retries / (total + retries) * 100
            stats["packet_loss_rate"] = round(retries / (total + retries) * 100, 2)
        else:
            stats["packet_loss_rate"] = 0.0
        return stats

    def _resync(self) -> None:
        """Flush late replies of earlier commands (``FPBProtocol.resync``)."""
        fn = getattr(self.fpb, "resync", None)
        ok = fn() if callable(fn) else True
        self._resyncs += 1
        if ok is False:
            self._log("[WARN] transfer: device did not answer the resync barrier")
            logger.warning("resync barrier got no answer")
            return
        self._desync = False
        self._log(f"[WARN] transfer: resynced with the device ({self._resyncs})")

    @staticmethod
    def _reply_problem(response: str, expect: Optional[str]) -> str:
        """Why ``response`` cannot be the answer to the last command ("" if it can).

        It needs exactly one outcome marker and, with ``expect``, a matching
        text after ``[FLOK]``; anything else may be a late reply of an earlier
        command.
        """
        has_ok = MARK_OK in response
        has_err = MARK_ERR in response
        if not has_ok and not has_err:
            return "no reply"
        if has_ok and has_err:
            return "mixed replies"
        if has_ok and expect:
            body = response.rsplit(MARK_OK, 1)[1]
            if not re.search(expect, body):
                return "reply does not belong to this command"
        return ""

    def _reply_timeout(self, reply_bytes: int) -> float:
        """Command timeout for a reply of about ``reply_bytes`` bytes.

        ``DEFAULT_CMD_TIMEOUT`` plus ``REPLY_WIRE_MARGIN`` times the time the
        reply needs at the configured baud rate. Without a usable baud rate
        (none configured, not a number) it is just the base timeout.
        """
        baud = getattr(getattr(self.fpb, "device", None), "baudrate", None)
        if isinstance(baud, bool) or not isinstance(baud, (int, float)) or baud <= 0:
            return self.DEFAULT_CMD_TIMEOUT
        wire_s = reply_bytes * 10 / baud
        return self.DEFAULT_CMD_TIMEOUT + self.REPLY_WIRE_MARGIN * wire_s

    def _send_cmd(
        self,
        cmd: str,
        timeout: float = DEFAULT_CMD_TIMEOUT,
        no_protocol_retry: bool = False,
        expect: Optional[str] = None,
    ) -> Tuple[bool, str]:
        """
        Send a command to device and get response.

        Success needs a positive ``[FLOK]``. After a reply that leaves the
        reply stream in doubt (none, mixed, or not for this command) the next
        command starts with a resync barrier.

        Args:
            cmd: Command string to send
            timeout: Response timeout in seconds
            no_protocol_retry: If True, disable protocol-level retry (for fread/fwrite)
            expect: Regex the text after ``[FLOK]`` must match

        Returns:
            Tuple of (success, response_message)
        """
        if self._desync:
            self._resync()
        ok, response = self.fpb.send_fl_cmd(
            cmd, timeout=timeout, max_retries=0 if no_protocol_retry else 3
        )
        problem = self._reply_problem(response, expect)
        if problem:
            self._desync = True
            if ok:
                ok = False
                response = f"{problem}: {response[-120:]}"
        return ok, response

    def fopen(self, path: str, mode: str = "r") -> Tuple[bool, str]:
        """
        Open a file on device.

        Args:
            path: File path on device
            mode: Open mode ("r", "w", "a", "rw")

        Returns:
            Tuple of (success, message)
        """
        path = _sanitize_path(path)
        crc = crc16_update(0xFFFF, path.encode("utf-8"))
        crc = crc16_update(crc, mode.encode("utf-8"))
        cmd = f"fl -c fopen --path {_format_path_arg(path)} -m {mode} -r 0x{crc:04X}"
        return self._send_cmd(cmd)

    def _seek_for_retry(self, offset: int, op: str, attempts: int = 1) -> bool:
        """Put the device's file position back to ``offset`` before a resend.

        A seek that did not land must not be ignored: the resend would read or
        write at the wrong place and still pass its chunk CRC. Seeking is
        idempotent. The callers' retry loop (``max_retries``) repeats a failed
        seek; ``attempts`` is for callers without such a loop.
        """
        reply = ""
        for n in range(1, attempts + 1):
            ok, reply = self.fseek(offset, 0)
            if ok:
                return True
            self._log(
                f"[WARN] {op}: fseek to {offset} not confirmed "
                f"({n}/{attempts}): {reply[-100:]!r}"
            )
        logger.error(f"{op}: cannot reposition to {offset}: {reply[-100:]!r}")
        return False

    def fwrite(
        self, data: bytes, max_retries: int = None, current_offset: int = None
    ) -> Tuple[bool, str]:
        """
        Write data to open file on device with retry support.

        Args:
            data: Data bytes to write
            max_retries: Maximum retry attempts (default: self.max_retries)
            current_offset: Current file offset for seek on retry (optional)

        Returns:
            Tuple of (success, message)
        """
        if max_retries is None:
            max_retries = self.max_retries

        b64_data = base64.b64encode(data).decode("ascii")
        crc = crc16(data)
        cmd = f"fl -c fwrite -d {b64_data} -r {crc}"
        self.stats["total_chunks"] += 1
        data_len = len(data)

        for attempt in range(max_retries + 1):
            # On retry, seek back to the correct position
            if attempt > 0:
                self.stats["retry_count"] += 1
                if current_offset is not None:
                    log_msg = f"[WARN] fwrite: retry {attempt}/{max_retries}, offset={current_offset}, len={data_len}"
                    self._log(log_msg)
                    logger.warning(
                        f"fwrite retry {attempt}/{max_retries}, seeking to offset {current_offset}"
                    )
                    if not self._seek_for_retry(current_offset, "fwrite"):
                        # writing at an unknown position would corrupt the file
                        self.stats["other_errors"] += 1
                        if attempt < max_retries:
                            continue
                        return False, f"Cannot reposition to offset {current_offset}"

            success, response = self._send_cmd(
                cmd,
                no_protocol_retry=True,
                expect=rf"FWRITE\s+{data_len}\s+bytes",
            )
            if success:
                return True, response

            # Check if it's a CRC mismatch (retryable)
            if "CRC mismatch" in response and attempt < max_retries:
                log_msg = f"[WARN] fwrite: CRC mismatch at offset={current_offset}, len={data_len}, retry {attempt + 1}/{max_retries}"
                self._log(log_msg)
                logger.warning(
                    f"fwrite CRC mismatch, retry {attempt + 1}/{max_retries}"
                )
                self.stats["crc_errors"] += 1
                continue

            if attempt < max_retries:
                self.stats["other_errors"] += 1
                continue

            return False, response

        return False, "Max retries exceeded"

    def fread(
        self, size: int = None, max_retries: int = None, current_offset: int = None
    ) -> Tuple[bool, bytes, str]:
        """
        Read data from open file on device with retry support.

        Args:
            size: Maximum bytes to read (default: download_chunk_size)
            max_retries: Maximum retry attempts (default: self.max_retries)
            current_offset: Current file offset for seek on retry (optional)

        Returns:
            Tuple of (success, data_bytes, message)
        """
        if size is None:
            size = self.download_chunk_size
        if max_retries is None:
            max_retries = self.max_retries

        cmd = f"fl -c fread -l {size}"
        self.stats["total_chunks"] += 1

        for attempt in range(max_retries + 1):
            # On retry, seek back to the correct position
            if attempt > 0:
                self.stats["retry_count"] += 1
                if current_offset is not None:
                    log_msg = f"[WARN] fread: retry {attempt}/{max_retries}, offset={current_offset}, len={size}"
                    self._log(log_msg)
                    logger.warning(
                        f"fread retry {attempt}/{max_retries}, seeking to offset {current_offset}"
                    )
                    if not self._seek_for_retry(current_offset, "fread"):
                        # the data would come from the wrong place with a valid CRC
                        self.stats["other_errors"] += 1
                        if attempt < max_retries:
                            continue
                        return (
                            False,
                            b"",
                            f"Cannot reposition to offset {current_offset}",
                        )

            success, response = self._send_cmd(
                cmd,
                timeout=self._reply_timeout(size * 4 // 3 + self.FREAD_REPLY_OVERHEAD),
                no_protocol_retry=True,
            )

            if not success:
                if attempt < max_retries:
                    log_msg = f"[WARN] fread: timeout at offset={current_offset}, len={size}, retry {attempt + 1}/{max_retries}"
                    self._log(log_msg)
                    logger.warning(f"fread failed, retry {attempt + 1}/{max_retries}")
                    self.stats["timeout_errors"] += 1
                    continue
                return False, b"", response

            # Parse response: [FLOK] FREAD <n> bytes crc=0x<crc> data=<base64>
            # or: [FLOK] FREAD 0 bytes EOF
            match = re.search(
                r"FREAD\s+(\d+)\s+bytes(?:\s+crc=0x([0-9A-Fa-f]+)\s+data=(\S+))?",
                response,
            )
            if not match:
                if "EOF" in response:
                    return True, b"", "EOF"
                if attempt < max_retries:
                    logger.warning(
                        f"fread invalid response, retry {attempt + 1}/{max_retries}"
                    )
                    self.stats["other_errors"] += 1
                    continue
                return False, b"", f"Invalid response: {response}"

            nbytes = int(match.group(1))
            if nbytes == 0:
                return True, b"", "EOF"

            crc_str = match.group(2)
            b64_data = match.group(3)

            if not b64_data:
                if attempt < max_retries:
                    logger.warning(f"fread no data, retry {attempt + 1}/{max_retries}")
                    self.stats["other_errors"] += 1
                    continue
                return False, b"", "No data in response"

            try:
                data = base64.b64decode(b64_data)
            except Exception as e:
                if attempt < max_retries:
                    logger.warning(
                        f"fread base64 error, retry {attempt + 1}/{max_retries}: {e}"
                    )
                    self.stats["other_errors"] += 1
                    continue
                return False, b"", f"Base64 decode error: {e}"

            # Verify CRC
            if crc_str:
                expected_crc = int(crc_str, 16)
                actual_crc = crc16(data)
                if expected_crc != actual_crc:
                    if attempt < max_retries:
                        log_msg = f"fread CRC mismatch: expected 0x{expected_crc:04X}, got 0x{actual_crc:04X}, at offset={current_offset}, len={len(data)}, retry {attempt + 1}/{max_retries}"
                        self._log("[WARN] fread: " + log_msg)
                        logger.warning(log_msg)
                        self.stats["crc_errors"] += 1
                        continue
                    return (
                        False,
                        b"",
                        f"CRC mismatch: expected 0x{expected_crc:04X}, got 0x{actual_crc:04X}",
                    )

            return True, data, f"Read {len(data)} bytes"

        return False, b"", "Max retries exceeded"

    def fclose(self) -> Tuple[bool, str]:
        """
        Close open file on device.

        Returns:
            Tuple of (success, message)
        """
        return self._send_cmd("fl -c fclose")

    # Response format: [FLOK] FCRC offset=<off> size=<n> crc=0x<XXXX>
    # offset= is echoed back by firmware so the host can detect a corrupted
    # request (the fcrc request args -a/-l/-r are NOT CRC-protected on the wire,
    # because -r is repurposed as the chained-CRC init value).
    _FCRC_RE = re.compile(r"FCRC\s+offset=(\d+)\s+size=(\d+)\s+crc=0x([0-9A-Fa-f]+)")

    def _fcrc_call(
        self, offset: int, length: int, init_crc: Optional[int]
    ) -> Tuple[bool, int, int, int]:
        """
        Perform a single fcrc exchange with the device and validate the echo.

        The fcrc request parameters (offset/length via -a/-l and the chained
        init CRC via -r) travel over the wire without their own integrity
        check. Under high packet loss a corrupted-but-parseable request can
        make the device seek to the wrong offset or read the wrong length and
        still return a well-formed [FLOK] FCRC line, which would silently fail
        the whole-file verification. To guard against this we require the
        device to echo back the offset it actually used and reject any reply
        whose offset/size do not match what we requested, retrying the
        exchange instead of trusting a bad result.

        Args:
            offset: Start offset requested (bytes from beginning)
            length: Number of bytes requested for this chunk
            init_crc: Chained CRC init value, or None for the initial 0xFFFF

        Returns:
            Tuple of (success, echoed_offset, chunk_size, crc)
        """
        if init_crc is None:
            cmd = f"fl -c fcrc -a {offset} -l {length}"
        else:
            cmd = f"fl -c fcrc -a {offset} -l {length} -r 0x{init_crc:04X}"

        last_msg = ""
        for attempt in range(self.max_retries + 1):
            if attempt > 0:
                self.stats["retry_count"] += 1
            success, response = self._send_cmd(cmd)
            if not success:
                last_msg = response
                if attempt < self.max_retries:
                    self.stats["timeout_errors"] += 1
                    continue
                return False, 0, 0, 0

            match = self._FCRC_RE.search(response)
            if not match:
                last_msg = response
                if attempt < self.max_retries:
                    self.stats["other_errors"] += 1
                    continue
                return False, 0, 0, 0

            echoed_offset = int(match.group(1))
            chunk_size = int(match.group(2))
            crc = int(match.group(3), 16)

            # The device echoes the offset it actually seeked to; if it does
            # not match our request, the request args were corrupted in
            # transit. A short chunk (chunk_size < length) is legitimate only
            # at EOF, so anything larger than requested is also rejected.
            if echoed_offset != offset or chunk_size > length:
                log_msg = (
                    f"fcrc echo mismatch: requested offset={offset} len={length}, "
                    f"device replied offset={echoed_offset} size={chunk_size}, "
                    f"retry {attempt + 1}/{self.max_retries}"
                )
                self._log("[WARN] fcrc: " + log_msg)
                logger.warning(log_msg)
                if attempt < self.max_retries:
                    self.stats["crc_errors"] += 1
                    continue
                return False, 0, 0, 0

            return True, echoed_offset, chunk_size, crc

        logger.error(f"fcrc failed after retries: {last_msg}")
        return False, 0, 0, 0

    def fcrc(self, size: int = 0) -> Tuple[bool, int, int]:
        """
        Calculate CRC of open file on device using chunked reads.

        Splits the CRC calculation into chunks to avoid watchdog timeout
        on large files. Each chunk is processed by the device and the
        intermediate CRC is chained to the next call.

        Requires firmware with chunked fcrc support (offset= response format).

        Args:
            size: Number of bytes to calculate CRC for (0 = entire file)

        Returns:
            Tuple of (success, size, crc)
        """
        FCRC_CHUNK = 32 * 1024  # 32KB per chunk to avoid watchdog timeout

        # For small files or unspecified size, use single call
        if 0 < size <= FCRC_CHUNK:
            ok, _echoed, chunk_size, crc = self._fcrc_call(0, size, None)
            if not ok:
                return False, 0, 0
            return True, chunk_size, crc

        # Chunked CRC for large files
        offset = 0
        crc = 0xFFFF
        total_read = 0
        remaining = size if size > 0 else 0x7FFFFFFF  # Large default

        while remaining > 0:
            chunk = min(FCRC_CHUNK, remaining)
            # Pass current CRC as init value via -r (None for the first chunk)
            init_crc = None if (offset == 0 and crc == 0xFFFF) else crc
            ok, _echoed, chunk_size, crc = self._fcrc_call(offset, chunk, init_crc)
            if not ok:
                return False, 0, 0

            total_read += chunk_size
            offset += chunk_size
            remaining -= chunk_size

            # EOF reached
            if chunk_size < chunk:
                break

        return True, total_read, crc

    def fseek(self, offset: int, whence: int = 0) -> Tuple[bool, str]:
        """
        Seek to position in open file on device.

        Args:
            offset: Offset in bytes
            whence: 0=SEEK_SET (from start), 1=SEEK_CUR (from current), 2=SEEK_END (from end)

        Returns:
            Tuple of (success, message)
        """
        crc = crc16_update(0xFFFF, struct.pack("<i", offset))
        cmd = f"fl -c fseek -a {offset} -r 0x{crc:04X}"
        return self._send_cmd(cmd, expect=rf"FSEEK\s+{offset}\b")

    def fstat(self, path: str) -> Tuple[bool, Dict[str, Any]]:
        """
        Get file status on device.

        Args:
            path: File path on device

        Returns:
            Tuple of (success, stat_dict)
            stat_dict contains: size, mtime, type
        """
        path = _sanitize_path(path)
        crc = crc16_update(0xFFFF, path.encode("utf-8"))
        cmd = f"fl -c fstat --path {_format_path_arg(path)} -r 0x{crc:04X}"
        success, response = self._send_cmd(cmd)

        if not success:
            return False, {"error": response}

        # Parse: [FLOK] FSTAT <path> size=<n> mtime=<t> type=<file|dir>
        # Path may contain spaces, so match everything before "size="
        match = re.search(
            r"FSTAT\s+(.+?)\s+size=(\d+)\s+mtime=(\d+)\s+type=(\w+)", response
        )
        if not match:
            return False, {"error": f"Invalid response: {response}"}

        return True, {
            "size": int(match.group(2)),
            "mtime": int(match.group(3)),
            "type": match.group(4),
        }

    def flist(self, path: str) -> Tuple[bool, List[Dict[str, Any]]]:
        """
        List directory contents on device.

        Args:
            path: Directory path on device

        Returns:
            Tuple of (success, entries_list)
            Each entry contains: name, type, size
        """
        path = _sanitize_path(path)
        crc = crc16_update(0xFFFF, path.encode("utf-8"))
        cmd = f"fl -c flist --path {_format_path_arg(path)} -r 0x{crc:04X}"
        success, response = self._send_cmd(cmd, timeout=5.0)

        if not success:
            return False, []

        entries = []
        lines = response.strip().split("\n")

        for line in lines:
            line = line.strip()
            # Parse: D <name> or F <name> <size>
            if line.startswith("D "):
                name = line[2:].strip()
                entries.append({"name": name, "type": "dir", "size": 0})
            elif line.startswith("F "):
                parts = line[2:].strip().rsplit(" ", 1)
                if len(parts) == 2:
                    name, size_str = parts
                    try:
                        size = int(size_str)
                    except ValueError:
                        size = 0
                else:
                    name = parts[0]
                    size = 0
                entries.append({"name": name, "type": "file", "size": size})

        return True, entries

    def fremove(self, path: str) -> Tuple[bool, str]:
        """
        Remove a file on device.

        Args:
            path: File path to remove

        Returns:
            Tuple of (success, message)
        """
        path = _sanitize_path(path)
        crc = crc16_update(0xFFFF, path.encode("utf-8"))
        cmd = f"fl -c fremove --path {_format_path_arg(path)} -r 0x{crc:04X}"
        return self._send_cmd(cmd)

    def fmkdir(self, path: str) -> Tuple[bool, str]:
        """
        Create a directory on device.

        Args:
            path: Directory path to create

        Returns:
            Tuple of (success, message)
        """
        path = _sanitize_path(path)
        crc = crc16_update(0xFFFF, path.encode("utf-8"))
        cmd = f"fl -c fmkdir --path {_format_path_arg(path)} -r 0x{crc:04X}"
        return self._send_cmd(cmd)

    def frename(self, old_path: str, new_path: str) -> Tuple[bool, str]:
        """
        Rename a file or directory on device.

        Args:
            old_path: Current path
            new_path: New path

        Returns:
            Tuple of (success, message)
        """
        old_path = _sanitize_path(old_path)
        new_path = _sanitize_path(new_path)
        crc = crc16_update(0xFFFF, old_path.encode("utf-8"))
        crc = crc16_update(crc, new_path.encode("utf-8"))
        cmd = f"fl -c frename --path {_format_path_arg(old_path)} --newpath {_format_path_arg(new_path)} -r 0x{crc:04X}"
        return self._send_cmd(cmd)

    def _verify_crc_with_retry(
        self,
        remote_path: str,
        expected_crc: int,
        expected_size: int,
        stop_when_stable: bool = False,
    ) -> Tuple[bool, int, int, str]:
        """
        Verify the whole-file CRC on device, retrying the entire exchange.

        Reopens the file read-only, runs fcrc, and closes it. Because every
        data chunk was already CRC-verified per-chunk during fwrite/fread, a
        whole-file CRC/size mismatch here is far more likely caused by a
        corrupted fcrc verification exchange (its -a/-l/-r request args are not
        integrity-protected on the wire) than by actually-bad data on storage.
        So we retry the whole verification before declaring failure, instead of
        failing a transfer whose data is already known good.

        Args:
            remote_path: File path on device to verify
            expected_crc: Locally computed CRC-16 of the data
            expected_size: Expected byte count
            stop_when_stable: Stop once two attempts in a row see the same wrong
                size/CRC: the device content is stable, asking again is useless

        Returns:
            Tuple of (ok, dev_size, dev_crc, reason). On failure, reason is
            "unavailable" (could not obtain a device CRC) or "mismatch"
            (device CRC/size disagreed on every attempt).
        """
        last_size = 0
        last_crc = 0
        for attempt in range(self.max_retries + 1):
            if attempt > 0:
                self.stats["retry_count"] += 1
                self._log(
                    f"[WARN] verify: whole-file CRC retry {attempt}/{self.max_retries}"
                )

            success, msg = self.fopen(remote_path, "r")
            if not success:
                logger.warning(f"verify reopen failed: {msg}")
                if attempt < self.max_retries:
                    continue
                return False, 0, 0, "unavailable"

            ok, dev_size, dev_crc = self.fcrc(expected_size)
            self.fclose()  # Always close regardless of CRC result

            if not ok:
                if attempt < self.max_retries:
                    continue
                return False, 0, 0, "unavailable"

            stable = (dev_size, dev_crc) == (last_size, last_crc) and attempt > 0
            last_size, last_crc = dev_size, dev_crc
            if dev_size == expected_size and dev_crc == expected_crc:
                return True, dev_size, dev_crc, ""
            if stop_when_stable and stable:
                self._log("[WARN] verify: same mismatch twice, the device file differs")
                break

            # Data is already known good chunk-by-chunk, so a whole-file
            # mismatch most likely means the verification exchange itself was
            # corrupted. Retry the whole verify before giving up.
            log_msg = (
                f"whole-file CRC/size mismatch: expected size={expected_size} "
                f"crc=0x{expected_crc:04X}, device size={dev_size} "
                f"crc=0x{dev_crc:04X}, retry {attempt + 1}/{self.max_retries}"
            )
            self._log("[WARN] verify: " + log_msg)
            logger.warning(log_msg)

        return False, last_size, last_crc, "mismatch"

    def upload(
        self,
        local_data: bytes,
        remote_path: str,
        progress_cb: Optional[Callable[[int, int], None]] = None,
    ) -> Tuple[bool, str]:
        """
        Upload data to a file on device.

        Args:
            local_data: Data bytes to upload
            remote_path: Destination path on device
            progress_cb: Optional callback(uploaded_bytes, total_bytes)

        Returns:
            Tuple of (success, message)
        """
        total_size = len(local_data)

        # Open file for writing
        success, msg = self.fopen(remote_path, "w")
        if not success:
            return False, f"Failed to open file: {msg}"

        try:
            uploaded = 0
            while uploaded < total_size:
                chunk = local_data[uploaded : uploaded + self.upload_chunk_size]
                # Pass current offset for seek on retry
                success, msg = self.fwrite(chunk, current_offset=uploaded)
                if not success:
                    self.fclose()
                    return False, f"Write failed at offset {uploaded}: {msg}"

                uploaded += len(chunk)
                if progress_cb:
                    progress_cb(uploaded, total_size)

            # Close file first to flush data to storage
            success, msg = self.fclose()
            if not success:
                return False, f"Failed to close file: {msg}"

            # Verify CRC after close: reopen read-only for safe verification.
            # Retries the whole verify exchange so a corrupted (not integrity-
            # protected) fcrc request cannot fail an already-good transfer.
            if total_size > 0:
                expected_crc = crc16(local_data)
                ok, dev_size, dev_crc, reason = self._verify_crc_with_retry(
                    remote_path, expected_crc, total_size
                )

                if reason == "unavailable":
                    self._log(
                        "[WARN] upload: CRC verification failed: could not get device CRC"
                    )
                    logger.warning("Failed to get device CRC for verification")
                elif not ok and dev_size != total_size:
                    return (
                        False,
                        f"Size mismatch: expected {total_size}, device has {dev_size}",
                    )
                elif not ok:
                    return (
                        False,
                        f"CRC mismatch: expected 0x{expected_crc:04X}, device has 0x{dev_crc:04X}",
                    )
                else:
                    self._log(f"[SUCCESS] upload: CRC verified: 0x{dev_crc:04X}")
                    logger.info(f"Upload CRC verified: 0x{dev_crc:04X}")

            return True, f"Uploaded {total_size} bytes to {remote_path}"

        except Exception as e:
            logger.exception(f"Upload exception at offset {uploaded}: {e}")
            try:
                self.fclose()
            except Exception as close_err:
                logger.error(f"Error closing file after exception: {close_err}")
            return False, f"Upload error: {e}"

    def _piece_matches(self, data: bytes, offset: int, length: int) -> Optional[bool]:
        """Does the device's CRC of ``[offset, offset+length)`` equal the local one?

        None if the device could not be asked.
        """
        end = min(offset + length, len(data))
        ok, _echoed, size, crc = self._fcrc_call(offset, end - offset, None)
        if not ok:
            return None
        return size == end - offset and crc == crc16(data[offset:end])

    def find_bad_ranges(self, data: bytes) -> Optional[List[Tuple[int, int]]]:
        """Ranges of the open device file that differ from ``data``.

        Uses ``fcrc -a/-l`` on segments, then on pieces of the segments that
        differ. None if the device could not be asked.
        """
        bad: List[Tuple[int, int]] = []
        for seg in range(0, len(data), REPAIR_SEGMENT):
            match = self._piece_matches(data, seg, REPAIR_SEGMENT)
            if match is None:
                return None
            if match:
                continue
            for piece in range(seg, min(seg + REPAIR_SEGMENT, len(data)), REPAIR_PIECE):
                match = self._piece_matches(data, piece, REPAIR_PIECE)
                if match is None:
                    return None
                if not match:
                    bad.append((piece, min(REPAIR_PIECE, len(data) - piece)))
        return bad

    def _reread(self, buf: bytearray, offset: int, length: int) -> bool:
        """Read ``[offset, offset+length)`` of the open device file into ``buf``."""
        if not self._seek_for_retry(offset, "repair", self.max_retries + 1):
            return False
        pos, end = offset, offset + length
        while pos < end:
            want = min(self.download_chunk_size, end - pos)
            ok, chunk, _msg = self.fread(want, current_offset=pos)
            if not ok or not chunk or len(chunk) > want:
                return False
            buf[pos : pos + len(chunk)] = chunk
            pos += len(chunk)
        return True

    def repair_download(
        self, data: bytes, remote_path: Optional[str] = None
    ) -> Tuple[bool, bytes, str]:
        """Read again only the parts of a download that differ from the device.

        Chunk CRCs prove a chunk arrived intact, not that it came from the right
        place. After a whole-file mismatch, fix what differs instead of
        fetching the file again.

        Args:
            data: What was downloaded (same length as the device file)
            remote_path: Opened (and closed) here; None if the file is open

        Returns:
            Tuple of (ok, data, message)
        """
        buf = bytearray(data)
        if remote_path is not None:
            ok, msg = self.fopen(remote_path, "r")
            if not ok:
                return False, data, f"Failed to reopen for repair: {msg}"
        try:
            for rnd in range(1, REPAIR_ROUNDS + 1):
                bad = self.find_bad_ranges(bytes(buf))
                if bad is None:
                    return False, data, "device did not answer the segment CRCs"
                if not bad:
                    return True, bytes(buf), f"repaired in {rnd - 1} round(s)"
                self._log(
                    f"[WARN] repair: {len(bad)} range(s) differ from the device "
                    f"(first at {bad[0][0]}), reading them again, round {rnd}"
                )
                for offset, length in bad:
                    if not self._reread(buf, offset, length):
                        return False, data, f"could not re-read offset {offset}"
            if self.find_bad_ranges(bytes(buf)) == []:
                return True, bytes(buf), f"repaired in {REPAIR_ROUNDS} round(s)"
            return False, data, "ranges still differ after repair"
        finally:
            if remote_path is not None:
                self.fclose()

    def download(
        self,
        remote_path: str,
        progress_cb: Optional[Callable[[int, int], None]] = None,
        cancel_event=None,
    ) -> Tuple[bool, bytes, str]:
        """
        Download a file from device.

        Args:
            remote_path: Source path on device
            progress_cb: Optional callback(downloaded_bytes, total_bytes)
            cancel_event: Optional threading.Event; when set, the download
                aborts between chunks, closes the file, and returns a
                "Cancelled" message. Lets a caller (or a disconnected client)
                stop a long transfer instead of running it to completion.

        Returns:
            Tuple of (success, data_bytes, message)
        """

        def _cancelled():
            return cancel_event is not None and cancel_event.is_set()

        # Get file size first
        success, stat = self.fstat(remote_path)
        if not success:
            return False, b"", f"Failed to stat file: {stat.get('error', 'unknown')}"

        total_size = stat.get("size", 0)
        if stat.get("type") == "dir":
            return False, b"", "Cannot download directory"

        # Open file for reading
        success, msg = self.fopen(remote_path, "r")
        if not success:
            return False, b"", f"Failed to open file: {msg}"

        try:
            # bytearray: `bytes += chunk` copies everything downloaded so far
            # on every chunk, so the transfer slows down as the file grows.
            buf = bytearray()
            current_offset = 0
            while True:
                if _cancelled():
                    self.fclose()
                    return False, b"", "Cancelled"

                # Pass current offset for seek on retry
                success, chunk, msg = self.fread(
                    self.download_chunk_size, current_offset=current_offset
                )
                if not success:
                    self.fclose()
                    return False, b"", f"Read failed: {msg}"

                if msg == "EOF" or len(chunk) == 0:
                    break

                buf += chunk
                current_offset += len(chunk)
                if progress_cb:
                    progress_cb(len(buf), total_size)

            data = bytes(buf)

            # Close file first, then verify CRC by reopening read-only
            success, msg = self.fclose()
            if not success:
                return False, b"", f"Failed to close file: {msg}"

            # Verify CRC after close: reopen read-only for safe verification.
            # Retries the whole verify exchange so a corrupted (not integrity-
            # protected) fcrc request cannot fail an already-good transfer.
            if len(data) > 0:
                local_crc = crc16(data)
                ok, dev_size, dev_crc, reason = self._verify_crc_with_retry(
                    remote_path, local_crc, len(data), stop_when_stable=True
                )

                if reason == "unavailable":
                    self._log(
                        "[WARN] download: CRC verification failed: could not get device CRC"
                    )
                    logger.warning("Failed to get device CRC for verification")
                elif not ok:
                    fixed, repaired, why = self.repair_download(data, remote_path)
                    if not fixed:
                        return (
                            False,
                            b"",
                            f"CRC mismatch: local 0x{local_crc:04X}, "
                            f"device 0x{dev_crc:04X} (repair failed: {why})",
                        )
                    data = repaired
                    self._log(f"[SUCCESS] download: repaired, {why}")
                else:
                    self._log(f"[SUCCESS] download: CRC verified: 0x{dev_crc:04X}")
                    logger.info(f"Download CRC verified: 0x{dev_crc:04X}")

            return True, data, f"Downloaded {len(data)} bytes from {remote_path}"

        except Exception as e:
            logger.exception(f"Download exception at offset {current_offset}: {e}")
            try:
                self.fclose()
            except Exception as close_err:
                logger.error(f"Error closing file after exception: {close_err}")
            return False, b"", f"Download error: {e}"
