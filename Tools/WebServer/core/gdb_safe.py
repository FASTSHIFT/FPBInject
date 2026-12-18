#!/usr/bin/env python3

# MIT License
# Copyright (c) 2025 - 2026 _VIFEXTech

"""
Input checks for text that is placed into GDB commands.

Symbol names, expressions and paths reach GDB from HTTP requests and from
the ELF itself. GDB evaluates expressions (``print``, ``whatis``,
``json-print``) and has convenience functions such as ``$_shell()``, so text
that is only meant to name a symbol must not be able to carry more than that.

Two checks, both raise ``UnsafeGdbInput``:

- ``check_symbol``: a symbol or type name (``main``, ``struct foo``,
  ``'file.c'::var``, ``ns::fn(int)``, ``operator==``). Quotes, ``$`` and
  ``;`` are refused; parentheses must be balanced. For names that are not
  evaluated; use ``check_expr`` for text GDB evaluates.
- ``check_expr``: an expression that GDB will evaluate (watch expressions).
  Assignment, ``++``/``--``, string literals, convenience functions
  (``$_...``) and calls by name are refused. Reading memory through casts, members, indexes and
  ``@`` is kept.

``quote_mi`` builds the argument of ``-interpreter-exec console`` and refuses
control characters, so one request can never become two GDB commands.
"""

import re

# Demangled C++ template names reach a few thousand characters.
MAX_NAME_LEN = 4096


class UnsafeGdbInput(ValueError):
    """Text that must not be placed into a GDB command."""


# C/C++ identifiers and the punctuation of qualified, demangled and quoted
# names, including `operator==` and `{lambda(int)#1}`. Symbol names are given
# to commands that do not evaluate them (info address, ptype, whatis,
# sizeof), so "=" and braces are harmless there; with balanced parentheses a
# name cannot close the sizeof( ) it is placed in. No quote ("), ";", "`",
# "\", "$" or control characters.
_SYMBOL_CHARS = re.compile(r"^[A-Za-z0-9_.:@'<>~*&,+\-\[\] (){}#=]+$")

# Expressions additionally allow the operators of reading expressions and
# $-names (registers, history, convenience variables), and "=" only as part
# of ==, !=, <=, >= (see _COMPARISON). Still no quote (") , ; ` \ or control
# characters, so no string literal.
_EXPR_CHARS = re.compile(r"^[A-Za-z0-9_.:@'<>~*&,+\-\[\] ()/%^|!?{}$=]+$")

# The comparison operators; a "=" left after removing them is an assignment
# (=, +=, <<=, >>=, |=, ...). "<<=" and ">>=" are not comparisons, hence the
# look-behind.
_COMPARISON = re.compile(r"(?<![<>])(?:==|!=|<=|>=)")

# $name: a register, a history value ($1) or a convenience variable. A "$"
# followed by anything else is refused, which covers "$_" (GDB's built-in
# functions and internal variables: $_shell, $_gdb_setting, ...) and "$$".
_DOLLAR = re.compile(r"\$(?![A-Za-z0-9])")
_DOLLAR_NAME_CALL = re.compile(r"\$[A-Za-z0-9]*\s*\(")

# name( ... ) is a call into the target; these keywords take parentheses
# without being calls.
_CALL = re.compile(r"\b([A-Za-z_]\w*)\s*\(")
_NOT_A_CALL = frozenset(
    (
        "sizeof",
        "alignof",
        "_Alignof",
        "typeof",
        "__typeof__",
        "decltype",
        "void",
        "int",
        "char",
        "short",
        "long",
        "float",
        "double",
        "signed",
        "unsigned",
        "struct",
        "union",
        "enum",
        "const",
        "volatile",
        "bool",
        "_Bool",
    )
)

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _balanced(text: str) -> bool:
    depth = 0
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def _common(text, what: str) -> str:
    if not isinstance(text, str):
        raise UnsafeGdbInput(f"{what} must be a string")
    text = text.strip()
    if not text:
        raise UnsafeGdbInput(f"empty {what}")
    if len(text) > MAX_NAME_LEN:
        raise UnsafeGdbInput(f"{what} too long (max {MAX_NAME_LEN} chars)")
    if _CONTROL.search(text):
        raise UnsafeGdbInput(f"control character in {what}")
    if not _balanced(text):
        raise UnsafeGdbInput(f"unbalanced parentheses in {what}")
    return text


def check_symbol(name) -> str:
    """Return the stripped symbol/type name or raise ``UnsafeGdbInput``."""
    name = _common(name, "symbol name")
    if not _SYMBOL_CHARS.match(name):
        raise UnsafeGdbInput("unsupported character in symbol name")
    return name


def check_expr(expr) -> str:
    """Return the stripped expression or raise ``UnsafeGdbInput``."""
    expr = _common(expr, "expression")
    if not _EXPR_CHARS.match(expr):
        raise UnsafeGdbInput("unsupported character in expression")
    if "=" in _COMPARISON.sub("", expr):
        raise UnsafeGdbInput("assignment writes to the target")
    if "++" in expr or "--" in expr:
        raise UnsafeGdbInput("increment and decrement write to the target")
    if _DOLLAR.search(expr):
        raise UnsafeGdbInput("'$' must start a register or variable name")
    if _DOLLAR_NAME_CALL.search(expr):
        raise UnsafeGdbInput("GDB convenience functions are not allowed")
    for m in _CALL.finditer(expr):
        if m.group(1) not in _NOT_A_CALL:
            raise UnsafeGdbInput(f"function calls are not allowed: {m.group(1)}()")
    return expr


def quote_mi(cmd: str) -> str:
    """Quote ``cmd`` as the MI c-string argument of ``-interpreter-exec``.

    Raises ``UnsafeGdbInput`` for control characters (a newline would start a
    second CLI command).
    """
    if _CONTROL.search(cmd):
        raise UnsafeGdbInput("control character in GDB command")
    return '"' + cmd.replace("\\", "\\\\").replace('"', '\\"') + '"'
