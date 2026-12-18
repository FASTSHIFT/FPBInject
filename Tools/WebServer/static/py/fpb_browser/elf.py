# MIT License
# Copyright (c) 2025 - 2026 _VIFEXTech
"""nm, GDB, strings and objdump for the browser build.

The server reads the ELF with the ARM toolchain (core/elf_utils.py) and asks
GDB for types, sizes and layouts (core/gdb_session.py). None of them run in
a browser. ``install()`` replaces them with the JavaScript ELF and DWARF
reader (ws-elf-api.js), keeping the same function names and result shapes,
so the symbol routes (app/routes/symbols.py) run unchanged:

- ``elf_utils.get_symbols`` and the same-name candidate caches, from the
  symbol table;
- ``elf_utils.describe_data_addresses``: the source file of a static, from
  its DWARF compile unit;
- ``elf_utils.get_elf_build_time``, ``disassemble_function`` (raw halfwords,
  there is no disassembler), ``get_signature``;
- ``gdb_manager.start_gdb`` and friends: "GDB" is ``ElfSession``, which
  answers the ``GDBSession`` calls the routes make.

``ElfSession`` understands GDB's ``'file.c'::name`` for a static of one
file, which the routes use for a name that several statics share.
"""

import logging
import os
import re

_log = logging.getLogger(__name__)
_api = None  # ws-elf-api.js ElfApi
_SCOPED_RE = re.compile(r"^'(?P<file>[^']+)'::(?P<name>.+)$")


def _py(value):
    return value.to_py() if hasattr(value, "to_py") else value


_rows_cache = {}  # path -> (mtime, [[name, addr, size, kind, section], ...])


def _rows(path):
    """The symbol table of ``path``, converted once per file version."""
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        mtime = None
    hit = _rows_cache.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    rows = _py(_api.symbols(path))
    _rows_cache[path] = (mtime, rows)
    return rows


# ---------------------------------------------------------------- elf_utils


def get_symbols(elf_path, toolchain_path=None):
    """{name: {"addr", "sym_type"}} like nm, and the same-name caches."""
    from fpbinject.core import elf_utils

    symbols = {}
    seen, seen_data = {}, {}
    nm_letter = {"function": "t", "variable": "b", "const": "r", "other": "a"}
    try:
        rows = _rows(elf_path)
    except Exception as e:
        _log.error(f"Cannot read the ELF symbols: {e}")
        return {}
    for name, addr, _size, kind, _section in rows:
        symbols[name] = {"addr": addr, "sym_type": kind}
        elf_utils._note_candidate(
            seen, name, addr, nm_letter.get(kind, "a"), name, seen_data
        )
    elf_utils._store_candidates(elf_path, seen, seen_data)
    _report_warnings(elf_path)
    return symbols


def describe_data_addresses(elf_path, addrs, toolchain_path=None):
    """{addr: "file"} of data symbols, from the compile unit defining each."""
    out = {}
    names = {}
    try:
        for name, addr, _size, kind, _section in _rows(elf_path):
            if addr in addrs and kind in ("variable", "const"):
                names.setdefault(addr, name)
    except Exception:
        return {}
    for addr, name in names.items():
        try:
            unit = _py(_api.unitOf(elf_path, name, addr))
        except Exception:
            unit = ""
        if unit:
            out[addr] = unit
    return out


def describe_addresses(elf_path, addrs, toolchain_path=None):
    return {}  # no line tables (addr2line) in the browser build


def get_elf_build_time(elf_path):
    if not elf_path or not os.path.exists(elf_path):
        return None
    try:
        return _py(_api.buildTime(elf_path))
    except Exception:
        return None


def disassemble_function(elf_path, func_name, toolchain_path=None, *args, **kw):
    try:
        text = _py(_api.disasm(elf_path, func_name))
    except Exception as e:
        return False, f"Cannot read the ELF: {e}"
    if text is None:
        return False, f"Function '{func_name}' not found"
    return True, text


def decompile_function(*args, **kwargs):
    return False, "Decompiling needs the FPBInject server (Ghidra)"


def get_signature(elf_path, func_name, toolchain_path=None):
    try:
        return _py(_api.signature(elf_path, func_name))
    except Exception:
        return None


def _report_warnings(elf_path):
    try:
        for msg in _py(_api.warnings(elf_path)):
            _log.warning(msg)
    except Exception:
        pass


# ------------------------------------------------------------- GDB session


