#!/usr/bin/env python3
"""Functions that share a name: candidates, name@addr targets and --addr."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fpbinject.cli.arg_parser import build_parser  # noqa: E402
from fpbinject.cli.fpb_cli import FPBCLI, FPBCLIError, main  # noqa: E402
from fpbinject.client import Client  # noqa: E402
from fpbinject.core import elf_utils  # noqa: E402
from fpbinject.core.state import DeviceState  # noqa: E402
from fpbinject.fpb_inject import FPBInject  # noqa: E402

MOD = "fpbinject.fpb_inject"

# Two static functions called blink_cb, a weak/strong pair at one address, a
# Thumb-bit alias, a variable with a function's name and C++ overloads
NM_RAW = (
    "08004121 t blink_cb\n"
    "08005231 t blink_cb\n"
    "08001001 T main\n"
    "08001000 W main\n"
    "20000010 b blink_cb\n"
    "08002001 T _ZN3Foo3barEi\n"
    "08002101 T _ZN3Foo3barEc\n"
    "08003001 T unique_fn\n"
)
NM_DEMANGLED = (
    "08004121 t blink_cb\n"
    "08005231 t blink_cb\n"
    "08001001 T main\n"
    "08001000 W main\n"
    "20000010 b blink_cb\n"
    "08002001 T Foo::bar(int)\n"
    "08002101 T Foo::bar(char)\n"
    "08003001 T unique_fn\n"
)


class ElfTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.elf = os.path.join(self.tmp.name, "app.elf")
        with open(self.elf, "wb") as f:
            f.write(b"\x7fELF")
        elf_utils._ambiguous_cache.pop(self.elf, None)


class TestSymbolCandidates(ElfTestCase):
    def _candidates(self, name):
        with patch("subprocess.run") as run:
            run.side_effect = [
                Mock(returncode=0, stdout=NM_RAW),
                Mock(returncode=0, stdout=NM_DEMANGLED),
            ]
            return elf_utils.get_symbol_candidates(self.elf, name)

    def test_same_name_at_two_addresses_lists_both_sorted(self):
        found = self._candidates("blink_cb")
        self.assertEqual([c["addr"] for c in found], [0x08004121, 0x08005231])
        self.assertEqual({c["nm_type"] for c in found}, {"t"})

    def test_variable_with_the_same_name_is_not_a_candidate(self):
        found = self._candidates("blink_cb")
        self.assertNotIn(0x20000010, [c["addr"] for c in found])

    def test_one_function_at_one_address_is_not_ambiguous(self):
        # weak and strong symbols, and the Thumb bit, do not make two functions
        self.assertEqual(self._candidates("main"), [])
        self.assertEqual(self._candidates("unique_fn"), [])

    def test_overloads_share_their_short_name(self):
        found = self._candidates("Foo::bar")
        self.assertEqual([c["addr"] for c in found], [0x08002001, 0x08002101])
        self.assertEqual(
            [c["name"] for c in found], ["Foo::bar(int)", "Foo::bar(char)"]
        )

    def test_unknown_name_and_missing_elf(self):
        self.assertEqual(self._candidates("nothing"), [])
        self.assertEqual(elf_utils.get_symbol_candidates("/nonexistent.elf", "x"), [])

    def test_result_is_a_copy(self):
        found = self._candidates("blink_cb")
        found[0]["addr"] = 0
        with patch("subprocess.run") as run:
            again = elf_utils.get_symbol_candidates(self.elf, "blink_cb")
            run.assert_not_called()  # served from the cache
        self.assertEqual(again[0]["addr"], 0x08004121)

    def test_cache_is_dropped_when_the_elf_changes(self):
        self._candidates("blink_cb")
        st = os.stat(self.elf)
        os.utime(self.elf, (st.st_atime, st.st_mtime + 10))
        with patch("subprocess.run") as run:
            run.side_effect = [
                Mock(returncode=0, stdout="08000000 t blink_cb\n"),
                Mock(returncode=0, stdout="08000000 t blink_cb\n"),
            ]
            self.assertEqual(elf_utils.get_symbol_candidates(self.elf, "blink_cb"), [])
            self.assertEqual(run.call_count, 2)

    def test_get_symbols_keeps_returning_the_last_one(self):
        with patch("subprocess.run") as run:
            run.side_effect = [
                Mock(returncode=0, stdout=NM_RAW),
                Mock(returncode=0, stdout=NM_DEMANGLED),
            ]
            symbols = elf_utils.get_symbols(self.elf)
        self.assertEqual(symbols["blink_cb"]["addr"], 0x20000010)  # the variable


class TestDescribeAddresses(ElfTestCase):
    def test_maps_addresses_to_file_and_line(self):
        out = "0x08004120\n/src/a.c:12\n0x08005230\n/src/b.c:40\n"
        with patch("subprocess.run", return_value=Mock(stdout=out)) as run:
            where = elf_utils.describe_addresses(self.elf, [0x08004121, 0x08005231])
        self.assertEqual(where, {0x08004121: "/src/a.c:12", 0x08005231: "/src/b.c:40"})
        cmd = run.call_args[0][0]
        self.assertIn("0x8004120", cmd)  # the Thumb bit is dropped
        self.assertIn("0x8005230", cmd)

    def test_unknown_locations_are_left_out(self):
        out = "0x08004120\n??:0\n0x08005230\n/src/b.c:40\n"
        with patch("subprocess.run", return_value=Mock(stdout=out)):
            where = elf_utils.describe_addresses(self.elf, [0x08004121, 0x08005231])
        self.assertEqual(where, {0x08005231: "/src/b.c:40"})

    def test_every_form_of_unknown_location_is_left_out(self):
        # older binutils print "??:0" or "??:?", newer ones ":?"
        out = (
            "0x1000\n??:0\n0x2000\n??:?\n0x3000\n:?\n0x4000\n?:?\n0x5000\n/src/c.c:7\n"
        )
        with patch("subprocess.run", return_value=Mock(stdout=out)):
            where = elf_utils.describe_addresses(
                self.elf, [0x1000, 0x2000, 0x3000, 0x4000, 0x5000]
            )
        self.assertEqual(where, {0x5000: "/src/c.c:7"})

    def test_failure_and_empty_input(self):
        self.assertEqual(elf_utils.describe_addresses(self.elf, []), {})
        with patch("subprocess.run", side_effect=OSError("no tool")):
            self.assertEqual(elf_utils.describe_addresses(self.elf, [0x1000]), {})


class FpbCase(ElfTestCase):
    def setUp(self):
        super().setUp()
        self.device = DeviceState()
        self.device.ser = Mock()
        self.device.elf_path = self.elf
        self.fpb = FPBInject(self.device)

    def candidates(self, name, listing):
        """Make elf_utils report ``listing`` for ``name`` (and nothing else)."""
        return patch(
            f"{MOD}.elf_utils.get_symbol_candidates",
            side_effect=lambda elf, n, tc=None: listing if n == name else [],
        )


TWO = [
    {"addr": 0x08004121, "nm_type": "t", "name": "blink_cb"},
    {"addr": 0x08005231, "nm_type": "t", "name": "blink_cb"},
]


class TestParseTargetSpec(unittest.TestCase):
    def test_forms(self):
        parse = FPBInject.parse_target_spec
        self.assertEqual(parse("blink_cb"), ("blink_cb", None))
        self.assertEqual(parse("blink_cb@0x08005230"), ("blink_cb", 0x08005230))
        self.assertEqual(parse("blink_cb@0x08005230"), ("blink_cb", 0x08005230))
        self.assertEqual(parse("Foo::bar(int)@0x8002001"), ("Foo::bar(int)", 0x8002001))
        # not an address: the name is taken as it is
        self.assertEqual(parse("a@b"), ("a@b", None))
        self.assertEqual(parse("a@1234"), ("a@1234", None))
        self.assertEqual(parse(""), ("", None))
        self.assertEqual(parse(None), (None, None))


class TestResolveTarget(FpbCase):
    def test_ambiguous_name_is_refused_with_the_candidates(self):
        where = {0x08004121: "/src/a.c:12", 0x08005231: "/src/b.c:40"}
        with (
            self.candidates("blink_cb", TWO),
            patch(f"{MOD}.elf_utils.describe_addresses", return_value=where),
        ):
            addr, name, err = self.fpb.resolve_target("blink_cb")
        self.assertIsNone(addr)
        self.assertEqual(name, "blink_cb")
        self.assertIn("ambiguous", err["error"])
        self.assertIn("2 functions", err["error"])
        self.assertIn("blink_cb@0x<address>", err["error"])
        self.assertIn("0x08004121  t  /src/a.c:12", err["error"])
        self.assertEqual(
            err["candidates"][1],
            {
                "addr": "0x08005231",
                "type": "t",
                "name": "blink_cb",
                "location": "/src/b.c:40",
            },
        )

    def test_location_falls_back_to_the_name(self):
        with (
            self.candidates("blink_cb", TWO),
            patch(f"{MOD}.elf_utils.describe_addresses", return_value={}),
        ):
            _, _, err = self.fpb.resolve_target("blink_cb")
        self.assertIn("0x08004121  t  blink_cb", err["error"])

    def test_address_picks_one_of_the_candidates(self):
        with self.candidates("blink_cb", TWO):
            self.assertEqual(
                self.fpb.resolve_target("blink_cb@0x08005231"),
                (0x08005231, "blink_cb", None),
            )
            # the Thumb bit may be missing
            addr, name, err = self.fpb.resolve_target("blink_cb@0x08005230")
        self.assertEqual((addr, name, err), (0x08005230, "blink_cb", None))

    def test_address_of_another_function_is_refused(self):
        with (
            self.candidates("blink_cb", TWO),
            patch(f"{MOD}.elf_utils.describe_addresses", return_value={}),
        ):
            addr, name, err = self.fpb.resolve_target("blink_cb@0x08003000")
        self.assertIsNone(addr)
        self.assertIn("0x08003000 is not one of the functions named", err["error"])
        self.assertEqual(len(err["candidates"]), 2)

    def test_unique_name_resolves_as_before(self):
        with (
            self.candidates("x", []),
            patch.object(self.fpb, "_resolve_symbol_addr", return_value=0x08003001),
        ):
            self.assertEqual(
                self.fpb.resolve_target("unique_fn"), (0x08003001, "unique_fn", None)
            )

    def test_unique_name_with_its_own_address_is_accepted(self):
        with (
            self.candidates("x", []),
            patch.object(self.fpb, "_resolve_symbol_addr", return_value=0x08003001),
        ):
            addr, _, err = self.fpb.resolve_target("unique_fn@0x08003000")
        self.assertEqual((addr, err), (0x08003000, None))

    def test_unique_name_with_a_wrong_address_is_refused(self):
        with (
            self.candidates("x", []),
            patch.object(self.fpb, "_resolve_symbol_addr", return_value=0x08003001),
        ):
            addr, name, err = self.fpb.resolve_target("unique_fn@0x08009000")
        self.assertIsNone(addr)
        self.assertIn("0x08009000 is not the address of 'unique_fn'", err["error"])
        self.assertIn("0x08003001", err["error"])
        self.assertNotIn("candidates", err)

    def test_unknown_name(self):
        with (
            self.candidates("x", []),
            patch.object(self.fpb, "_resolve_symbol_addr", return_value=None),
        ):
            addr, name, err = self.fpb.resolve_target("nothing")
            self.assertEqual(
                (addr, name, err),
                (
                    None,
                    "nothing",
                    {"error": "Target function 'nothing' not found in ELF"},
                ),
            )
            # a name that is not in the ELF takes the address it is given
            self.assertEqual(
                self.fpb.resolve_target("nothing@0x08004000"),
                (0x08004000, "nothing", None),
            )

    def test_without_an_elf_only_the_symbol_lookup_is_used(self):
        self.device.elf_path = None
        with (
            patch(f"{MOD}.elf_utils.get_symbol_candidates") as cand,
            patch.object(self.fpb, "_resolve_symbol_addr", return_value=0x08003001),
        ):
            self.assertEqual(self.fpb.resolve_target("unique_fn")[0], 0x08003001)
        cand.assert_not_called()


class TestInjectUsesTheResolvedTarget(FpbCase):
    def _inject(self, target, listing):
        with ExitStack() as stack:
            stack.enter_context(self.candidates("blink_cb", listing))
            stack.enter_context(
                patch(f"{MOD}.elf_utils.describe_addresses", return_value={})
            )
            stack.enter_context(
                patch.object(self.fpb, "_resolve_symbol_addr", return_value=None)
            )
            slot = stack.enter_context(
                patch.object(self.fpb, "find_slot_for_target", return_value=(0, False))
            )
            stack.enter_context(
                patch.object(self.fpb, "info", return_value=({"fpb_version": 1}, ""))
            )
            stack.enter_context(
                patch.object(self.fpb, "alloc", return_value=(0x20001000, ""))
            )
            stack.enter_context(
                patch.object(self.fpb, "upload", return_value=(True, {"time": 0.1}))
            )
            tpatch = stack.enter_context(
                patch.object(self.fpb, "tpatch", return_value=(True, "ok"))
            )
            compile_inject = stack.enter_context(
                patch.object(
                    self.fpb,
                    "compile_inject",
                    return_value=(b"\x00" * 16, {"blink_cb": 0x20001000}, ""),
                )
            )
            out = self.fpb.inject(source_content="src", target_func=target)
        return out, slot, tpatch, compile_inject

    def test_ambiguous_target_stops_before_the_device_is_touched(self):
        (ok, res), slot, tpatch, compile_inject = self._inject("blink_cb", TWO)
        self.assertFalse(ok)
        self.assertIn("ambiguous", res["error"])
        self.assertEqual(len(res["candidates"]), 2)
        slot.assert_not_called()
        compile_inject.assert_not_called()
        tpatch.assert_not_called()

    def test_target_with_an_address_patches_that_function(self):
        (ok, res), slot, tpatch, _ = self._inject("blink_cb@0x08005231", TWO)
        self.assertTrue(ok)
        self.assertEqual(res["target_addr"], "0x08005231")
        slot.assert_called_once_with(0x08005231)
        tpatch.assert_called_once_with(0, 0x08005231, 0x20001001)
        # the patch function is found by the plain name, and that is what is kept
        self.assertEqual(res["inject_func"], "blink_cb")
        self.assertEqual(self.device.last_inject_target, "blink_cb")


class TestInjectMultiWithAmbiguousTarget(FpbCase):
    def test_the_ambiguous_one_fails_and_the_others_go_on(self):
        symbols = {"blink_cb": 0x20001000, "unique_fn": 0x20001100}

        def fake_inject(**kw):
            if kw["target_func"] == "blink_cb":
                return False, {"error": "Target function 'blink_cb' is ambiguous"}
            return True, {"slot": 1, "target_addr": "0x08003001"}

        with (
            patch.object(
                self.fpb, "compile_inject", return_value=(b"\x00" * 8, symbols, "")
            ),
            patch.object(self.fpb, "_resolve_symbol_addr", return_value=0x08000000),
            patch.object(self.fpb, "inject", side_effect=fake_inject),
        ):
            ok, res = self.fpb.inject_multi(source_content="src")
        self.assertTrue(ok)
        self.assertEqual(res["successful_count"], 1)
        failed = [i for i in res["injections"] if not i["success"]]
        self.assertEqual(failed[0]["target_func"], "blink_cb")
        self.assertIn("ambiguous", failed[0]["error"])
        self.assertTrue(any("blink_cb" in e for e in res["errors"]))


class TestCliAddr(unittest.TestCase):
    def test_parser_accepts_decimal_hex_and_nothing(self):
        parser = build_parser("fpbinject")
        a = parser.parse_args(["inject", "blink_cb", "p.c", "--addr", "0x08005230"])
        self.assertEqual(a.addr, 0x08005230)
        self.assertEqual(
            parser.parse_args(["inject", "t", "p.c", "--addr", "4096"]).addr, 4096
        )
        self.assertIsNone(parser.parse_args(["inject", "t", "p.c"]).addr)

    def test_main_passes_the_address_on(self):
        with patch("sys.argv", ["fpb_cli.py", "inject", "t", "p.c", "--addr", "0x10"]):
            with patch("fpbinject.cli.fpb_cli.FPBCLI") as cls:
                cls.return_value = MagicMock(had_failure=False)
                main()
        self.assertEqual(cls.return_value.inject.call_args.kwargs["target_addr"], 0x10)

    def _cli_inject(self, target, **kw):
        cli = FPBCLI()
        self.addCleanup(cli.cleanup)
        cli._proxy = MagicMock()
        cli._proxy.inject.return_value = {"success": True}
        with tempfile.NamedTemporaryFile("w", suffix=".c") as src:
            src.write("/* FPB_INJECT */\nvoid f(void) {}\n")
            src.flush()
            with patch("builtins.print"):
                cli.inject(target, src.name, **kw)
        return cli._proxy.inject.call_args.kwargs

    def test_addr_becomes_a_target_spec(self):
        sent = self._cli_inject("blink_cb", target_addr=0x08005230)
        self.assertEqual(sent["target_func"], "blink_cb@0x08005230")

    def test_without_addr_the_name_is_sent_as_it_is(self):
        self.assertEqual(self._cli_inject("blink_cb")["target_func"], "blink_cb")

    def test_address_given_twice_is_an_error(self):
        cli = FPBCLI()
        self.addCleanup(cli.cleanup)
        cli._proxy = MagicMock()
        with patch("builtins.print") as out:
            cli.inject("blink_cb@0x10", "p.c", target_addr=0x10)
        self.assertTrue(cli.had_failure)
        self.assertIn("once", str(out.call_args_list))
        cli._proxy.inject.assert_not_called()
        self.assertTrue(issubclass(FPBCLIError, Exception))


class TestSdkTargetAddr(unittest.TestCase):
    def test_proxy_mode_sends_the_spec(self):
        client = Client("http://127.0.0.1:5500")
        client._proxy = MagicMock()
        client._call = lambda fn, **kw: fn(**kw)
        client.inject("blink_cb", "p.c", target_addr=0x08005230)
        sent = client._proxy.inject.call_args.kwargs
        self.assertEqual(sent["target_func"], "blink_cb@0x08005230")

    def test_name_only_is_unchanged(self):
        client = Client("http://127.0.0.1:5500")
        client._proxy = MagicMock()
        client._call = lambda fn, **kw: fn(**kw)
        client.inject("blink_cb", "p.c")
        self.assertEqual(
            client._proxy.inject.call_args.kwargs["target_func"], "blink_cb"
        )


@unittest.skipUnless(shutil.which("arm-none-eabi-gcc"), "needs the ARM toolchain")
class TestRealElf(unittest.TestCase):
    """Two static functions with one name, built and read back with real tools."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        flags = [
            "-mcpu=cortex-m4",
            "-mthumb",
            "-g",
            "-O0",
            "-nostdlib",
            "-ffreestanding",
        ]
        sources = {
            "a.c": "static int blink_cb(int x) { return x + 1; }\n"
            "int a_entry(int x) { return blink_cb(x); }\n",
            "b.c": "static int blink_cb(int x) { return x * 3 + 7; }\n"
            "int b_entry(int x) { return blink_cb(x); }\n"
            "int main(void) { return b_entry(1); }\n",
        }
        objs = []
        for name, text in sources.items():
            path = os.path.join(cls.tmp.name, name)
            with open(path, "w") as f:
                f.write(text)
            obj = path[:-2] + ".o"
            subprocess.run(
                ["arm-none-eabi-gcc", *flags, "-c", path, "-o", obj], check=True
            )
            objs.append(obj)
        cls.elf = os.path.join(cls.tmp.name, "dup.elf")
        subprocess.run(
            ["arm-none-eabi-gcc", *flags[:2], "-nostdlib", "-Wl,-e,main", *objs]
            + ["-o", cls.elf],
            check=True,
        )

    def test_candidates_carry_their_source_file(self):
        found = elf_utils.get_symbol_candidates(self.elf, "blink_cb")
        self.assertEqual(len(found), 2)
        where = elf_utils.describe_addresses(self.elf, [c["addr"] for c in found])
        files = sorted(os.path.basename(where[c["addr"]]) for c in found)
        self.assertEqual(files, ["a.c:1", "b.c:1"])

    def test_unique_names_are_not_ambiguous(self):
        for name in ("a_entry", "b_entry", "main"):
            self.assertEqual(elf_utils.get_symbol_candidates(self.elf, name), [])

    def test_resolve_target_end_to_end(self):
        device = DeviceState()
        device.elf_path = self.elf
        fpb = FPBInject(device)
        addr, _, err = fpb.resolve_target("blink_cb")
        self.assertIsNone(addr)
        self.assertEqual(len(err["candidates"]), 2)
        self.assertTrue(all(c["location"] for c in err["candidates"]))
        second = int(err["candidates"][1]["addr"], 16)
        self.assertEqual(
            fpb.resolve_target(f"blink_cb@0x{second:x}"), (second, "blink_cb", None)
        )
        self.assertIsNotNone(fpb.resolve_target("a_entry")[0])


if __name__ == "__main__":
    unittest.main()
