/**
 * Tests for the page side of the browser-only (WebSerial) build:
 * static/js/webserial/ without Python. The Python worker itself (the
 * WebServer running in Pyodide) is tested by tests/test_webserial_py.mjs.
 *
 * Run: node tests/test_webserial.js
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const pathMod = require('path');

const WSDIR = '../static/js/webserial/';
const U = require(WSDIR + 'ws-util.js');
const S = require(WSDIR + 'ws-serial.js');
const E = require(WSDIR + 'ws-elf.js');
require(WSDIR + 'ws-dwarf.js');
const EA = require(WSDIR + 'ws-elf-api.js');
const H = require(WSDIR + 'ws-host.js');

const hexOf = (bytes) =>
  [...bytes].map((b) => b.toString(16).padStart(2, '0')).join('');

/** Resolve once `cond()` is true; fail after `ms` (no fixed sleeps). */
async function waitFor(cond, ms = 3000) {
  const end = Date.now() + ms;
  while (!cond()) {
    if (Date.now() > end) throw new Error('waitFor: condition not met');
    await new Promise((r) => setTimeout(r, 2));
  }
}

/**
 * Install a fake `navigator.serial`; returns a function that undoes it.
 * Node 20 has no `globalThis.navigator` (added in Node 21), so create one
 * when it is missing and remove it again on restore.
 */
function fakeSerial(serial) {
  const hadNav = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  if (!globalThis.navigator) {
    Object.defineProperty(globalThis, 'navigator', {
      configurable: true,
      writable: true,
      value: {},
    });
  }
  const had = Object.getOwnPropertyDescriptor(globalThis.navigator, 'serial');
  Object.defineProperty(globalThis.navigator, 'serial', {
    configurable: true,
    value: serial,
  });
  return () => {
    if (had) Object.defineProperty(globalThis.navigator, 'serial', had);
    else delete globalThis.navigator.serial;
    if (hadNav) Object.defineProperty(globalThis, 'navigator', hadNav);
    else delete globalThis.navigator;
  };
}

/** A Host on a fake worker that records what the page sends. */
function fakeHost(ready = true) {
  const sent = [];
  const worker = { postMessage: (m) => sent.push(m), onmessage: null };
  const host = new H.Host(worker);
  const fromWorker = (m) => worker.onmessage({ data: m });
  if (ready) fromWorker({ t: 'ready' });
  return { host, sent, fromWorker };
}

/* ---------------- helpers ---------------- */

test('base64 helpers and error text', () => {
  const bytes = Uint8Array.from([0, 1, 2, 250, 255]);
  assert.deepEqual(U.b64Decode(U.b64Encode(bytes)), bytes);
  assert.throws(() => U.b64Decode('***'), /Invalid base64/);
  assert.equal(U.errText(new Error('x')), 'x');
  assert.equal(U.errText(null), 'Unknown error');
  assert.deepEqual(U.toBytes('ab'), Uint8Array.from([97, 98]));
});

/* ---------------- serial port ---------------- */

test('serial settings map to Web Serial options', () => {
  const o = S.toSerialOptions({
    baudrate: '921600',
    data_bits: 7,
    stop_bits: 2,
    parity: 'even',
    flow_control: 'rtscts',
  });
  assert.deepEqual(
    [o.baudRate, o.dataBits, o.stopBits, o.parity, o.flowControl],
    [921600, 7, 2, 'even', 'hardware'],
  );
  assert.throws(() => S.toSerialOptions({ data_bits: 5 }), /Data bits/);
  assert.throws(() => S.toSerialOptions({ stop_bits: 1.5 }), /Stop bits/);
  assert.throws(() => S.toSerialOptions({ parity: 'mark' }), /Parity/);
  assert.throws(
    () => S.toSerialOptions({ flow_control: 'xonxoff' }),
    /Flow control/,
  );
});

test('WebSerialLink passes bytes on, writes and reports a lost port', async () => {
  let readerCtrl;
  const written = [];
  const port = {
    readable: new ReadableStream({ start: (c) => (readerCtrl = c) }),
    writable: new WritableStream({ write: (chunk) => written.push(chunk) }),
    opened: null,
    async open(o) {
      this.opened = o;
    },
    async setSignals() {},
    async close() {},
  };
  const link = new S.WebSerialLink(port);
  const got = [];
  link.onData = (bytes) => got.push(...bytes);
  let lost = false;
  link.onClose = () => (lost = true);
  await link.open({ baudrate: 115200 });
  assert.equal(port.opened.baudRate, 115200);
  readerCtrl.enqueue(Uint8Array.from([0xff, 0x41]));
  await waitFor(() => got.length === 2);
  assert.deepEqual(got, [0xff, 0x41]); // raw bytes, not decoded text
  await link.write(new TextEncoder().encode('x'));
  assert.equal(written.length, 1);
  port.readable = null;
  readerCtrl.close();
  await waitFor(() => lost);
  assert.equal(link.isOpen, false);
  await assert.rejects(link.write(new Uint8Array(1)), /not connected/);
});

