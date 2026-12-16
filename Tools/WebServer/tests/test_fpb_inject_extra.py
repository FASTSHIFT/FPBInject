#!/usr/bin/env python3
"""Additional tests for fpb_inject.py (delegation, slot logic, inject error paths)."""

import os
import sys
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.core.state import DeviceState  # noqa: E402
from fpbinject.fpb_inject import FPBInject  # noqa: E402

MOD = "fpbinject.fpb_inject"


class FpbTestCase(unittest.TestCase):
    def setUp(self):
        self.device = DeviceState()
        self.device.ser = Mock()
        self.device.ser.isOpen.return_value = True
        self.device.ser.in_waiting = 0
        self.fpb = FPBInject(self.device)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.elf = os.path.join(self.tmp.name, "app.elf")
        with open(self.elf, "wb") as f:
            f.write(b"\x7fELF")


class TestDelegation(FpbTestCase):
    def test_fix_veneer_thumb_bits_forwards_toolchain(self):
        self.fpb._toolchain_path = "/opt/tc/bin"
        with patch(f"{MOD}.compiler_utils.fix_veneer_thumb_bits") as fix:
            fix.return_value = b"fixed"
            out = self.fpb._fix_veneer_thumb_bits(b"raw", 0x20000000, "/a.elf", True)
        self.assertEqual(out, b"fixed")
        fix.assert_called_once_with(b"raw", 0x20000000, "/a.elf", "/opt/tc/bin", True)

    def test_is_response_complete_uses_protocol(self):
        with patch.object(
            self.fpb._protocol, "_is_response_complete", return_value=True
        ) as check:
            self.assertTrue(self.fpb._is_response_complete("[OK]", "fl --cmd ping"))
        check.assert_called_once_with("[OK]", "fl --cmd ping")

    def test_enable_patch_uses_protocol(self):
        with patch.object(
            self.fpb._protocol, "enable_patch", return_value=(True, "enabled")
        ) as enable:
            self.assertEqual(self.fpb.enable_patch(2, False, True), (True, "enabled"))
        enable.assert_called_once_with(2, False, True)

    def test_memory_access_uses_protocol_with_progress_callback(self):
        cb = Mock()
        with patch.object(
            self.fpb._protocol, "read_memory", return_value=(b"\x01", "ok")
        ) as read:
            self.assertEqual(self.fpb.read_memory(0x20000000, 1, cb), (b"\x01", "ok"))
        read.assert_called_once_with(0x20000000, 1, cb)
        with patch.object(
            self.fpb._protocol, "write_memory", return_value=(True, "ok")
        ) as write:
            self.assertEqual(
                self.fpb.write_memory(0x20000000, b"\x02", cb), (True, "ok")
            )
        write.assert_called_once_with(0x20000000, b"\x02", cb)

    def test_elf_helpers_pass_toolchain_path(self):
        self.fpb._toolchain_path = "/opt/tc/bin"
        with patch(
            f"{MOD}.elf_utils.disassemble_function", return_value=(True, "d")
        ) as d:
            self.assertEqual(
                self.fpb.disassemble_function("/a.elf", "main"), (True, "d")
            )
        d.assert_called_once_with("/a.elf", "main", "/opt/tc/bin")
        with patch(f"{MOD}.elf_utils.get_signature", return_value="int main()") as s:
            self.assertEqual(self.fpb.get_signature("/a.elf", "main"), "int main()")
        s.assert_called_once_with("/a.elf", "main", "/opt/tc/bin")

    def test_compiler_helpers_forward_arguments(self):
        with patch(f"{MOD}.compiler_utils.parse_dep_file_for_compile_command") as dep:
            dep.return_value = "gcc -c x.c"
            self.assertEqual(
                self.fpb.parse_dep_file_for_compile_command("x.c", "/out"), "gcc -c x.c"
            )
        dep.assert_called_once_with("x.c", "/out")
        with patch(f"{MOD}.compiler_utils.compile_inject") as comp:
            comp.return_value = (b"bin", {"f": 1}, "")
            out = self.fpb.compile_inject(
                source_content="src",
                base_addr=0x20001000,
                elf_path="/a.elf",
                comp_id=3,
            )
        self.assertEqual(out, (b"bin", {"f": 1}, ""))
        kwargs = comp.call_args[1]
        self.assertEqual(kwargs["source_content"], "src")
        self.assertEqual(kwargs["base_addr"], 0x20001000)
        self.assertEqual(kwargs["elf_path"], "/a.elf")
        self.assertEqual(kwargs["comp_id"], 3)


