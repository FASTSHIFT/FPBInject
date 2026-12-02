# MIT License
# Copyright (c) 2025 - 2026 _VIFEXTech
"""Framing markers of the fl serial protocol.

The firmware prints these (App/func_loader/fl_log.c, fl_cmd_exec.c,
fl_port_nuttx.c) and the host looks for them. They are spelled out only here
so the two sides are easy to compare and the host code never repeats them.

A reply is one result line, ``MARK_OK <text>`` or ``MARK_ERR <text>``, closed
by ``MARK_END``. ``MARK_EXEC`` precedes an ``exec`` command's output and
``MARK_EXIT`` confirms that the interactive loop was left.
"""

import re

MARK_OK = "[FLOK]"
MARK_ERR = "[FLERR]"
MARK_END = "[FLEND]"
MARK_EXIT = "[FLEXIT]"
MARK_EXEC = "[FLEXEC]"

# The two markers that open a result line
RESULT_MARKS = (MARK_OK, MARK_ERR)

# Regex source matching either result marker (no group), for building patterns
RESULT_ALT = "|".join(re.escape(m) for m in RESULT_MARKS)


def has_result_mark(text: str) -> bool:
    """True if ``text`` contains a result line marker (OK or ERR)."""
    return MARK_OK in text or MARK_ERR in text