test('a hung write times out and gives the port up', async () => {
  const port = {
    readable: new ReadableStream({ start() {} }),
    writable: new WritableStream({ write: () => new Promise(() => {}) }),
    async open() {},
    async setSignals() {},
    async close() {},
  };
  const link = new S.WebSerialLink(port);
  link.writeTimeoutMs = 20;
  let lost = false;
  link.onClose = () => (lost = true);
  await link.open({ baudrate: 115200 });
  await assert.rejects(link.write(new Uint8Array(4)), /write timeout/);
  assert.equal(lost, true);
});

/* ---------------- page host ---------------- */

test('port list: allowed ports by name, numbered twins, forget', async () => {
  const usb = (v, p) => ({
    forgotten: false,
    getInfo: () => ({ usbVendorId: v, usbProductId: p }),
    async forget() {
      this.forgotten = true;
      granted = granted.filter((x) => x !== this);
    },
  });
  const a = usb(0x1a86, 0x7523);
  const b = usb(0x1a86, 0x7523);
  const c = usb(0x0483, 0x374b);
  let granted = [a, c];
  const restore = fakeSerial({ getPorts: async () => granted });
  try {
    const { host, sent } = fakeHost();
    let labels = (await host.refreshPorts()).map((p) => p.label);
    assert.deepEqual(labels, ['CH340 (1A86:7523)', 'ST-Link (0483:374B)']);
    granted = [a, c, b];
    labels = (await host.refreshPorts()).map((p) => p.label);
    assert.deepEqual(labels, [
      'CH340 (1A86:7523) #1',
      'ST-Link (0483:374B)',
      'CH340 (1A86:7523) #2',
    ]);
    // What the pyserial stand-in gets from comports()
    host._answer({ t: 'call', cid: 7, name: 'serial.ports', args: [] });
    await waitFor(() => sent.some((m) => m.t === 'ret' && m.cid === 7));
    const ret = sent.find((m) => m.cid === 7);
    assert.equal(ret.ok, true);
    assert.deepEqual(
      ret.value.map((p) => p.device),
      ['CH340 (1A86:7523) #1', 'ST-Link (0483:374B)', 'CH340 (1A86:7523) #2'],
    );
    assert.equal(await host.forgetPort('ST-Link (0483:374B)'), true);
    assert.equal(c.forgotten, true);
    assert.equal(await host.forgetPort('nope'), false);
    host._answer({ t: 'call', cid: 8, name: 'nope', args: [] });
    await waitFor(() => sent.some((m) => m.cid === 8));
    assert.match(sent.find((m) => m.cid === 8).error, /Unknown call/);
  } finally {
    restore();
  }
});

test('serial calls: open, bytes to the worker, write, lost, close', async () => {
  let ctrl;
  const written = [];
  const port = {
    getInfo: () => ({ usbVendorId: 0x1a86, usbProductId: 0x7523 }),
    async open() {
      this.readable = new ReadableStream({ start: (c) => (ctrl = c) });
      this.writable = new WritableStream({ write: (x) => written.push(x) });
    },
    async setSignals() {},
    async close() {},
  };
  const restore = fakeSerial({ getPorts: async () => [port] });
  try {
    const { host, sent } = fakeHost();
    let lostSeen = false;
    host.onUnexpectedClose = () => (lostSeen = true);
    const id = await host._call('serial.open', [
      { port: 'CH340 (1A86:7523)', baudrate: 115200 },
    ]);
    ctrl.enqueue(Uint8Array.from([1, 2, 3]));
    await waitFor(() => sent.some((m) => m.t === 'rx'));
    const rx = sent.find((m) => m.t === 'rx');
    assert.equal(rx.link, id);
    assert.deepEqual([...new Uint8Array(rx.data)], [1, 2, 3]);
    await host._call('serial.write', [id, Uint8Array.from([9])]);
    assert.deepEqual([...written[0]], [9]);
    await assert.rejects(host._call('serial.write', [99, []]), /not connected/);
    await assert.rejects(
      host._call('serial.open', [{ port: 'gone' }]),
      /No such port/,
    );
    // Unplugged: the worker hears "lost" and the server a disconnect
    port.readable = null;
    ctrl.close();
    await waitFor(() => sent.some((m) => m.t === 'lost' && m.link === id));
    await waitFor(() =>
      sent.some((m) => m.t === 'req' && m.path === '/api/disconnect'),
    );
    const req = sent.find((m) => m.path === '/api/disconnect');
    host._onMessage({ t: 'head', id: req.id, status: 200, headers: [] });
    host._onMessage({
      t: 'chunk',
      id: req.id,
      data: new TextEncoder().encode('{}'),
    });
    host._onMessage({ t: 'end', id: req.id });
    await waitFor(() => lostSeen);
    assert.equal(host.links.size, 0);
  } finally {
    restore();
  }
});