class TestSlotState(FpbTestCase):
    def test_no_device_is_ignored(self):
        self.fpb.device = None
        self.assertIsNone(self.fpb._update_slot_state({"slots": []}))

    def test_malformed_info_logs_warning_and_keeps_state(self):
        before = self.device.slot_update_id
        with self.assertLogs(MOD, level="WARNING") as logs:
            self.fpb._update_slot_state(None)
        self.assertTrue(any("Failed to update slot state" in m for m in logs.output))
        self.assertEqual(self.device.slot_update_id, before)


class TestSendFlCmdAndResync(FpbTestCase):
    def test_success_returns_raw_text(self):
        with patch.object(self.fpb._protocol, "send_cmd", return_value="resp") as send:
            with patch.object(
                self.fpb._protocol,
                "parse_response",
                return_value={"ok": True, "raw": "RAW", "msg": "m"},
            ) as parse:
                self.assertEqual(self.fpb.send_fl_cmd("ping", 1.5, 2), (True, "RAW"))
        send.assert_called_once_with("ping", timeout=1.5, max_retries=2)
        parse.assert_called_once_with("resp")

    def test_failure_returns_message(self):
        with patch.object(self.fpb._protocol, "send_cmd", return_value="resp"):
            with patch.object(
                self.fpb._protocol,
                "parse_response",
                return_value={"ok": False, "msg": "bad crc"},
            ):
                self.assertEqual(self.fpb.send_fl_cmd("ping"), (False, "bad crc"))

    def test_transport_exception_is_returned_as_failure(self):
        with patch.object(
            self.fpb._protocol, "send_cmd", side_effect=OSError("port closed")
        ):
            self.assertEqual(self.fpb.send_fl_cmd("ping"), (False, "port closed"))

    def test_resync_delegates_and_swallows_errors(self):
        with patch.object(self.fpb._protocol, "resync", return_value=True) as rs:
            self.assertTrue(self.fpb.resync(3.0))
        rs.assert_called_once_with(3.0)
        with patch.object(self.fpb._protocol, "resync", side_effect=OSError("x")):
            with self.assertLogs(MOD, level="WARNING"):
                self.assertFalse(self.fpb.resync())


class TestFindSlotForTarget(FpbTestCase):
    def _find(self, info, error="", target=0x08001000):
        with patch.object(self.fpb, "info", return_value=(info, error)):
            return self.fpb.find_slot_for_target(target)

    def test_info_error_defaults_to_slot_zero(self):
        self.assertEqual(self._find(None, "no response"), (0, False))
        self.assertEqual(self._find({"slots": []}, "boom"), (0, False))

    def test_missing_info_defaults_to_slot_zero(self):
        self.assertEqual(self._find({}, ""), (0, False))

    def test_reuses_slot_already_patching_target(self):
        slots = [
            {"id": 0, "occupied": True, "orig_addr": 0x08002000},
            {"id": 1, "occupied": True, "orig_addr": 0x08001000},
        ]
        self.assertEqual(self._find({"slots": slots}), (1, True))

    def test_thumb_bit_difference_still_matches(self):
        slots = [{"id": 3, "occupied": True, "orig_addr": 0x08001000}]
        self.assertEqual(self._find({"slots": slots}, target=0x08001001), (3, True))

    def test_picks_first_empty_slot(self):
        slots = [
            {"id": 0, "occupied": True, "orig_addr": 0x08002000},
            {"id": 1, "occupied": False},
            {"id": 2, "occupied": False},
        ]
        self.assertEqual(self._find({"slots": slots}), (1, False))

    def test_no_free_slot(self):
        slots = [
            {"id": 0, "occupied": True, "orig_addr": 0x08002000},
            {"id": 1, "occupied": True, "orig_addr": 0x08003000},
        ]
        self.assertEqual(self._find({"slots": slots}), (-1, False))

    def test_matching_slot_wins_over_earlier_empty_slot(self):
        slots = [
            {"id": 0, "occupied": False},
            {"id": 1, "occupied": True, "orig_addr": 0x08001000},
        ]
        self.assertEqual(self._find({"slots": slots}), (1, True))


