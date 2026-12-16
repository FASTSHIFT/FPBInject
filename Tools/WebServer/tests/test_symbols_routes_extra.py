#!/usr/bin/env python3
"""Additional tests for app/routes/symbols.py (helpers, error and edge paths)."""

import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.app.routes import symbols as sym_mod  # noqa: E402
from fpbinject.core.state import state  # noqa: E402
from test_symbols_routes import (  # noqa: E402
    SymbolRoutesBase,
    _mock_run_worker_sync,
    _parse_sse_events,
)

GDB_AVAILABLE = "fpbinject.core.gdb_manager.is_gdb_available"
LOOKUP = "fpbinject.app.routes.symbols._lookup_symbol"
GET_FPB = "fpbinject.app.routes.symbols._get_fpb_inject"
RUN_SERIAL = "fpbinject.app.routes.symbols._run_serial_op"
WORKER = "fpbinject.app.routes.symbols.run_in_device_worker"

U16_LAYOUT = [
    {"name": "a", "offset": 0, "size": 2, "type_name": "uint16_t"},
    {"name": "b", "offset": 2, "size": 2, "type_name": "int16_t"},
]


def _run_inline(func, **kwargs):
    """Stand-in for _run_serial_op that runs the work function inline."""
    return func()


class ExtraBase(SymbolRoutesBase):
    """Base with a helper that creates a temporary ELF placeholder file."""

    def setUp(self):
        super().setUp()
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.elf = os.path.join(self.tmpdir.name, "app.elf")
        with open(self.elf, "wb") as f:
            f.write(b"\x7fELF")

    def use_elf(self):
        state.device.elf_path = self.elf


class TestStructLayoutCache(ExtraBase):
    def test_cache_hit_returns_cached_layout(self):
        sym_mod._struct_layout_cache["cached_var"] = U16_LAYOUT
        with patch(GDB_AVAILABLE) as avail:
            self.assertIs(sym_mod._get_struct_layout_cached("cached_var"), U16_LAYOUT)
        avail.assert_not_called()

    def test_queries_gdb_and_caches_result(self):
        session = Mock()
        session.get_struct_layout.return_value = U16_LAYOUT
        state.gdb_session = session
        with patch(GDB_AVAILABLE, return_value=True):
            first = sym_mod._get_struct_layout_cached("my_struct")
            second = sym_mod._get_struct_layout_cached("my_struct")
        self.assertEqual(first, U16_LAYOUT)
        self.assertEqual(second, U16_LAYOUT)
        session.get_struct_layout.assert_called_once_with("my_struct")

    def test_gdb_exception_caches_none(self):
        session = Mock()
        session.get_struct_layout.side_effect = RuntimeError("gdb died")
        state.gdb_session = session
        with patch(GDB_AVAILABLE, return_value=True):
            self.assertIsNone(sym_mod._get_struct_layout_cached("broken"))
        self.assertIn("broken", sym_mod._struct_layout_cache)
        self.assertIsNone(sym_mod._struct_layout_cache["broken"])

    def test_gdb_unavailable_returns_none(self):
        with patch(GDB_AVAILABLE, return_value=False):
            self.assertIsNone(sym_mod._get_struct_layout_cached("no_gdb"))


class TestRunSerialOp(ExtraBase):
    def setUp(self):
        super().setUp()
        patcher = patch(WORKER, side_effect=_mock_run_worker_sync)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_returns_work_result_and_exits_fl_mode(self):
        fpb = Mock()
        self.assertEqual(sym_mod._run_serial_op(lambda: 42, fpb=fpb), 42)
        fpb.exit_fl_mode.assert_called_once_with()

    def test_keep_fl_skips_exit(self):
        fpb = Mock()
        self.assertEqual(
            sym_mod._run_serial_op(lambda: "x", keep_fl=True, fpb=fpb), "x"
        )
        fpb.exit_fl_mode.assert_not_called()

    def test_exception_is_reported_as_error_dict(self):
        fpb = Mock()

        def boom():
            raise ValueError("bad read")

        with self.assertLogs("fpbinject.app.routes.symbols", level="ERROR"):
            result = sym_mod._run_serial_op(boom, fpb=fpb)
        self.assertEqual(result, {"error": "bad read"})
        fpb.exit_fl_mode.assert_called_once_with()

    def test_slow_operation_logs_warning(self):
        fake_time = Mock()
        fake_time.time.side_effect = [100.0, 104.0]
        with patch.object(sym_mod, "time", fake_time):
            with self.assertLogs("fpbinject.app.routes.symbols", level="WARNING") as cm:
                result = sym_mod._run_serial_op(lambda: 7, fpb=Mock())
        self.assertEqual(result, 7)
        self.assertTrue(any("took 4.0s" in line for line in cm.output))

    def test_worker_timeout_returns_error(self):
        with patch(WORKER, return_value=False):
            with self.assertLogs("fpbinject.app.routes.symbols", level="WARNING"):
                result = sym_mod._run_serial_op(lambda: 1, fpb=Mock())
        self.assertIn("timeout", result["error"].lower())


