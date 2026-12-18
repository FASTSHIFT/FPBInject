#!/usr/bin/env python3

# MIT License
# Copyright (c) 2025 - 2026 _VIFEXTech

"""Data symbols that share a name: ``name@0xADDR`` for the symbol routes.

Static variables of the same name in different files are common in
firmware. nm lists each of them; GDB (``info address``, ``ptype``) picks
one by its own scope rules. So a symbol read or write by a bare name could
reach the wrong variable without saying so.

``resolve_symbol()`` makes the routes refuse a name that matches several
data symbols, and accept ``name@0xADDR`` to say which one. That symbol is
then given to GDB as ``'file.c'::name``, which GDB resolves to the static
of that file, so its size, type and layout are the right ones too.
"""

import os
import re

from fpbinject.core import elf_utils
from fpbinject.core.state import state

_SPEC_RE = re.compile(r"^(?P<name>.+)@(?P<addr>0[xX][0-9a-fA-F]+)$")


def parse_spec(spec):
    """``(name, addr)`` of ``name@0xADDR``, ``(spec, None)`` otherwise."""
    m = _SPEC_RE.match(spec)
    if not m:
        return spec, None
    return m.group("name"), int(m.group("addr"), 16)


def data_candidates(name):
    """Data symbols called ``name`` with their locations, or [] when unique."""
    device = state.device
    if not device.elf_path:
        return []
    found = elf_utils.get_symbol_candidates(
        device.elf_path, name, device.toolchain_path, kind="data"
    )
    if not found:
        return []
    where = elf_utils.describe_data_addresses(
        device.elf_path, [c["addr"] for c in found], device.toolchain_path
    )
    for c in found:
        c["location"] = where.get(c["addr"], "")
    return found


def spec_of(name, addr):
    return f"{name}@0x{addr:08X}"


def _listing(name, found):
    return ", ".join(
        f"{spec_of(name, c['addr'])}"
        + (f" ({c['location']})" if c.get("location") else "")
        for c in found
    )


def _candidates_json(name, found):
    return [
        {
            "name": spec_of(name, c["addr"]),
            "addr": f"0x{c['addr']:08X}",
            "location": c.get("location", ""),
        }
        for c in found
    ]


def resolve_symbol(spec, lookup):
    """Find the symbol a route was asked for.

    Args:
        spec: "name" or "name@0xADDR"
        lookup: the route's lookup function (name -> info dict or None)

    Returns:
        ``(info, gdb_name, error)``: ``info`` from ``lookup`` (None when the
        name is unknown), the name to give GDB for this symbol, and an error
        reply (a dict for jsonify) when the spec cannot be resolved safely.
    """
    name, wanted = parse_spec(spec)
    found = data_candidates(name)
    if found:
        if wanted is None:
            return (
                None,
                name,
                {
                    "success": False,
                    "error": f"'{name}' names {len(found)} symbols; "
                    f"choose one: {_listing(name, found)}",
                    "candidates": _candidates_json(name, found),
                },
            )
        match = [c for c in found if c["addr"] == wanted]
        if not match:
            return (
                None,
                name,
                {
                    "success": False,
                    "error": f"0x{wanted:08X} is not the address of '{name}' "
                    f"({_listing(name, found)})",
                    "candidates": _candidates_json(name, found),
                },
            )
        location = match[0].get("location", "")
        source = location.rpartition(":")[0] if ":" in location else location
        if not source:
            return (
                None,
                name,
                {
                    "success": False,
                    "error": f"Cannot tell the symbols named '{name}' apart: "
                    "the ELF has no debug info for them",
                },
            )
        gdb_name = f"'{os.path.basename(source)}'::{name}"
        info = lookup(gdb_name)
        return _checked(info, name, wanted, gdb_name)
    info = lookup(name)
    if wanted is None:
        return info, name, None
    return _checked(info, name, wanted, name)


def _checked(info, name, wanted, gdb_name):
    """The looked-up symbol must be the one at the address asked for."""
    if info and isinstance(info, dict) and info.get("addr") != wanted:
        return (
            None,
            gdb_name,
            {
                "success": False,
                "error": f"0x{wanted:08X} is not the address of '{name}' "
                f"(0x{info.get('addr', 0):08X} in the ELF)",
            },
        )
    return info, gdb_name, None


def expand_search_results(matched):
    """One search entry per data symbol for names shared by several.

    ``matched`` holds {"name", "addr", "type"} entries from the nm cache,
    one per name. A name with several data symbols becomes one entry per
    symbol, named ``name@0xADDR`` with its location, so each can be opened.
    """
    out = []
    for entry in matched:
        found = (
            data_candidates(entry["name"])
            if entry.get("type") in ("variable", "const")
            else []
        )
        if not found:
            out.append(entry)
            continue
        for c in found:
            out.append(
                {
                    "name": spec_of(entry["name"], c["addr"]),
                    "addr": f"0x{c['addr']:08X}",
                    "type": entry["type"],
                    "location": c.get("location", ""),
                }
            )
    return out
