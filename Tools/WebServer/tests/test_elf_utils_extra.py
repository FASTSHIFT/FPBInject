#!/usr/bin/env python3
"""Additional tests for core/elf_utils.py (decompile flow, parsing edge cases)."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.core import elf_utils  # noqa: E402
from test_elf_memory_regions import _build_elf32, _build_elf64  # noqa: E402

PT_LOAD = 1


class TestTruncatedProgramHeaders(unittest.TestCase):
    """A file cut inside the program header table keeps the complete entries."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _regions(self, data):
        path = os.path.join(self.tmp.name, "cut.elf")
        with open(path, "wb") as f:
            f.write(data)
        return elf_utils.get_memory_regions(path)

    def test_elf32_truncated_second_header(self):
        full = _build_elf32(
            [(PT_LOAD, 0x08000000, 0x1000), (PT_LOAD, 0x20000000, 0x800)]
        )
        # 52-byte header + 32-byte first phdr + 10 bytes of the second one
        regions = self._regions(full[: 52 + 32 + 10])
        self.assertEqual(len(regions), 1)
        start, end = regions[0]
        self.assertLessEqual(start, 0x08000000)
        self.assertGreaterEqual(end, 0x08001000)
        self.assertLess(end, 0x20000000)

    def test_elf64_truncated_second_header(self):
        full = _build_elf64(
            [(PT_LOAD, 0x08000000, 0x1000), (PT_LOAD, 0x20000000, 0x800)]
        )
        regions = self._regions(full[: 64 + 56 + 20])
        self.assertEqual(len(regions), 1)
        start, end = regions[0]
        self.assertLessEqual(start, 0x08000000)
        self.assertLess(end, 0x20000000)


class TestGetSymbolsMalformedLines(unittest.TestCase):
    @patch("subprocess.run")
    def test_unparsable_address_lines_are_skipped(self, mock_run):
        mangled = "zzzzzzzz T bad_sym\n08000000 T good_sym\n"
        demangled = "yyyyyyyy T bad_cpp(int)\n08000010 T good_cpp(int)\n"
        mock_run.side_effect = [
            Mock(returncode=0, stdout=mangled),
            Mock(returncode=0, stdout=demangled),
        ]
        symbols = elf_utils.get_symbols("/tmp/app.elf")
        self.assertEqual(
            symbols["good_sym"], {"addr": 0x08000000, "sym_type": "function"}
        )
        self.assertEqual(
            symbols["good_cpp"], {"addr": 0x08000010, "sym_type": "function"}
        )
        self.assertIn("good_cpp(int)", symbols)
        self.assertNotIn("bad_sym", symbols)
        self.assertNotIn("bad_cpp", symbols)
        self.assertNotIn("bad_cpp(int)", symbols)


class TestGetSymbolsFailure(unittest.TestCase):
    @patch("subprocess.run", side_effect=subprocess.CalledProcessError(1, "nm"))
    def test_tool_failure_returns_empty_dict(self, _mock_run):
        with self.assertLogs("fpbinject.core.elf_utils", level="ERROR"):
            self.assertEqual(elf_utils.get_symbols("/tmp/app.elf"), {})