class TestGdbValuesHelper(ExtraBase):
    def test_gdb_unavailable_returns_none(self):
        with patch(GDB_AVAILABLE, return_value=False):
            self.assertIsNone(sym_mod._get_gdb_values("v", 0x20000000, U16_LAYOUT))

    def test_no_session_returns_none(self):
        state.gdb_session = None
        with patch(GDB_AVAILABLE, return_value=True):
            self.assertIsNone(sym_mod._get_gdb_values("v", 0x20000000, U16_LAYOUT))

    def test_empty_layout_returns_none(self):
        state.gdb_session = Mock()
        with patch(GDB_AVAILABLE, return_value=True):
            self.assertIsNone(sym_mod._get_gdb_values("v", 0x20000000, []))
        state.gdb_session.parse_struct_values.assert_not_called()

    def test_delegates_to_session(self):
        session = Mock()
        session.parse_struct_values.return_value = {"a": "1"}
        state.gdb_session = session
        with patch(GDB_AVAILABLE, return_value=True):
            result = sym_mod._get_gdb_values("v", 0x20000000, U16_LAYOUT)
        self.assertEqual(result, {"a": "1"})
        session.parse_struct_values.assert_called_once_with("v", 0x20000000, "v")

    def test_exception_returns_none(self):
        session = Mock()
        session.parse_struct_values.side_effect = RuntimeError("parse failed")
        state.gdb_session = session
        with patch(GDB_AVAILABLE, return_value=True):
            self.assertIsNone(sym_mod._get_gdb_values("v", 0x20000000, U16_LAYOUT))


class TestDecodeHelpersEdge(unittest.TestCase):
    def test_fallback_rejects_odd_sizes(self):
        self.assertIsNone(sym_mod._decode_field_value_fallback(b"\x01\x02\x03", "my_t"))

    def test_fallback_rejects_array_types(self):
        self.assertIsNone(sym_mod._decode_field_value_fallback(b"\x01\x02", "my_t[2]"))

    def test_fallback_decodes_little_endian(self):
        self.assertEqual(sym_mod._decode_field_value_fallback(b"\x01\x02", "my_t"), 513)

    def test_get_addr_passes_through_plain_int(self):
        self.assertEqual(sym_mod._get_addr(0x1234), 0x1234)

    def test_get_addr_dict_without_addr_is_zero(self):
        self.assertEqual(sym_mod._get_addr({"size": 4}), 0)


class TestNestedStructLayout(ExtraBase):
    def test_cache_hit(self):
        sym_mod._nested_layout_cache["lv_t"] = U16_LAYOUT
        self.assertIs(sym_mod._get_nested_struct_layout("lv_t"), U16_LAYOUT)

    def test_no_gdb_caches_none(self):
        with patch(GDB_AVAILABLE, return_value=False):
            self.assertIsNone(sym_mod._get_nested_struct_layout("lv_t"))
        self.assertIn("lv_t", sym_mod._nested_layout_cache)
        self.assertIsNone(sym_mod._nested_layout_cache["lv_t"])

    def test_strips_qualifiers_and_falls_back_to_bare_name(self):
        session = Mock()
        session.get_struct_layout.side_effect = [None, U16_LAYOUT]
        state.gdb_session = session
        with patch(GDB_AVAILABLE, return_value=True):
            result = sym_mod._get_nested_struct_layout("const struct foo_s")
        self.assertEqual(result, U16_LAYOUT)
        self.assertEqual(
            session.get_struct_layout.call_args_list,
            [call("struct foo_s"), call("foo_s")],
        )
        self.assertEqual(sym_mod._nested_layout_cache["const struct foo_s"], U16_LAYOUT)

    def test_first_hit_stops_search(self):
        session = Mock()
        session.get_struct_layout.return_value = U16_LAYOUT
        state.gdb_session = session
        with patch(GDB_AVAILABLE, return_value=True):
            result = sym_mod._get_nested_struct_layout("union bar_u")
        self.assertEqual(result, U16_LAYOUT)
        session.get_struct_layout.assert_called_once_with("struct bar_u")

    def test_exception_caches_none(self):
        session = Mock()
        session.get_struct_layout.side_effect = RuntimeError("ptype failed")
        state.gdb_session = session
        with patch(GDB_AVAILABLE, return_value=True):
            self.assertIsNone(sym_mod._get_nested_struct_layout("volatile baz_t"))
        self.assertIsNone(sym_mod._nested_layout_cache["volatile baz_t"])


