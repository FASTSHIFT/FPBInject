/**
 * End-to-end tests of the browser-only (WebSerial) build: the WebServer's
 * own Python code running in Pyodide (py-runtime.mjs), driven through the
 * page side (ws-host.js) the way the workbench drives it, over a fake Web
 * Serial port wired to the mock fl firmware.
 *
 * Needs a built site (Pyodide, wheels, sources):
 *   python -m fpbinject.static_build -o /tmp/site
 *   WEBSERIAL_SITE=/tmp/site node tests/test_webserial_py.mjs
 * Node 22+ (JSPI).
 */

import { after, before, test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';

const require = createRequire(import.meta.url);
const HERE = path.dirname(fileURLToPath(import.meta.url));
const WSDIR = path.join(HERE, '..', 'static', 'js', 'webserial');
const SITE = process.env.WEBSERIAL_SITE;
if (!SITE) {
  console.error('Set WEBSERIAL_SITE to a site built by fpbinject.static_build');
  process.exit(2);
}

// Page and worker modules share one global namespace here (FPBWS)
require(path.join(WSDIR, 'ws-serial.js'));
require(path.join(WSDIR, 'ws-elf.js'));
require(path.join(WSDIR, 'ws-dwarf.js'));
require(path.join(WSDIR, 'ws-elf-api.js'));
const LF = require(path.join(WSDIR, 'ws-logfile.js'));
const H = require(path.join(WSDIR, 'ws-host.js'));
const { MockFirmware } = require('./webserial/mock_firmware.js');
const { startRuntime } = await import(
  pathToFileURL(path.join(WSDIR, 'py-runtime.mjs')).href
);

const SAME_NAME_ELF = path.join(HERE, 'fixtures', 'test_same_name.elf');

/* ---------- a Web Serial port on the mock firmware ---------- */

function fakePort(fw) {
  let ctrl = null;
  const port = {
    opened: null,
    getInfo: () => ({ usbVendorId: 0x1a86, usbProductId: 0x7523 }),
    async open(o) {
      this.opened = o;
      this.readable = new ReadableStream({ start: (c) => (ctrl = c) });
      this.writable = new WritableStream({
        write: (chunk) => fw.feed(chunk),
      });
    },
    async setSignals() {},
    async close() {
      this.opened = null;
      try {
        ctrl.close();
      } catch (e) {
        /* already closed */
      }
    },
    /** Device output that no command asked for (a log line). */
    say(text) {
      ctrl.enqueue(new TextEncoder().encode(text));
    },
    unplug() {
      this.readable = null;
      ctrl.close();
    },
  };
  fw.rx = {
    pushText: (t) => ctrl && ctrl.enqueue(new TextEncoder().encode(t)),
    pushBytes: (b) => ctrl && ctrl.enqueue(new Uint8Array(b)),
  };
  return port;
}

let fw;
let port;
let host;
let runtime;
let port1Ref = null;

before(async () => {
  fw = new MockFirmware({
    files: { '/data/a.txt': new TextEncoder().encode('hello') },
  });
  port = fakePort(fw);
  // Node 21+ has a read-only navigator getter: replace the property
  // (Pyodide reads navigator.userAgent, so only add "serial" to it)
  Object.defineProperty(globalThis.navigator, 'serial', {
    configurable: true,
    value: { getPorts: async () => [port] },
  });
  const { port1, port2 } = new MessageChannel();
  port1Ref = port1;
  host = new H.Host(port2);
  const pyodideDir = path.join(SITE, 'static', 'pyodide');
  const pyDir = path.join(SITE, 'static', 'py');
  const { loadPyodide } = await import(
    pathToFileURL(path.join(pyodideDir, 'pyodide.mjs')).href
  );
  runtime = await startRuntime({
    loadPyodide,
    indexURL: pyodideDir + path.sep,
    manifest: JSON.parse(fs.readFileSync(path.join(pyDir, 'manifest.json'))),
    fetchAsset: async (name) =>
      new Uint8Array(fs.readFileSync(path.join(pyDir, name))),
    port: port1,
    FPBWS: globalThis.FPBWS,
    persist: false,
  });
  await host.whenReady();
});

after(() => {
  // The worker side keeps a message port open: end the process once the
  // reporter has written its summary
  setTimeout(() => process.exit(), 500).unref();
  port1Ref && port1Ref.close();
  host && host.worker.close && host.worker.close();
});

/* ---------- helpers ---------- */

async function get(p, query = '') {
  return (await host.request('GET', p, query)).json();
}

const post = (p, data) => host.postJson(p, data);

/** The SSE events of a streamed reply, until the stream ends. */
async function sse(res) {
  const text = await res.text();
  return text
    .split('\n\n')
    .filter((b) => b.startsWith('data: '))
    .map((b) => JSON.parse(b.slice(6)));
}

async function upload(remotePath, bytes) {
  const form = new FormData();
  form.append('remote_path', remotePath);
  form.append('file', new Blob([bytes]), path.basename(remotePath));
  const enc = await H.encodeRequest({ method: 'POST', body: form });
  const res = await host.request(
    'POST',
    '/api/transfer/upload',
    '',
    enc.headers,
    enc.body,
  );
  return sse(res);
}

async function waitFor(cond, ms = 5000) {
  const end = Date.now() + ms;
  while (!(await cond())) {
    if (Date.now() > end) throw new Error('waitFor: condition not met');
    await new Promise((r) => setTimeout(r, 10));
  }
}

/* ---------- tests (they run in order and share the connection) ---------- */

test('the Flask app answers in the worker', async () => {
  const schema = await get('/api/config/schema');
  const keys = schema.schema.map((i) => i.key);
  assert.ok(keys.includes('upload_chunk_size'));
  assert.ok(!keys.includes('toolchain_path')); // host-only settings hidden
  const status = await get('/api/status');
  assert.equal(status.connected, false);
  const config = await get('/api/config');
  assert.equal(config.first_launch, false); // no tutorial in this build
  // Settings are written to the worker's /persist (IndexedDB in a browser)
  const saved = await post('/api/config', { upload_chunk_size: 96 });
  assert.equal(saved.success, true);
  assert.equal((await get('/api/config')).upload_chunk_size, 96);
  const file = runtime.py.FS.readFile('/persist/config.json', {
    encoding: 'utf8',
  });
  assert.equal(JSON.parse(file).upload_chunk_size, 96);
});

test('ports come from Web Serial; connect, info and ping', async () => {
  const ports = await get('/api/ports');
  assert.equal(ports.success, true);
  assert.deepEqual(
    ports.ports.map((p) => p.device),
    ['CH340 (1A86:7523)'],
  );
  const r = await post('/api/connect', {
    port: 'CH340 (1A86:7523)',
    baudrate: 921600,
  });
  assert.equal(r.success, true, r.error);
  assert.equal(port.opened.baudRate, 921600);
  assert.equal((await get('/api/status')).connected, true);
  const info = await get('/api/fpb/info');
  assert.equal(info.success, true, info.error);
  assert.equal(info.info.build_time, 'Dec 17 2026 10:00:00');
  const ping = await post('/api/fpb/ping', {});
  assert.equal(ping.success, true, ping.message);
});

test('memory read and write go through the Python protocol', async () => {
  const w = await post('/api/memory/write', {
    addr: '0x20000100',
    hex_data: 'deadbeef01020304',
  });
  assert.equal(w.success, true, w.error);
  const r = await get('/api/memory/read', 'addr=0x20000100&size=8');
  assert.equal(r.success, true, r.error);
  assert.equal(r.hex_data, 'deadbeef01020304');
  assert.ok(fw.lines.some((l) => /fl -c write/.test(l)));
});

test('file transfer survives lost and corrupted replies', async () => {
  const data = new Uint8Array(5000).map((_, i) => (i * 7) & 0xff);
  fw.fault(/fwrite/, 'drop', 1);
  fw.fault(/fwrite/, 'corrupt', 1);
  const events = await upload('/data/b.bin', data);
  const result = events[events.length - 1];
  assert.equal(result.type, 'result');
  assert.equal(result.success, true, result.error);
  assert.ok(events.some((e) => e.type === 'progress'));
  assert.deepEqual(fw.files.get('/data/b.bin'), data);

  fw.fault(/fread/, 'drop', 1);
  const dl = await post('/api/transfer/download-sync', {
    remote_path: '/data/b.bin',
  });
  assert.equal(dl.success, true, dl.error);
  assert.deepEqual(Buffer.from(dl.data, 'base64'), Buffer.from(data));

  const list = await get('/api/transfer/list', 'path=/data');
  assert.deepEqual(list.entries.map((e) => e.name).sort(), ['a.txt', 'b.bin']);
  assert.equal(
    (
      await post('/api/transfer/rename', {
        old_path: '/data/b.bin',
        new_path: '/data/c.bin',
      })
    ).success,
    true,
  );
  assert.equal(
    (await post('/api/transfer/delete', { path: '/data/c.bin' })).success,
    true,
  );
  assert.equal(fw.files.has('/data/c.bin'), false);
});

test('two requests at once: a status call while a download streams', async () => {
  fw.files.set('/data/big.bin', new Uint8Array(20000).fill(5));
  const res = await host.request(
    'POST',
    '/api/transfer/download',
    '',
    [['Content-Type', 'application/json']],
    new TextEncoder().encode(JSON.stringify({ remote_path: '/data/big.bin' }))
      .buffer,
  );
  const streamed = sse(res);
  const status = await get('/api/status'); // answered while the download runs
  assert.equal(status.connected, true);
  const events = await streamed;
  assert.equal(events[events.length - 1].success, true);
});

test('device output reaches the log stream and the log file', async () => {
  const handle = {
    content: '',
    name: 'fpb.log',
    async createWritable() {
      return {
        write: async (t) => (handle.content += t),
        seek: async () => {},
        close: async () => {},
      };
    },
    async getFile() {
      return { size: handle.content.length };
    },
  };
  host.recorder = new LF.LogRecorder({ pickFile: async () => handle });
  const start = await post('/api/log_file/start', {
    path: '/tmp/fpb.log',
    append: false,
    timestamp: false,
  });
  assert.equal(start.success, true, start.error);
  assert.equal((await get('/api/log_file/status')).enabled, true);

  const es = new H.HostEventSource(host, '/api/logs/stream', '');
  let raw = '';
  es.onmessage = (e) => (raw += JSON.parse(e.data).raw_data || '');
  await waitFor(() => es.readyState === H.HostEventSource.OPEN);
  port.say('boot: hello from the device\n');
  await waitFor(() => raw.includes('hello from the device'));
  es.close();

  const stop = await post('/api/log_file/stop', {});
  assert.equal(stop.success, true, stop.error);
  assert.match(handle.content, /^boot: hello from the device$/m);
  host.recorder = null;
});

test('ELF symbols: statics of the same name are told apart', async () => {
  const elf = await host.loadElf(
    new Uint8Array(fs.readFileSync(SAME_NAME_ELF)),
    'test_same_name.elf',
  );
  assert.equal(elf.name, 'test_same_name.elf');
  const found = await get('/api/symbols/search', 'q=counter');
  assert.equal(found.success, true, found.error);
  const names = found.symbols.map((s) => s.name);
  assert.equal(names.length, 2, JSON.stringify(found));
  assert.ok(names.every((n) => /^counter@0x[0-9A-F]{8}$/.test(n)));
  assert.deepEqual(found.symbols.map((s) => s.location).sort(), [
    'test_same_name_a.c',
    'test_same_name_b.c',
  ]);

  // The bare name is refused: it would pick one of them silently
  const bare = await get('/api/symbols/value', 'name=counter');
  assert.equal(bare.success, false);
  assert.match(bare.error, /names 2 symbols/);
  assert.equal(bare.candidates.length, 2);
  const w = await post('/api/symbols/write', {
    name: 'counter',
    hex_data: '05000000',
  });
  assert.equal(w.success, false);

  // name@0xADDR reads the initial value of that one
  const byFile = {};
  for (const s of found.symbols) byFile[s.location] = s.name;
  const va = await get(
    '/api/symbols/value',
    `name=${encodeURIComponent(byFile['test_same_name_a.c'])}`,
  );
  const vb = await get(
    '/api/symbols/value',
    `name=${encodeURIComponent(byFile['test_same_name_b.c'])}`,
  );
  assert.equal(va.success, true, va.error);
  assert.deepEqual([va.decoded_value, vb.decoded_value], [1, 2]);

  // ... and writes the device memory of that one only
  const target = byFile['test_same_name_b.c'];
  const addr = parseInt(target.split('@')[1], 16);
  const wb = await post('/api/symbols/write', {
    name: target,
    hex_data: '2a000000',
  });
  assert.equal(wb.success, true, wb.error);
  const live = await sse(
    await host.request(
      'POST',
      '/api/symbols/read/stream',
      '',
      [['Content-Type', 'application/json']],
      new TextEncoder().encode(JSON.stringify({ name: target })).buffer,
    ),
  );
  const result = live[live.length - 1];
  assert.equal(result.success, true, result.error);
  assert.equal(
    result.addr,
    `0x${addr.toString(16).toUpperCase().padStart(8, '0')}`,
  );
  assert.equal(result.decoded_value, 42);
  const other = parseInt(byFile['test_same_name_a.c'].split('@')[1], 16);
  const untouched = await get(
    '/api/memory/read',
    `addr=0x${other.toString(16)}&size=4`,
  );
  assert.equal(untouched.hex_data, '00000000');

  // The struct "state" has another type in each file
  const states = (await get('/api/symbols/search', 'q=state')).symbols;
  const layouts = [];
  for (const s of states) {
    const v = await get(
      '/api/symbols/value',
      `name=${encodeURIComponent(s.name)}`,
    );
    assert.equal(v.success, true, v.error);
    layouts.push(v.struct_layout.map((m) => m.name).join(','));
  }
  assert.deepEqual(layouts.sort(), ['level,flags', 'ticks,mode']);
  const wrong = await get('/api/symbols/value', 'name=counter@0x12345678');
  assert.match(wrong.error, /is not the address of 'counter'/);
});

test('a unique symbol works by name; signature and raw listing', async () => {
  const sig = await get('/api/symbols/signature', 'func=a_tick');
  assert.equal(sig.success, true, sig.error);
  assert.equal(sig.signature, 'int a_tick(void)');
  const dis = await get('/api/symbols/disasm', 'func=main');
  assert.equal(dis.success, true, dis.error);
  assert.match(dis.disasm, /raw Thumb halfwords/);
  const fn = await get('/api/symbols/search', 'q=b_tick');
  assert.deepEqual(
    fn.symbols.map((s) => s.name),
    ['b_tick'],
  );
});

test('an unplugged port disconnects the server', async () => {
  let told = false;
  host.onUnexpectedClose = () => (told = true);
  port.unplug();
  await waitFor(() => told);
  await waitFor(async () => !(await get('/api/status')).connected);
  // and the port can be opened again
  const r = await post('/api/connect', { port: 'CH340 (1A86:7523)' });
  assert.equal(r.success, true, r.error);
  assert.equal((await post('/api/fpb/ping', {})).success, true);
  assert.equal((await post('/api/disconnect', {})).success, true);
  assert.equal((await get('/api/status')).connected, false);
});
