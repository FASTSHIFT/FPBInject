#!/usr/bin/env python3
# MIT License
# Copyright (c) 2025 - 2026 _VIFEXTech
"""
Host-side cost of a transfer must not depend on how much was already moved.

A large download used to slow down steadily: both download loops did
``data += chunk`` on ``bytes``, which copies everything received so far on
every chunk. These tests pin the fix (a ``bytearray`` accumulator) without a
device.

The scaling tests compare the time for N chunks with the time for 4N chunks.
Linear cost gives a ratio near 4, the old quadratic cost near 16. The limit
sits in between with wide margin, and the best of several runs is used so one
slow run on a busy machine does not fail the test.
"""

import base64
import json
import os
import random
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from flask import Flask  # noqa: E402
from fpbinject.app.routes.transfer import bp  # noqa: E402
from fpbinject.core.file_transfer import FileTransfer  # noqa: E402
from fpbinject.utils.crc import crc16, crc16_update  # noqa: E402

# Linear is 4, quadratic is 16 (4x the data, 4x the chunks).
RATIO_LIMIT = 9.0
REPEATS = 3


def _best_of(fn, repeats=REPEATS):
    best = float("inf")
    for _ in range(repeats):
        t0 = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - t0)
    return best


class _DownloadStub:
    """A FileTransfer whose device answers instantly with ``n_chunks`` chunks."""

    @staticmethod
    def make(n_chunks, chunk):
        ft = FileTransfer(Mock(), download_chunk_size=len(chunk))
        total = n_chunks * len(chunk)
        sent = {"n": 0}

        def fread(size, current_offset=None):
            if sent["n"] >= n_chunks:
                return True, b"", "EOF"
            sent["n"] += 1
            return True, chunk, f"Read {len(chunk)} bytes"

        ft.fstat = lambda path: (True, {"size": total, "type": "file"})
        ft.fopen = lambda path, mode: (True, "ok")
        ft.fclose = lambda: (True, "ok")
        ft.fread = fread
        # the whole-file CRC exchange is not what is measured here
        ft._verify_crc_with_retry = lambda *a, **k: (True, total, 0, "")
        return ft


class TestFileTransferDownloadLoop(unittest.TestCase):
    def test_multi_chunk_content_and_type(self):
        """Many differently sized chunks come back as one exact ``bytes``."""
        rng = random.Random(5)
        pieces = [
            bytes(rng.getrandbits(8) for _ in range(rng.randint(1, 300)))
            for _ in range(200)
        ]
        ft = FileTransfer(Mock(), download_chunk_size=300)
        queue = list(pieces)
        total = sum(len(p) for p in pieces)

        def fread(size, current_offset=None):
            if not queue:
                return True, b"", "EOF"
            piece = queue.pop(0)
            return True, piece, "ok"

        ft.fstat = lambda path: (True, {"size": total, "type": "file"})
        ft.fopen = lambda path, mode: (True, "ok")
        ft.fclose = lambda: (True, "ok")
        ft.fread = fread
        ft._verify_crc_with_retry = lambda *a, **k: (True, total, 0, "")
        progress = []

        ok, data, _msg = ft.download("/f", progress_cb=lambda d, t: progress.append(d))

        self.assertTrue(ok)
        self.assertIs(type(data), bytes)
        self.assertEqual(data, b"".join(pieces))
        self.assertEqual(len(progress), len(pieces))
        self.assertEqual(progress, sorted(progress))
        self.assertEqual(progress[-1], total)

    def test_cost_does_not_grow_with_downloaded_size(self):
        chunk = bytes(512)  # the real chunk size: many small chunks, not few big ones

        def run(n):
            ft = _DownloadStub.make(n, chunk)
            ok, data, _ = ft.download("/f")
            self.assertTrue(ok)
            self.assertEqual(len(data), n * len(chunk))

        small = _best_of(lambda: run(4000))  # 2 MB
        large = _best_of(lambda: run(16000))  # 8 MB
        self.assertLess(
            large / small,
            RATIO_LIMIT,
            f"4x the data took {large / small:.1f}x as long "
            f"({small * 1000:.0f} ms -> {large * 1000:.0f} ms)",
        )


