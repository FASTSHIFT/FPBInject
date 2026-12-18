/*========================================
  FPBInject WebSerial - DWARF reader

  Reads the debug info of the loaded ELF (DWARF 2 to 5, .debug_info and
  .debug_abbrev) for what the server asks GDB:
    - the C type of a global variable and its struct layout
      ({name, offset, size, type_name} per member);
    - values decoded from raw bytes in the shape of the GDB JSON printer
      the workbench renders (numbers, strings, {_kind: "ptr"|"func_ptr"|
      "enum"}, nested objects for structs, arrays for arrays);
    - a function's signature ("int32_t add(int32_t, int32_t)").

  DIEs are read lazily: one pass indexes the named globals, everything else
  is parsed when a symbol is shown. Type units (.debug_types, ref_sig8) and
  split DWARF are not followed.
  ========================================*/

(function (root) {
  'use strict';

  // Tags
  const T = {
    array: 0x01,
    class: 0x02,
    enum: 0x04,
    param: 0x05,
    lexical_block: 0x0b,
    member: 0x0d,
    pointer: 0x0f,
    reference: 0x10,
    compile_unit: 0x11,
    struct: 0x13,
    subroutine: 0x15,
    typedef: 0x16,
    union: 0x17,
    unspecified_params: 0x18,
    subrange: 0x21,
    base: 0x24,
    const: 0x26,
    enumerator: 0x28,
    subprogram: 0x2e,
    variable: 0x34,
    volatile: 0x35,
    restrict: 0x37,
    namespace: 0x39,
    partial_unit: 0x3c,
    rvalue_reference: 0x42,
    atomic: 0x47,
  };
  // Attributes
  const A = {
    sibling: 0x01,
    location: 0x02,
    name: 0x03,
    byte_size: 0x0b,
    bit_offset: 0x0c,
    bit_size: 0x0d,
    const_value: 0x1c,
    upper_bound: 0x2f,
    data_member_location: 0x38,
    declaration: 0x3c,
    encoding: 0x3e,
    count: 0x37,
    specification: 0x47,
    type: 0x49,
    data_bit_offset: 0x6b,
    linkage_name: 0x6e,
    str_offsets_base: 0x72,
    language: 0x13,
    prototyped: 0x27,
    mips_linkage_name: 0x2007,
  };
  // DW_LANG_C_plus_plus, _03, _11, _14: GDB names classes without "class"
  const CPP_LANGS = [0x04, 0x19, 0x1a, 0x21, 0x2a, 0x2b]; // ... _17, _20
  const SHF_COMPRESSED = 0x800;
  const SHT_NOBITS = 8;
  // Base type encodings
  const ATE = {
    boolean: 2,
    float: 4,
    signed: 5,
    signed_char: 6,
    unsigned: 7,
    unsigned_char: 8,
    utf: 0x10,
  };

  const MAX_ARRAY_ITEMS = 1024;
  const MAX_DEPTH = 12;

  /** Little-endian cursor over a byte array. */
  class Reader {
    constructor(bytes, pos = 0) {
      this.b = bytes;
      this.v = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
      this.pos = pos;
    }
    u8() {
      return this.b[this.pos++];
    }
    u16() {
      const x = this.v.getUint16(this.pos, true);
      this.pos += 2;
      return x;
    }
    u24() {
      const x =
        this.b[this.pos] |
        (this.b[this.pos + 1] << 8) |
        (this.b[this.pos + 2] << 16);
      this.pos += 3;
      return x;
    }
    u32() {
      const x = this.v.getUint32(this.pos, true);
      this.pos += 4;
      return x;
    }
    u64() {
      const lo = this.v.getUint32(this.pos, true);
      const hi = this.v.getUint32(this.pos + 4, true);
      this.pos += 8;
      return hi * 0x100000000 + lo;
    }
    uleb() {
      let result = 0;
      let mul = 1;
      let byte;
      do {
        byte = this.b[this.pos++];
        result += (byte & 0x7f) * mul;
        mul *= 128;
      } while (byte & 0x80);
      return result;
    }
    sleb() {
      let result = 0;
      let mul = 1;
      let byte;
      do {
        byte = this.b[this.pos++];
        result += (byte & 0x7f) * mul;
        mul *= 128;
      } while (byte & 0x80);
      if (byte & 0x40) result -= mul;
      return result;
    }
    cstr() {
      let end = this.pos;
      while (end < this.b.length && this.b[end] !== 0) end++;
      const s = new TextDecoder().decode(this.b.subarray(this.pos, end));
      this.pos = end + 1;
      return s;
    }
    /** The next `n` bytes (the length was read before). */
    block(n) {
      const out = this.b.subarray(this.pos, this.pos + n);
      this.pos += n;
      return out;
    }
    uN(n) {
      return n === 1
        ? this.u8()
        : n === 2
          ? this.u16()
          : n === 4
            ? this.u32()
            : this.u64();
    }
  }

  function cstrAt(bytes, offset) {
    if (!bytes || offset >= bytes.length) return '';
    let end = offset;
    while (end < bytes.length && bytes[end] !== 0) end++;
    return new TextDecoder().decode(bytes.subarray(offset, end));
  }

  class Dwarf {
    /** @param {ElfFile} elf */
    constructor(elf) {
      // Compressed debug sections (gcc -gz: SHF_COMPRESSED or .zdebug_*)
      // are not inflated here; say so instead of reading garbage
      this.compressed = elf.sections.some(
        (s) =>
          (s.name.startsWith('.debug_') && s.flags & SHF_COMPRESSED) ||
          s.name.startsWith('.zdebug_'),
      );
      const sec = (name) => {
        const s = elf.sections.find((x) => x.name === name);
        if (!s || s.type === SHT_NOBITS || s.flags & SHF_COMPRESSED)
          return null;
        return elf.bytes.subarray(s.offset, s.offset + s.size);
      };
      this.info = sec('.debug_info');
      this.abbrevSec = sec('.debug_abbrev');
      this.str = sec('.debug_str');
      this.lineStr = sec('.debug_line_str');
      this.strOffsets = sec('.debug_str_offsets');
      this.available = !!(this.info && this.abbrevSec);
      this.indexError = null;
      this._abbrevs = new Map(); // abbrev offset -> Map(code -> abbrev)
      this._dies = new Map(); // DIE offset -> die
      this._units = null;
      this._names = null; // name -> [variable/subprogram DIE offsets]
    }

    /* ---------- units and abbreviations ---------- */

    _abbrevTable(offset) {
      let table = this._abbrevs.get(offset);
      if (table) return table;
      table = new Map();
      const r = new Reader(this.abbrevSec, offset);
      while (r.pos < this.abbrevSec.length) {
        const code = r.uleb();
        if (!code) break;
        const tag = r.uleb();
        const children = r.u8() === 1;
        const specs = [];
        while (true) {
          const at = r.uleb();
          const form = r.uleb();
          if (!at && !form) break;
          specs.push([at, form, form === 0x21 ? r.sleb() : 0]);
        }
        table.set(code, { tag, children, specs });
      }
      this._abbrevs.set(offset, table);
      return table;
    }

    units() {
      if (this._units) return this._units;
      const units = [];
      const r = new Reader(this.info);
      while (r.pos + 11 <= this.info.length) {
        const start = r.pos;
        let len = r.u32();
        let offsetSize = 4;
        if (len === 0xffffffff) {
          len = r.u64();
          offsetSize = 8;
        }
        const end = r.pos + len;
        const version = r.u16();
        let unitType = 1;
        let abbrevOffset;
        let addrSize;
        if (version >= 5) {
          unitType = r.u8();
          addrSize = r.u8();
          abbrevOffset = r.uN(offsetSize);
          if (unitType === 2 || unitType === 6) r.pos += 8 + offsetSize;
          else if (unitType === 4 || unitType === 5) r.pos += 8;
        } else {
          abbrevOffset = r.uN(offsetSize);
          addrSize = r.u8();
        }
        if (
          version >= 2 &&
          version <= 5 &&
          (unitType === 1 || unitType === 3)
        ) {
          const unit = {
            start,
            end,
            version,
            offsetSize,
            addrSize,
            abbrevOffset,
            firstDie: r.pos,
            strBase: 0,
            cpp: false,
          };
          units.push(unit);
          const top = this.readDie(r.pos, unit);
          if (top && top.attrs.has(A.str_offsets_base))
            unit.strBase = top.attrs.get(A.str_offsets_base);
          // The source file of the unit ("src/a.c"), set after strBase so
          // a DW_FORM_strx name resolves
          unit.name = '';
          try {
            const named = this.readDie(r.pos, unit);
            const n = named && named.attrs.get(A.name);
            if (typeof n === 'string') unit.name = n;
          } catch (e) {
            /* a unit without a readable name stays unnamed */
          }
          // C++ (DW_LANG_C_plus_plus*): GDB names classes without "class"/"struct"
          if (top) unit.cpp = CPP_LANGS.includes(top.attrs.get(A.language));
        }
        r.pos = end;
      }
      this._units = units;
      return units;
    }

    _unitAt(offset) {
      const units = this.units();
      let lo = 0;
      let hi = units.length - 1;
      while (lo <= hi) {
        const mid = (lo + hi) >> 1;
        if (offset < units[mid].start) hi = mid - 1;
        else if (offset >= units[mid].end) lo = mid + 1;
        else return units[mid];
      }
      return null;
    }

    _strx(unit, index) {
      if (!this.strOffsets) return '';
      const base = unit.strBase || (unit.version >= 5 ? 8 : 0);
      const at = base + index * unit.offsetSize;
      if (at + unit.offsetSize > this.strOffsets.length) return '';
      return cstrAt(
        this.str,
        new Reader(this.strOffsets, at).uN(unit.offsetSize),
      );
    }

    /** Value of one attribute; references come back as absolute offsets. */
    _form(r, form, unit, implicit) {
      const os = unit.offsetSize;
      switch (form) {
        case 0x01:
          return r.uN(unit.addrSize);
        case 0x03:
          return r.block(r.u16());
        case 0x04:
          return r.block(r.u32());
        case 0x05:
          return r.u16();
        case 0x06:
          return r.u32();
        case 0x07:
          return r.u64();
        case 0x08:
          return r.cstr();
        case 0x09:
        case 0x18:
          return r.block(r.uleb());
        case 0x0a:
          return r.block(r.u8());
        case 0x0b:
          return r.u8();
        case 0x0c:
          return r.u8() !== 0;
        case 0x0d:
          return r.sleb();
        case 0x0e:
          return cstrAt(this.str, r.uN(os));
        case 0x0f:
          return r.uleb();
        case 0x10:
          return { ref: r.uN(unit.version <= 2 ? unit.addrSize : os) };
        case 0x11:
          return { ref: unit.start + r.u8() };
        case 0x12:
          return { ref: unit.start + r.u16() };
        case 0x13:
          return { ref: unit.start + r.u32() };
        case 0x14:
          return { ref: unit.start + r.u64() };
        case 0x15:
          return { ref: unit.start + r.uleb() };
        case 0x16:
          return this._form(r, r.uleb(), unit, implicit);
        case 0x17:
        case 0x1d:
        case 0x1f20:
        case 0x1f21:
          return r.uN(os);
        case 0x19:
          return true;
        case 0x1a:
        case 0x1f02:
          return this._strx(unit, r.uleb());
        case 0x1b:
        case 0x22:
        case 0x23:
        case 0x1f01:
          return r.uleb();
        case 0x1c:
          return r.u32();
        case 0x1e:
          r.pos += 16;
          return 0;
        case 0x1f:
          return cstrAt(this.lineStr, r.uN(os));
        case 0x20:
          r.pos += 8;
          return { sig8: true };
        case 0x21:
          return implicit;
        case 0x24:
          return r.u64();
        case 0x25:
          return this._strx(unit, r.u8());
        case 0x26:
          return this._strx(unit, r.u16());
        case 0x27:
          return this._strx(unit, r.u24());
        case 0x28:
          return this._strx(unit, r.u32());
        case 0x29:
          return r.u8();
        case 0x2a:
          return r.u16();
        case 0x2b:
          return r.u24();
        case 0x2c:
          return r.u32();
        default:
          throw new Error(`Unknown DWARF form 0x${form.toString(16)}`);
      }
    }

    /** DIE at an offset of .debug_info (null for the end-of-children entry), cached. */
    readDie(offset, unit) {
      if (this._dies.has(offset)) return this._dies.get(offset);
      unit = unit || this._unitAt(offset);
      if (!unit) return null;
      const die = this._parseDie(offset, unit);
      if (die) this._dies.set(offset, die);
      return die;
    }

    _parseDie(offset, unit) {
      const r = new Reader(this.info, offset);
      const code = r.uleb();
      if (!code) return null;
      const ab = this._abbrevTable(unit.abbrevOffset).get(code);
      if (!ab) {
        throw new Error(
          `Bad DWARF abbreviation ${code} at 0x${offset.toString(16)}`,
        );
      }
      const attrs = new Map();
      for (const [at, form, implicit] of ab.specs)
        attrs.set(at, this._form(r, form, unit, implicit));
      return {
        offset,
        tag: ab.tag,
        hasChildren: ab.children,
        attrs,
        next: r.pos,
        unit,
      };
    }

    /** Offset just past a DIE and all its descendants. */
    _skip(die) {
      if (!die.hasChildren) return die.next;
      const sib = die.attrs.get(A.sibling);
      if (sib && sib.ref) return sib.ref;
      let pos = die.next;
      while (pos < die.unit.end) {
        const child = this._peek(pos, die.unit);
        if (!child) return pos + 1; // null entry closes the children
        pos = this._skip(child);
      }
      return pos;
    }

    /** readDie without caching (for the index pass over every DIE). */
    _peek(offset, unit) {
      return this._dies.get(offset) || this._parseDie(offset, unit);
    }

    children(die) {
      if (!die || !die.hasChildren) return [];
      if (die._children) return die._children;
      const out = [];
      let pos = die.next;
      while (pos < die.unit.end) {
        const child = this.readDie(pos, die.unit);
        if (!child) break;
        out.push(child);
        pos = this._skip(child);
      }
      die._children = out;
      return out;
    }

    ref(die, at) {
      const v = die.attrs.get(at);
      return v && v.ref !== undefined ? this.readDie(v.ref) : null;
    }

    /* ---------- index of named globals ---------- */

    _index() {
      if (this._names) return this._names;
      const names = new Map();
      const add = (name, off) => {
        if (!name) return;
        if (!names.has(name)) names.set(name, []);
        names.get(name).push(off);
      };
      const walk = (pos, unit, end) => {
        while (pos < end) {
          const die = this._peek(pos, unit);
          if (!die) return;
          if (die.tag === T.variable || die.tag === T.subprogram) {
            add(die.attrs.get(A.name), die.offset);
            add(
              die.attrs.get(A.linkage_name) ||
                die.attrs.get(A.mips_linkage_name),
              die.offset,
            );
            const spec = die.attrs.get(A.specification);
            if (spec && spec.ref !== undefined && !die.attrs.has(A.name)) {
              const decl = this._peek(spec.ref, this._unitAt(spec.ref) || unit);
              if (decl) {
                add(decl.attrs.get(A.name), die.offset);
                add(decl.attrs.get(A.linkage_name), die.offset);
              }
            }
          }
          const next = this._skip(die);
          if (die.tag === T.namespace && die.hasChildren)
            walk(die.next, unit, next);
          pos = next;
        }
      };
      // A unit that cannot be read is skipped, not the whole index; the
      // first error is kept so the caller can report it once
      this.indexError = null;
      for (const unit of this.units()) {
        try {
          const top = this.readDie(unit.firstDie, unit);
          if (top && top.hasChildren) walk(top.next, unit, unit.end);
        } catch (e) {
          if (!this.indexError) this.indexError = e;
        }
      }
      this._names = names;
      return names;
    }

    /** DIE address of a variable from DW_OP_addr, or null. */
    _varAddr(die) {
      const loc = die.attrs.get(A.location);
      if (loc instanceof Uint8Array && loc.length >= 5 && loc[0] === 0x03) {
        return (loc[1] | (loc[2] << 8) | (loc[3] << 16) | (loc[4] << 24)) >>> 0;
      }
      return null;
    }

    /** Variable or function DIE for a symbol, matched by address when several share the name. */
    lookup(name, addr = null, tag = null) {
      const offs = this._index().get(name);
      if (!offs) return null;
      let fallback = null;
      for (const off of offs) {
        const die = this.readDie(off);
        if (tag && die.tag !== tag) continue;
        if (die.attrs.get(A.declaration) && !die.attrs.has(A.location)) {
          fallback = fallback || die;
          continue;
        }
        if (addr === null || die.tag !== T.variable) return die;
        const a = this._varAddr(die);
        if (a === null || a === addr) return die;
        fallback = fallback || die;
      }
      return fallback;
    }

    /** The DIE's type, following DW_AT_specification for definitions. */
    typeOf(die) {
      let t = this.ref(die, A.type);
      if (!t) {
        const spec = this.ref(die, A.specification);
        if (spec) t = this.ref(spec, A.type);
      }
      return t;
    }

    /* ---------- types ---------- */

    /** Skip typedef/const/volatile/restrict/atomic. */
    strip(type) {
      let t = type;
      for (let i = 0; t && i < 32; i++) {
        if (
          t.tag === T.typedef ||
          t.tag === T.const ||
          t.tag === T.volatile ||
          t.tag === T.restrict ||
          t.tag === T.atomic
        ) {
          t = this.ref(t, A.type);
        } else break;
      }
      return t;
    }

    arrayDims(type) {
      return this.children(type)
        .filter((c) => c.tag === T.subrange)
        .map((c) => {
          if (c.attrs.has(A.count) && typeof c.attrs.get(A.count) === 'number')
            return c.attrs.get(A.count);
          const ub = c.attrs.get(A.upper_bound);
          return typeof ub === 'number' ? ub + 1 : 0;
        });
    }

    sizeOf(type, depth = 0) {
      if (!type || depth > MAX_DEPTH * 2) return 0;
      const bs = type.attrs.get(A.byte_size);
      if (typeof bs === 'number') return bs;
      switch (type.tag) {
        case T.pointer:
        case T.reference:
        case T.rvalue_reference:
          return type.unit.addrSize;
        case T.array: {
          const n = this.arrayDims(type).reduce((a, b) => a * b, 1);
          return n * this.sizeOf(this.ref(type, A.type), depth + 1);
        }
        case T.typedef:
        case T.const:
        case T.volatile:
        case T.restrict:
        case T.atomic:
          return this.sizeOf(this.ref(type, A.type), depth + 1);
        default:
          return 0;
      }
    }

    _params(fn) {
      const params = [];
      let variadic = false;
      for (const c of this.children(fn)) {
        if (c.tag === T.param) params.push(this.typeName(this.ref(c, A.type)));
        else if (c.tag === T.unspecified_params) variadic = true;
      }
      if (variadic) params.push('...');
      if (!params.length && fn.attrs.get(A.prototyped)) params.push('void');
      return params;
    }

    /** C spelling of a type, as GDB prints it ("struct Point", "char [32]", "void (*)(int)"). */
    typeName(type, depth = 0) {
      if (!type) return 'void';
      if (depth > MAX_DEPTH) return '...';
      const name = type.attrs.get(A.name);
      const inner = () => this.typeName(this.ref(type, A.type), depth + 1);
      switch (type.tag) {
        case T.base:
        case T.typedef:
          return name || '?';
        case T.struct:
        case T.class:
        case T.union:
        case T.enum: {
          if (name && type.unit.cpp) return name;
          const kw = {
            [T.struct]: 'struct',
            [T.class]: 'class',
            [T.union]: 'union',
            [T.enum]: 'enum',
          }[type.tag];
          return `${kw} ${name || '{...}'}`;
        }
        case T.const: {
          // GCC wraps a const array in const_type and also marks its elements
          const s = inner();
          return s.startsWith('const ') ? s : `const ${s}`;
        }
        case T.volatile: {
          const s = inner();
          return s.startsWith('volatile ') ? s : `volatile ${s}`;
        }
        case T.restrict:
          return `${inner()} restrict`;
        case T.atomic:
          return `_Atomic ${inner()}`;
        case T.pointer:
        case T.reference:
        case T.rvalue_reference: {
          const mark =
            type.tag === T.pointer
              ? '*'
              : type.tag === T.reference
                ? '&'
                : '&&';
          const target = this.strip(this.ref(type, A.type));
          if (target && target.tag === T.subroutine) {
            return `${this.typeName(this.ref(target, A.type), depth + 1)} (${mark})(${this._params(target).join(', ')})`;
          }
          return `${inner()} ${mark}`;
        }
        case T.array:
          return `${inner()} ${this.arrayDims(type)
            .map((n) => `[${n}]`)
            .join('')}`;
        case T.subroutine:
          return `${inner()} (${this._params(type).join(', ')})`;
        default:
          return name || '?';
      }
    }

    /** Members of a struct/union: [{name, offset, size, type_name, die}]. */
    members(type) {
      const out = [];
      for (const m of this.children(type)) {
        if (m.tag !== T.member) continue;
        let offset = 0;
        const loc = m.attrs.get(A.data_member_location);
        if (typeof loc === 'number') offset = loc;
        else if (loc instanceof Uint8Array && loc[0] === 0x23)
          offset = new Reader(loc, 1).uleb();
        const mt = this.ref(m, A.type);
        const entry = {
          name: m.attrs.get(A.name) || '<anonymous>',
          offset,
          size: this.sizeOf(mt),
          type_name: this.typeName(mt),
          die: mt,
        };
        if (m.attrs.has(A.bit_size)) {
          entry.bit_size = m.attrs.get(A.bit_size);
          if (m.attrs.has(A.data_bit_offset)) {
            const dbo = m.attrs.get(A.data_bit_offset);
            entry.offset = Math.floor(dbo / 8);
            entry.bit_offset = dbo % 8;
          } else if (m.attrs.has(A.bit_offset)) {
            // DWARF 2/3: counted from the most significant bit of the storage unit
            const storage = entry.size * 8;
            entry.bit_offset =
              storage - m.attrs.get(A.bit_offset) - entry.bit_size;
          } else entry.bit_offset = 0;
        }
        out.push(entry);
      }
      return out;
    }

    /** A one-dimensional array of a "char" type: shown as a string. */
    _isCharArray(t) {
      if (!t || t.tag !== T.array) return false;
      const elemType = this.ref(t, A.type);
      const elem = this.strip(elemType);
      if (!elem || elem.tag !== T.base || this.sizeOf(elem) !== 1) return false;
      return (
        this.arrayDims(t).length === 1 && /char/.test(this.typeName(elemType))
      );
    }

    /* ---------- values ---------- */

    _int(bytes, pos, size, signed) {
      let v = 0n;
      for (let i = size - 1; i >= 0; i--)
        v = (v << 8n) | BigInt(bytes[pos + i] || 0);
      if (signed && size > 0 && v >= 1n << BigInt(size * 8 - 1))
        v -= 1n << BigInt(size * 8);
      // 64-bit values past 2^53 stay exact as a decimal string
      const n = Number(v);
      return Number.isSafeInteger(n) ? n : v.toString();
    }

    _hex32(bytes, pos, size) {
      return (
        '0x' +
        (this._int(bytes, pos, Math.min(size, 4), false) >>> 0)
          .toString(16)
          .toUpperCase()
          .padStart(8, '0')
      );
    }

    /**
     * Value of `type` stored at bytes[pos...], in the GDB JSON printer shape.
     * `bits` = {size, offset} for a bitfield.
     */
    decode(type, bytes, pos = 0, depth = 0, bits = null) {
      const t = this.strip(type);
      if (!t) return null;
      const size = this.sizeOf(t);
      if (depth > MAX_DEPTH)
        return { _kind: 'struct', _type: this.typeName(type) };
      if (pos + Math.max(size, 1) > bytes.length && t.tag !== T.array)
        return null;
      switch (t.tag) {
        case T.base: {
          const enc = t.attrs.get(A.encoding);
          if (bits) {
            const raw = this._int(bytes, pos, size, false);
            let v = Math.floor(raw / 2 ** bits.offset) % 2 ** bits.size;
            const signed = enc === ATE.signed || enc === ATE.signed_char;
            if (signed && v >= 2 ** (bits.size - 1)) v -= 2 ** bits.size;
            return v;
          }
          if (enc === ATE.float) {
            const v = new DataView(bytes.buffer, bytes.byteOffset + pos, size);
            if (size === 4) return Number(v.getFloat32(0, true).toPrecision(7));
            if (size === 8)
              return Number(v.getFloat64(0, true).toPrecision(15));
            return null;
          }
          if (enc === ATE.boolean)
            return this._int(bytes, pos, size, false) ? 'true' : 'false';
          return this._int(
            bytes,
            pos,
            size,
            enc === ATE.signed || enc === ATE.signed_char,
          );
        }
        case T.enum: {
          const val = this._int(bytes, pos, size, false);
          const signedVal = this._int(bytes, pos, size, true);
          for (const e of this.children(t)) {
            if (e.tag !== T.enumerator) continue;
            const cv = e.attrs.get(A.const_value);
            if (cv === val || cv === signedVal)
              return { _kind: 'enum', _val: cv, _name: e.attrs.get(A.name) };
          }
          return { _kind: 'enum', _val: signedVal, _name: String(signedVal) };
        }
        case T.pointer:
        case T.reference:
        case T.rvalue_reference: {
          const target = this.strip(this.ref(t, A.type));
          const addr = this._hex32(bytes, pos, size);
          if (target && target.tag === T.subroutine) {
            return { _kind: 'func_ptr', _addr: addr, _sig: this.typeName(t) };
          }
          return {
            _kind: 'ptr',
            _addr: addr,
            _target: this.typeName(this.ref(t, A.type)),
          };
        }
        case T.struct:
        case T.class:
        case T.union: {
          const out = {};
          for (const m of this.members(t)) {
            const b = m.bit_size
              ? { size: m.bit_size, offset: m.bit_offset }
              : null;
            out[m.name] = this.decode(
              m.die,
              bytes,
              pos + m.offset,
              depth + 1,
              b,
            );
          }
          return out;
        }
        case T.array: {
          const elemType = this.ref(t, A.type);
          const elem = this.strip(elemType);
          const dims = this.arrayDims(t);
          const elemSize = this.sizeOf(elemType);
          if (!elemSize) return [];
          if (this._isCharArray(t)) {
            const n = Math.min(dims[0] || 0, bytes.length - pos);
            let s = '';
            for (let i = 0; i < n; i++) {
              const c = bytes[pos + i];
              if (c === 0) break;
              s += c >= 32 && c < 127 ? String.fromCharCode(c) : '.';
            }
            return `"${s}"`;
          }
          const decodeDim = (d, at) => {
            const count = dims[d] || 0;
            const stride =
              dims.slice(d + 1).reduce((a, b) => a * b, 1) * elemSize;
            const list = [];
            for (let i = 0; i < Math.min(count, MAX_ARRAY_ITEMS); i++) {
              const p = at + i * stride;
              if (p + Math.min(stride, elemSize) > bytes.length) break;
              list.push(
                d + 1 < dims.length
                  ? decodeDim(d + 1, p)
                  : this.decode(elemType, bytes, p, depth + 1),
              );
            }
            return list;
          };
          return decodeDim(0, pos);
        }
        default:
          return null;
      }
    }

    /* ---------- what the routes need ---------- */

    /**
     * Type details of a global variable, for /api/symbols/value and /read:
     * {c_type, is_pointer, pointer_target, layout: [{name, offset, size,
     * type_name}] | null, decode(bytes) -> {gdb_values, decoded_value}}.
     */
    variableInfo(name, addr = null) {
      if (!this.available) return null;
      const die = this.lookup(name, addr, T.variable);
      if (!die) return null;
      const type = this.typeOf(die);
      if (!type) return null;
      return this.typeInfo(type);
    }

    /** Source file of the compile unit that defines variable `name` at `addr`. */
    unitOf(name, addr = null) {
      if (!this.available) return '';
      const die = this.lookup(name, addr, T.variable);
      return die && die.unit ? die.unit.name || '' : '';
    }

    /**
     * Type DIE named by `text` as GDB would read it: "struct foo",
     * "union u", "lv_obj_t", "const uint8_t". Null when there is none.
     */
    typeNamed(text) {
      if (!this.available) return null;
      if (!this._types) this._types = this._indexTypes();
      let s = String(text || '').trim();
      let kind = null;
      for (;;) {
        const m = s.match(/^(const|volatile|struct|union|class|enum)\s+(.*)$/);
        if (!m) break;
        if (m[1] !== 'const' && m[1] !== 'volatile') kind = m[1];
        s = m[2].trim();
      }
      const want = {
        struct: [T.struct, T.class],
        class: [T.class, T.struct],
        union: [T.union],
        enum: [T.enum],
      }[kind];
      const offs = this._types.get(s) || [];
      let fallback = null;
      for (const off of offs) {
        const die = this.readDie(off);
        if (want && !want.includes(die.tag)) continue;
        // A full definition beats a forward declaration
        if (!die.attrs.get(A.declaration)) return die;
        fallback = fallback || die;
      }
      return fallback;
    }

    /** Named types of the top level (and namespaces) of every unit. */
    _indexTypes() {
      const types = new Map();
      const TYPE_TAGS = [T.struct, T.class, T.union, T.enum, T.typedef, T.base];
      const walk = (pos, unit, end) => {
        while (pos < end) {
          const die = this._peek(pos, unit);
          if (!die) return;
          const name = die.attrs.get(A.name);
          if (name && TYPE_TAGS.includes(die.tag)) {
            if (!types.has(name)) types.set(name, []);
            types.get(name).push(die.offset);
          }
          const next = this._skip(die);
          if (die.tag === T.namespace && die.hasChildren)
            walk(die.next, unit, next);
          pos = next;
        }
      };
      for (const unit of this.units()) {
        try {
          const top = this.readDie(unit.firstDie, unit);
          if (top && top.hasChildren) walk(top.next, unit, unit.end);
        } catch (e) {
          /* a unit that cannot be read is skipped, as in _index */
        }
      }
      return types;
    }

    /** {c_type, is_pointer, pointer_target, layout, type} of a type DIE. */
    typeInfo(type) {
      const t = this.strip(type);
      const info = {
        c_type: this.typeName(type),
        is_pointer: false,
        pointer_target: null,
        layout: null,
        type,
      };
      if (t && t.tag === T.pointer) {
        info.is_pointer = true;
        info.pointer_target = this.typeName(this.ref(t, A.type));
      } else if (
        t &&
        (t.tag === T.struct || t.tag === T.union || t.tag === T.class)
      ) {
        info.layout = this.members(t).map(
          ({ name: n, offset, size, type_name: tn }) => ({
            name: n,
            offset,
            size,
            type_name: tn,
          }),
        );
      } else if (t && t.tag === T.array && !this._isCharArray(t)) {
        const elemType = this.ref(t, A.type);
        const dims = this.arrayDims(t);
        const rowSize = (this.sizeOf(type) / (dims[0] || 1)) | 0;
        const rowType =
          dims.length > 1
            ? `${this.typeName(elemType)} ${dims
                .slice(1)
                .map((n) => `[${n}]`)
                .join('')}`
            : this.typeName(elemType);
        info.layout = [];
        for (let i = 0; i < Math.min(dims[0] || 0, MAX_ARRAY_ITEMS); i++) {
          info.layout.push({
            name: `[${i}]`,
            offset: i * rowSize,
            size: rowSize,
            type_name: rowType,
          });
        }
      }
      return info;
    }

    /** {gdb_values, decoded_value} of a variable's bytes. */
    values(info, bytes) {
      if (!info || !bytes) return { gdb_values: null, decoded_value: null };
      const v = this.decode(info.type, bytes, 0);
      if (info.layout) {
        if (Array.isArray(v)) {
          const out = {};
          v.forEach((x, i) => (out[`[${i}]`] = x));
          return { gdb_values: out, decoded_value: null };
        }
        return { gdb_values: v, decoded_value: null };
      }
      if (info.is_pointer) return { gdb_values: null, decoded_value: null };
      if (v && typeof v === 'object' && v._kind === 'enum')
        return { gdb_values: null, decoded_value: v._name };
      return {
        gdb_values: null,
        decoded_value: typeof v === 'object' ? null : v,
      };
    }

    /** "ret name(params)" of a function, or null. */
    signature(name) {
      if (!this.available) return null;
      const die = this.lookup(name, null, T.subprogram);
      if (!die) return null;
      const decl = die.attrs.has(A.specification)
        ? this.ref(die, A.specification)
        : null;
      const fn =
        this.children(die).some((c) => c.tag === T.param) || !decl ? die : decl;
      const params = this._params(fn);
      return `${this.typeName(this.typeOf(die))} ${name}(${params.length ? params.join(', ') : 'void'})`;
    }
  }

  const api = { Dwarf, Reader, TAG: T, AT: A };
  root.FPBWS = root.FPBWS || {};
  root.FPBWS.dwarf = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