class TestLookupSymbol(ExtraBase):
    def test_detail_cache_hit(self):
        detail = {"addr": 1, "size": 2, "type": "variable", "section": ".bss"}
        sym_mod._symbol_detail_cache["cached"] = detail
        self.assertIs(sym_mod._lookup_symbol("cached"), detail)

    def test_missing_elf_returns_none(self):
        state.symbols = {"v": {"addr": 0x20000000, "sym_type": "variable"}}
        state.device.elf_path = os.path.join(self.tmpdir.name, "missing.elf")
        self.assertIsNone(sym_mod._lookup_symbol("v"))

    def test_nm_only_without_gdb_builds_minimal_detail(self):
        self.use_elf()
        state.symbols = {"v": {"addr": 0x20000000, "sym_type": "variable"}}
        with patch(GDB_AVAILABLE, return_value=False):
            result = sym_mod._lookup_symbol("v")
        self.assertEqual(
            result,
            {"addr": 0x20000000, "size": 0, "type": "variable", "section": ""},
        )
        self.assertIs(sym_mod._symbol_detail_cache["v"], result)

    def test_unknown_symbol_without_gdb_returns_none(self):
        self.use_elf()
        with patch(GDB_AVAILABLE, return_value=False):
            with self.assertLogs("fpbinject.app.routes.symbols", level="WARNING"):
                self.assertIsNone(sym_mod._lookup_symbol("ghost"))

    def test_gdb_none_falls_back_to_nm_address(self):
        self.use_elf()
        state.symbols = {"v": {"addr": 0x20000040, "sym_type": "variable"}}
        session = Mock()
        session.lookup_symbol.return_value = None
        state.gdb_session = session
        with patch(GDB_AVAILABLE, return_value=True):
            result = sym_mod._lookup_symbol("v")
        session.lookup_symbol.assert_called_once_with("v")
        self.assertEqual(result["addr"], 0x20000040)
        self.assertEqual(result["size"], 0)
        self.assertEqual(result["type"], "variable")

    def test_gdb_none_and_unknown_to_nm_returns_none(self):
        self.use_elf()
        session = Mock()
        session.lookup_symbol.return_value = None
        state.gdb_session = session
        with patch(GDB_AVAILABLE, return_value=True):
            self.assertIsNone(sym_mod._lookup_symbol("ghost"))
        self.assertNotIn("ghost", sym_mod._symbol_detail_cache)

    def test_slow_gdb_lookup_logs_warning_and_caches(self):
        self.use_elf()
        detail = {"addr": 8, "size": 4, "type": "variable", "section": ".data"}
        session = Mock()
        session.lookup_symbol.return_value = detail
        state.gdb_session = session
        fake_time = Mock()
        fake_time.time.side_effect = [10.0, 12.5]
        with patch(GDB_AVAILABLE, return_value=True):
            with patch.object(sym_mod, "time", fake_time):
                with self.assertLogs(
                    "fpbinject.app.routes.symbols", level="WARNING"
                ) as cm:
                    result = sym_mod._lookup_symbol("slow_var")
        self.assertIs(result, detail)
        self.assertIs(sym_mod._symbol_detail_cache["slow_var"], detail)
        self.assertTrue(any("took 2.50s" in line for line in cm.output))


class TestEnsureSymbolsLoaded(ExtraBase):
    def test_loaded_flag_set_while_waiting_for_lock(self):
        """A concurrent loader finishing first makes this call a no-op."""

        class RacingLock:
            def __enter__(self_inner):
                state.symbols_loaded = True
                return self_inner

            def __exit__(self_inner, *args):
                return False

        self.use_elf()
        with patch.object(state, "_symbols_load_lock", RacingLock()):
            with patch(GET_FPB) as get_fpb:
                sym_mod._ensure_symbols_loaded()
        get_fpb.assert_not_called()

    def test_nm_failure_leaves_symbols_unloaded(self):
        self.use_elf()
        fpb = Mock()
        fpb.get_symbols.side_effect = RuntimeError("nm missing")
        with patch(GET_FPB, return_value=fpb):
            with self.assertLogs("fpbinject.app.routes.symbols", level="ERROR"):
                sym_mod._ensure_symbols_loaded()
        self.assertFalse(state.symbols_loaded)

    def test_loads_symbols_via_fpb(self):
        self.use_elf()
        fpb = Mock()
        fpb.get_symbols.return_value = {"main": {"addr": 1, "sym_type": "function"}}
        with patch(GET_FPB, return_value=fpb):
            sym_mod._ensure_symbols_loaded()
        fpb.get_symbols.assert_called_once_with(self.elf)
        self.assertTrue(state.symbols_loaded)
        self.assertIn("main", state.symbols)