class TestDownloadRouteLoop(unittest.TestCase):
    """The Web UI download (SSE route) has its own loop; same checks."""

    def setUp(self):
        self.app = Flask(__name__)
        self.app.config["TESTING"] = True
        self.app.register_blueprint(bp, url_prefix="/api")
        self.client = self.app.test_client()
        device = Mock()
        device.download_chunk_size = 64
        device.upload_chunk_size = 64
        device.transfer_max_retries = 3
        device.file_txn_lock = threading.Lock()
        device.file_txn_active = None
        patches = [
            patch("fpbinject.app.routes.transfer.state"),
            patch("fpbinject.app.routes.transfer._get_helpers"),
            patch(
                "fpbinject.app.routes.transfer.run_in_device_worker",
                side_effect=lambda dev, func, timeout=10.0: (func(), True)[1],
            ),
            patch(
                "fpbinject.app.routes.transfer.with_fl_exit",
                side_effect=lambda f, **k: f,
            ),
        ]
        mocks = [p.start() for p in patches]
        self.addCleanup(lambda: [p.stop() for p in patches])
        mocks[0].device = device
        mocks[1].return_value = (Mock(), Mock(), Mock(), Mock(), lambda: Mock())

    def _ft(self, n_chunks, chunk):
        ft = Mock()
        ft.download_chunk_size = len(chunk)
        total = n_chunks * len(chunk)
        sent = {"n": 0}

        def fread(size, current_offset=None):
            if sent["n"] >= n_chunks:
                return True, b"", "EOF"
            sent["n"] += 1
            return True, chunk, "ok"

        ft.fstat.return_value = (True, {"size": total, "type": "file"})
        ft.fopen.return_value = (True, "ok")
        ft.fclose.return_value = (True, "ok")
        ft.fread.side_effect = fread
        crc = 0xFFFF
        for _ in range(n_chunks):
            crc = crc16_update(crc, chunk)
        ft.fcrc.return_value = (True, total, crc)
        ft.get_stats.return_value = {"packet_loss_rate": 0.0}
        return ft, total

    def _download(self, ft):
        with patch("fpbinject.app.routes.transfer._get_file_transfer", return_value=ft):
            response = self.client.post(
                "/api/transfer/download",
                json={"remote_path": "/data/f.bin"},
                content_type="application/json",
            )
            body = response.get_data(as_text=True)
        events = [
            json.loads(line[6:])
            for line in body.split("\n")
            if line.startswith("data: ")
        ]
        return [e for e in events if e.get("type") == "result"][-1]

    def test_multi_chunk_content(self):
        rng = random.Random(3)
        pieces = [bytes(rng.getrandbits(8) for _ in range(97)) for _ in range(40)]
        ft = Mock()
        ft.download_chunk_size = 97
        total = sum(len(p) for p in pieces)
        queue = list(pieces)
        ft.fstat.return_value = (True, {"size": total, "type": "file"})
        ft.fopen.return_value = (True, "ok")
        ft.fclose.return_value = (True, "ok")
        ft.fread.side_effect = lambda size, current_offset=None: (
            (True, queue.pop(0), "ok") if queue else (True, b"", "EOF")
        )
        ft.fcrc.return_value = (True, total, crc16(b"".join(pieces)))
        ft.get_stats.return_value = {"packet_loss_rate": 0.0}

        result = self._download(ft)

        self.assertTrue(result["success"], result)
        self.assertEqual(base64.b64decode(result["data"]), b"".join(pieces))
        self.assertEqual(result["size"], total)

    def test_cost_does_not_grow_with_downloaded_size(self):
        chunk = bytes(512)

        def run(n):
            ft, total = self._ft(n, chunk)
            self.assertTrue(self._download(ft)["success"])

        small = _best_of(lambda: run(4000))  # 2 MB
        large = _best_of(lambda: run(16000))  # 8 MB
        self.assertLess(
            large / small,
            RATIO_LIMIT,
            f"4x the data took {large / small:.1f}x as long "
            f"({small * 1000:.0f} ms -> {large * 1000:.0f} ms)",
        )


if __name__ == "__main__":
    unittest.main()