test('requests wait for the worker and stream the reply', async () => {
  const { host, sent, fromWorker } = fakeHost(false);
  const pending = host.request('GET', '/api/status', 'a=1');
  assert.equal(sent.length, 0); // held until Python is up
  fromWorker({ t: 'ready' });
  assert.equal(sent[0].t, 'req');
  assert.deepEqual([sent[0].path, sent[0].query], ['/api/status', 'a=1']);
  const id = sent[0].id;
  fromWorker({
    t: 'head',
    id,
    status: 200,
    headers: [['Content-Type', 'text/plain']],
  });
  const res = await pending;
  assert.equal(res.headers.get('content-type'), 'text/plain');
  fromWorker({ t: 'chunk', id, data: new TextEncoder().encode('he') });
  fromWorker({ t: 'chunk', id, data: new TextEncoder().encode('llo') });
  fromWorker({ t: 'end', id });
  assert.equal(await res.text(), 'hello');

  // A failure before the head rejects; an abort tells the worker
  const failing = host.request('GET', '/api/x');
  fromWorker({ t: 'fail', id: sent[1].id, error: 'boom' });
  await assert.rejects(failing, /boom/);
  const ctrl = new AbortController();
  const aborted = host.request('GET', '/api/y', '', [], null, ctrl.signal);
  ctrl.abort();
  await assert.rejects(aborted, /aborted/);
  assert.ok(sent.some((m) => m.t === 'abort' && m.id === sent[2].id));

  // A worker that fails to start rejects whenReady()
  const other = fakeHost(false);
  other.fromWorker({ t: 'boot-error', error: 'no JSPI' });
  await assert.rejects(other.host.whenReady(), /no JSPI/);
});

test('files go to the worker file system', async () => {
  const { host, sent, fromWorker } = fakeHost();
  const done = host.putFile('/elf/a.elf', Uint8Array.from([1, 2]));
  const put = sent.find((m) => m.t === 'put');
  assert.equal(put.path, '/elf/a.elf');
  assert.deepEqual([...new Uint8Array(put.data)], [1, 2]);
  fromWorker({ t: 'done', cid: put.cid });
  await done;
  const bad = host.putFile('/x', Uint8Array.from([1]));
  fromWorker({ t: 'done', cid: sent[sent.length - 1].cid, error: 'EIO' });
  await assert.rejects(bad, /EIO/);
});

test('EventSource stand-in parses events and closes', async () => {
  const { host, sent, fromWorker } = fakeHost();
  const es = new H.HostEventSource(host, '/api/logs/stream', '');
  const got = [];
  let opened = false;
  let closedEvent = false;
  es.onopen = () => (opened = true);
  es.onmessage = (e) => got.push(JSON.parse(e.data));
  es.addEventListener('close', () => (closedEvent = true));
  await waitFor(() => sent.length === 1);
  const id = sent[0].id;
  fromWorker({ t: 'head', id, status: 200, headers: [] });
  await waitFor(() => opened);
  const enc = (s) => new TextEncoder().encode(s);
  fromWorker({ t: 'chunk', id, data: enc('data: {"a":') });
  fromWorker({
    t: 'chunk',
    id,
    data: enc('1}\n\ndata: {"b":2}\n\nevent: close\ndata: {}\n\n'),
  });
  await waitFor(() => closedEvent);
  assert.deepEqual(got, [{ a: 1 }, { b: 2 }]);
  let errored = false;
  es.onerror = () => (errored = true);
  fromWorker({ t: 'end', id });
  await waitFor(() => errored); // the stream ended, as EventSource reports it
  assert.equal(es.readyState, H.HostEventSource.CLOSED);
  const es2 = new H.HostEventSource(host, '/api/logs/stream', '');
  es2.close();
  assert.equal(es2.readyState, H.HostEventSource.CLOSED);
});

test('apiPath and request encoding', async () => {
  assert.deepEqual(H.apiPath('/api/symbols/search?q=ab'), {
    path: '/api/symbols/search',
    query: 'q=ab',
  });
  assert.equal(H.apiPath('/static/x.js'), null);
  const json = await H.encodeRequest({
    method: 'post',
    headers: { 'Content-Type': 'application/json' },
    body: '{"a":1}',
  });
  assert.equal(json.method, 'POST');
  assert.equal(json.text, '{"a":1}');
  assert.equal(new TextDecoder().decode(json.body), '{"a":1}');
  const form = new FormData();
  form.append('remote_path', '/a.bin');
  form.append('file', new Blob([Uint8Array.from([1, 2, 3])]), 'a.bin');
  const mp = await H.encodeRequest({ method: 'POST', body: form });
  const type = mp.headers.find(([k]) => k === 'content-type')[1];
  assert.match(type, /^multipart\/form-data; boundary=/);
  assert.match(new TextDecoder().decode(mp.body), /name="remote_path"/);
  const get = await H.encodeRequest({ headers: [['X-A', '1']] });
  assert.deepEqual(
    [get.method, get.body, get.headers],
    ['GET', null, [['X-A', '1']]],
  );
});

test('ELF watcher routes follow the picked file', async () => {
  const { host } = fakeHost();
  let modified = 1000;
  const handle = {
    getFile: async () => ({
      lastModified: modified,
      name: 'fw.elf',
      arrayBuffer: async () => fs.readFileSync(FIXTURE_ELF).buffer,
    }),
    queryPermission: async () => 'granted',
  };
  const status = async () =>
    await (await host.local('GET', '/api/watch/elf_status', '')).json();
  assert.deepEqual(await status(), { success: true, changed: false });
  host.elf = { name: 'fw.elf' };
  host.elfPath = '/elf/fw.elf';
  host.elfSource = { handle, lastModified: 1000, ignored: null };
  assert.equal((await status()).changed, false);
  modified = 2000;
  assert.deepEqual(await status(), {
    success: true,
    changed: true,
    elf_path: '/elf/fw.elf',
  });
  await host.local('POST', '/api/watch/elf_acknowledge', '');
  assert.equal((await status()).changed, false);
  assert.equal(await host.local('GET', '/api/status', ''), null);
});