class TestSearchEdgeCases(ExtraBase):
    def test_single_char_query_returns_empty(self):
        self.use_elf()
        state.symbols = {"alpha": {"addr": 0x08000000, "sym_type": "function"}}
        state.symbols_loaded = True
        data = self.client.get("/api/symbols/search?q=a").get_json()
        self.assertTrue(data["success"])
        self.assertEqual(data["symbols"], [])
        self.assertEqual(data["filtered"], 0)

    def test_symbols_not_loaded_reports_error(self):
        self.use_elf()
        with patch.object(sym_mod, "_ensure_symbols_loaded"):
            data = self.client.get("/api/symbols/search?q=main").get_json()
        self.assertFalse(data["success"])
        self.assertIn("not loaded", data["error"])
        self.assertEqual(data["symbols"], [])

    def test_malformed_symbol_entry_reports_search_failure(self):
        self.use_elf()
        state.symbols = {"foo": {"addr": None, "sym_type": "function"}}
        state.symbols_loaded = True
        data = self.client.get("/api/symbols/search?q=0x1234").get_json()
        self.assertFalse(data["success"])
        self.assertIn("Failed to search symbols", data["error"])


class TestSignatureFallback(ExtraBase):
    def test_batch_fallback_used_when_gdb_session_missing(self):
        state.device.elf_path = self.elf
        with patch(GDB_AVAILABLE, return_value=False):
            with patch.object(
                sym_mod, "_get_signature_via_gdb_batch", return_value="int f(void)"
            ) as batch:
                data = self.client.get("/api/symbols/signature?func=f").get_json()
        batch.assert_called_once_with(self.elf, "f")
        self.assertTrue(data["success"])
        self.assertEqual(data["signature"], "int f(void)")
        self.assertEqual(data["source"], "gdb")

    def test_batch_fallback_failure_reports_not_found(self):
        state.device.elf_path = self.elf
        with patch(GDB_AVAILABLE, return_value=False):
            with patch.object(
                sym_mod, "_get_signature_via_gdb_batch", return_value=None
            ):
                data = self.client.get("/api/symbols/signature?func=f").get_json()
        self.assertFalse(data["success"])
        self.assertIn("'f'", data["error"])


class TestSignatureViaGdbBatch(unittest.TestCase):
    def _run(self, stdout, which="/usr/bin/gdb-multiarch"):
        completed = Mock(stdout=stdout)
        with patch("shutil.which", return_value=which):
            with patch("subprocess.run", return_value=completed) as run:
                result = sym_mod._get_signature_via_gdb_batch("/tmp/a.elf", "func")
        return result, run

    def test_no_gdb_executable(self):
        with patch("shutil.which", return_value=None):
            with patch("subprocess.run") as run:
                self.assertIsNone(sym_mod._get_signature_via_gdb_batch("/x.elf", "f"))
        run.assert_not_called()

    def test_parses_signature_and_passes_batch_args(self):
        result, run = self._run("type = int (int, char *)\n")
        self.assertEqual(result, "int func(int, char *)")
        args = run.call_args[0][0]
        self.assertEqual(args[0], "/usr/bin/gdb-multiarch")
        self.assertIn("-batch", args)
        self.assertIn("file /tmp/a.elf", args)
        self.assertIn("ptype func", args)

    def test_empty_params_become_void(self):
        result, _ = self._run("type = void (void)")
        self.assertEqual(result, "void func(void)")
        result, _ = self._run("type = int ()")
        self.assertEqual(result, "int func(void)")

    def test_empty_output(self):
        self.assertIsNone(self._run("  \n")[0])

    def test_no_symbol_output(self):
        self.assertIsNone(self._run('No symbol "func" in current context.')[0])

    def test_unparseable_output(self):
        self.assertIsNone(self._run("type = int")[0])

    def test_subprocess_error_returns_none(self):
        with patch("shutil.which", return_value="/usr/bin/gdb-multiarch"):
            with patch(
                "subprocess.run",
                side_effect=subprocess.TimeoutExpired(cmd="gdb", timeout=10.0),
            ):
                self.assertIsNone(sym_mod._get_signature_via_gdb_batch("/x.elf", "f"))


class TestDecompileStreamFailure(ExtraBase):
    @patch(GET_FPB)
    @patch(
        "fpbinject.core.elf_utils._ghidra_project_cache",
        {"elf_path": None, "elf_mtime": None, "project_dir": None},
    )
    def test_failed_decompile_emits_error_result(self, mock_get_fpb):
        fpb = Mock()
        fpb.decompile_function.return_value = (False, "analysis failed")
        mock_get_fpb.return_value = fpb
        self.use_elf()
        state.device.ghidra_path = "/opt/ghidra"
        response = self.client.get("/api/symbols/decompile/stream?func=main")
        events = _parse_sse_events(response.get_data(as_text=True))
        result = events[-1]
        self.assertEqual(result["type"], "result")
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "analysis failed")
        fpb.decompile_function.assert_called_once_with(self.elf, "main")