class TestDisassembleEdgeCases(unittest.TestCase):
    @patch("subprocess.run")
    def test_stops_after_two_consecutive_blank_lines(self, mock_run):
        out = (
            "08000000 <main>:\n"
            " 8000000: push {r7, lr}\n"
            "\n"
            "\n"
            " 8000010: unrelated_tail\n"
        )
        mock_run.return_value = Mock(returncode=0, stdout=out)
        ok, text = elf_utils.disassemble_function("/tmp/app.elf", "main")
        self.assertTrue(ok)
        self.assertIn("push {r7, lr}", text)
        self.assertNotIn("unrelated_tail", text)

    @patch("subprocess.run")
    def test_no_matching_function_header(self, mock_run):
        mock_run.return_value = Mock(returncode=0, stdout="08000000 <other>:\n nop\n")
        ok, text = elf_utils.disassemble_function("/tmp/app.elf", "main")
        self.assertFalse(ok)
        self.assertEqual(text, "Could not extract disassembly for 'main'")

    @patch("subprocess.run")
    def test_section_banner_truncates_output(self, mock_run):
        out = (
            "08000000 <main>:\n"
            " 8000000: push {r7, lr}\n"
            "Disassembly of section .fini:\n"
            " 8000004: should_not_appear\n"
        )
        mock_run.return_value = Mock(returncode=0, stdout=out)
        ok, text = elf_utils.disassemble_function("/tmp/app.elf", "main")
        self.assertTrue(ok)
        self.assertIn("push {r7, lr}", text)
        self.assertNotIn("Disassembly of section", text)
        self.assertNotIn("should_not_appear", text)

    @patch("subprocess.run", side_effect=OSError("exec format error"))
    def test_unexpected_error_is_reported(self, _mock_run):
        with self.assertLogs("fpbinject.core.elf_utils", level="ERROR"):
            ok, text = elf_utils.disassemble_function("/tmp/app.elf", "main")
        self.assertFalse(ok)
        self.assertEqual(text, "exec format error")


class TestGhidraCacheCleanupErrors(unittest.TestCase):
    def setUp(self):
        elf_utils.clear_ghidra_cache()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(elf_utils.clear_ghidra_cache)

    def test_rmtree_failure_when_replacing_project_is_ignored(self):
        old_dir = os.path.join(self.tmp.name, "old_project")
        os.makedirs(old_dir)
        elf = os.path.join(self.tmp.name, "a.elf")
        with open(elf, "wb") as f:
            f.write(b"x")
        cache = elf_utils._ghidra_project_cache
        cache.update(elf_path="/other.elf", elf_mtime=1.0, project_dir=old_dir)
        with patch("shutil.rmtree", side_effect=OSError("busy")):
            project_dir, name, is_new = elf_utils._get_cached_ghidra_project(elf, "/g")
        try:
            self.assertTrue(is_new)
            self.assertNotEqual(project_dir, old_dir)
            self.assertEqual(cache["project_dir"], project_dir)
            self.assertEqual(cache["elf_path"], elf)
        finally:
            shutil.rmtree(project_dir, ignore_errors=True)

    def test_rmtree_failure_in_clear_cache_still_resets_state(self):
        proj = os.path.join(self.tmp.name, "proj")
        os.makedirs(proj)
        cache = elf_utils._ghidra_project_cache
        cache.update(elf_path="/a.elf", elf_mtime=2.0, project_dir=proj)
        with patch("shutil.rmtree", side_effect=OSError("busy")):
            elf_utils.clear_ghidra_cache()
        self.assertIsNone(cache["elf_path"])
        self.assertIsNone(cache["elf_mtime"])
        self.assertIsNone(cache["project_dir"])