class ElfSession:
    """The ``GDBSession`` calls of the symbol routes, from the ELF itself."""

    is_alive = True

    def __init__(self, elf_path):
        self.elf_path = elf_path

    def stop(self):
        self.is_alive = False

    def _resolve(self, sym_name):
        """(name, addr or None) of a symbol name, ``'file'::name`` included."""
        bare = re.sub(r"\[.*\]$", "", sym_name.strip())
        m = _SCOPED_RE.match(bare)
        if not m:
            return bare, None
        name, file = m.group("name"), m.group("file")
        for row in _rows(self.elf_path):
            if row[0] != name or row[3] not in ("variable", "const"):
                continue
            unit = _py(_api.unitOf(self.elf_path, name, row[1])) or ""
            if os.path.basename(unit) == file:
                return name, row[1]
        return name, -1  # no such static in that file

    def _symbol(self, sym_name):
        name, addr = self._resolve(sym_name)
        if addr == -1:
            return None, None
        s = _py(_api.lookup(self.elf_path, name, addr))
        return name, s

    def lookup_symbol(self, sym_name):
        name, s = self._symbol(sym_name)
        if not s:
            return None
        sym_type = s["sym_type"] if s["sym_type"] != "other" else "variable"
        result = {
            "addr": s["addr"],
            "size": s["size"],
            "type": sym_type,
            "section": s["section"],
        }
        if sym_type in ("variable", "const"):
            info = _py(_api.variable(self.elf_path, name, s["addr"]))
            if info:
                result["c_type"] = info["c_type"]
                if info.get("size"):
                    result["size"] = info["size"]
                if info.get("is_pointer"):
                    result["is_pointer"] = True
                    result["pointer_target"] = info["pointer_target"]
                if sym_type == "variable" and info["c_type"].startswith("const "):
                    result["type"] = "const"
        _report_warnings(self.elf_path)
        return result

    def read_symbol_value(self, sym_name):
        """Initial bytes from the ELF (None for .bss, as GDB on a file)."""
        _name, s = self._symbol(sym_name)
        if not s or s["size"] <= 0 or s["section"].startswith(".bss"):
            return None
        data = _py(_api.bytes(self.elf_path, s["addr"], s["size"]))
        return bytes(data) if data is not None else None

    def get_struct_layout(self, sym_name):
        name, addr = self._resolve(sym_name)
        if addr == -1:
            return None
        info = None
        if _py(_api.lookup(self.elf_path, name, addr)):
            info = _py(_api.variable(self.elf_path, name, addr))
        if info is None:
            info = _py(_api.type(self.elf_path, sym_name))  # "struct foo"
        return info.get("layout") if info else None

    def read_symbol_value_and_layout(self, sym_name):
        return self.read_symbol_value(sym_name), self.get_struct_layout(sym_name)

    def parse_struct_values(self, sym_name, addr, type_name):
        """Field values of the symbol's initial bytes (GDB json-print shape)."""
        name, s = self._symbol(sym_name)
        if not s:
            return None
        data = self.read_symbol_value(sym_name)
        if data is None:
            return None
        from pyodide.ffi import to_js

        values = _py(_api.values(self.elf_path, name, s["addr"], to_js(data)))
        return values.get("gdb_values") if values else None

    def get_sizeof(self, type_or_sym):
        name, addr = self._resolve(type_or_sym)
        if addr != -1 and _py(_api.lookup(self.elf_path, name, addr)):
            info = _py(_api.variable(self.elf_path, name, addr))
            if info and info.get("size"):
                return info["size"]
        info = _py(_api.type(self.elf_path, type_or_sym))
        return info.get("size", 0) if info else 0

    def get_function_signature(self, func_name):
        return get_signature(self.elf_path, func_name)

    def search_symbols(self, query, limit=100):
        return [], 0  # the routes search the nm cache (get_symbols)

    def get_symbols(self):
        return {}


def start_gdb(state, read_memory_fn=None, write_memory_fn=None):
    elf_path = state.device.elf_path
    if not elf_path or not os.path.exists(elf_path):
        state.gdb_session = None
        return False
    state.gdb_session = ElfSession(elf_path)
    return True


def start_gdb_async(state, read_memory_fn=None, write_memory_fn=None):
    start_gdb(state)
    return None


def stop_gdb(state):
    state.gdb_session = None


def install(api):
    """Swap the toolchain and GDB paths for the ELF reader."""
    global _api
    _api = api
    from fpbinject.core import elf_utils, gdb_manager

    for name in (
        "get_symbols",
        "describe_data_addresses",
        "describe_addresses",
        "get_elf_build_time",
        "disassemble_function",
        "decompile_function",
        "get_signature",
    ):
        setattr(elf_utils, name, globals()[name])
    gdb_manager.start_gdb = start_gdb
    gdb_manager.start_gdb_async = start_gdb_async
    gdb_manager.stop_gdb = stop_gdb
    gdb_manager.get_external_gdb_port = lambda state: None