/* ---------------- ELF facade (for the Python worker) ---------------- */

const FIXTURE_ELF = pathMod.join(__dirname, 'fixtures', 'test_symbols.elf');
const SAME_NAME_ELF = pathMod.join(__dirname, 'fixtures', 'test_same_name.elf');

function elfApi() {
  return new EA.ElfApi((p) => ({
    bytes: new Uint8Array(fs.readFileSync(p)),
    mtime: fs.statSync(p).mtimeMs,
  }));
}

test('ELF facade: statics of the same name stay apart', () => {
  const api = elfApi();
  const p = SAME_NAME_ELF;
  const counters = api.symbols(p).filter((r) => r[0] === 'counter');
  assert.equal(counters.length, 2);
  const [a, b] = counters.map((r) => r[1]);
  assert.notEqual(a, b);
  assert.deepEqual(
    [api.unitOf(p, 'counter', a), api.unitOf(p, 'counter', b)].sort(),
    ['test_same_name_a.c', 'test_same_name_b.c'],
  );
  assert.equal(api.lookup(p, 'counter', a).addr, a);
  assert.equal(api.lookup(p, 'counter', 0x1234), null);
  // "state" has a different type in each file
  const states = api.symbols(p).filter((r) => r[0] === 'state');
  const types = states.map((r) => api.variable(p, 'state', r[1]).c_type).sort();
  assert.deepEqual(types, [
    'volatile struct a_state',
    'volatile struct b_state',
  ]);
  const sb = states.find(
    (r) => api.variable(p, 'state', r[1]).c_type === 'volatile struct b_state',
  );
  const v = api.values(p, 'state', sb[1], api.bytes(p, sb[1], sb[2]));
  assert.deepEqual(v.gdb_values, { level: 7, flags: [8, 9] });
  assert.equal(api.variable(p, 'state', sb[1]).size, 6);
});

test('ELF facade: types by name, signature, raw listing, build time', () => {
  const api = elfApi();
  const p = SAME_NAME_ELF;
  const t = api.type(p, 'struct a_state');
  assert.equal(t.size, 8);
  assert.deepEqual(
    t.layout.map((m) => m.name),
    ['ticks', 'mode'],
  );
  assert.equal(api.type(p, 'const volatile struct b_state').size, 6);
  assert.equal(api.type(p, 'struct nope'), null);
  assert.equal(api.type(p, 'int').size, 4);
  assert.equal(api.signature(p, 'a_tick'), 'int a_tick(void)');
  assert.match(api.disasm(p, 'main'), /^; main @ 0x[0-9a-f]{8}, 40 bytes/);
  assert.equal(api.disasm(p, 'counter'), null); // not a function
  assert.equal(api.buildTime(p), null);
  assert.deepEqual(api.warnings(p), []);
  // Parsed once per file version
  assert.equal(api._open(p), api._open(p));
});

/* ---------------- worker runtime pieces (no Pyodide) ---------------- */

test('worker receive buffer and waiter', async () => {
  const R = await import(WSDIR + 'py-runtime.mjs');
  const rx = new R.RxBuffer();
  assert.equal(await rx.wait(5), false);
  const later = rx.wait(-1);
  rx.push(Uint8Array.from([1, 2, 3]));
  rx.push(Uint8Array.from([4]));
  assert.equal(await later, true);
  assert.equal(rx.size, 4);
  assert.deepEqual([...rx.take(2)], [1, 2]);
  assert.deepEqual([...rx.take(9)], [3, 4]);
  assert.equal(rx.take(1).length, 0);
  rx.push(Uint8Array.from([5]));
  rx.clear();
  assert.equal(rx.size, 0);
  const closing = rx.wait(-1);
  rx.close();
  assert.equal(await closing, true);

  const w = R.waiter(-1);
  assert.equal(w.wake(), true);
  assert.equal(w.wake(), false);
  assert.equal(await w.promise, true);
  const t = R.waiter(1);
  assert.equal(await t.promise, false);
  assert.equal(t.wake(), false); // too late: the lock goes to the next waiter
});

/* ---------------- ELF ---------------- */

const FIXTURE = pathMod.join(__dirname, 'fixtures', 'test_symbols.elf');

function fixtureElf() {
  return new E.ElfFile(fs.readFileSync(FIXTURE), 'test_symbols.elf');
}