class TestResolveSymbolGdbFallback(FpbTestCase):
    def test_gdb_lookup_miss_returns_none(self):
        from fpbinject.core.state import state

        session = Mock()
        session.lookup_symbol.return_value = None
        with patch.object(self.fpb, "_get_elf_symbols", return_value={}):
            with patch(
                "fpbinject.core.gdb_manager.is_gdb_available", return_value=True
            ):
                with patch.object(state, "gdb_session", session):
                    self.device.elf_path = self.elf
                    self.assertIsNone(self.fpb._resolve_symbol_addr("missing_fn"))
        session.lookup_symbol.assert_called_once_with("missing_fn")


class TestInjectSingle(FpbTestCase):
    def _run(self, patch_mode="trampoline", comp=-1, **mocks):
        defaults = {
            "find_slot_for_target": (2, False),
            "upload": (True, {"time": 0.123}),
            "tpatch": (True, "ok"),
            "dpatch": (True, "ok"),
            "patch": (True, "ok"),
            "unpatch": (True, "ok"),
        }
        defaults.update(mocks)
        with ExitStack() as stack:
            m = {
                name: stack.enter_context(
                    patch.object(self.fpb, name, return_value=value)
                )
                for name, value in defaults.items()
            }
            out = self.fpb.inject_single(
                0x08001000, 0x20001000, "hook", b"\x00" * 8, 4, patch_mode, comp
            )
        return out, m

    def test_no_free_slot(self):
        (ok, res), m = self._run(find_slot_for_target=(-1, False))
        self.assertFalse(ok)
        self.assertEqual(res, {"error": "No available FPB slots"})
        m["upload"].assert_not_called()

    def test_reused_slot_is_unpatched_first(self):
        (ok, res), m = self._run(find_slot_for_target=(1, True))
        self.assertTrue(ok)
        self.assertEqual(res["slot"], 1)
        m["unpatch"].assert_called_once_with(comp=1)
        m["tpatch"].assert_called_once_with(1, 0x08001000, 0x20001001)

    def test_explicit_comp_skips_slot_search(self):
        (ok, res), m = self._run(comp=3)
        self.assertTrue(ok)
        self.assertEqual(res["slot"], 3)
        m["find_slot_for_target"].assert_not_called()
        self.assertEqual(res["upload_time"], 0.12)

    def test_upload_failure_message_is_propagated(self):
        (ok, res), m = self._run(upload=(False, {"error": "crc"}))
        self.assertEqual((ok, res), (False, {"error": "crc"}))
        (ok, res), _ = self._run(upload=(False, {}))
        self.assertEqual(res, {"error": "Upload failed"})
        m["tpatch"].assert_not_called()

    def test_direct_mode_uses_plain_patch(self):
        (ok, _), m = self._run(patch_mode="direct")
        self.assertTrue(ok)
        m["patch"].assert_called_once_with(2, 0x08001000, 0x20001001)
        m["tpatch"].assert_not_called()

    def test_debugmon_mode_uses_dpatch(self):
        (ok, _), m = self._run(patch_mode="debugmon")
        self.assertTrue(ok)
        m["dpatch"].assert_called_once_with(2, 0x08001000, 0x20001001)

    def test_patch_failure_is_reported(self):
        (ok, res), _ = self._run(tpatch=(False, "slot busy"))
        self.assertEqual((ok, res), (False, {"error": "Patch failed: slot busy"}))