class TestSymbolValueExtra(ExtraBase):
    def _get(self, info, session):
        self.use_elf()
        state.gdb_session = session
        with patch(GDB_AVAILABLE, return_value=True):
            with patch(LOOKUP, return_value=info):
                return self.client.get("/api/symbols/value?name=my_var").get_json()

    def test_pointer_reads_raw_value_only(self):
        session = Mock()
        session.read_symbol_value.return_value = b"\x00\x10\x00\x20"
        info = {
            "addr": 0x20000000,
            "size": 4,
            "type": "variable",
            "c_type": "int *",
            "is_pointer": True,
            "pointer_target": "int",
        }
        data = self._get(info, session)
        self.assertTrue(data["success"])
        self.assertEqual(data["hex_data"], "00100020")
        self.assertTrue(data["is_pointer"])
        self.assertEqual(data["pointer_target"], "int")
        self.assertEqual(data["c_type"], "int *")
        self.assertIsNone(data["struct_layout"])
        session.read_symbol_value.assert_called_once_with("my_var")
        session.read_symbol_value_and_layout.assert_not_called()

    def test_large_symbol_skips_layout_analysis(self):
        session = Mock()
        session.read_symbol_value.return_value = b"\x07"
        info = {
            "addr": 0x20000000,
            "size": sym_mod.MAX_LAYOUT_ANALYSIS_SIZE + 1,
            "type": "variable",
            "c_type": "uint8_t",
        }
        data = self._get(info, session)
        self.assertTrue(data["success"])
        self.assertEqual(data["hex_data"], "07")
        self.assertIsNone(data["struct_layout"])
        self.assertEqual(data["decoded_value"], 7)
        session.read_symbol_value.assert_called_once_with("my_var")
        session.read_symbol_value_and_layout.assert_not_called()

    def test_scalar_signed_value_decoded_from_c_type(self):
        session = Mock()
        session.read_symbol_value_and_layout.return_value = (b"\xfe\xff\xff\xff", None)
        info = {
            "addr": 0x20000000,
            "size": 4,
            "type": "variable",
            "c_type": "int32_t",
        }
        data = self._get(info, session)
        self.assertEqual(data["decoded_value"], -2)
        self.assertEqual(data["c_type"], "int32_t")

    def test_typedef_scalar_uses_unsigned_fallback(self):
        session = Mock()
        session.read_symbol_value_and_layout.return_value = (b"\x01\x02", None)
        info = {"addr": 0x20000000, "size": 2, "type": "variable", "c_type": "my_t"}
        data = self._get(info, session)
        self.assertEqual(data["decoded_value"], 513)

    def test_no_c_type_means_no_decoded_value(self):
        session = Mock()
        session.read_symbol_value_and_layout.return_value = (b"\x01\x02", None)
        info = {"addr": 0x20000000, "size": 2, "type": "variable"}
        data = self._get(info, session)
        self.assertNotIn("decoded_value", data)
        self.assertNotIn("c_type", data)
        self.assertNotIn("is_pointer", data)