test('ELF symbol kinds follow nm (test_elf_symbols.py expectations)', () => {
  const elf = fixtureElf();
  const kind = (n) => elf.lookup(n).sym_type;
  for (const n of ['global_func', 'add_values', 'static_helper', '_start'])
    assert.equal(kind(n), 'function');
  for (const n of [
    'g_counter',
    'g_point',
    'g_bss_var',
    'g_bss_array',
    's_static_var',
  ])
    assert.equal(kind(n), 'variable');
  for (const n of [
    'g_const_value',
    'g_const_string',
    'g_pin_map',
    's_static_const',
  ])
    assert.equal(kind(n), 'const');
  const dot = [...elf.symbols.keys()].find((n) => n.startsWith('call_count.'));
  assert.equal(kind(dot), 'variable');
  // Thumb bit cleared, like nm
  const f = elf.lookup('global_func');
  assert.equal(f.addr % 2, 0);
  assert.equal(f.section, '.text');
  assert.equal(elf.nameAt(f.addr | 1), 'global_func');
  assert.ok(![...elf.symbols.keys()].some((n) => n.startsWith('$')));
});

test('ELF bytes, search and build time', () => {
  const elf = fixtureElf();
  const c = elf.lookup('g_counter');
  assert.equal(hexOf(elf.readBytes(c.addr, c.size)), '2a000000');
  const k = elf.lookup('g_const_value');
  assert.equal(hexOf(elf.readBytes(k.addr, 4)), 'a5a5a5a5');
  const b = elf.lookup('g_bss_var');
  assert.equal(b.section, '.bss');
  assert.equal(elf.readBytes(b.addr, b.size), null);

  const byName = elf.search('g_const');
  assert.ok(byName.length >= 4);
  assert.deepEqual(
    byName.map((s) => s.name),
    byName
      .map((s) => s.name)
      .slice()
      .sort(),
  );
  const byAddr = elf.search(c.addr.toString(16));
  assert.ok(byAddr.some((s) => s.name === 'g_counter'));
  assert.equal(byAddr[0].addr.length, 10);
  assert.deepEqual(elf.search('g'), []);
  assert.equal(elf.search('g_', 3).length, 3);

  assert.equal(
    E.findBuildTime(['FPBInject v1.6.14', 'Dec 17 2026', '10:11:12']),
    'Dec 17 2026 10:11:12',
  );
  assert.equal(
    E.findBuildTime(['x', 'Jan  5 2026', '01:02:03']),
    'Jan  5 2026 01:02:03',
  );
  assert.equal(E.findBuildTime(['nothing here']), null);
  assert.deepEqual(
    E.extractStrings(Uint8Array.from([0x41, 0x42, 0x43, 0x44, 0, 0x41, 0x42])),
    ['ABCD'],
  );
  assert.equal(elf.buildTime, null);
});

test('ELF reader refuses other files', () => {
  assert.throws(() => new E.ElfFile(new Uint8Array(100)), /Not an ELF/);
  const b = new Uint8Array(fs.readFileSync(FIXTURE));
  b[4] = 2;
  assert.throws(() => new E.ElfFile(b), /32-bit/);
  b[4] = 1;
  b[5] = 2;
  assert.throws(() => new E.ElfFile(b), /little-endian/);
});
/* ---------------- DWARF ---------------- */

const DW = require(WSDIR + 'ws-dwarf.js');

function fixtureDwarf(file = 'test_symbols.elf') {
  const elf = new E.ElfFile(
    fs.readFileSync(pathMod.join(__dirname, 'fixtures', file)),
    file,
  );
  return { elf, dw: new DW.Dwarf(elf) };
}

function valuesOf(elf, dw, name) {
  const s = elf.lookup(name);
  const info = dw.variableInfo(name, s.addr);
  return { info, ...dw.values(info, elf.readBytes(s.addr, s.size)) };
}

test('DWARF: C types as GDB names them (test_symbols.c)', () => {
  const { elf, dw } = fixtureDwarf();
  const ctype = (n) => dw.variableInfo(n, elf.lookup(n).addr).c_type;
  assert.equal(ctype('g_counter'), 'volatile uint32_t');
  assert.equal(ctype('g_point'), 'struct Point');
  assert.equal(ctype('g_union'), 'union MixedUnion');
  assert.equal(ctype('g_const_string'), 'const char [23]');
  assert.equal(ctype('g_const_table'), 'const uint8_t [16]');
  assert.equal(ctype('g_pin_map'), 'const PinMap_t [4]');
  assert.equal(
    dw.signature('add_values'),
    'int32_t add_values(int32_t, int32_t)',
  );
  assert.equal(dw.signature('global_func'), 'void global_func(void)');
  assert.equal(
    dw.signature('sum_array'),
    'uint32_t sum_array(const uint32_t *, uint32_t)',
  );
  assert.equal(
    dw.signature('make_point'),
    'struct Point make_point(int32_t, int32_t)',
  );
  assert.equal(dw.variableInfo('no_such_var'), null);
});

