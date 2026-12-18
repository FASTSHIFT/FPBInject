#!/usr/bin/env python3
"""Tests for core/gdb_safe.py and its use in GDBSession / WatchEvaluator."""

import os
import sys
import unittest
from unittest.mock import MagicMock, Mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fpbinject.core.gdb_safe import (  # noqa: E402
    UnsafeGdbInput,
    check_expr,
    check_symbol,
    quote_mi,
)
from fpbinject.core.gdb_session import GDBSession  # noqa: E402
from fpbinject.core.watch_evaluator import WatchEvaluator  # noqa: E402


class TestCheckSymbol(unittest.TestCase):
    def test_accepts_names(self):
        for name in (
            "main",
            "g_var.1234",
            "struct foo",
            "const struct foo *",
            "'file.c'::counter",
            "ns::Class::method(int, char const*)",
            "std::vector<int>",
            "fn.part.0",
            "Foo::operator==(Foo const&)",
            "{lambda(int)#1}::operator()(int) const",
            "(anonymous namespace)::helper",
            "T<" + "int, " * 500 + "int>",
        ):
            self.assertEqual(check_symbol(name), name)

    def test_strips(self):
        self.assertEqual(check_symbol("  main\t"), "main")

    def test_refuses(self):
        for bad in (
            "",
            "   ",
            None,
            "main\nshell id",
            "main\rx",
            "a\x00b",
            'x") + $_shell("id',
            "x; y",
            "$_shell",
            "a`b`",
            "a\\b",
            "x)+f(1",
            "(x",
            "a" * 4097,
        ):
            with self.assertRaises(UnsafeGdbInput, msg=repr(bad)):
                check_symbol(bad)


class TestCheckExpr(unittest.TestCase):
    def test_accepts_reading_expressions(self):
        for expr in (
            "g_counter",
            "g_cfg.mode",
            "g_ptr->next->value",
            "*(struct foo *)0x20001000",
            "((uint8_t *)0x20000000)[0:16]",
            "arr[3]",
            "*p@10",
            "&g_var",
            "sizeof(struct foo)",
            "(unsigned int)g_x + 4",
            "$pc",
            "$r0",
            "$1",
            "g_a < g_b",
            "g_a == g_b",
            "g_a != 1",
            "g_a<=2",
            "g_a >= 2",
            "'a'",
        ):
            self.assertEqual(check_expr(expr), expr)

    def test_refuses_dangerous(self):
        for bad in (
            '$_shell("touch /tmp/x")',
            '$_gdb_setting("x")',
            "$_strlen(1)",
            "$foo(1)",
            "$$",
            "$",
            "x = 5",
            "x == 5 = 1",
            "x === 5",
            "x += 1",
            "x -= 1",
            "x <<= 1",
            "x >>= 1",
            "x |= 1",
            "x ^= 1",
            "x++",
            'puts("a")',
            "g_fn(1)",
            "g_fn (1)",
            "x\nshell id",
            "x; y",
            "x`y`",
            "a\\b",
            "a" * 4097,
            "((",
            "x)(",
        ):
            with self.assertRaises(UnsafeGdbInput, msg=repr(bad)):
                check_expr(bad)