class TestReadSymbolExtra(ExtraBase):
    def _post(self, info, fpb, body=None, run_serial=_run_inline):
        self.use_elf()
        body = body or {"name": "my_var"}
        with patch(LOOKUP, return_value=info), patch(GET_FPB, return_value=fpb):
            with patch(RUN_SERIAL, side_effect=run_serial):
                return self.client.post("/api/symbols/read", json=body).get_json()

    def _info(self, **kw):
        info = {"addr": 0x20001000, "size": 4, "type": "variable"}
        info.update(kw)
        return info

    def test_serial_error_dict_is_reported(self):
        data = self._post(
            self._info(),
            Mock(),
            run_serial=lambda func, **kw: {"error": "Operation timeout"},
        )
        self.assertFalse(data["success"])
        self.assertEqual(data["error"], "Operation timeout")

    def test_struct_fields_decoded_from_device_bytes(self):
        fpb = Mock()
        fpb.read_memory.return_value = (b"\x01\x00\xff\xff", "ok")
        with patch.object(
            sym_mod, "_get_struct_layout_cached", return_value=U16_LAYOUT
        ):
            data = self._post(self._info(), fpb)
        self.assertTrue(data["success"])
        self.assertEqual(data["gdb_values"], {"a": 1, "b": -1})
        self.assertEqual(data["struct_layout"], U16_LAYOUT)
        fpb.read_memory.assert_called_once_with(0x20001000, 4)

    def test_large_symbol_skips_layout(self):
        size = sym_mod.MAX_LAYOUT_ANALYSIS_SIZE + 1
        fpb = Mock()
        fpb.read_memory.return_value = (b"\x00" * size, "ok")
        with patch.object(sym_mod, "_get_struct_layout_cached") as layout:
            data = self._post(self._info(size=size), fpb)
        self.assertTrue(data["success"])
        self.assertIsNone(data["struct_layout"])
        layout.assert_not_called()

    def test_scalar_decoded_with_c_type(self):
        fpb = Mock()
        fpb.read_memory.return_value = (b"\xfe\xff\xff\xff", "ok")
        with patch.object(sym_mod, "_get_struct_layout_cached", return_value=None):
            data = self._post(self._info(c_type="int32_t"), fpb)
        self.assertEqual(data["decoded_value"], -2)
        self.assertEqual(data["c_type"], "int32_t")

    def test_typedef_scalar_fallback(self):
        fpb = Mock()
        fpb.read_memory.return_value = (b"\x10\x00\x00\x00", "ok")
        with patch.object(sym_mod, "_get_struct_layout_cached", return_value=None):
            data = self._post(self._info(c_type="my_word_t"), fpb)
        self.assertEqual(data["decoded_value"], 16)

    def test_pointer_without_deref(self):
        fpb = Mock()
        fpb.read_memory.return_value = (b"\x00\x20\x00\x20", "ok")
        info = self._info(is_pointer=True, pointer_target="int", c_type="int *")
        with patch.object(sym_mod, "_get_struct_layout_cached") as layout:
            data = self._post(info, fpb)
        self.assertTrue(data["is_pointer"])
        self.assertEqual(data["pointer_target"], "int")
        self.assertNotIn("pointer_value", data)
        layout.assert_not_called()

    def _deref_post(self, fpb, info=None, gdb_session=None, gdb_ok=True):
        state.gdb_session = gdb_session
        info = info or self._info(is_pointer=True, pointer_target="cfg_t")
        with patch(GDB_AVAILABLE, return_value=gdb_ok):
            return self._post(info, fpb, body={"name": "my_var", "deref": True})

    def test_deref_reads_target_and_decodes_struct(self):
        fpb = Mock()
        fpb.read_memory.side_effect = [
            (b"\x00\x20\x00\x20", "ok"),
            (b"\x05\x00\xfe\xff", "ok"),
        ]
        session = Mock()
        session.get_sizeof.return_value = 4
        session.get_struct_layout.return_value = U16_LAYOUT
        data = self._deref_post(fpb, gdb_session=session)
        self.assertTrue(data["success"])
        self.assertEqual(data["pointer_value"], "0x20002000")
        deref = data["deref_data"]
        self.assertEqual(deref["addr"], "0x20002000")
        self.assertEqual(deref["size"], 4)
        self.assertEqual(deref["hex_data"], "0500feff")
        self.assertEqual(deref["gdb_values"], {"a": 5, "b": -2})
        self.assertEqual(deref["type_name"], "cfg_t")
        self.assertEqual(
            fpb.read_memory.call_args_list,
            [call(0x20001000, 4), call(0x20002000, 4)],
        )
        session.get_sizeof.assert_called_once_with("cfg_t")

    def test_deref_without_layout_returns_raw_target(self):
        fpb = Mock()
        fpb.read_memory.side_effect = [
            (b"\x00\x20\x00\x20", "ok"),
            (b"\xaa\xbb", "ok"),
        ]
        session = Mock()
        session.get_sizeof.return_value = 2
        session.get_struct_layout.return_value = None
        data = self._deref_post(fpb, gdb_session=session)
        self.assertEqual(data["deref_data"]["hex_data"], "aabb")
        self.assertIsNone(data["deref_data"]["gdb_values"])

    def test_deref_null_pointer(self):
        fpb = Mock()
        fpb.read_memory.return_value = (b"\x00\x00\x00\x00", "ok")
        data = self._deref_post(fpb)
        self.assertEqual(data["pointer_value"], "0x00000000")
        self.assertEqual(data["deref_error"], "NULL pointer")
        self.assertNotIn("deref_data", data)

    def test_deref_unknown_target_size(self):
        fpb = Mock()
        fpb.read_memory.return_value = (b"\x00\x20\x00\x20", "ok")
        data = self._deref_post(fpb, gdb_ok=False)
        self.assertEqual(data["deref_error"], "Cannot determine size of 'cfg_t'")

    def test_deref_target_size_zero(self):
        fpb = Mock()
        fpb.read_memory.return_value = (b"\x00\x20\x00\x20", "ok")
        session = Mock()
        session.get_sizeof.return_value = 0
        data = self._deref_post(fpb, gdb_session=session)
        self.assertEqual(data["deref_error"], "Cannot determine size of 'cfg_t'")
        session.get_struct_layout.assert_not_called()

    def test_deref_read_failure(self):
        fpb = Mock()
        fpb.read_memory.side_effect = [
            (b"\x00\x20\x00\x20", "ok"),
            (None, "read failed"),
        ]
        session = Mock()
        session.get_sizeof.return_value = 8
        session.get_struct_layout.return_value = None
        data = self._deref_post(fpb, gdb_session=session)
        self.assertEqual(data["deref_error"], "Failed to read 8 bytes at 0x20002000")

    def test_deref_serial_error_dict(self):
        fpb = Mock()
        fpb.read_memory.return_value = (b"\x00\x20\x00\x20", "ok")
        session = Mock()
        session.get_sizeof.return_value = 8
        session.get_struct_layout.return_value = None
        calls = []

        def run_serial(func, **kw):
            calls.append(1)
            if len(calls) == 1:
                return func()
            return {"error": "device busy"}

        state.gdb_session = session
        info = self._info(is_pointer=True, pointer_target="cfg_t")
        with patch(GDB_AVAILABLE, return_value=True):
            data = self._post(
                info, fpb, body={"name": "my_var", "deref": True}, run_serial=run_serial
            )
        self.assertEqual(data["deref_error"], "Failed to read 8 bytes at 0x20002000")

    def test_slow_symbol_lookup_logs_warning_but_still_reads(self):
        fpb = Mock()
        fpb.read_memory.return_value = (b"\x01\x02\x03\x04", "ok")
        ticks = iter([0.0] + [5.0] * 20)
        fake_time = Mock()
        fake_time.time.side_effect = lambda: next(ticks)
        with patch.object(sym_mod, "time", fake_time):
            with patch.object(sym_mod, "_get_struct_layout_cached", return_value=None):
                with self.assertLogs(
                    "fpbinject.app.routes.symbols", level="WARNING"
                ) as cm:
                    data = self._post(self._info(), fpb)
        self.assertTrue(data["success"])
        self.assertEqual(data["hex_data"], "01020304")
        self.assertTrue(any("Symbol lookup for 'my_var' took" in m for m in cm.output))

    def test_unexpected_exception_reported(self):
        self.use_elf()
        with patch(LOOKUP, return_value=self._info()):
            with patch(GET_FPB, side_effect=RuntimeError("no fpb")):
                data = self.client.post(
                    "/api/symbols/read", json={"name": "v"}
                ).get_json()
        self.assertFalse(data["success"])
        self.assertEqual(data["error"], "no fpb")


