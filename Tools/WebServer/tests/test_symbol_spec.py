#!/usr/bin/env python3

# MIT License
# Copyright (c) 2025 - 2026 _VIFEXTech

"""Data symbols that share a name: candidates, name@0xADDR and the routes.

Two files that each define ``static int counter`` give two symbols called
``counter``. A read or write by that name must not silently pick one.
"""

import os
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fpbinject.app.utils import symbol_spec  # noqa: E402
from fpbinject.core import elf_utils  # noqa: E402
from fpbinject.core.state import state  # noqa: E402

# Two statics called counter, one called state, a function, a variable that
# shares a function's name, and one unique variable
NM = (
    "20000010 d counter\n"
    "20000020 d counter\n"
    "20000030 b state\n"
    "08000101 T counter_fn\n"
    "20000040 B g_unique\n"
    "08000201 t blink\n"
    "20000050 b blink\n"
)
NM_L = (
    "20000010 d counter\t/src/app/a.c:3\n"
    "20000020 d counter\t/src/app/b.c:3\n"
    "20000030 b state\t/src/app/a.c:9\n"
    "08000101 T counter_fn\t/src/app/a.c:12\n"
)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.elf = os.path.join(self.tmp.name, "fw.elf")
        with open(self.elf, "wb") as f:
            f.write(b"\x7fELF")
        for cache in (
            elf_utils._ambiguous_cache,
            elf_utils._ambiguous_data_cache,
            elf_utils._data_location_cache,
        ):
            cache.pop(self.elf, None)
        self.run_patch = patch("subprocess.run", side_effect=self._nm)
        self.run = self.run_patch.start()
        self.addCleanup(self.run_patch.stop)
        self.old = (state.device.elf_path, state.device.toolchain_path)
        state.device.elf_path = self.elf
        state.device.toolchain_path = None
        self.addCleanup(self._restore)

    def _restore(self):
        state.device.elf_path, state.device.toolchain_path = self.old

    @staticmethod
    def _nm(cmd, **kwargs):
        return Mock(returncode=0, stdout=NM_L if "-l" in cmd else NM)


class TestDataCandidates(Base):
    def test_two_statics_are_candidates_with_their_files(self):
        found = symbol_spec.data_candidates("counter")
        self.assertEqual([c["addr"] for c in found], [0x20000010, 0x20000020])
        self.assertEqual(
            [c["location"] for c in found], ["/src/app/a.c:3", "/src/app/b.c:3"]
        )

    def test_unique_names_and_functions_are_not_data_candidates(self):
        self.assertEqual(symbol_spec.data_candidates("g_unique"), [])
        self.assertEqual(symbol_spec.data_candidates("counter_fn"), [])
        # a variable and a function called blink: one of each, not ambiguous
        self.assertEqual(symbol_spec.data_candidates("blink"), [])
        self.assertEqual(
            elf_utils.get_symbol_candidates(self.elf, "blink", kind="data"), []
        )

    def test_function_candidates_are_unchanged(self):
        self.assertEqual(elf_utils.get_symbol_candidates(self.elf, "counter"), [])

    def test_locations_are_cached_per_elf_version(self):
        elf_utils.describe_data_addresses(self.elf, [0x20000010])
        calls = len(self.run.call_args_list)
        elf_utils.describe_data_addresses(self.elf, [0x20000020])
        self.assertEqual(len(self.run.call_args_list), calls)
        self.assertEqual(elf_utils.describe_data_addresses(self.elf, []), {})

    def test_location_lookup_failure_is_empty(self):
        with patch("subprocess.run", side_effect=OSError("no nm")):
            elf_utils._data_location_cache.pop(self.elf, None)
            self.assertEqual(
                elf_utils.describe_data_addresses(self.elf, [0x20000010]), {}
            )

    def test_no_elf(self):
        state.device.elf_path = ""
        self.assertEqual(symbol_spec.data_candidates("counter"), [])
        self.assertEqual(
            elf_utils.describe_data_addresses("/nope.elf", [1]),
            {},
        )


