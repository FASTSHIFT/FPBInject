/*========================================
  FPBInject WebSerial - ELF reader

  Reads the firmware ELF the user picks, in the browser, for what the server
  gets from nm, objdump and strings:
    - the symbol table (name, address, size, section, kind), with the same
      kinds as elf_utils._nm_type_to_category: function / variable / const /
      other;
    - the bytes behind a symbol (initial values of data and constants);
    - the build time the firmware embeds (elf_utils.get_elf_build_time).

  ELF32 little-endian (ARM Cortex-M) only. The debug info (types, struct
  layouts) is read by ws-dwarf.js, reached through ElfFile.dwarf().
  ========================================*/

(function (root) {
  'use strict';

  const SHT_PROGBITS = 1;
  const SHT_SYMTAB = 2;
  const SHT_NOBITS = 8;
  const SHF_WRITE = 0x1;
  const SHF_ALLOC = 0x2;
  const SHF_EXECINSTR = 0x4;
  const STT_FUNC = 2;
  const STT_SECTION = 3;
  const STT_FILE = 4;
  const SHN_UNDEF = 0;
  const SHN_ABS = 0xfff1;
  const SHN_COMMON = 0xfff2;

  const MONTHS = 'Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec';
  const DATE_RE = new RegExp(`(${MONTHS})\\s+\\d{1,2}\\s+\\d{4}`);
  const TIME_RE = /\d{2}:\d{2}:\d{2}/;

  function cstring(bytes, offset) {
    let end = offset;
    while (end < bytes.length && bytes[end] !== 0) end++;
    return new TextDecoder('utf-8').decode(bytes.subarray(offset, end));
  }

  /** Printable runs of 4+ characters, like `strings -a`. */
  const MAX_STRING = 4096;

  function extractStrings(bytes, minLen = 4) {
    const out = [];
    let start = -1;
    for (let i = 0; i <= bytes.length; i++) {
      const b = i < bytes.length ? bytes[i] : 0;
      const printable = (b >= 0x20 && b < 0x7f) || b === 0x09;
      if (printable) {
        if (start < 0) start = i;
      } else if (start >= 0) {
        if (i - start >= minLen) {
          // Only short strings matter (dates, the version line). A long run
          // (an embedded text or table) is cut, which also keeps
          // fromCharCode.apply below the engine's argument limit.
          const end = Math.min(i, start + MAX_STRING);
          out.push(String.fromCharCode.apply(null, bytes.subarray(start, end)));
        }
        start = -1;
      }
    }
    return out;
  }

  /** "Mon DD YYYY HH:MM:SS" from the embedded strings (get_elf_build_time). */
  function findBuildTime(lines) {
    for (let i = 0; i < lines.length; i++) {
      if (lines[i].includes('FPBInject') && /v\d+\.\d+/.test(lines[i])) {
        const win = lines
          .slice(Math.max(0, i - 3), Math.min(lines.length, i + 10))
          .join('\n');
        const d = win.match(DATE_RE);
        const t = win.match(TIME_RE);
        if (d && t) return `${d[0]} ${t[0]}`;
      }
    }
    const dateOnly = new RegExp(`^(${MONTHS})\\s+\\d{1,2}\\s+\\d{4}$`);
    for (let i = 0; i + 1 < lines.length; i++) {
      const d = lines[i].trim();
      const t = lines[i + 1].trim();
      if (dateOnly.test(d) && /^\d{2}:\d{2}:\d{2}$/.test(t)) return `${d} ${t}`;
    }
    return null;
  }

  class ElfFile {
    /**
     * @param {ArrayBuffer|Uint8Array} data - the whole ELF file
     * @param {string} name - file name, shown in the UI
     */
    constructor(data, name = 'firmware.elf') {
      this.bytes = data instanceof Uint8Array ? data : new Uint8Array(data);
      this.name = name;
      const b = this.bytes;
      if (
        b.length < 52 ||
        b[0] !== 0x7f ||
        b[1] !== 0x45 ||
        b[2] !== 0x4c ||
        b[3] !== 0x46
      ) {
        throw new Error('Not an ELF file');
      }
      if (b[4] !== 1) throw new Error('Only 32-bit ELF files are supported');
      if (b[5] !== 1)
        throw new Error('Only little-endian ELF files are supported');
      this.view = new DataView(b.buffer, b.byteOffset, b.byteLength);
      this.machine = this.view.getUint16(18, true);
      this.entry = this.view.getUint32(24, true);
      this._readSections();
      this._readSymbols();
      this._buildTime = undefined;
    }

    _readSections() {
      const v = this.view;
      const shoff = v.getUint32(32, true);
      const shentsize = v.getUint16(46, true);
      const shnum = v.getUint16(48, true);
      const shstrndx = v.getUint16(50, true);
      if (!shoff || !shnum || shoff + shnum * shentsize > this.bytes.length) {
        throw new Error('ELF file has no section table');
      }
      this.sections = [];
      for (let i = 0; i < shnum; i++) {
        const o = shoff + i * shentsize;
        this.sections.push({
          index: i,
          nameOff: v.getUint32(o, true),
          type: v.getUint32(o + 4, true),
          flags: v.getUint32(o + 8, true),
          addr: v.getUint32(o + 12, true),
          offset: v.getUint32(o + 16, true),
          size: v.getUint32(o + 20, true),
          link: v.getUint32(o + 24, true),
          entsize: v.getUint32(o + 36, true),
          name: '',
        });
      }
      const strtab = this.sections[shstrndx];
      this.sections.forEach((s) => {
        s.name = strtab ? cstring(this.bytes, strtab.offset + s.nameOff) : '';
      });
    }

    /** nm-style kind of a symbol in section `shndx`. */
    _kind(shndx) {
      if (shndx === SHN_ABS) return 'other';
      if (shndx === SHN_COMMON) return 'variable';
      const sec = this.sections[shndx];
      if (!sec) return 'other';
      if (sec.flags & SHF_EXECINSTR) return 'function';
      if (!(sec.flags & SHF_ALLOC)) return 'other';
      if (sec.flags & SHF_WRITE) return 'variable';
      return 'const';
    }

    _readSymbols() {
      // `symbols` keeps the last symbol of a name (like nm | sort); `all`
      // keeps every one, so names shared by several statics can be told apart
      this.symbols = new Map();
      this.all = [];
      const symtab = this.sections.find((s) => s.type === SHT_SYMTAB);
      if (!symtab) return;
      const strtab = this.sections[symtab.link];
      const v = this.view;
      const n = Math.floor(symtab.size / 16);
      for (let i = 1; i < n; i++) {
        const o = symtab.offset + i * 16;
        const info = v.getUint8(o + 12);
        const type = info & 0xf;
        const shndx = v.getUint16(o + 14, true);
        if (type === STT_SECTION || type === STT_FILE || shndx === SHN_UNDEF)
          continue;
        const name = cstring(this.bytes, strtab.offset + v.getUint32(o, true));
        // Skip empty names and ARM mapping symbols ($a, $t, $d)
        if (!name || name[0] === '$') continue;
        let addr = v.getUint32(o + 4, true);
        // Thumb functions carry bit 0; nm shows the address without it
        if (type === STT_FUNC) addr = (addr & ~1) >>> 0;
        const sec = this.sections[shndx];
        // nm's letter comes from the section, so does the kind here
        const kind = this._kind(shndx);
        const entry = {
          name,
          addr,
          size: v.getUint32(o + 8, true),
          sym_type: kind,
          section: sec
            ? sec.name
            : shndx === SHN_ABS
              ? '*ABS*'
              : shndx === SHN_COMMON
                ? '*COM*'
                : '',
        };
        this.symbols.set(name, entry);
        this.all.push(entry);
      }
    }

    /** Every symbol called `name` (several for statics in different files). */
    lookupAll(name) {
      return this.all.filter((s) => s.name === name);
    }

    get symbolCount() {
      return this.symbols.size;
    }

    lookup(name) {
      return this.symbols.get(name) || null;
    }

    /** Address -> name of function symbols (for the slot list). */
    reverseMap() {
      if (!this._reverse) {
        this._reverse = new Map();
        for (const s of this.symbols.values()) {
          if (!this._reverse.has(s.addr)) this._reverse.set(s.addr, s.name);
        }
      }
      return this._reverse;
    }

    nameAt(addr) {
      const map = this.reverseMap();
      return map.get(addr >>> 0) || map.get((addr & ~1) >>> 0) || '';
    }

    /**
     * Search like /api/symbols/search: a name substring, or with "0x" (or
     * 4+ hex digits) a substring of the 8-digit address.
     */
    search(query, limit = 100) {
      const q = String(query || '')
        .trim()
        .toLowerCase();
      if (q.length < 2) return [];
      const isAddr =
        q.startsWith('0x') || (q.length >= 4 && /^[0-9a-f]+$/.test(q));
      const addrStr = q.startsWith('0x') ? q.slice(2) : q;
      const matched = [];
      for (const s of this.symbols.values()) {
        if (isAddr) {
          if (!s.addr.toString(16).padStart(8, '0').includes(addrStr)) continue;
        } else if (!s.name.toLowerCase().includes(q)) {
          continue;
        }
        matched.push({
          name: s.name,
          addr: '0x' + s.addr.toString(16).toUpperCase().padStart(8, '0'),
          type: s.sym_type,
        });
      }
      matched.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
      return matched.slice(0, limit);
    }

    /** Section that holds `addr` in memory, or null. */
    sectionAt(addr) {
      return (
        this.sections.find(
          (s) =>
            s.flags & SHF_ALLOC &&
            s.size > 0 &&
            addr >= s.addr &&
            addr < s.addr + s.size,
        ) || null
      );
    }

    /** Initial bytes at [addr, addr+size) from the file; null for .bss etc. */
    readBytes(addr, size) {
      const sec = this.sectionAt(addr);
      if (!sec || sec.type === SHT_NOBITS || sec.type !== SHT_PROGBITS)
        return null;
      if (addr + size > sec.addr + sec.size) return null;
      const start = sec.offset + (addr - sec.addr);
      return this.bytes.slice(start, start + size);
    }

    get buildTime() {
      if (this._buildTime === undefined) {
        try {
          this._buildTime = findBuildTime(extractStrings(this.bytes));
        } catch (e) {
          this._buildTime = null; // a build time is optional
        }
      }
      return this._buildTime;
    }

    /** DWARF reader of this file (ws-dwarf.js), made on first use; null without debug info. */
    dwarf() {
      if (this._dwarf === undefined) {
        const D = root.FPBWS && root.FPBWS.dwarf;
        this._dwarf = null;
        if (D) {
          const dw = new D.Dwarf(this);
          this.dwarfCompressed = dw.compressed;
          if (dw.available) this._dwarf = dw;
        }
      }
      return this._dwarf;
    }
  }

  const api = { ElfFile, extractStrings, findBuildTime };
  root.FPBWS = root.FPBWS || {};
  root.FPBWS.elf = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