class TestReadSymbolStreamExtra(ExtraBase):
    def setUp(self):
        super().setUp()
        patcher = patch(WORKER, side_effect=_mock_run_worker_sync)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _stream(self, info, fpb, layout=None):
        self.use_elf()
        with patch(LOOKUP, return_value=info), patch(GET_FPB, return_value=fpb):
            with patch.object(
                sym_mod, "_get_struct_layout_cached", return_value=layout
            ):
                response = self.client.post(
                    "/api/symbols/read/stream", json={"name": "my_var"}
                )
                return _parse_sse_events(response.get_data(as_text=True))

    @staticmethod
    def _result(events):
        return next(e for e in events if e["type"] == "result")

    def test_unknown_size_rejected(self):
        self.use_elf()
        with patch(LOOKUP, return_value={"addr": 0x20000000, "size": 0}):
            data = self.client.post(
                "/api/symbols/read/stream", json={"name": "my_var"}
            ).get_json()
        self.assertFalse(data["success"])
        self.assertIn("unknown size", data["error"])

    def test_read_exception_becomes_error_result(self):
        fpb = Mock()
        fpb.read_memory.side_effect = RuntimeError("serial dropped")
        events = self._stream({"addr": 0x20000000, "size": 4}, fpb)
        result = self._result(events)
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "serial dropped")

    def test_fpb_lookup_exception_becomes_error_result(self):
        self.use_elf()
        with patch(LOOKUP, return_value={"addr": 0x20000000, "size": 4}):
            with patch(GET_FPB, side_effect=RuntimeError("no fpb")):
                response = self.client.post(
                    "/api/symbols/read/stream", json={"name": "my_var"}
                )
                events = _parse_sse_events(response.get_data(as_text=True))
        result = self._result(events)
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "no fpb")

    def test_struct_values_decoded(self):
        fpb = Mock()
        fpb.read_memory.return_value = (b"\x01\x00\xff\xff", "ok")
        events = self._stream({"addr": 0x20000000, "size": 4}, fpb, layout=U16_LAYOUT)
        result = self._result(events)
        self.assertTrue(result["success"])
        self.assertEqual(result["gdb_values"], {"a": 1, "b": -1})

    def test_scalar_and_pointer_metadata(self):
        fpb = Mock()
        fpb.read_memory.return_value = (b"\xfe\xff\xff\xff", "ok")
        info = {"addr": 0x20000000, "size": 4, "c_type": "int32_t"}
        result = self._result(self._stream(info, fpb))
        self.assertEqual(result["decoded_value"], -2)
        self.assertEqual(result["c_type"], "int32_t")
        self.assertNotIn("is_pointer", result)

        info = {"addr": 0x20000000, "size": 4, "c_type": "wide_t"}
        result = self._result(self._stream(info, fpb))
        self.assertEqual(result["decoded_value"], 0xFFFFFFFE)

        info = {
            "addr": 0x20000000,
            "size": 4,
            "c_type": "char *",
            "is_pointer": True,
            "pointer_target": "char",
        }
        result = self._result(self._stream(info, fpb))
        self.assertTrue(result["is_pointer"])
        self.assertEqual(result["pointer_target"], "char")
        self.assertNotIn("decoded_value", result)