class TestDecompileFunction(unittest.TestCase):
    """decompile_function with a faked analyzeHeadless subprocess."""

    def setUp(self):
        elf_utils.clear_ghidra_cache()
        self.addCleanup(elf_utils.clear_ghidra_cache)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ghidra = os.path.join(self.tmp.name, "ghidra")
        os.makedirs(os.path.join(self.ghidra, "support"))
        self.headless = os.path.join(self.ghidra, "support", "analyzeHeadless")
        with open(self.headless, "w") as f:
            f.write("#!/bin/sh\n")
        self.elf = os.path.join(self.tmp.name, "app.elf")
        with open(self.elf, "wb") as f:
            f.write(b"\x7fELF")
        self.calls = []

    def _fake_run(self, output=None, returncode=0, stderr=""):
        """Build a subprocess.run stand-in that writes the script's output file."""

        def run(cmd, **kwargs):
            self.calls.append((cmd, kwargs))
            script = cmd[cmd.index("-postScript") + 1]
            self.script_dir = os.path.dirname(script)
            if output is not None:
                with open(script) as f:
                    m = re.search(r'output_path = "([^"]+)"', f.read())
                with open(m.group(1), "w") as out:
                    out.write(output)
            return Mock(returncode=returncode, stdout="", stderr=stderr)

        return run

    def _decompile(self, func="my_func"):
        return elf_utils.decompile_function(self.elf, func, self.ghidra)

    def test_first_run_imports_elf_and_returns_annotated_code(self):
        with patch("subprocess.run", side_effect=self._fake_run("int my_func(void){}")):
            ok, text = self._decompile()
        self.assertTrue(ok)
        self.assertIn("// Decompiled from: app.elf", text)
        self.assertIn("// Function: my_func", text)
        self.assertIn("// Decompiler: Ghidra", text)
        self.assertTrue(text.endswith("int my_func(void){}"))
        cmd, kwargs = self.calls[0]
        self.assertEqual(cmd[0], self.headless)
        self.assertEqual(cmd[3], "-import")
        self.assertEqual(cmd[4], self.elf)
        self.assertEqual(kwargs["timeout"], 180)
        self.assertFalse(
            os.path.exists(self.script_dir), "temp script dir must be removed"
        )

    def test_script_targets_requested_function(self):
        seen = {}

        def run(cmd, **kwargs):
            script = cmd[cmd.index("-postScript") + 1]
            with open(script) as f:
                seen["script"] = f.read()
            return Mock(returncode=0, stdout="", stderr="")

        with patch("subprocess.run", side_effect=run):
            self._decompile("special_fn")
        self.assertIn('func_name = "special_fn"', seen["script"])

    def test_second_run_reuses_project_without_analysis(self):
        with patch("subprocess.run", side_effect=self._fake_run("code")):
            self.assertTrue(self._decompile()[0])
            self.assertTrue(self._decompile()[0])
        first, second = self.calls
        self.assertIn("-import", first[0])
        self.assertNotIn("-process", first[0])
        self.assertIn("-process", second[0])
        self.assertEqual(second[0][second[0].index("-process") + 1], "app.elf")
        self.assertIn("-noanalysis", second[0])
        self.assertNotIn("-import", second[0])
        self.assertEqual(second[1]["timeout"], 30)
        self.assertEqual(first[0][1], second[0][1], "same project dir expected")

    def test_error_marker_in_output_is_returned_as_failure(self):
        with patch(
            "subprocess.run",
            side_effect=self._fake_run("ERROR: Function 'my_func' not found\n"),
        ):
            ok, text = self._decompile()
        self.assertFalse(ok)
        self.assertEqual(text, "Function 'my_func' not found")

    def test_error_marker_without_space_is_stripped_exactly(self):
        with patch("subprocess.run", side_effect=self._fake_run("ERROR:boom")):
            ok, text = self._decompile()
        self.assertFalse(ok)
        self.assertEqual(text, "boom")

    def test_no_output_and_success_exit_code(self):
        with patch("subprocess.run", side_effect=self._fake_run(None)):
            ok, text = self._decompile()
        self.assertFalse(ok)
        self.assertEqual(text, "Decompilation produced no output")

    def test_failed_first_analysis_keeps_cache_and_truncates_stderr(self):
        run = self._fake_run(None, returncode=1, stderr="E" * 500)
        with patch("subprocess.run", side_effect=run):
            with self.assertLogs("fpbinject.core.elf_utils", level="ERROR"):
                ok, text = self._decompile()
        self.assertFalse(ok)
        self.assertEqual(text, "Ghidra analysis failed: " + "E" * 200)
        self.assertEqual(elf_utils._ghidra_project_cache["elf_path"], self.elf)

    def test_failed_cached_run_clears_cache(self):
        with patch("subprocess.run", side_effect=self._fake_run("ok")):
            self.assertTrue(self._decompile()[0])
        run = self._fake_run(None, returncode=2, stderr="project corrupt")
        with patch("subprocess.run", side_effect=run):
            with self.assertLogs("fpbinject.core.elf_utils", level="ERROR"):
                ok, text = self._decompile()
        self.assertFalse(ok)
        self.assertIn("project corrupt", text)
        self.assertIsNone(elf_utils._ghidra_project_cache["project_dir"])

    def test_timeout_on_first_run(self):
        err = subprocess.TimeoutExpired(cmd="x", timeout=180)
        with patch("subprocess.run", side_effect=err):
            ok, text = self._decompile()
        self.assertFalse(ok)
        self.assertIn(">180s", text)
        self.assertEqual(elf_utils._ghidra_project_cache["elf_path"], self.elf)

    def test_timeout_on_cached_run_clears_cache(self):
        with patch("subprocess.run", side_effect=self._fake_run("ok")):
            self.assertTrue(self._decompile()[0])
        err = subprocess.TimeoutExpired(cmd="x", timeout=30)
        with patch("subprocess.run", side_effect=err):
            ok, text = self._decompile()
        self.assertFalse(ok)
        self.assertIn(">30s", text)
        self.assertIsNone(elf_utils._ghidra_project_cache["project_dir"])

    def test_missing_executable(self):
        with patch("subprocess.run", side_effect=FileNotFoundError("nope")):
            ok, text = self._decompile()
        self.assertFalse(ok)
        self.assertEqual(text, "Ghidra analyzeHeadless not found")

    def test_unexpected_exception(self):
        with patch("subprocess.run", side_effect=RuntimeError("kaput")):
            with self.assertLogs("fpbinject.core.elf_utils", level="ERROR"):
                ok, text = self._decompile()
        self.assertFalse(ok)
        self.assertEqual(text, "kaput")

    def test_headless_found_in_path_when_ghidra_path_unset(self):
        with patch("shutil.which", return_value=self.headless) as which:
            with patch("subprocess.run", side_effect=self._fake_run("body")):
                ok, text = elf_utils.decompile_function(self.elf, "my_func", None)
        which.assert_called_once_with("analyzeHeadless")
        self.assertTrue(ok)
        self.assertTrue(text.endswith("body"))
        self.assertEqual(self.calls[0][0][0], self.headless)

    def test_temp_dir_cleanup_failure_does_not_mask_result(self):
        with patch("subprocess.run", side_effect=self._fake_run("body")):
            with patch("shutil.rmtree", side_effect=OSError("busy")):
                ok, text = self._decompile()
        self.assertTrue(ok)
        self.assertTrue(text.endswith("body"))
        shutil.rmtree(self.script_dir, ignore_errors=True)

    def test_headless_at_install_root(self):
        os.remove(self.headless)
        root_script = os.path.join(self.ghidra, "analyzeHeadless")
        with open(root_script, "w") as f:
            f.write("#!/bin/sh\n")
        with patch("subprocess.run", side_effect=self._fake_run("body")):
            ok, _ = self._decompile()
        self.assertTrue(ok)
        self.assertEqual(self.calls[0][0][0], root_script)


