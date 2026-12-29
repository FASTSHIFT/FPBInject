#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for mpu-guard (injected-programmer implementation).

Models the injected fl_cmd_ping programmer: inject succeeds, the first ping
announces the mailbox, and a ping with mb_op set applies the MPU update. Covers
occupancy discipline (free-region pick, never overwrite in-use), hazard guards
(NULL page / vector table), size/alignment validation, install readback, remove
(disable region + drain/unpatch programmer), fault status, and overlap warning.
"""

import os
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.plugins_runtime import run_plugin  # noqa: E402
from test_plugins_runtime import FakeClient  # noqa: E402

NAME = "mpu-guard"
MPU_TYPE = 0xE000ED90
MPU_CTRL = 0xE000ED94
MPU_RNR = 0xE000ED98
MPU_RBAR = 0xE000ED9C
MPU_RASR = 0xE000EDA0
CFSR = 0xE000ED28
VTOR = 0x20004000
MB = {
    "op": 0x20001000,
    "region": 0x20001004,
    "rbar": 0x20001008,
    "rasr": 0x2000100C,
    "done": 0x20001010,
    "inside": 0x20001014,
    "stop": 0x20001018,
}
SYMS = {"fl_cmd_ping": {"addr": 0x08001001}}


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += max(float(s), 0.001)


MPUMB = (
    "MPUMB op=0x%x region=0x%x rbar=0x%x rasr=0x%x done=0x%x inside=0x%x stop=0x%x"
    % (
        MB["op"],
        MB["region"],
        MB["rbar"],
        MB["rasr"],
        MB["done"],
        MB["inside"],
        MB["stop"],
    )
)


class MpuClient(FakeClient):
    def __init__(self, enabled=range(6)):
        super().__init__()
        self.rnr = 15
        self.writes = []
        self.unpatch_calls = []
        self.injected = []
        self.programmer = False
        self.announced = False
        self.fault = {CFSR: 0, 0xE000ED2C: 0, 0xE000ED34: 0, 0xE000ED38: 0}
        self.regions = {}
        for i in range(16):
            self.regions[i] = (
                {"rbar": 0x68000000 + i * 0x1000, "rasr": 1 | (4 << 1)}
                if i in enabled
                else {"rbar": 0, "rasr": 0}
            )
        for a in MB.values():
            self.mem[a] = 0
        self.on_send = self._respond

    def _respond(self, data):
        if data.startswith("fl -c ping"):
            if self.programmer:
                if not self.announced:
                    self.announced = True
                    self.buffer += MPUMB + "\r\n"
                op = self.mem.get(MB["op"], 0)
                if op:
                    reg = self.mem.get(MB["region"], 0)
                    self.regions[reg]["rbar"] = self.mem.get(MB["rbar"], 0)
                    self.regions[reg]["rasr"] = self.mem.get(MB["rasr"], 0)
                    self.mem[MB["done"]] = op
                    self.mem[MB["op"]] = 0
            self.buffer += "[FLOK] PONG\r\n[FLEND]\r\n"
        elif data.startswith("q"):
            self.buffer += "[FLEXIT]\r\n"

    def inject(self, target, source, elf=None, **kw):
        with open(source) as f:
            self.injected.append(f.read())
        self.programmer = True
        self.announced = False
        return {"success": True, "slot": 0}

    def unpatch(self, comp=0, all=False):
        self.unpatch_calls.append(comp)
        self.programmer = False
        return {"success": True}

    def mem_read(self, addr, length, fmt="raw"):
        if addr == MPU_TYPE:
            v = 0x1000
        elif addr == MPU_CTRL:
            v = 0x5
        elif addr == 0xE000ED08:
            v = VTOR
        elif addr == MPU_RNR:
            v = self.rnr
        elif addr == MPU_RBAR:
            v = self.regions[self.rnr]["rbar"]
        elif addr == MPU_RASR:
            v = self.regions[self.rnr]["rasr"]
        elif addr in self.fault:
            v = self.fault[addr]
        else:
            v = self.mem.get(addr, 0)
        return {"success": True, "data": struct.pack("<I", v).hex()}

    def mem_write(self, addr, hexdata):
        v = struct.unpack("<I", bytes.fromhex(hexdata))[0]
        self.writes.append((addr, v))
        if addr == MPU_RNR:
            self.rnr = v
        elif addr == MPU_RBAR:
            self.regions[self.rnr]["rbar"] = v
        elif addr == MPU_RASR:
            self.regions[self.rnr]["rasr"] = v
        else:
            self.mem[addr] = v
        return {"success": True}


class TestMpuGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        self.clock = FakeClock()
        for pt in (
            patch("fpbinject.core.elf_utils.get_symbols", return_value=SYMS),
            patch("fpbinject.core.elf_utils.get_symbol_candidates", return_value=[]),
            patch("time.time", self.clock.time),
            patch("time.sleep", self.clock.sleep),
        ):
            pt.start()
            self.addCleanup(pt.stop)

    def _run(self, fc, params=None):
        p = {"session_dir": self.dir}
        p.update(params or {})
        return run_plugin(NAME, p, client=fc, yes=True)

    def _install(self, fc, **kw):
        p = {"action": "install", "addr": "0x20000000", "size": 32}
        p.update(kw)
        return self._run(fc, p)

    def test_inventory(self):
        env = self._run(MpuClient(), {"action": "inventory"})
        self.assertTrue(env["success"], env)
        self.assertEqual(env["result"]["free"], list(range(6, 16)))

    def test_install_picks_free_region_and_programs(self):
        fc = MpuClient()
        env = self._install(fc)
        self.assertTrue(env["success"], env)
        self.assertEqual(env["result"]["region"], 6)
        self.assertTrue(fc.regions[6]["rasr"] & 1)
        self.assertEqual(fc.regions[0]["rasr"], 1 | (4 << 1))  # untouched
        self.assertTrue(fc.injected)  # programmer injected
        self.assertIn((MB["op"], 1), fc.writes)  # install op issued
        sid = env["result"]["id"]
        self.assertTrue(os.path.exists(os.path.join(self.dir, sid + ".json")))

    def test_install_explicit_free_region(self):
        env = self._install(MpuClient(), region=9)
        self.assertTrue(env["success"], env)
        self.assertEqual(env["result"]["region"], 9)

    def test_install_refuses_in_use_region(self):
        env = self._install(MpuClient(), region=0)
        self.assertEqual(env["error_code"], "unsafe_state")

    def test_install_no_free_region(self):
        env = self._install(MpuClient(enabled=range(16)))
        self.assertEqual(env["error_code"], "no_slots")

    def test_invalid_size(self):
        for size in (33, 16, 0):
            env = self._install(MpuClient(), size=size)
            self.assertEqual(env["error_code"], "bad_params", size)

    def test_misaligned_addr(self):
        env = self._install(MpuClient(), addr="0x20000004", size=32)
        self.assertEqual(env["error_code"], "bad_params")

    def test_null_page_refused_unless_forced(self):
        env = self._install(MpuClient(), addr="0x0", size=32)
        self.assertEqual(env["error_code"], "unsafe_state")
        env = self._install(MpuClient(), addr="0x0", size=32, force=True)
        self.assertTrue(env["success"], env)

    def test_no_access_over_vector_table_refused(self):
        env = self._install(
            MpuClient(), addr="0x20004000", size=1024, access="no-access"
        )
        self.assertEqual(env["error_code"], "unsafe_state")
        self.assertIn("vector table", env["error"])

    def test_read_write_over_vector_table_allowed(self):
        env = self._install(
            MpuClient(), addr="0x20004000", size=1024, access="read-write"
        )
        self.assertTrue(env["success"], env)

    def test_remove_disables_region_and_unpatches_programmer(self):
        fc = MpuClient()
        sid = self._install(fc)["result"]["id"]
        env = self._run(fc, {"action": "remove", "id": sid})
        self.assertTrue(env["success"], env)
        self.assertEqual(fc.regions[6]["rasr"], 0)
        self.assertIn((MB["op"], 2), fc.writes)  # remove op issued
        self.assertEqual(fc.unpatch_calls, [0])  # programmer drained + unpatched
        self.assertIn((MB["stop"], 1), fc.writes)  # stop flag set before unpatch
        self.assertFalse(os.path.exists(os.path.join(self.dir, sid + ".json")))

    def test_status_decodes_fault_regs(self):
        fc = MpuClient()
        sid = self._install(fc)["result"]["id"]
        fc.fault[CFSR] = 0x82
        env = self._run(fc, {"action": "status", "id": sid})
        self.assertTrue(env["success"], env)
        self.assertTrue(env["result"]["enabled"])
        self.assertTrue(env["result"]["memmanage_fault"])

    def test_overlap_warning(self):
        fc = MpuClient(enabled=list(range(6)) + [6])
        fc.regions[6] = {"rbar": 0x20000000, "rasr": 1 | (4 << 1)}
        env = self._install(fc, addr="0x20000000", size=32)  # auto picks 7, overlaps 6
        self.assertTrue(env["success"], env)
        self.assertEqual(env["result"]["region"], 7)
        self.assertTrue(any(s["name"] == "overlap_warning" for s in env["steps"]))

    def test_server_mismatch_rejected(self):
        fc = MpuClient()
        fc.base_url = "http://127.0.0.1:5599"
        sid = self._install(fc)["result"]["id"]
        fc.base_url = "http://127.0.0.1:5598"
        env = self._run(fc, {"action": "status", "id": sid})
        self.assertEqual(env["error_code"], "bad_params")

    def test_bad_params(self):
        fc = MpuClient()
        for params in (
            {"action": "bogus"},
            {"action": "install"},
            {"action": "status", "id": "mg-00000000"},
            {"action": "remove", "id": "../../etc/passwd"},
            {"action": "install", "addr": "0x20000000", "size": 32, "access": "wild"},
        ):
            env = self._run(fc, params)
            self.assertEqual(env["error_code"], "bad_params", params)

    def test_list_sessions(self):
        fc = MpuClient()
        self._install(fc)
        self._install(fc, addr="0x20001000", size=32)
        env = self._run(fc, {"action": "list"})
        self.assertEqual(env["result"]["count"], 2)

    def test_status_null_mmfar_when_no_fault(self):
        fc = MpuClient()
        sid = self._install(fc)["result"]["id"]
        env = self._run(fc, {"action": "status", "id": sid})
        self.assertFalse(env["result"]["memmanage_fault"])
        self.assertIsNone(env["result"]["mmfar"])
        self.assertIsNone(env["result"]["bfar"])

    def test_readonly_inventory_skips_yes(self):
        env = run_plugin(NAME, {"action": "inventory"}, client=MpuClient(), yes=False)
        self.assertTrue(env["success"], env)

    def test_session_dir_fallback_on_readonly(self):
        import os as _os

        real = _os.makedirs

        def fake(path, *a, **k):
            if ".fpbinject" in str(path) and "mpu-sessions" in str(path):
                raise OSError("read-only")
            return real(path, *a, **k)

        # default session_dir (home mpu-sessions) so the fallback path is hit
        with patch("os.makedirs", side_effect=fake):
            env = run_plugin(
                NAME,
                {"action": "install", "addr": "0x20000000", "size": 32},
                client=MpuClient(),
                yes=True,
            )
        self.assertTrue(env["success"], env)
        self.assertTrue(any(s["name"] == "session_dir_fallback" for s in env["steps"]))


if __name__ == "__main__":
    unittest.main()
