#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for func-profiler against a scripted FakeClient.

Covers: manifest, mem/once/each report modes, statistics and 16-bit PMU
wrap handling, signature resolution (explicit/DWARF/name conventions),
trigger discipline, calls/duration stop conditions, register save/restore
on success and failure paths, and the null-ORIG calibration flow.

A fake clock replaces time.sleep/time.time so waits are instant.
"""

import importlib.util
import os
import struct
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.plugins_runtime import discover_plugins, run_plugin  # noqa: E402
from fpbinject.plugins_runtime.errors import PluginError  # noqa: E402
from fpbinject.plugins_runtime.manifest import (  # noqa: E402
    coerce_params,
    load_manifest,
)
from test_plugins_runtime import FakeClient  # noqa: E402

NAME = "func-profiler"
PLUGIN_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "plugins",
    "func-profiler",
)

DWT_CTRL = 0xE0001000
PMU_CTRL = 0xE0003E04
PMU_CNTENSET = 0xE0003C00
PMU_CNTENCLR = 0xE0003C20
EVTYPER0 = 0xE0003400
EVTYPER1 = 0xE0003404

# Fake patch-local statistic addresses announced through PFADDR.
ADDRS = {
    "cyc": 0x20001000,
    "cycmin": 0x20001004,
    "cycmax": 0x20001008,
    "i": 0x2000100C,
    "imin": 0x20001010,
    "imax": 0x20001014,
    "d": 0x20001018,
    "dmin": 0x2000101C,
    "dmax": 0x20001020,
    "n": 0x20001024,
    "inside": 0x20001028,
    "pflag": 0x2000102C,
    "wrap": 0x20001030,
    "ia": 0x20001034,
    "iamin": 0x20001038,
    "iamax": 0x2000103C,
    "da": 0x20001040,
    "damin": 0x20001044,
    "damax": 0x20001048,
    "stop": 0x2000104C,
}

# Register originals the plugin must save and restore.
ORIG_DWT_CTRL = 0x40000000
ORIG_EVTYPER0 = 0xAA
ORIG_EVTYPER1 = 0xBB


def _load_counters():
    path = os.path.join(PLUGIN_DIR, "counters.py")
    spec = importlib.util.spec_from_file_location("prof_counters_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


counters = _load_counters()


def pfaddr_line(metric_keys):
    keys = []
    for k in metric_keys:
        keys.extend([k, k + "min", k + "max"])
    keys.extend(["n", "inside", "pflag", "wrap", "stop"])
    return "PFADDR " + " ".join("%s=0x%x" % (k, ADDRS[k]) for k in keys)


class FakeClock:
    """time.time/time.sleep replacement: waits advance simulated time."""

    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += max(float(s), 0.001)


class ProfilerClient(FakeClient):
    """FakeClient extended with a scripted profiling patch.

    - inject appends the PFADDR announcement (first hit) to the serial log;
    - mem_read on the calls address advances toward ``hits`` (auto_hits);
    - mem_write(pflag, 1) appends a PFSTAT line (report=once);
    - every mem_write is logged so restore sequences can be asserted.
    """

    def __init__(
        self,
        metric_keys=("cyc", "i", "d"),
        hits=5,
        auto_hits=True,
        announce=True,
        pfstat=True,
        each=False,
        dwarf="default",
    ):
        super().__init__()
        self.metric_keys = metric_keys
        self.hits = hits
        self.auto_hits = auto_hits
        self.announce = announce
        self.pfstat = pfstat
        self.each = each
        self.dwarf = dwarf
        self.sources = []
        self.source_paths = []
        self.inject_targets = []
        self.writes = []
        self.mem[DWT_CTRL] = ORIG_DWT_CTRL
        self.mem[PMU_CTRL] = 0
        self.mem[PMU_CNTENSET] = 0
        self.mem[EVTYPER0] = ORIG_EVTYPER0
        self.mem[EVTYPER1] = ORIG_EVTYPER1
        self.mem[ADDRS["cyc"]] = 186856
        self.mem[ADDRS["cycmin"]] = 35520
        self.mem[ADDRS["cycmax"]] = 43719
        self.mem[ADDRS["i"]] = 2089
        self.mem[ADDRS["imin"]] = 400
        self.mem[ADDRS["imax"]] = 440
        self.mem[ADDRS["d"]] = 400
        self.mem[ADDRS["dmin"]] = 70
        self.mem[ADDRS["dmax"]] = 90
        self.mem[ADDRS["n"]] = 0 if auto_hits else hits
        self.on_send = self._respond

    def _respond(self, data):
        if data.startswith("fl -c "):
            self.buffer += "[FLOK] PONG\r\n[FLEND]\r\n"
        elif data.startswith("q"):
            self.buffer += "[FLEXIT]\r\n"

    def inject(self, target, source, elf=None, **kw):
        with open(source, "r", encoding="utf-8") as f:
            self.sources.append(f.read())
        self.source_paths.append(source)
        self.inject_targets.append(target)
        r = super().inject(target, source, elf=elf, **kw)
        if r.get("success") and self.announce:
            self.buffer += pfaddr_line(self.metric_keys) + "\r\n"
            if self.each:
                self.buffer += "PFCALL n=1 cyc=37000 i=410 d=80\r\n"
        return r

    def mem_read(self, addr, length, fmt="raw"):
        if self.auto_hits and addr == ADDRS["n"]:
            cur = self.mem.get(addr, 0)
            if cur < self.hits:
                self.mem[addr] = cur + 1
        return super().mem_read(addr, length, fmt=fmt)

    def mem_write(self, addr, hexdata):
        value = struct.unpack("<I", bytes.fromhex(hexdata))[0]
        self.writes.append((addr, value))
        if addr == ADDRS["pflag"] and value == 1 and self.pfstat:
            self.buffer += "PFSTAT n=5 cyc=186856 i=2089 d=400\r\n"
        return super().mem_write(addr, hexdata)

    def signature(self, elf, func):
        if self.dwarf == "default":
            return super().signature(elf, func)
        return self.dwarf


SYMS = {
    "blink_cb": {"addr": 0x08004121},
    "fl_cmd_ping": {"addr": 0x08005001},
}


def _run(fc, params=None, symbols=None):
    clock = FakeClock()
    p = {"target": "blink_cb"}
    p.update(params or {})
    with (
        patch(
            "fpbinject.core.elf_utils.get_symbols",
            return_value=SYMS if symbols is None else symbols,
        ),
        patch("fpbinject.core.elf_utils.get_symbol_candidates", return_value=[]),
        patch("time.sleep", clock.sleep),
        patch("time.time", clock.time),
    ):
        return run_plugin(NAME, p, client=fc, yes=True)


def _restore_writes():
    """Expected cleanup write sequence for metrics cycles,icache-miss,dcache-miss."""
    return [
        (PMU_CNTENCLR, 2),
        (EVTYPER1, ORIG_EVTYPER1),
        (PMU_CNTENCLR, 1),
        (EVTYPER0, ORIG_EVTYPER0),
        (PMU_CNTENSET, 0),
        (PMU_CTRL, 0),
        (DWT_CTRL, ORIG_DWT_CTRL),
    ]


class TestManifest(unittest.TestCase):
    def test_manifest_valid_and_discovered(self):
        m = load_manifest(os.path.join(PLUGIN_DIR, "plugin.json"))
        self.assertEqual(m["name"], NAME)
        self.assertEqual(m["risk"], "inject")
        self.assertIn(NAME, discover_plugins())

    def test_param_defaults(self):
        m = load_manifest(os.path.join(PLUGIN_DIR, "plugin.json"))
        p = coerce_params(m, {"target": "x"})
        self.assertEqual(p["metrics"], "cycles,icache-miss,dcache-miss")
        self.assertEqual(p["calls"], 0)
        self.assertEqual(p["duration"], 10.0)
        self.assertEqual(p["report"], "mem")
        self.assertFalse(p["calibrate"])
        self.assertEqual(p["grace"], 0.5)

    def test_confirmation_gate(self):
        fc = ProfilerClient()
        env = run_plugin(NAME, {"target": "blink_cb"}, client=fc)
        self.assertEqual(env["error_code"], "confirmation_required")
        self.assertEqual(fc.sources, [])


class TestCounters(unittest.TestCase):
    def test_parse_metrics_order_dedupe(self):
        self.assertEqual(
            counters.parse_metrics("cycles, icache-miss,cycles,dcache-access"),
            ["cycles", "icache-miss", "dcache-access"],
        )

    def test_parse_metrics_rejects_unknown_and_empty(self):
        for text in ("bogus", "", "cycles,,"):
            if text == "cycles,,":
                self.assertEqual(counters.parse_metrics(text), ["cycles"])
                continue
            with self.assertRaises(PluginError) as cm:
                counters.parse_metrics(text)
            self.assertEqual(cm.exception.code, "bad_params")

    def test_pmu_delta_mod_65536_and_wrap_suspect(self):
        self.assertEqual(counters.pmu_delta(0xFFF0, 0x0010), (0x20, False))
        self.assertEqual(counters.pmu_delta(0x0000, 0xF500), (0xF500, True))
        self.assertEqual(counters.pmu_delta(0x0010, 0x0010), (0, False))

    def test_dwt_delta_32bit_wrap(self):
        self.assertEqual(counters.dwt_delta(0xFFFFFFF0, 5), 21)

    def test_build_counters_pmu_indices(self):
        cs = counters.build_counters(["cycles", "icache-miss", "dcache-access"])
        self.assertEqual(cs[0].snap_addr, 0xE0001004)
        self.assertEqual(
            (cs[1].index, cs[1].event, cs[1].snap_addr), (0, 0x01, 0xE0003000)
        )
        self.assertEqual(
            (cs[2].index, cs[2].event, cs[2].snap_addr), (1, 0x04, 0xE0003004)
        )


class TestProfiler(unittest.TestCase):
    def test_mem_mode_stats_and_zero_extra_output(self):
        fc = ProfilerClient(hits=5)
        env = _run(fc, {"calls": 5})
        self.assertTrue(env["success"], env)
        r = env["result"]
        self.assertEqual(r["calls"], 5)
        self.assertEqual(
            r["metrics"]["cycles"],
            {"total": 186856, "avg": 37371.2, "min": 35520, "max": 43719},
        )
        self.assertEqual(r["metrics"]["icache_miss"]["total"], 2089)
        self.assertEqual(r["metrics"]["icache_miss"]["avg"], 417.8)
        self.assertEqual(r["metrics"]["dcache_miss"]["avg"], 80.0)
        self.assertEqual(r["wrap_suspect"], 0)
        self.assertIsNone(r["overhead_estimate"])
        self.assertEqual(r["report"], "mem")
        # Only the single PFADDR announcement, no PFCALL/PFSTAT traffic.
        self.assertEqual(fc.buffer.count("PFADDR"), 1)
        self.assertNotIn("PFCALL", fc.buffer)
        self.assertNotIn("PFSTAT", fc.buffer)
        self.assertEqual(fc.unpatch_calls, [0])
        self.assertFalse(os.path.exists(fc.source_paths[0]))
        # ORIG address has the Thumb bit handled in the template.
        self.assertIn("0x08004120u | 1u", fc.sources[0])
        self.assertIn(".fpb.text", fc.sources[0])

    def test_once_mode_sets_pflag_and_waits_pfstat(self):
        fc = ProfilerClient(hits=5)
        env = _run(fc, {"calls": 5, "report": "once"})
        self.assertTrue(env["success"], env)
        self.assertIn((ADDRS["pflag"], 1), fc.writes)
        self.assertIn("PFSTAT", fc.buffer)
        self.assertTrue(any(s["name"] == "pfstat" for s in env["steps"]))
        self.assertEqual(env["result"]["report"], "once")

    def test_once_mode_pfstat_timeout_is_not_fatal(self):
        fc = ProfilerClient(hits=5, pfstat=False)
        env = _run(fc, {"calls": 5, "report": "once"})
        self.assertTrue(env["success"], env)
        self.assertTrue(any(s["name"] == "pfstat_timeout" for s in env["steps"]))
        self.assertEqual(env["result"]["calls"], 5)

    def test_each_mode_emits_pfcall(self):
        fc = ProfilerClient(hits=5, each=True)
        env = _run(fc, {"calls": 5, "report": "each"})
        self.assertTrue(env["success"], env)
        self.assertIn("PFCALL", fc.buffer)
        self.assertIn("PFCALL", fc.sources[0])
        self.assertEqual(env["result"]["report"], "each")

    def test_wrap_suspect_reported(self):
        fc = ProfilerClient(hits=5)
        fc.mem[ADDRS["wrap"]] = 2
        env = _run(fc, {"calls": 5})
        self.assertTrue(env["success"], env)
        self.assertEqual(env["result"]["wrap_suspect"], 2)
        self.assertTrue(any("wrap" in n for n in env["result"]["notes"]))
        # The generated patch carries the 16-bit mask and threshold.
        self.assertIn("& 0xFFFFu", fc.sources[0])
        self.assertIn("0xF000u", fc.sources[0])

    def test_no_signature_rejected_before_any_write(self):
        fc = ProfilerClient(dwarf=None)
        env = _run(
            fc,
            {"target": "mystery_fn"},
            symbols={"mystery_fn": {"addr": 0x08002001}},
        )
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "no_signature")
        self.assertEqual(fc.writes, [])
        self.assertEqual(fc.sources, [])

    def test_cmd_convention_three_args(self):
        fc = ProfilerClient(dwarf=None, hits=5)
        env = _run(
            fc,
            {"target": "cmd_hello", "calls": 5},
            symbols={"cmd_hello": {"addr": 0x08003001}},
        )
        self.assertTrue(env["success"], env)
        self.assertIn("int cmd_hello(void* vtbl, int argc, char** argv)", fc.sources[0])
        self.assertIn("ORIG(vtbl, argc, argv)", fc.sources[0])

    def test_fl_cmd_convention_two_args(self):
        fc = ProfilerClient(dwarf=None, hits=5)
        env = _run(fc, {"target": "fl_cmd_ping", "calls": 5})
        self.assertTrue(env["success"], env)
        self.assertIn("int fl_cmd_ping(void* a0, void* a1)", fc.sources[0])

    def test_explicit_signature_wins_over_dwarf(self):
        fc = ProfilerClient(hits=5)
        env = _run(
            fc,
            {"calls": 5, "signature": "int (*)(void*, int, char**)"},
        )
        self.assertTrue(env["success"], env)
        self.assertIn("void* a0, int a1, char** a2", fc.sources[0])
        self.assertIn("ORIG(a0, a1, a2)", fc.sources[0])

    def test_dwarf_named_params_forwarded(self):
        fc = ProfilerClient(
            hits=5, dwarf="int blink_cb(void *vtbl, int argc, char **argv)"
        )
        env = _run(fc, {"calls": 5})
        self.assertTrue(env["success"], env)
        self.assertIn("void * vtbl", fc.sources[0])
        self.assertIn("ORIG(vtbl, argc, argv)", fc.sources[0])

    def test_trigger_starting_with_fl_rejected(self):
        fc = ProfilerClient()
        env = _run(fc, {"trigger": "fl -c ping"})
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "bad_params")
        self.assertEqual(fc.sources, [])
        self.assertEqual(fc.writes, [])
        self.assertEqual(fc.exec_calls, [])

    def test_trigger_exec_runs_plain_nsh_command(self):
        fc = ProfilerClient(hits=5)
        env = _run(fc, {"calls": 5, "trigger": "echo go"})
        self.assertTrue(env["success"], env)
        self.assertIn("echo go", fc.exec_calls)
        self.assertTrue(any(s["name"] == "trigger" for s in env["steps"]))

    def test_trigger_provokes_first_hit_before_announce_wait(self):
        # Regression: the target only hits when the trigger runs, so the
        # trigger must execute BEFORE waiting for the first announcement.
        class TriggerOnlyClient(ProfilerClient):
            def __init__(self):
                super().__init__(announce=False, auto_hits=False, hits=1)

            def exec_cmd(self, cmd, timeout=10):
                if cmd == "usleep 1000":
                    self.buffer += pfaddr_line(self.metric_keys) + "\r\n"
                return super().exec_cmd(cmd, timeout=timeout)

        fc = TriggerOnlyClient()
        syms = dict(SYMS, cmd_usleep={"addr": 0x08006001})
        env = _run(
            fc,
            {"target": "cmd_usleep", "calls": 1, "trigger": "usleep 1000"},
            symbols=syms,
        )
        self.assertTrue(env["success"], env)
        self.assertEqual(env["result"]["calls"], 1)
        self.assertIn("usleep 1000", fc.exec_calls)

    def test_calibrate_without_fle_nd_reply(self):
        # Regression: the null-ORIG wrapper replaces fl_cmd_ping's responder,
        # so ping prints no [FLOK]/[FLEND]; calibration must not wait for it.
        class NullOrigClient(ProfilerClient):
            def _respond(self, data):
                if data.startswith("q"):
                    self.buffer += "[FLEXIT]\r\n"

        fc = NullOrigClient()
        env = _run(fc, {"target": "fl_cmd_ping", "calls": 5, "calibrate": True})
        self.assertTrue(env["success"], env)
        self.assertIsNotNone(env["result"]["overhead_estimate"])

    def test_cleanup_sets_stop_flag(self):
        fc = ProfilerClient(hits=2)
        env = _run(fc, {"calls": 2})
        self.assertTrue(env["success"], env)
        self.assertIn((ADDRS["stop"], 1), fc.writes)

    def test_duration_stop(self):
        fc = ProfilerClient(hits=3)
        env = _run(fc, {"calls": 0, "duration": 10.0})
        self.assertTrue(env["success"], env)
        self.assertEqual(env["result"]["calls"], 3)

    def test_calls_stop(self):
        fc = ProfilerClient(hits=5)
        env = _run(fc, {"calls": 5, "duration": 3600.0})
        self.assertTrue(env["success"], env)
        self.assertEqual(env["result"]["calls"], 5)

    def test_cleanup_restores_pmu_and_dwt_originals(self):
        fc = ProfilerClient(hits=5)
        env = _run(fc, {"calls": 5})
        self.assertTrue(env["success"], env)
        # Setup: RMW DWT enable, then per-PMU EVTYPER/CNTENSET/CTRL writes.
        self.assertEqual(
            fc.writes[:7],
            [
                (DWT_CTRL, ORIG_DWT_CTRL | 1),
                (EVTYPER0, 0x01),
                (PMU_CNTENSET, 1),
                (PMU_CTRL, 3),
                (EVTYPER1, 0x03),
                (PMU_CNTENSET, 2),
                (PMU_CTRL, 3),
            ],
        )
        # Cleanup tail: exact restore sequence, unpatch happened first.
        self.assertEqual(fc.writes[-7:], _restore_writes())
        self.assertEqual(fc.unpatch_calls, [0])

    def test_inject_failed_still_restores_counters(self):
        fc = ProfilerClient()
        fc.inject_results = [{"success": False, "error": "DebugMonitor init failed"}]
        env = _run(fc, {"calls": 5})
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "inject_failed")
        self.assertEqual(fc.writes[-7:], _restore_writes())
        self.assertEqual(fc.unpatch_calls, [])
        self.assertFalse(os.path.exists(fc.source_paths[0]))

    def test_never_called_timeout_hints_trigger_and_cleans_up(self):
        fc = ProfilerClient(announce=False)
        env = _run(fc, {"calls": 5})
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "timeout")
        self.assertIn("trigger", env["error"])
        # No announcement -> no inside address, but unpatch + restore still run.
        self.assertEqual(fc.unpatch_calls, [0])
        self.assertEqual(fc.writes[-7:], _restore_writes())

    def test_unsafe_cleanup_does_not_mask_result(self):
        fc = ProfilerClient(hits=5)
        fc.mem[ADDRS["inside"]] = 1  # a thread stays inside the patch
        env = _run(fc, {"calls": 5})
        self.assertTrue(env["success"], env)
        self.assertEqual(env["result"]["calls"], 5)
        self.assertEqual(fc.unpatch_calls, [])  # never freed while inside
        self.assertTrue(any(s["name"] == "cleanup_error" for s in env["steps"]))
        # Counter restore still ran after the failed unpatch.
        self.assertEqual(fc.writes[-7:], _restore_writes())

    def test_calibrate_null_orig_flow(self):
        fc = ProfilerClient(hits=5, auto_hits=False)
        fc.mem[ADDRS["cyc"]] = 1000
        fc.inject_results = [
            {"success": True, "slot": 0},
            {"success": True, "slot": 1},
        ]
        env = _run(fc, {"calls": 5, "calibrate": True})
        self.assertTrue(env["success"], env)
        self.assertEqual(env["result"]["overhead_estimate"], 200.0)
        self.assertEqual(fc.inject_targets, ["fl_cmd_ping", "blink_cb"])
        self.assertEqual(len(fc.sources), 2)
        self.assertNotIn("ORIG(", fc.sources[0])  # null-ORIG calibration
        self.assertIn("ORIG(", fc.sources[1])
        # Five pings, all through fl_oneshot raw transactions, never exec.
        self.assertEqual(fc.sent.count("fl -c ping\r"), 5)
        self.assertEqual(fc.exec_calls, [])
        self.assertEqual(fc.unpatch_calls, [0, 1])

    def test_calibrate_requires_cycles(self):
        fc = ProfilerClient(metric_keys=("i", "d"))
        env = _run(fc, {"metrics": "icache-miss,dcache-miss", "calibrate": True})
        self.assertFalse(env["success"])
        self.assertEqual(env["error_code"], "bad_params")

    def test_bad_metrics_and_report_rejected(self):
        fc = ProfilerClient()
        env = _run(fc, {"metrics": "bogus"})
        self.assertEqual(env["error_code"], "bad_params")
        env = _run(fc, {"report": "loud"})
        self.assertEqual(env["error_code"], "bad_params")
        self.assertEqual(fc.sources, [])

    def test_all_five_metrics_supported(self):
        fc = ProfilerClient(metric_keys=("cyc", "i", "d", "ia", "da"), hits=5)
        fc.mem[ADDRS["ia"]] = 5000
        fc.mem[ADDRS["da"]] = 9000
        env = _run(
            fc,
            {
                "calls": 5,
                "metrics": "cycles,icache-miss,dcache-miss,icache-access,dcache-access",
            },
        )
        self.assertTrue(env["success"], env)
        m = env["result"]["metrics"]
        self.assertEqual(m["icache_access"]["avg"], 1000.0)
        self.assertEqual(m["dcache_access"]["avg"], 1800.0)


class TestAnnouncementRobustness(unittest.TestCase):
    """C.2.3: PFADDR must be a complete, key-complete line; no bare KeyError."""

    def _plugin(self):
        path = os.path.join(PLUGIN_DIR, "plugin.py")
        spec = importlib.util.spec_from_file_location("prof_plugin_ann", path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m

    def _ctx(self, fc):
        from fpbinject.plugins_runtime.context import PluginContext

        return PluginContext(fc, {}, stream=open(os.devnull, "w"))

    def test_complete_line_accepted(self):
        plug = self._plugin()
        cnts = counters.build_counters(["cycles"])
        fc = ProfilerClient()
        fc.buffer = pfaddr_line(["cyc"]) + "\r\n"
        clock = FakeClock()
        with patch("time.time", clock.time), patch("time.sleep", clock.sleep):
            addrs, _ = plug._read_announcement(
                self._ctx(fc), 0, 2.0, plug._required_keys(cnts)
            )
        self.assertIn("n", addrs)
        self.assertIn("stop", addrs)

    def test_partial_line_times_out_deterministic(self):
        plug = self._plugin()
        cnts = counters.build_counters(["cycles"])
        fc = ProfilerClient()
        fc.buffer = "PFADDR cyc=0x1 cycmin=0x2"  # truncated, no newline, missing keys
        clock = FakeClock()
        from fpbinject.plugins_runtime.errors import PluginError

        with patch("time.time", clock.time), patch("time.sleep", clock.sleep):
            with self.assertRaises(PluginError) as cm:
                plug._read_announcement(
                    self._ctx(fc), 0, 2.0, plug._required_keys(cnts)
                )
        self.assertEqual(cm.exception.code, "timeout")


if __name__ == "__main__":
    unittest.main()
