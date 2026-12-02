#!/usr/bin/env python3
"""Tests for core/fl_markers.py.

This is the one place that spells the protocol markers out: the firmware prints
exactly these strings, so a changed value would break every device.
"""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from fpbinject.core import fl_markers  # noqa: E402
from fpbinject.core.fl_markers import (  # noqa: E402
    MARK_END,
    MARK_ERR,
    MARK_EXEC,
    MARK_EXIT,
    MARK_OK,
    RESULT_ALT,
    RESULT_MARKS,
    has_result_mark,
)


class TestMarkerValues(unittest.TestCase):
    def test_wire_values(self):
        self.assertEqual(MARK_OK, "[FLOK]")
        self.assertEqual(MARK_ERR, "[FLERR]")
        self.assertEqual(MARK_END, "[FLEND]")
        self.assertEqual(MARK_EXIT, "[FLEXIT]")
        self.assertEqual(MARK_EXEC, "[FLEXEC]")

    def test_markers_are_distinct_and_bracketed(self):
        marks = [MARK_OK, MARK_ERR, MARK_END, MARK_EXIT, MARK_EXEC]
        self.assertEqual(len(set(marks)), len(marks))
        for m in marks:
            self.assertTrue(m.startswith("[FL") and m.endswith("]"), m)

    def test_no_marker_is_contained_in_another(self):
        """A plain substring search for one must never hit another."""
        marks = [MARK_OK, MARK_ERR, MARK_END, MARK_EXIT, MARK_EXEC]
        for a in marks:
            for b in marks:
                if a != b:
                    self.assertNotIn(a, b)

    def test_result_marks(self):
        self.assertEqual(RESULT_MARKS, (MARK_OK, MARK_ERR))


class TestHasResultMark(unittest.TestCase):
    def test_ok_and_err(self):
        self.assertTrue(has_result_mark(f"{MARK_OK} done"))
        self.assertTrue(has_result_mark(f"x\r\n{MARK_ERR} failed\r\n"))

    def test_other_markers_are_not_results(self):
        for m in (MARK_END, MARK_EXIT, MARK_EXEC):
            self.assertFalse(has_result_mark(f"text {m} text"))

    def test_plain_text(self):
        self.assertFalse(has_result_mark(""))
        self.assertFalse(has_result_mark("FLOK without brackets"))


class TestResultAlt(unittest.TestCase):
    def test_matches_each_result_marker(self):
        rx = re.compile(RESULT_ALT)
        for m in RESULT_MARKS:
            self.assertIsNotNone(rx.search(f"prefix {m} suffix"))

    def test_does_not_match_the_others(self):
        rx = re.compile(RESULT_ALT)
        for m in (MARK_END, MARK_EXIT, MARK_EXEC):
            self.assertIsNone(rx.search(m))

    def test_brackets_are_escaped(self):
        """[FLOK] unescaped would be a character class, not a literal."""
        self.assertIsNone(re.search(RESULT_ALT, "F"))
        self.assertIsNone(re.search(RESULT_ALT, "FLOK"))


class TestSingleDefinition(unittest.TestCase):
    """The host code must not spell the markers out again."""

    def test_no_marker_literals_left_in_host_code(self):
        root = Path(__file__).parent.parent
        marks = (MARK_OK, MARK_ERR, MARK_END, MARK_EXIT, MARK_EXEC)
        offenders = []
        for sub in ("core", "app", "cli", "services", "utils"):
            for path in (root / sub).rglob("*.py"):
                if path.name == Path(fl_markers.__file__).name:
                    continue
                for n, line in enumerate(path.read_text().splitlines(), 1):
                    code = line.split("#", 1)[0]
                    if any(f'"{m}"' in code or f"'{m}'" in code for m in marks):
                        offenders.append(f"{path.relative_to(root)}:{n}")
        self.assertEqual(offenders, [], "use core.fl_markers instead of literals")


if __name__ == "__main__":
    unittest.main()