class TestWriteSymbolExtra(ExtraBase):
    def test_symbol_not_found(self):
        self.use_elf()
        with patch(LOOKUP, return_value=None):
            data = self.client.post(
                "/api/symbols/write", json={"name": "ghost", "hex_data": "00"}
            ).get_json()
        self.assertFalse(data["success"])
        self.assertIn("'ghost' not found", data["error"])

    def test_exception_reported(self):
        self.use_elf()
        info = {"addr": 0x20000000, "size": 4, "type": "variable"}
        with patch(LOOKUP, return_value=info):
            with patch(GET_FPB, side_effect=RuntimeError("no fpb")):
                data = self.client.post(
                    "/api/symbols/write", json={"name": "v", "hex_data": "01"}
                ).get_json()
        self.assertFalse(data["success"])
        self.assertEqual(data["error"], "no fpb")


class TestMemoryEndpointsExtra(ExtraBase):
    def test_read_serial_error_dict(self):
        with patch(GET_FPB, return_value=Mock()):
            with patch(RUN_SERIAL, return_value={"error": "busy"}):
                data = self.client.get(
                    "/api/memory/read?addr=0x20000000&size=4"
                ).get_json()
        self.assertFalse(data["success"])
        self.assertEqual(data["error"], "busy")

    def test_read_exception(self):
        with patch(GET_FPB, side_effect=RuntimeError("no fpb")):
            data = self.client.get("/api/memory/read?addr=0x20000000&size=4").get_json()
        self.assertFalse(data["success"])
        self.assertEqual(data["error"], "no fpb")

    def test_write_serial_error_dict(self):
        with patch(GET_FPB, return_value=Mock()):
            with patch(RUN_SERIAL, return_value={"error": "busy"}):
                data = self.client.post(
                    "/api/memory/write", json={"addr": "0x20000000", "hex_data": "aa"}
                ).get_json()
        self.assertFalse(data["success"])
        self.assertEqual(data["error"], "busy")

    def test_write_exception(self):
        with patch(GET_FPB, side_effect=RuntimeError("no fpb")):
            data = self.client.post(
                "/api/memory/write", json={"addr": "0x20000000", "hex_data": "aa"}
            ).get_json()
        self.assertFalse(data["success"])
        self.assertEqual(data["error"], "no fpb")


class TestMemoryReadStreamExtra(ExtraBase):
    def _post(self, body):
        response = self.client.post("/api/memory/read/stream", json=body)
        return _parse_sse_events(response.get_data(as_text=True))

    def test_non_numeric_size_rejected(self):
        data = self.client.post(
            "/api/memory/read/stream", json={"addr": "0x20000000", "size": "abc"}
        ).get_json()
        self.assertFalse(data["success"])
        self.assertEqual(data["error"], "Invalid 'size'")

    def test_worker_timeout_reported(self):
        with patch(GET_FPB, return_value=Mock()), patch(WORKER, return_value=False):
            events = self._post({"addr": "0x20000000", "size": 8})
        result = events[-1]
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "Operation timeout")

    def test_fpb_exception_reported(self):
        with patch(GET_FPB, side_effect=RuntimeError("no fpb")):
            events = self._post({"addr": "0x20000000", "size": 8})
        result = events[-1]
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "no fpb")

    def test_read_exception_reported(self):
        fpb = Mock()
        fpb.read_memory.side_effect = RuntimeError("serial dropped")
        with patch(GET_FPB, return_value=fpb):
            with patch(WORKER, side_effect=_mock_run_worker_sync):
                events = self._post({"addr": "0x20000000", "size": 8})
        result = events[-1]
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "serial dropped")


if __name__ == "__main__":
    unittest.main()
