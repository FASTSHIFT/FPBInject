/*========================================
  FPBInject WebSerial - ELF facade for the Python side

  Runs in the Python worker. fpb_browser/elf.py stands in for nm, GDB,
  strings and objdump with these calls, all answered from the ELF file at
  `path` in the worker's file system (ws-elf.js, ws-dwarf.js). Results are
  plain data (no DIE objects), so they convert to Python cleanly.

  The file is parsed once per (path, mtime).
  ========================================*/

(function (root) {
  'use strict';

  const WS = root.FPBWS;

  class ElfApi {
    /** @param {(path) => {bytes: Uint8Array, mtime: number}} readFile */
    constructor(readFile) {
      this.readFile = readFile;
      this._cache = new Map(); // path -> {mtime, elf, warned}
    }

    _open(path) {
      const { bytes, mtime } = this.readFile(path);
      const hit = this._cache.get(path);
      if (hit && hit.mtime === mtime) return hit;
      const name = String(path).split('/').pop();
      const entry = { mtime, elf: new WS.elf.ElfFile(bytes, name), warned: [] };
      this._cache.set(path, entry);
      return entry;
    }

    _elf(path) {
      return this._open(path).elf;
    }

    /** DWARF reader, or null; problems are queued once for warnings(). */
    _dwarf(path) {
      const entry = this._open(path);
      const note = (msg) => {
        if (!entry.warned.includes(msg)) entry.warned.push(msg);
      };
      let dw = null;
      try {
        dw = entry.elf.dwarf();
      } catch (e) {
        note(`Cannot read the ELF debug info: ${e && e.message}`);
        return null;
      }
      if (!dw && entry.elf.dwarfCompressed)
        note(
          'The ELF debug info is compressed (-gz), which the WebSerial build cannot read',
        );
      if (dw) {
        try {
          dw._index();
        } catch (e) {
          /* reported below */
        }
        if (dw.indexError)
          note(
            `Part of the ELF debug info was skipped: ${dw.indexError.message}`,
          );
      }
      return dw;
    }

    /** Messages about unreadable debug info, each returned once. */
    warnings(path) {
      const entry = this._open(path);
      const out = (entry.warned || []).filter(
        (m) => !(entry.told || []).includes(m),
      );
      entry.told = (entry.told || []).concat(out);
      return out;
    }

    /** [[name, addr, size, kind, section], ...] for every symbol. */
    symbols(path) {
      return this._elf(path).all.map((s) => [
        s.name,
        s.addr,
        s.size,
        s.sym_type,
        s.section,
      ]);
    }

    /** One symbol: the one at `addr` when given, else the last of the name. */
    lookup(path, name, addr = null) {
      const elf = this._elf(path);
      const s =
        addr === null || addr === undefined
          ? elf.symbols.get(name)
          : elf.lookupAll(name).find((x) => x.addr === addr >>> 0);
      return s ? Object.assign({}, s) : null;
    }

    bytes(path, addr, size) {
      return this._elf(path).readBytes(addr >>> 0, size);
    }

    buildTime(path) {
      return this._elf(path).buildTime;
    }

    static _plain(info) {
      if (!info) return null;
      return {
        c_type: info.c_type,
        is_pointer: info.is_pointer,
        pointer_target: info.pointer_target,
        layout: info.layout,
      };
    }

    /** Type info of variable `name` (at `addr` when several share it). */
    variable(path, name, addr = null) {
      const dw = this._dwarf(path);
      if (!dw) return null;
      const info = dw.variableInfo(name, addr === null ? null : addr >>> 0);
      if (!info) return null;
      const out = ElfApi._plain(info);
      out.size = dw.sizeOf(info.type);
      return out;
    }

    /** Type info of a type named like GDB's ptype argument ("struct foo"). */
    type(path, text) {
      const dw = this._dwarf(path);
      const t = dw ? dw.typeNamed(text) : null;
      if (!t) return null;
      const out = ElfApi._plain(dw.typeInfo(t));
      out.size = dw.sizeOf(t);
      return out;
    }

    /** Decoded value of variable `name` from `bytes`: {gdb_values, decoded_value}. */
    values(path, name, addr, bytes) {
      const dw = this._dwarf(path);
      if (!dw || !bytes) return null;
      const info = dw.variableInfo(name, addr === null ? null : addr >>> 0);
      return info ? dw.values(info, bytes) : null;
    }

    signature(path, name) {
      const dw = this._dwarf(path);
      return dw ? dw.signature(name) : null;
    }

    /** Source file of the unit that defines variable `name` at `addr`. */
    unitOf(path, name, addr) {
      const dw = this._dwarf(path);
      return dw ? dw.unitOf(name, addr >>> 0) : '';
    }

    /** The function's raw halfwords as a listing (there is no objdump). */
    disasm(path, name) {
      const s = this.lookup(path, name);
      if (!s || s.sym_type !== 'function') return null;
      const hex = (v, n) => v.toString(16).padStart(n, '0');
      const size = Math.min(s.size || 0, 4096);
      const bytes = size ? this.bytes(path, s.addr, size) : null;
      const lines = [
        `; ${name} @ 0x${hex(s.addr, 8)}, ${s.size} bytes (${s.section})`,
        '; The WebSerial build has no disassembler: raw Thumb halfwords below.',
        '; Use the FPBInject server for objdump disassembly.',
        '',
      ];
      if (!bytes) {
        lines.push('; (no code bytes in the ELF for this symbol)');
        return lines.join('\n');
      }
      for (let off = 0; off < bytes.length; off += 16) {
        const words = [];
        for (let i = off; i < Math.min(off + 16, bytes.length); i += 2) {
          const hi = i + 1 < bytes.length ? bytes[i + 1] : 0;
          words.push(hex((hi << 8) | bytes[i], 4));
        }
        lines.push(`${hex(s.addr + off, 8)}:  ${words.join(' ')}`);
      }
      if (s.size > size) lines.push(`; ... ${s.size - size} more bytes`);
      return lines.join('\n');
    }
  }

  const api = { ElfApi };
  root.FPBWS = root.FPBWS || {};
  root.FPBWS.elfApi = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