class TestInjectWorkflowErrors(FpbTestCase):
    """Error and mode branches of FPBInject.inject()."""

    def _run(self, patch_mode="trampoline", comp=-1, compile_results=None, **overrides):
        self.device.elf_path = self.elf
        compile_results = compile_results or [
            (b"\x00" * 16, {"target_fn": 0x20001000}, ""),
            (b"\x00" * 16, {"target_fn": 0x20001000}, ""),
        ]
        defaults = {
            "_resolve_symbol_addr": 0x08001000,
            "find_slot_for_target": (1, False),
            "info": ({"fpb_version": 1}, ""),
            "alloc": (0x20001000, ""),
            "upload": (True, {"time": 0.1}),
            "tpatch": (True, "ok"),
            "dpatch": (True, "ok"),
            "patch": (True, "ok"),
            "unpatch": (True, "ok"),
        }
        defaults.update(overrides)
        with ExitStack() as stack:
            m = {
                name: stack.enter_context(
                    patch.object(self.fpb, name, return_value=value)
                )
                for name, value in defaults.items()
            }
            m["compile_inject"] = stack.enter_context(
                patch.object(self.fpb, "compile_inject", side_effect=compile_results)
            )
            out = self.fpb.inject(
                source_content="src",
                target_func="target_fn",
                patch_mode=patch_mode,
                comp=comp,
            )
        return out, m

    def test_success_records_state_and_mode(self):
        (ok, res), m = self._run()
        self.assertTrue(ok)
        self.assertEqual(res["slot"], 1)
        self.assertEqual(res["patch_mode"], "trampoline")
        self.assertEqual(res["inject_func"], "target_fn")
        self.assertEqual(self.device.last_inject_target, "target_fn")
        self.assertTrue(self.device.inject_active)
        m["tpatch"].assert_called_once_with(1, 0x08001000, 0x20001001)

    def test_no_free_slot(self):
        (ok, res), m = self._run(find_slot_for_target=(-1, False))
        self.assertEqual((ok, res), (False, {"error": "No available FPB slots"}))
        m["info"].assert_not_called()

    def test_slot_reuse_unpatches_before_compile(self):
        (ok, res), m = self._run(find_slot_for_target=(2, True))
        self.assertTrue(ok)
        m["unpatch"].assert_called_once_with(comp=2)
        self.assertEqual(res["slot"], 2)

    def test_info_failure(self):
        (ok, res), m = self._run(info=(None, "device silent"))
        self.assertEqual(
            (ok, res), (False, {"error": "Failed to get device info: device silent"})
        )
        m["compile_inject"].assert_not_called()

    def test_alloc_failure_reports_reason(self):
        (ok, res), _ = self._run(alloc=(None, "out of memory"))
        self.assertEqual((ok, res), (False, {"error": "Alloc failed: out of memory"}))

    def test_alloc_without_address(self):
        (ok, res), _ = self._run(alloc=(None, ""))
        self.assertEqual(res, {"error": "Alloc failed: No address returned"})

    def test_second_compile_error_is_reported(self):
        results = [
            (b"\x00" * 16, {"target_fn": 0x20001000}, ""),
            (None, None, "link error"),
        ]
        (ok, res), m = self._run(compile_results=results)
        self.assertEqual((ok, res), (False, {"error": "link error"}))
        m["upload"].assert_not_called()

    def test_upload_failure(self):
        (ok, res), m = self._run(upload=(False, {"error": "crc"}))
        self.assertEqual((ok, res), (False, {"error": "crc"}))
        (ok, res), _ = self._run(upload=(False, {}))
        self.assertEqual(res, {"error": "Upload failed"})
        m["tpatch"].assert_not_called()

    def test_direct_mode_uses_plain_patch(self):
        (ok, res), m = self._run(patch_mode="direct")
        self.assertTrue(ok)
        m["patch"].assert_called_once_with(1, 0x08001000, 0x20001001)
        m["tpatch"].assert_not_called()
        self.assertEqual(res["patch_mode"], "direct")

    def test_patch_failure(self):
        (ok, res), _ = self._run(tpatch=(False, "refused"))
        self.assertEqual((ok, res), (False, {"error": "Patch failed: refused"}))

    def test_fpb_v2_forces_debugmon_and_records_request(self):
        (ok, res), m = self._run(info=({"fpb_version": 2}, ""))
        self.assertTrue(ok)
        self.assertEqual(res["patch_mode"], "debugmon")
        self.assertEqual(res["patch_mode_requested"], "trampoline")
        m["dpatch"].assert_called_once()
        m["tpatch"].assert_not_called()