test('DWARF: struct layouts and decoded initial values', () => {
  const { elf, dw } = fixtureDwarf();
  let v = valuesOf(elf, dw, 'g_padded');
  assert.deepEqual(
    v.info.layout.map((m) => [m.name, m.offset, m.size, m.type_name]),
    [
      ['a', 0, 1, 'uint8_t'],
      ['b', 4, 4, 'uint32_t'],
      ['c', 8, 2, 'uint16_t'],
      ['d', 10, 1, 'uint8_t'],
    ],
  );
  assert.deepEqual(v.gdb_values, { a: 1, b: 0xdeadbeef, c: 0x1234, d: 0xff });
  v = valuesOf(elf, dw, 'g_rect');
  assert.deepEqual(v.gdb_values, {
    origin: { x: 0, y: 0 },
    size: { x: 100, y: 200 },
  });
  v = valuesOf(elf, dw, 'g_nested');
  assert.equal(v.gdb_values.id, 999);
  assert.equal(v.gdb_values.inner.b, 0xcafe);
  v = valuesOf(elf, dw, 'g_union');
  assert.equal(v.gdb_values.as_u32, 0x12345678);
  assert.deepEqual(v.gdb_values.as_bytes, [0x78, 0x56, 0x34, 0x12]);
  v = valuesOf(elf, dw, 'g_driver');
  assert.equal(v.gdb_values.init._kind, 'func_ptr');
  assert.equal(v.gdb_values.init._sig, 'void (*)(void *, int)');
  assert.equal(v.gdb_values.ctx._kind, 'ptr');
  v = valuesOf(elf, dw, 'g_signed_var');
  assert.equal(v.decoded_value, -100);
  assert.equal(v.info.layout, null);
  v = valuesOf(elf, dw, 'g_const_string');
  assert.equal(v.decoded_value, '"FPBInject Test Fixture"');
  v = valuesOf(elf, dw, 'g_const_table');
  assert.equal(v.info.layout.length, 16);
  assert.equal(v.gdb_values['[15]'], 15);
  v = valuesOf(elf, dw, 'g_pin_map');
  assert.equal(v.info.layout[1].offset, 12);
  assert.equal(v.gdb_values['[3]'].channel, 1);
});

test('DWARF: C++ classes, templates and methods', () => {
  const { elf, dw } = fixtureDwarf('test_symbols_cpp.elf');
  const ctype = (n) => dw.variableInfo(n, elf.lookup(n).addr).c_type;
  assert.equal(ctype('g_sensor'), 'SensorDevice');
  assert.equal(ctype('g_ring_u8'), 'RingBuffer<unsigned char, 16>');
  assert.equal(
    dw.signature('_ZN3HAL9GPIO_ReadEm'),
    'uint32_t _ZN3HAL9GPIO_ReadEm(uint32_t)',
  );
  assert.ok(
    dw.variableInfo('g_cpp_point', elf.lookup('g_cpp_point').addr).layout
      .length > 0,
  );
});

test('DWARF: bitfields, enums and floats from hand-made types', () => {
  // decode() only needs DIE-like objects, so small types are built by hand
  const { dw } = fixtureDwarf();
  const unit = { addrSize: 4, cpp: false };
  const base = (name, size, enc) => ({
    tag: DW.TAG.base,
    attrs: new Map([
      [DW.AT.name, name],
      [DW.AT.byte_size, size],
      [DW.AT.encoding, enc],
    ]),
    unit,
  });
  const u8 = base('uint8_t', 1, 8);
  const i16 = base('short', 2, 5);
  const bytes = Uint8Array.from([0b10110101, 0xfe, 0xff]);
  assert.equal(dw.decode(u8, bytes, 0, 0, { size: 3, offset: 2 }), 0b101);
  assert.equal(dw.decode(i16, bytes, 1), -2);
  const f32 = base('float', 4, 4);
  assert.equal(
    dw.decode(f32, new Uint8Array(new Float32Array([1.5]).buffer)),
    1.5,
  );
  const bool = base('_Bool', 1, 2);
  assert.equal(dw.decode(bool, Uint8Array.from([1])), 'true');
  assert.equal(dw.decode(null, bytes), null);
});

/* ---------------- LVGL preview (icu wasm) ---------------- */

const ICU = require(WSDIR + 'ws-icu.js');
const ICU_DIR = pathMod.join(__dirname, '..', 'static', 'js', 'lib', 'icu');

/** Load the vendored module the way the page does, without a DOM. */
function nodeIcuLoader() {
  return async () => {
    (0, eval)(
      fs.readFileSync(pathMod.join(ICU_DIR, 'fpb_icu_wasm.js'), 'utf8') +
        ';globalThis.__icuTest = wasm_bindgen;',
    );
    const wb = globalThis.__icuTest;
    wb.initSync({
      module: fs.readFileSync(pathMod.join(ICU_DIR, 'fpb_icu_wasm_bg.wasm')),
    });
    return wb;
  };
}

