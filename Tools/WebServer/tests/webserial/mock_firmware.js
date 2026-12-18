/**
 * A fake fl firmware for the WebSerial tests.
 *
 * It answers the command lines the host writes with the reply texts of
 * App/func_loader (fl_response, FREAD/FCRC/FSTAT formats), checks every
 * request CRC like fl.c does, and keeps a small in-memory file system and
 * memory map. Faults can be injected to exercise the host's retries.
 */

const U = require('./fl_util.js');

function tokenize(line) {
  const out = [];
  let cur = '';
  let inQuote = false;
  let has = false;
  for (const ch of line) {
    if (ch === '"') {
      inQuote = !inQuote;
      has = true;
    } else if ((ch === ' ' || ch === '\t') && !inQuote) {
      if (has) out.push(cur);
      cur = '';
      has = false;
    } else {
      cur += ch;
      has = true;
    }
  }
  if (has) out.push(cur);
  return out;
}

const ALIASES = {
  '-c': 'cmd',
  '--cmd': 'cmd',
  '-d': 'data',
  '--data': 'data',
  '-r': 'crc',
  '--crc': 'crc',
  '-a': 'addr',
  '--addr': 'addr',
  '-l': 'len',
  '--len': 'len',
  '-m': 'mode',
  '--mode': 'mode',
  '-s': 'size',
  '--size': 'size',
  '--path': 'path',
  '--newpath': 'newpath',
  '--comp': 'comp',
  '--enable': 'enable',
  '--orig': 'orig',
  '--target': 'target',
};

class MockFirmware {
  constructor(opts = {}) {
    this.interactive = !!opts.interactive;
    this.inLoop = false;
    this.files = new Map(Object.entries(opts.files || {}));
    this.dirs = new Set(['/', '/data']);
    this.memory = new Map(); // addr -> byte
    this.slots = opts.slots || [
      { id: 0, orig: 0x08001234, target: 0x20001000, size: 64, on: true },
    ];
    this.open = null; // {path, pos, mode}
    this.lines = [];
    this.faults = []; // [{match: RegExp, action: 'drop'|'corrupt', times}]
    this.lineMax = opts.lineMax || 0; // longest command line the shell takes
    this.chunked = !!opts.chunked; // deliver replies in 1..7 byte pieces
    this._seed = 12345;
    this.echobackMax = opts.echobackMax || 0;
    this._buf = '';
    this.rx = null; // RxBuffer of the host
  }

  /** Inject a fault for the next `times` lines matching `match`. */
  fault(match, action, times = 1) {
    this.faults.push({ match, action, times });
  }

  feed(bytes) {
    this._buf += Buffer.from(bytes).toString('utf8');
    let nl;
    while ((nl = this._buf.indexOf('\n')) !== -1) {
      const line = this._buf.slice(0, nl).replace(/\r$/, '');
      this._buf = this._buf.slice(nl + 1);
      this._handleLine(line);
    }
  }

  _send(text) {
    if (!this.chunked) {
      setTimeout(() => this.rx.pushText(text), 1);
      return;
    }
    // Like a real port: the reply arrives in small pieces, as bytes, so
    // markers ("[FL" + "END]") and UTF-8 characters are split
    const bytes = new TextEncoder().encode(text);
    let pos = 0;
    let delay = 1;
    while (pos < bytes.length) {
      const n = 1 + Math.floor(this._rand() * 7);
      const piece = bytes.slice(pos, pos + n);
      setTimeout(() => this.rx.pushBytes(piece), delay);
      pos += n;
      delay += this._rand() < 0.3 ? 1 : 0;
    }
  }

  /** Deterministic pseudo-random numbers in [0, 1) for the chunked mode. */
  _rand() {
    this._seed = (this._seed * 1103515245 + 12345) & 0x7fffffff;
    return this._seed / 0x80000000;
  }

  _handleLine(line) {
    this.lines.push(line);
    if (line === '') return;
    if (this.lineMax && line.length > this.lineMax) {
      // The shell's line buffer overflowed: the command is cut, no reply
      return;
    }
    if (line === 'q') {
      if (this.inLoop) {
        this.inLoop = false;
        this._send('[FLEXIT]\nnsh> ');
      } else {
        this._send('nsh: q: command not found\nnsh> ');
      }
      return;
    }
    const fault = this.faults.find((f) => f.times > 0 && f.match.test(line));
    let reply = this._execute(line);
    if (fault) {
      fault.times -= 1;
      if (fault.action === 'drop') return;
      if (fault.action === 'corrupt')
        reply = reply.replace(/data=(\S)(\S)/, 'data=$2$1');
    }
    if (this.interactive) {
      this.inLoop = true;
      reply += 'fl> ';
    }
    this._send(reply);
  }