class TestResolve(Base):
    def lookup(self, name):
        self.asked.append(name)
        table = {
            "'a.c'::counter": {"addr": 0x20000010, "size": 4, "type": "variable"},
            "'b.c'::counter": {"addr": 0x20000020, "size": 4, "type": "variable"},
            "g_unique": {"addr": 0x20000040, "size": 4, "type": "variable"},
        }
        return table.get(name)

    def setUp(self):
        super().setUp()
        self.asked = []

    def test_bare_shared_name_is_refused_with_the_choices(self):
        info, _, err = symbol_spec.resolve_symbol("counter", self.lookup)
        self.assertIsNone(info)
        self.assertFalse(err["success"])
        self.assertIn("names 2 symbols", err["error"])
        self.assertIn("counter@0x20000010 (/src/app/a.c:3)", err["error"])
        self.assertEqual(
            [c["name"] for c in err["candidates"]],
            ["counter@0x20000010", "counter@0x20000020"],
        )
        self.assertEqual(self.asked, [])  # GDB was not asked to guess

    def test_address_picks_the_static_of_its_file(self):
        info, gdb_name, err = symbol_spec.resolve_symbol(
            "counter@0x20000020", self.lookup
        )
        self.assertIsNone(err)
        self.assertEqual(gdb_name, "'b.c'::counter")
        self.assertEqual(info["addr"], 0x20000020)

    def test_address_that_is_not_one_of_them_is_refused(self):
        _, _, err = symbol_spec.resolve_symbol("counter@0x20000099", self.lookup)
        self.assertIn("is not the address of 'counter'", err["error"])
        self.assertEqual(len(err["candidates"]), 2)

    def test_gdb_answer_for_another_address_is_refused(self):
        def wrong(name):
            return {"addr": 0x20000010, "size": 4}

        _, _, err = symbol_spec.resolve_symbol("counter@0x20000020", wrong)
        self.assertIn("0x20000010 in the ELF", err["error"])

    def test_without_debug_info_the_statics_cannot_be_told_apart(self):
        with patch.object(elf_utils, "describe_data_addresses", return_value={}):
            _, _, err = symbol_spec.resolve_symbol("counter@0x20000010", self.lookup)
        self.assertIn("no debug info", err["error"])

    def test_unique_name_works_by_name_and_with_its_address(self):
        info, gdb_name, err = symbol_spec.resolve_symbol("g_unique", self.lookup)
        self.assertEqual((info["addr"], gdb_name, err), (0x20000040, "g_unique", None))
        info, _, err = symbol_spec.resolve_symbol("g_unique@0x20000040", self.lookup)
        self.assertIsNone(err)
        _, _, err = symbol_spec.resolve_symbol("g_unique@0x20000044", self.lookup)
        self.assertIn("is not the address", err["error"])

    def test_unknown_name_is_left_to_the_route(self):
        self.assertEqual(
            symbol_spec.resolve_symbol("nope", self.lookup), (None, "nope", None)
        )

    def test_parse_spec(self):
        self.assertEqual(symbol_spec.parse_spec("a@0x10"), ("a", 0x10))
        self.assertEqual(symbol_spec.parse_spec("a@10"), ("a@10", None))
        self.assertEqual(symbol_spec.parse_spec("a"), ("a", None))


class TestSearchExpansion(Base):
    def test_shared_data_names_become_one_entry_each(self):
        matched = [
            {"name": "counter", "addr": "0x20000020", "type": "variable"},
            {"name": "counter_fn", "addr": "0x08000101", "type": "function"},
            {"name": "g_unique", "addr": "0x20000040", "type": "variable"},
        ]
        out = symbol_spec.expand_search_results(matched)
        self.assertEqual(
            [e["name"] for e in out],
            ["counter@0x20000010", "counter@0x20000020", "counter_fn", "g_unique"],
        )
        self.assertEqual(out[1]["location"], "/src/app/b.c:3")


class TestRoutes(Base):
    """The symbol routes refuse the bare name and use the scoped GDB name."""

    def setUp(self):
        super().setUp()
        from fpbinject.app import create_app
        from fpbinject.app.routes import symbols as routes

        self.routes = routes
        routes._symbol_detail_cache.clear()
        routes._struct_layout_cache.clear()
        self.client = create_app().test_client()
        state.symbols = {
            "counter": {"addr": 0x20000020, "sym_type": "variable"},
            "g_unique": {"addr": 0x20000040, "sym_type": "variable"},
        }
        state.symbols_loaded = True
        self.addCleanup(setattr, state, "symbols_loaded", False)
        self.addCleanup(setattr, state, "symbols", {})
        self.gdb = Mock(is_alive=True)
        self.gdb.lookup_symbol.side_effect = lambda n: {
            "'a.c'::counter": {
                "addr": 0x20000010,
                "size": 4,
                "type": "variable",
                "section": ".data",
                "c_type": "int",
            },
            "'b.c'::counter": {
                "addr": 0x20000020,
                "size": 4,
                "type": "variable",
                "section": ".data",
                "c_type": "int",
            },
        }.get(n)
        self.gdb.read_symbol_value_and_layout.return_value = (b"\x02\0\0\0", None)
        old = state.gdb_session
        state.gdb_session = self.gdb
        self.addCleanup(setattr, state, "gdb_session", old)

    def test_search_lists_every_counter(self):
        r = self.client.get("/api/symbols/search?q=counter").get_json()
        self.assertEqual(
            [s["name"] for s in r["symbols"]],
            ["counter@0x20000010", "counter@0x20000020"],
        )

    def test_value_by_bare_name_is_refused(self):
        r = self.client.get("/api/symbols/value?name=counter").get_json()
        self.assertFalse(r["success"])
        self.assertEqual(len(r["candidates"]), 2)
        self.gdb.lookup_symbol.assert_not_called()

    def test_value_by_spec_asks_gdb_for_that_static(self):
        r = self.client.get("/api/symbols/value?name=counter@0x20000020").get_json()
        self.assertTrue(r["success"], r)
        self.assertEqual(r["addr"], "0x20000020")
        self.assertEqual(r["decoded_value"], 2)
        self.gdb.read_symbol_value_and_layout.assert_called_with("'b.c'::counter")

    def test_write_by_bare_name_is_refused_before_the_device(self):
        with patch.object(self.routes, "_run_serial_op") as op:
            r = self.client.post(
                "/api/symbols/write", json={"name": "counter", "hex_data": "01000000"}
            ).get_json()
        self.assertFalse(r["success"])
        op.assert_not_called()

    def test_write_by_spec_writes_that_address(self):
        fpb = Mock()
        fpb.write_memory.return_value = (True, "ok")
        with (
            patch.object(self.routes, "_get_fpb_inject", return_value=fpb),
            patch.object(
                self.routes, "_run_serial_op", side_effect=lambda f, **kw: f()
            ),
        ):
            r = self.client.post(
                "/api/symbols/write",
                json={"name": "counter@0x20000010", "hex_data": "01000000"},
            ).get_json()
        self.assertTrue(r["success"], r)
        fpb.write_memory.assert_called_once_with(0x20000010, b"\x01\0\0\0")


if __name__ == "__main__":
    unittest.main()