class TestInjectMultiErrors(FpbTestCase):
    def test_missing_elf(self):
        self.device.elf_path = os.path.join(self.tmp.name, "absent.elf")
        ok, res = self.fpb.inject_multi("src")
        self.assertEqual((ok, res), (False, {"error": "ELF file not found"}))

    def test_compile_error(self):
        self.device.elf_path = self.elf
        with patch.object(
            self.fpb, "compile_inject", return_value=(None, None, "syntax error")
        ):
            ok, res = self.fpb.inject_multi("src")
        self.assertEqual((ok, res), (False, {"error": "syntax error"}))

    def _multi(self, inject_results, status_callback=None):
        self.device.elf_path = self.elf
        symbols = {"fn_a": 0x20001000, "fn_b": 0x20001100}
        with ExitStack() as stack:
            stack.enter_context(
                patch.object(
                    self.fpb, "compile_inject", return_value=(b"\x00" * 8, symbols, "")
                )
            )
            stack.enter_context(
                patch.object(self.fpb, "_resolve_symbol_addr", return_value=0x08000000)
            )
            inject = stack.enter_context(
                patch.object(self.fpb, "inject", side_effect=inject_results)
            )
            out = self.fpb.inject_multi("src", status_callback=status_callback)
        return out, inject

    def test_partial_failure_is_recorded_and_reported(self):
        events = []
        results = [
            (
                True,
                {"slot": 0, "code_size": 8, "compile_time": 1.0, "target_addr": "A"},
            ),
            (False, {"error": "No available FPB slots"}),
        ]
        (ok, res), inject = self._multi(results, status_callback=events.append)
        self.assertTrue(ok)
        self.assertEqual(res["successful_count"], 1)
        self.assertEqual(res["total_count"], 2)
        self.assertEqual(res["code_size"], 8)
        self.assertEqual(res["compile_time"], 1.0)
        self.assertEqual(
            res["errors"], ["Inject 'fn_b' failed: No available FPB slots"]
        )
        failed = res["injections"][1]
        self.assertFalse(failed["success"])
        self.assertEqual(failed["error"], "No available FPB slots")
        self.assertEqual(failed["target_addr"], "?")
        self.assertEqual(
            events,
            [
                {"stage": "injecting", "index": 0, "name": "fn_a", "total": 2},
                {"stage": "injecting", "index": 1, "name": "fn_b", "total": 2},
            ],
        )
        self.assertTrue(self.device.inject_active)
        self.assertEqual(inject.call_count, 2)

    def test_all_failures_return_false_without_marking_active(self):
        results = [(False, {}), (False, {"error": "x"})]
        (ok, res), _ = self._multi(results)
        self.assertFalse(ok)
        self.assertEqual(res["successful_count"], 0)
        self.assertEqual(res["injections"][0]["error"], "Unknown error")
        self.assertEqual(res["errors"][0], "Inject 'fn_a' failed: ?")
        self.assertFalse(self.device.inject_active)


if __name__ == "__main__":
    unittest.main()