  _execute(line) {
    const tokens = tokenize(line);
    if (tokens[0] !== 'fl') return `nsh: ${tokens[0]}: command not found\n`;
    const args = { all: false };
    for (let i = 1; i < tokens.length; i++) {
      const key = ALIASES[tokens[i]];
      if (tokens[i] === '--all') args.all = true;
      else if (key) args[key] = tokens[++i];
    }
    const ok = (msg) => `[FLOK] ${msg}\n[FLEND]\n`;
    const err = (msg) => `[FLERR] ${msg}\n[FLEND]\n`;
    const crcArg = args.crc === undefined ? null : Number(args.crc);
    const needCrc = (bytes) => {
      if (crcArg === null) return 'CRC required';
      const calc = U.crc16(bytes);
      if (calc !== crcArg)
        return `CRC mismatch: 0x${crcArg.toString(16)} != 0x${calc.toString(16)}`;
      return '';
    };
    const num = (v) => Number(v);
    const enc = new TextEncoder();
    let problem;

    switch (args.cmd) {
      case 'ping':
        return ok('PONG');
      case 'echo': {
        const d = args.data || '';
        return ok(
          `ECHO ${Math.floor(d.length / 2)} Bytes, CRC ${U.hex(d ? U.crc16(d) : 0, 4)}`,
        );
      }
      case 'echoback': {
        const len = num(args.len);
        if (!(len > 0) || len > (this.echobackMax || 4096))
          return err(`Invalid length ${len} (max ${this.echobackMax || 4096})`);
        const data = Uint8Array.from({ length: len }, (_, i) => i % 256);
        return `[FLOK] ECHOBACK ${len} bytes crc=${U.hex(U.crc16(data), 4)} data=${U.b64Encode(data)}\n[FLEND]\n`;
      }
      case 'info': {
        const lines = [
          'FPBInject v1.6.14',
          'Build: Dec 17 2026 10:00:00',
          `Mode: ${this.interactive ? 'interactive' : 'oneshot'}`,
          'Exec: disabled',
          'FPB: v1, 6 code + 2 lit = 8 total',
          'Used: 64',
          `Slots: ${this.slots.filter((s) => s.size).length}/6`,
        ];
        for (let i = 0; i < 6; i++) {
          const s = this.slots.find((x) => x.id === i && x.size);
          lines.push(
            s
              ? `Slot[${i}]: ${U.hex(s.orig, 8)} -> ${U.hex(s.target, 8)}, ${s.size} bytes (COMP=${i}, ${s.on ? 'on' : 'off'})`
              : `Slot[${i}]: empty`,
          );
        }
        lines.push('FileTransfer: enabled');
        return lines.join('\n') + '\n' + ok('Info complete');
      }
      case 'unpatch':
        if (args.all) {
          this.slots = [];
          return ok('All patches cleared');
        }
        if ((problem = needCrc(U.packLE(num(args.comp))))) return err(problem);
        this.slots = this.slots.filter((s) => s.id !== num(args.comp));
        return ok(`Unpatched ${args.comp}`);
      case 'enable': {
        const val = num(args.enable);
        if (args.all) {
          this.slots.forEach((s) => (s.on = !!val));
          return ok('All enabled');
        }
        if ((problem = needCrc(U.packLE(num(args.comp), val))))
          return err(problem);
        this.slots
          .filter((s) => s.id === num(args.comp))
          .forEach((s) => (s.on = !!val));
        return ok(`Slot ${args.comp} ${val ? 'enabled' : 'disabled'}`);
      }
      case 'read': {
        const addr = num(args.addr);
        const len = num(args.len);
        if ((problem = needCrc(U.packLE(addr, len)))) return err(problem);
        const data = new Uint8Array(len);
        for (let i = 0; i < len; i++) data[i] = this.memory.get(addr + i) || 0;
        const crc = U.crc16Update(U.crc16(U.packLE(addr, len)), data);
        return ok(
          `READ ${len} bytes crc=${U.hex(crc, 4)} data=${U.b64Encode(data)}`,
        );
      }
      case 'write': {
        const addr = num(args.addr);
        const data = U.b64Decode(args.data);
        if (
          (problem = needCrc(U.concatBytes(U.packLE(addr, data.length), data)))
        )
          return err(problem);
        data.forEach((b, i) => this.memory.set(addr + i, b));
        return ok(`Written ${data.length} bytes`);
      }
      case 'fopen': {
        if (
          (problem = needCrc(
            U.concatBytes(enc.encode(args.path), enc.encode(args.mode)),
          ))
        )
          return err(problem);
        if (args.mode.includes('w'))
          this.files.set(args.path, new Uint8Array(0));
        else if (!this.files.has(args.path))
          return err(`Failed to open: ${args.path}`);
        this.open = { path: args.path, pos: 0 };
        return ok(`FOPEN ${args.path} mode=${args.mode}`);
      }
      case 'fwrite': {
        if (!this.open) return err('No file open');
        const data = U.b64Decode(args.data);
        if ((problem = needCrc(data))) return err(problem);
        const old = this.files.get(this.open.path);
        const size = Math.max(old.length, this.open.pos + data.length);
        const next = new Uint8Array(size);
        next.set(old);
        next.set(data, this.open.pos);
        this.files.set(this.open.path, next);
        this.open.pos += data.length;
        return ok(`FWRITE ${data.length} bytes`);
      }
      case 'fread': {
        if (!this.open) return err('No file open');
        const file = this.files.get(this.open.path);
        const data = file.subarray(
          this.open.pos,
          this.open.pos + num(args.len),
        );
        this.open.pos += data.length;
        if (!data.length) return ok('FREAD 0 bytes EOF');
        return ok(
          `FREAD ${data.length} bytes crc=${U.hex(U.crc16(data), 4)} data=${U.b64Encode(data)}`,
        );
      }
      case 'fseek': {
        if (!this.open) return err('No file open');
        const off = num(args.addr);
        if ((problem = needCrc(U.packLE(off)))) return err(problem);
        this.open.pos = off;
        return ok(`FSEEK ${off}`);
      }
      case 'fcrc': {
        if (!this.open) return err('No file open');
        const file = this.files.get(this.open.path);
        const off = num(args.addr || 0);
        const part = file.subarray(off, off + num(args.len));
        const init = args.crc === undefined ? 0xffff : Number(args.crc);
        return ok(
          `FCRC offset=${off} size=${part.length} crc=${U.hex(U.crc16Update(init, part), 4)}`,
        );
      }
      case 'fclose':
        this.open = null;
        return ok('FCLOSE');
      case 'fstat': {
        if ((problem = needCrc(enc.encode(args.path)))) return err(problem);
        if (this.dirs.has(args.path))
          return ok(`FSTAT ${args.path} size=0 mtime=0 type=dir`);
        if (!this.files.has(args.path)) return err(`Stat failed: ${args.path}`);
        return ok(
          `FSTAT ${args.path} size=${this.files.get(args.path).length} mtime=1 type=file`,
        );
      }
      case 'flist': {
        if ((problem = needCrc(enc.encode(args.path)))) return err(problem);
        const prefix = args.path.endsWith('/') ? args.path : args.path + '/';
        const out = [];
        for (const d of this.dirs) {
          if (
            d !== args.path &&
            d.startsWith(prefix) &&
            !d.slice(prefix.length).includes('/')
          ) {
            out.push(`  D ${d.slice(prefix.length)}`);
          }
        }
        for (const [p, data] of this.files) {
          if (p.startsWith(prefix) && !p.slice(prefix.length).includes('/')) {
            out.push(`  F ${p.slice(prefix.length)} ${data.length}`);
          }
        }
        return (
          out.map((l) => l + '\n').join('') +
          ok(`FLIST dir=0 file=${out.length}`)
        );
      }
      case 'fremove':
        if ((problem = needCrc(enc.encode(args.path)))) return err(problem);
        if (!this.files.delete(args.path))
          return err(`Remove failed: ${args.path}`);
        return ok(`FREMOVE ${args.path}`);
      case 'fmkdir':
        if ((problem = needCrc(enc.encode(args.path)))) return err(problem);
        this.dirs.add(args.path);
        return ok(`FMKDIR ${args.path}`);
      case 'frename': {
        if (
          (problem = needCrc(
            U.concatBytes(enc.encode(args.path), enc.encode(args.newpath)),
          ))
        )
          return err(problem);
        if (!this.files.has(args.path))
          return err(`Rename failed: ${args.path} -> ${args.newpath}`);
        this.files.set(args.newpath, this.files.get(args.path));
        this.files.delete(args.path);
        return ok(`FRENAME ${args.path} -> ${args.newpath}`);
      }
      default:
        return err(`Unknown: ${args.cmd}`);
    }
  }
}

/** A link object with the WebSerialLink interface, wired to `fw`. */
function mockLink(fw, RxBuffer) {
  const link = {
    isOpen: true,
    rx: new RxBuffer(),
    written: [],
    async write(bytes) {
      link.written.push(Buffer.from(bytes).toString('utf8'));
      fw.feed(bytes);
    },
    closed: false,
    async close() {
      link.isOpen = false;
      link.closed = true;
    },
  };
  fw.rx = link.rx;
  return link;
}

module.exports = { MockFirmware, mockLink, tokenize };