class TestQuoteMi(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(quote_mi("ptype main"), '"ptype main"')

    def test_escapes_quote_and_backslash(self):
        self.assertEqual(quote_mi('a"b'), '"a\\"b"')
        self.assertEqual(quote_mi("a\\b"), '"a\\\\b"')
        # a trailing backslash must not escape the closing quote
        self.assertEqual(quote_mi("a\\"), '"a\\\\"')
        # a backslash before a quote stays two separate escapes
        self.assertEqual(quote_mi('a\\"b'), '"a\\\\\\"b"')

    def test_refuses_control_characters(self):
        for bad in ("a\nshell id", "a\rb", "a\x00b", "a\tb", "a\x7fb"):
            with self.assertRaises(UnsafeGdbInput, msg=repr(bad)):
                quote_mi(bad)


class TestGDBSessionRefuses(unittest.TestCase):
    def setUp(self):
        self.session = GDBSession("/tmp/fake.elf")
        self.session._io = MagicMock()
        self.session._proc = MagicMock()
        self.session._proc.poll.return_value = None
        self.session._alive = True
        self.session._execute_cli = Mock(return_value="")

    def test_write_mi_refuses_newline(self):
        self.assertIsNone(self.session._write_mi("ptype main\nshell id"))
        self.session._io.write.assert_not_called()

    def test_write_mi_sends_escaped(self):
        self.session._io.write.return_value = [{"type": "result"}]
        self.session._write_mi('echo "a\\"')
        sent = self.session._io.write.call_args[0][0]
        self.assertEqual(sent, '-interpreter-exec console "echo \\"a\\\\\\""')

    def test_public_methods_refuse_bad_names(self):
        bad = 'x") + $_shell("id'
        s = self.session
        self.assertIsNone(s.lookup_symbol(bad))
        self.assertIsNone(s.get_struct_layout(bad))
        self.assertEqual(s.get_sizeof(bad), 0)
        self.assertIsNone(s.read_symbol_value(bad))
        self.assertIsNone(s.get_function_signature(bad))
        self.assertEqual(s.read_symbol_value_and_layout(bad), (None, None))
        self.assertIsNone(s.parse_struct_values(bad, 0x20000000, "t"))
        self.assertIsNone(s.parse_struct_values("$_shell(1)", 0x20000000, "t"))
        s._execute_cli.assert_not_called()


class TestJsonPrintGuard(unittest.TestCase):
    def setUp(self):
        self.session = GDBSession("/tmp/fake.elf")
        self.session._io = MagicMock()
        self.session._proc = MagicMock()
        self.session._proc.poll.return_value = None
        self.session._alive = True
        self.calls = []

    def run_with(self, whatis_reply):
        def fake(cmd, timeout=None):
            self.calls.append(cmd)
            if cmd.startswith("whatis"):
                return whatis_reply
            return ""

        self.session._execute_cli = fake
        return self.session.parse_struct_values("Foo::get()::inst", 0x20000000, "t")

    def test_unevaluable_name_still_resolves_through_whatis(self):
        # function-local statics are valid names but not valid expressions:
        # json-print is not asked for them, the address path is used
        self.run_with("type = struct foo")
        self.assertTrue(
            any(c.startswith("whatis Foo::get()::inst") for c in self.calls)
        )
        sent = [c for c in self.calls if c.startswith("json-print")]
        self.assertEqual(
            sent,
            [
                'json-print "*((struct struct foo *)0x20000000)" 2',
                'json-print "*((struct foo *)0x20000000)" 2',
            ],
        )

    def test_hostile_type_from_gdb_is_not_evaluated(self):
        self.run_with('type = foo") + $_shell("id')
        self.assertEqual([c for c in self.calls if c.startswith("json-print")], [])


class TestWatchEvaluatorRefuses(unittest.TestCase):
    def setUp(self):
        self.gdb = Mock()
        self.ev = WatchEvaluator(self.gdb)

    def test_evaluate_refuses(self):
        for bad in ('$_shell("id")', "g_x = 1", "g_fn(2)", "x\nshell id"):
            result = self.ev.evaluate(bad)
            self.assertIn("Unsupported expression", result["error"], bad)
        self.gdb.execute.assert_not_called()

    def test_deref_info_refuses_type(self):
        r = self.ev.get_deref_info('x") + $_shell("id *')
        self.assertIn("Unsupported type", r["error"])
        self.gdb.execute.assert_not_called()

    def test_enum_display_refuses_type(self):
        self.assertIsNone(self.ev.resolve_enum_display("a;b", 1))
        self.gdb.execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