/** RGBA pixels of a non-interlaced 8-bit RGBA PNG. */
function pngPixels(png) {
  const zlib = require('zlib');
  const buf = Buffer.from(png);
  assert.equal(buf.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  let pos = 8;
  let w = 0;
  let h = 0;
  const idat = [];
  while (pos < buf.length) {
    const len = buf.readUInt32BE(pos);
    const type = buf.subarray(pos + 4, pos + 8).toString('ascii');
    const data = buf.subarray(pos + 8, pos + 8 + len);
    if (type === 'IHDR') {
      w = data.readUInt32BE(0);
      h = data.readUInt32BE(4);
      assert.equal(data[8], 8); // bit depth
      assert.equal(data[9], 6); // RGBA
    } else if (type === 'IDAT') idat.push(data);
    pos += 12 + len;
  }
  const raw = zlib.inflateSync(Buffer.concat(idat));
  const px = [];
  const stride = w * 4;
  let prev = Buffer.alloc(stride);
  for (let y = 0; y < h; y++) {
    const f = raw[y * (stride + 1)];
    const line = Buffer.from(
      raw.subarray(y * (stride + 1) + 1, (y + 1) * (stride + 1)),
    );
    for (let i = 0; i < stride; i++) {
      const a = i >= 4 ? line[i - 4] : 0;
      const b = prev[i];
      const c = i >= 4 ? prev[i - 4] : 0;
      if (f === 1) line[i] = (line[i] + a) & 0xff;
      else if (f === 2) line[i] = (line[i] + b) & 0xff;
      else if (f === 3) line[i] = (line[i] + ((a + b) >> 1)) & 0xff;
      else if (f === 4) {
        const p = a + b - c;
        const pa = Math.abs(p - a);
        const pb = Math.abs(p - b);
        const pc = Math.abs(p - c);
        line[i] =
          (line[i] + (pa <= pb && pa <= pc ? a : pb <= pc ? b : c)) & 0xff;
      }
    }
    for (let x = 0; x < w; x++) px.push([...line.subarray(x * 4, x * 4 + 4)]);
    prev = line;
  }
  return { w, h, px };
}

test('LVGL v9 image converts to PNG with icu_lib (wasm)', async () => {
  const conv = new ICU.LvglConverter(nodeIcuLoader());
  // 2x2 RGB565: red, green / blue, white
  const lvgl = Uint8Array.from([
    0x19, 0x12, 0, 0, 2, 0, 2, 0, 4, 0, 0, 0, 0x00, 0xf8, 0xe0, 0x07, 0x1f,
    0x00, 0xff, 0xff,
  ]);
  const r = await conv.convert(U.b64Encode(lvgl));
  assert.equal(r.success, true, r.error);
  const { w, h, px } = pngPixels(U.b64Decode(r.data));
  assert.deepEqual([w, h], [2, 2]);
  // icu_lib widens RGB565 by shifting (5 bits -> v << 3, 6 bits -> v << 2)
  assert.deepEqual(px, [
    [248, 0, 0, 255],
    [0, 252, 0, 255],
    [0, 0, 248, 255],
    [248, 252, 248, 255],
  ]);
  assert.equal(r.size, U.b64Decode(r.data).length);

  assert.match(
    (await conv.convert(U.b64Encode([1, 2, 3]))).error,
    /shorter than its header/,
  );
  assert.match(
    (await conv.convert(U.b64Encode(new Uint8Array(16)))).error,
    /bad magic/,
  );
  assert.equal((await conv.convert('')).error, 'No data provided');
  assert.match((await conv.convert('@@')).error, /Invalid base64/);
  // Truncated pixel data is refused, and the module still works after it
  const cut = lvgl.slice(0, 14);
  cut[4] = 200;
  assert.equal((await conv.convert(U.b64Encode(cut))).success, false);
  assert.equal((await conv.convert(U.b64Encode(lvgl))).success, true);
});

/* ---------------- log file ---------------- */

const LF = require(WSDIR + 'ws-logfile.js');

function fakeHandle(initial = '') {
  const h = {
    name: 'picked.log',
    content: initial,
    async getFile() {
      return { size: h.content.length };
    },
    async createWritable({ keepExistingData }) {
      let buf = keepExistingData ? h.content : '';
      let pos = 0;
      return {
        async seek(p) {
          pos = p;
        },
        async write(text) {
          buf = buf.slice(0, pos) + text;
          pos = buf.length;
        },
        async close() {
          h.content = buf;
        },
      };
    },
  };
  return h;
}

test('log recorder writes clean lines to the picked file', async () => {
  const handle = fakeHandle('old\n');
  const rec = new LF.LogRecorder({ pickFile: async () => handle });
  assert.deepEqual(await rec.start('~/x/fpb.log', true, false), [true, '']);
  assert.equal(rec.path, 'picked.log');
  assert.deepEqual(await rec.start('a', true, true), [
    false,
    'Already recording',
  ]);
  rec.feed('\x1b[32mhel');
  rec.feed('lo\x1b[0m\r\n\n   \nnsh> ls\npartial');
  assert.deepEqual(await rec.stop(), [true, '']);
  assert.equal(handle.content, 'old\nhello\nnsh> ls\n');
  assert.deepEqual(await rec.stop(), [false, 'Not recording']);

  const fresh = fakeHandle('old\n');
  const rec2 = new LF.LogRecorder({ pickFile: async () => fresh });
  await rec2.start('a.log', false, true);
  rec2.feed('boot\n');
  await rec2.stop();
  assert.match(
    fresh.content,
    /^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}\] boot\n$/,
  );
});