class TestGetSignatureReadelfFallback(unittest.TestCase):
    DWARF = (
        " <1><2d>: Abbrev Number: 5 (DW_TAG_subprogram)\n"
        "    <2e>   DW_AT_name        : my_func\n"
        "    <33>   DW_AT_type        : <0x5a>\n"
    )

    @patch("subprocess.run")
    def test_dwarf_entry_with_type_yields_call_signature(self, mock_run):
        mock_run.side_effect = [
            Mock(returncode=0, stdout="08000000 T other\n"),
            Mock(returncode=0, stdout=self.DWARF),
        ]
        self.assertEqual(
            elf_utils.get_signature("/tmp/app.elf", "my_func"), "my_func()"
        )
        readelf_cmd = mock_run.call_args_list[1][0][0]
        self.assertIn("--debug-dump=info", readelf_cmd)
        self.assertIn("/tmp/app.elf", readelf_cmd)

    @patch("subprocess.run")
    def test_dwarf_without_type_returns_plain_name(self, mock_run):
        mock_run.side_effect = [
            Mock(returncode=0, stdout=""),
            Mock(returncode=0, stdout="    <2e>   DW_AT_name        : my_func\n"),
        ]
        self.assertEqual(elf_utils.get_signature("/tmp/app.elf", "my_func"), "my_func")

    @patch("subprocess.run")
    def test_unrelated_dwarf_returns_plain_name(self, mock_run):
        mock_run.side_effect = [
            Mock(returncode=0, stdout=""),
            Mock(returncode=0, stdout=self.DWARF),
        ]
        self.assertEqual(elf_utils.get_signature("/tmp/app.elf", "absent"), "absent")


if __name__ == "__main__":
    unittest.main()