test('log recorder without the file API downloads on stop', async () => {
  const got = [];
  const rec = new LF.LogRecorder({
    pickFile: null,
    download: (n, t) => got.push([n, t]),
  });
  await rec.start('C:\\logs\\dev.log', true, false);
  rec.feed('a\nb\n');
  await rec.stop();
  assert.deepEqual(got, [['dev.log', 'a\nb\n']]);
  const cancelled = new LF.LogRecorder({
    pickFile: async () => {
      throw new DOMException('x', 'AbortError');
    },
  });
  assert.deepEqual(await cancelled.start('a', true, true), [
    false,
    'No file chosen',
  ]);
  assert.equal(LF.baseName(''), 'fpb_console.log');
});

test('DWARF: block forms, 64-bit values, compressed sections, a bad unit', () => {
  const { elf, dw } = fixtureDwarf();
  const unit = { addrSize: 4, offsetSize: 4, version: 4, start: 0 };
  const read = (form, bytes) => {
    const r = new DW.Reader(Uint8Array.from(bytes));
    const v = dw._form(r, form, unit, 0);
    return [Array.from(v), r.pos];
  };
  assert.deepEqual(read(0x0a, [2, 0xaa, 0xbb, 0xcc]), [[0xaa, 0xbb], 3]); // block1
  assert.deepEqual(read(0x03, [2, 0, 0xaa, 0xbb, 0xcc]), [[0xaa, 0xbb], 4]); // block2
  assert.deepEqual(read(0x04, [1, 0, 0, 0, 0xaa, 0xbb]), [[0xaa], 5]); // block4
  assert.deepEqual(read(0x18, [1, 0xaa, 0xbb]), [[0xaa], 2]); // exprloc
  assert.equal(
    dw._int(
      Uint8Array.from([0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff]),
      0,
      8,
      false,
    ),
    '18446744073709551615',
  );
  assert.equal(
    dw._int(
      Uint8Array.from([0xfe, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff]),
      0,
      8,
      true,
    ),
    -2,
  );

  const zipped = new DW.Dwarf({
    bytes: new Uint8Array(16),
    sections: [
      { name: '.debug_info', flags: 0x800, type: 1, offset: 0, size: 16 },
    ],
  });
  assert.equal(zipped.compressed, true);
  assert.equal(zipped.available, false);

  // A unit that cannot be parsed is skipped; the others stay indexed
  const fresh = new DW.Dwarf(elf);
  const units = fresh.units();
  // Same first DIE, but an abbreviation table that does not know its code
  fresh._units = [{ ...units[0], abbrevOffset: 0x7fffffff }, ...units];
  fresh._abbrevs.set(0x7fffffff, new Map());
  fresh._dies.clear();
  const names = fresh._index();
  assert.ok(fresh.indexError);
  assert.ok(names.has('g_counter'));
});

test('ELF: a long printable run does not break the build-time scan', () => {
  const run = new Uint8Array(300000).fill(0x41);
  const strings = E.extractStrings(run);
  assert.equal(strings.length, 1);
  assert.equal(strings[0].length, 4096);
  const elf = fixtureElf();
  elf.bytes = run; // buildTime reads this.bytes
  assert.equal(elf.buildTime, null);
});

test('log file reaches the picked file before recording stops', async () => {
  const handle = fakeHandle('');
  const rec = new LF.LogRecorder({ pickFile: async () => handle });
  await rec.start('x.log', true, false);
  rec.feed('one\ntwo\n');
  await rec.commit();
  assert.equal(handle.content, 'one\ntwo\n'); // on disk while still recording
  rec.feed('three\n');
  await rec.stop();
  assert.equal(handle.content, 'one\ntwo\nthree\n');

  const rec2 = new LF.LogRecorder({ pickFile: null, download: () => {} });
  await rec2.start('m.log', true, false);
  rec2._chunks.push('x'.repeat(33 * 1024 * 1024));
  rec2._memBytes = 33 * 1024 * 1024;
  rec2.feed('newest\n');
  assert.equal(rec2._chunks.length, 1);
  assert.equal(rec2._droppedOld, true);
  await rec2.stop();
});

test('LVGL preview is answered in the page', async () => {
  const { host } = fakeHost();
  host.lvgl = new ICU.LvglConverter(nodeIcuLoader());
  const img = U.b64Encode(
    Uint8Array.from([0x19, 0x12, 0, 0, 1, 0, 1, 0, 2, 0, 0, 0, 0x1f, 0x00]),
  );
  const res = await host.local(
    'POST',
    '/api/convert/lvgl-to-png',
    JSON.stringify({ data: img }),
  );
  const r = await res.json();
  assert.equal(r.success, true, r.error);
  let calls = 0;
  host.lvgl = new ICU.LvglConverter(async () => {
    calls++;
    throw new Error('offline');
  });
  const r2 = await (
    await host.local(
      'POST',
      '/api/convert/lvgl-to-png',
      JSON.stringify({ data: img }),
    )
  ).json();
  assert.match(r2.error, /icu module not available: offline/);
  await host.lvgl.convert(img);
  assert.equal(calls, 2); // a failed load is tried again
  assert.equal(ICU.icuBase(), 'static/js/lib/icu/');
  host.lvgl = null;
  const r3 = await (
    await host.local('POST', '/api/convert/lvgl-to-png', '{}')
  ).json();
  assert.equal(r3.success, false);
});
