/*========================================
  FPBInject WebSerial - Page side of the Python worker

  The browser build runs the WebServer's own Python code in a worker
  (py-runtime.mjs). This module is its page side:

    - fetch('/api/...') and EventSource('/api/...') become requests to the
      worker; replies stream back, so SSE progress arrives live;
    - the serial port: the worker's pyserial stand-in asks the page to list,
      open, write and close Web Serial ports, and gets the received bytes;
    - the log file: the page picks it (File System Access API) and writes
      the lines the worker sends;
    - the ELF: the user's file is copied into the worker's file system;
      its handle is polled here to notice a rebuild (/api/watch/elf_*);
    - LVGL preview runs here with the icu wasm module (ws-icu.js).

  Everything else is answered by the Flask routes in the worker.
  ========================================*/

(function (root) {
  'use strict';

  const WS = root.FPBWS;
  const { WebSerialLink, describePort } = WS.serial;
  const ELF_DIR = '/elf/';

  function jsonResponse(data, status = 200) {
    return new Response(JSON.stringify(data), {
      status,
      headers: { 'Content-Type': 'application/json' },
    });
  }

  const errText = (e) => (e && e.message) || String(e);

  class Host {
    /** @param {object} worker - Worker or MessagePort-like */
    constructor(worker) {
      this.worker = worker;
      this.ready = false;
      this.bootError = null;
      this._readyWaiters = [];
      this._queue = []; // messages held until the worker is ready
      this._requests = new Map(); // id -> {resolve, reject, ctrl, done}
      this._puts = new Map();
      this._nextId = 1;
      this.ports = []; // [{label, port}]
      this.links = new Map(); // link id -> WebSerialLink
      this._nextLink = 1;
      this.elf = null; // ElfFile of the loaded ELF (for the panel)
      this.elfPath = '';
      this.elfSource = null; // {handle, lastModified, ignored}
      this.onUnexpectedClose = null;
      this.onLog = null;
      this.recorder =
        WS.logfile && root.document
          ? new WS.logfile.LogRecorder(WS.logfile.browserEnv(root))
          : null;
      this.lvgl = WS.icu && root.document ? new WS.icu.LvglConverter() : null;
      worker.onmessage = (ev) => this._onMessage(ev.data || {});
    }

    /** Resolves when Python is up; rejects when it could not start. */
    whenReady() {
      if (this.ready) return Promise.resolve();
      if (this.bootError) return Promise.reject(new Error(this.bootError));
      return new Promise((resolve, reject) =>
        this._readyWaiters.push({ resolve, reject }),
      );
    }

    _send(msg, transfer) {
      if (!this.ready && msg.t !== 'ret') {
        this._queue.push([msg, transfer]);
        return;
      }
      this.worker.postMessage(msg, transfer || []);
    }

    _onMessage(m) {
      switch (m.t) {
        case 'ready': {
          this.ready = true;
          const q = this._queue;
          this._queue = [];
          q.forEach(([msg, tr]) => this.worker.postMessage(msg, tr || []));
          this._readyWaiters.forEach((w) => w.resolve());
          this._readyWaiters = [];
          return;
        }
        case 'boot-error':
          this.bootError = m.error;
          this._readyWaiters.forEach((w) => w.reject(new Error(m.error)));
          this._readyWaiters = [];
          return;
        case 'log':
          if (this.onLog) this.onLog(m.text);
          return;
        case 'head': {
          const r = this._requests.get(m.id);
          if (r) r.resolve(r.makeResponse(m.status, m.headers));
          return;
        }
        case 'chunk': {
          const r = this._requests.get(m.id);
          if (r && r.ctrl && !r.done) r.ctrl.enqueue(new Uint8Array(m.data));
          return;
        }
        case 'end':
        case 'fail': {
          const r = this._requests.get(m.id);
          if (!r) return;
          this._requests.delete(m.id);
          if (m.t === 'fail') {
            r.reject(new Error(m.error));
            if (r.ctrl && !r.done) r.ctrl.error(new Error(m.error));
          } else if (r.ctrl && !r.done) {
            r.ctrl.close();
          }
          r.done = true;
          return;
        }
        case 'call':
          this._answer(m);
          return;
        case 'post':
          this._post(m.name, m.args || []);
          return;
        case 'done': {
          const p = this._puts.get(m.cid);
          if (!p) return;
          this._puts.delete(m.cid);
          if (m.error) p.reject(new Error(m.error));
          else p.resolve();
          return;
        }
        default:
      }
    }

    /* ---------- requests ---------- */

    /**
     * Send a request to the Flask app in the worker. Resolves with a
     * Response once the status line is there; the body streams.
     */
    request(method, path, query = '', headers = [], body = null, signal) {
      const id = this._nextId++;
      return new Promise((resolve, reject) => {
        const entry = { resolve, reject, ctrl: null, done: false };
        entry.makeResponse = (status, hdrs) => {
          const stream = new ReadableStream({
            start: (c) => (entry.ctrl = c),
            cancel: () => {
              entry.done = true;
              this._send({ t: 'abort', id });
            },
          });
          return new Response(stream, {
            status,
            headers: (hdrs || []).map(([k, v]) => [k, v]),
          });
        };
        this._requests.set(id, entry);
        if (signal) {
          if (signal.aborted) {
            reject(
              new DOMException('The operation was aborted.', 'AbortError'),
            );
            return;
          }
          signal.addEventListener('abort', () => {
            this._send({ t: 'abort', id });
            if (!entry.done && entry.ctrl) {
              entry.done = true;
              entry.ctrl.error(
                new DOMException('The operation was aborted.', 'AbortError'),
              );
            }
            reject(
              new DOMException('The operation was aborted.', 'AbortError'),
            );
          });
        }
        const msg = { t: 'req', id, method, path, query, headers, body };
        this._send(msg, body ? [body] : []);
      });
    }

    /** POST a JSON body and return the parsed reply. */
    async postJson(path, data) {
      const body = new TextEncoder().encode(JSON.stringify(data)).buffer;
      const res = await this.request(
        'POST',
        path,
        '',
        [['Content-Type', 'application/json']],
        body,
      );
      return res.json();
    }

    /** Write `bytes` to `path` in the worker's file system. */
    putFile(path, bytes) {
      const cid = this._nextId++;
      return new Promise((resolve, reject) => {
        this._puts.set(cid, { resolve, reject });
        const data = bytes.slice().buffer;
        this._send({ t: 'put', cid, path, data }, [data]);
      });
    }

    /* ---------- calls from Python ---------- */

    async _answer(m) {
      let value;
      try {
        value = await this._call(m.name, m.args || []);
      } catch (e) {
        this.worker.postMessage({
          t: 'ret',
          cid: m.cid,
          ok: false,
          error: errText(e),
        });
        return;
      }
      this.worker.postMessage({ t: 'ret', cid: m.cid, ok: true, value });
    }

    async _call(name, args) {
      switch (name) {
        case 'serial.ports':
          return (await this.refreshPorts()).map((p) => ({
            device: p.label,
            description: p.label,
          }));
        case 'serial.open':
          return this._openLink(args[0] || {});
        case 'serial.write': {
          const link = this.links.get(args[0]);
          if (!link) throw new Error('Serial port not connected');
          await link.write(new Uint8Array(args[1]));
          return true;
        }
        case 'serial.close':
          await this._closeLink(args[0]);
          return true;
        case 'logfile.start': {
          if (!this.recorder) return [false, 'Not available here', ''];
          const [ok, err] = await this.recorder.start(
            args[0],
            args[1],
            args[2],
          );
          return [ok, err, this.recorder.path];
        }
        case 'logfile.stop':
          if (!this.recorder) return [false, 'Not recording'];
          return this.recorder.stop();
        default:
          throw new Error(`Unknown call ${name}`);
      }
    }

    _post(name, args) {
      if (name === 'logfile.write' && this.recorder)
        this.recorder.feed(args[0]);
    }

    /* ---------- serial ports ---------- */

    /** The ports this page may use, named "CH340 (1A86:7523)" (#n if twice). */
    async refreshPorts() {
      const serial = root.navigator && root.navigator.serial;
      const granted = serial ? await serial.getPorts() : [];
      const kept = this.ports.filter((p) => granted.includes(p.port));
      granted.forEach((port) => {
        if (!kept.some((p) => p.port === port)) kept.push({ port, label: '' });
      });
      const total = {};
      kept.forEach((p) => {
        p.base = describePort(p.port);
        total[p.base] = (total[p.base] || 0) + 1;
      });
      const seen = {};
      kept.forEach((p) => {
        seen[p.base] = (seen[p.base] || 0) + 1;
        p.label = total[p.base] > 1 ? `${p.base} #${seen[p.base]}` : p.base;
      });
      this.ports = kept;
      return kept;
    }

    async _openLink(opts) {
      await this.refreshPorts();
      const entry = this.ports.find((p) => p.label === opts.port);
      if (!entry) throw new Error(`No such port: ${opts.port}`);
      const link = new WebSerialLink(entry.port);
      try {
        await link.open(opts);
      } catch (e) {
        // pyserial words, so utils/serial.py classifies the error
        const busy =
          e && (e.name === 'InvalidStateError' || e.name === 'NetworkError');
        throw new Error(
          busy ? `Device or resource busy: ${errText(e)}` : errText(e),
        );
      }
      const id = this._nextLink++;
      link.portLabel = entry.label;
      link.onData = (bytes) => {
        const data = bytes.slice().buffer;
        this.worker.postMessage({ t: 'rx', link: id, data }, [data]);
      };
      link.onClose = () => {
        this.links.delete(id);
        this.worker.postMessage({ t: 'lost', link: id });
        link.close().catch(() => {});
        this._lost();
      };
      this.links.set(id, link);
      return id;
    }

    async _closeLink(id) {
      const link = this.links.get(id);
      if (!link) return;
      this.links.delete(id);
      link.onClose = null;
      await link.close();
      this.worker.postMessage({ t: 'lost', link: id });
    }

    /** The port went away: tell the server (disconnect) and the page. */
    async _lost() {
      try {
        await this.postJson('/api/disconnect', {});
      } catch (e) {
        /* the page is told anyway */
      }
      if (this.onUnexpectedClose) this.onUnexpectedClose();
    }

    /** Forget a port (SerialPort.forget); disconnects it first. */
    async forgetPort(label) {
      await this.refreshPorts();
      const entry = this.ports.find((p) => p.label === label);
      if (!entry) return false;
      for (const link of this.links.values()) {
        if (link.port === entry.port) {
          await this.postJson('/api/disconnect', {});
          break;
        }
      }
      if (typeof entry.port.forget === 'function') await entry.port.forget();
      this.ports = this.ports.filter((p) => p !== entry);
      return true;
    }

    /* ---------- ELF ---------- */

    /** Use an ELF file's bytes for symbols; throws if it is not one. */
    async loadElf(bytes, name) {
      const elf = new WS.elf.ElfFile(bytes, name);
      const path = ELF_DIR + name.replace(/[\\/]/g, '_');
      await this.putFile(path, elf.bytes);
      this.elf = elf;
      this.elfPath = path;
      const r = await this.postJson('/api/config', { elf_path: path });
      if (!r.success) throw new Error(r.error || 'Cannot use the ELF');
      return elf;
    }

    async unloadElf() {
      this.elf = null;
      this.elfPath = '';
      this.elfSource = null;
      await this.postJson('/api/config', { elf_path: '' });
    }

    /** Load the ELF from a file handle and watch it for rebuilds. */
    async loadElfHandle(handle) {
      const file = await handle.getFile();
      const elf = await this.loadElf(
        new Uint8Array(await file.arrayBuffer()),
        file.name,
      );
      this.elfSource = {
        handle,
        lastModified: file.lastModified,
        ignored: null,
      };
      return elf;
    }

    async _readable(handle) {
      if (!handle) return false;
      if (typeof handle.queryPermission !== 'function') return true;
      return (await handle.queryPermission({ mode: 'read' })) === 'granted';
    }

    async _elfStatus() {
      const src = this.elfSource;
      if (!src || !this.elf || !(await this._readable(src.handle)))
        return { success: true, changed: false };
      let file;
      try {
        file = await src.handle.getFile();
      } catch (e) {
        return { success: true, changed: false };
      }
      const changed =
        file.lastModified !== src.lastModified &&
        file.lastModified !== src.ignored;
      return { success: true, changed, elf_path: this.elfPath };
    }

    async _elfAcknowledge() {
      const src = this.elfSource;
      if (src && src.handle) {
        try {
          src.ignored = (await src.handle.getFile()).lastModified;
        } catch (e) {
          /* file gone: nothing to ignore */
        }
      }
      return { success: true };
    }

    /* ---------- routes answered in the page ---------- */

    /** A Response for routes that live here, or null to ask the worker. */
    async local(method, path, bodyText) {
      const key = `${method} ${path}`;
      if (key === 'GET /api/watch/elf_status')
        return jsonResponse(await this._elfStatus());
      if (key === 'POST /api/watch/elf_acknowledge')
        return jsonResponse(await this._elfAcknowledge());
      if (key === 'POST /api/convert/lvgl-to-png') {
        if (!this.lvgl)
          return jsonResponse({ success: false, error: 'Not available' });
        const data = (parseJson(bodyText) || {}).data;
        return jsonResponse(await this.lvgl.convert(data));
      }
      if (key === 'POST /api/config' && this.elfSource) {
        // The ELF watcher's "reload": read the rebuilt file again first
        const body = parseJson(bodyText) || {};
        if (body.elf_path && body.elf_path === this.elfPath) {
          try {
            await this.loadElfHandle(this.elfSource.handle);
          } catch (e) {
            return jsonResponse({ success: false, error: errText(e) });
          }
        }
      }
      return null;
    }
  }

  function parseJson(text) {
    try {
      return text ? JSON.parse(text) : null;
    } catch (e) {
      return null;
    }
  }

  /* ---------- EventSource over a streamed request ---------- */

  class HostEventSource {
    constructor(host, path, query) {
      this.readyState = HostEventSource.CONNECTING;
      this.onopen = this.onmessage = this.onerror = null;
      this._listeners = {};
      this._abort = new AbortController();
      this._run(host, path, query);
    }

    addEventListener(type, fn) {
      (this._listeners[type] = this._listeners[type] || []).push(fn);
    }

    removeEventListener(type, fn) {
      this._listeners[type] = (this._listeners[type] || []).filter(
        (f) => f !== fn,
      );
    }

    _dispatch(type, event) {
      const handler = this[`on${type}`];
      if (typeof handler === 'function') handler.call(this, event);
      (this._listeners[type] || []).forEach((fn) => fn.call(this, event));
    }

    async _run(host, path, query) {
      let reader;
      try {
        const res = await host.request(
          'GET',
          path,
          query,
          [],
          null,
          this._abort.signal,
        );
        if (this.readyState === HostEventSource.CLOSED) return;
        this.readyState = HostEventSource.OPEN;
        this._dispatch('open', { type: 'open' });
        reader = res.body.getReader();
        const dec = new TextDecoder();
        let buf = '';
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          let cut;
          while ((cut = buf.indexOf('\n\n')) !== -1) {
            this._event(buf.slice(0, cut));
            buf = buf.slice(cut + 2);
          }
        }
      } catch (e) {
        /* closed or failed: reported below */
      }
      if (this.readyState === HostEventSource.CLOSED) return;
      this.readyState = HostEventSource.CLOSED;
      this._dispatch('error', { type: 'error' });
    }

    _event(block) {
      let type = 'message';
      const data = [];
      block.split('\n').forEach((line) => {
        if (line.startsWith('event:')) type = line.slice(6).trim();
        else if (line.startsWith('data:'))
          data.push(line.slice(5).replace(/^ /, ''));
      });
      if (this.readyState === HostEventSource.CLOSED) return;
      this._dispatch(type, { type, data: data.join('\n') });
    }

    close() {
      this.readyState = HostEventSource.CLOSED;
      this._abort.abort();
    }
  }
  HostEventSource.CONNECTING = 0;
  HostEventSource.OPEN = 1;
  HostEventSource.CLOSED = 2;

  /* ---------- fetch / EventSource ---------- */

  /** {path, query} of this page's own /api/... URL, or null. */
  function apiPath(url) {
    let u;
    try {
      u = new URL(
        String(url),
        root.location ? root.location.href : 'http://localhost/',
      );
    } catch (e) {
      return null;
    }
    if (root.location && u.origin !== root.location.origin) return null;
    const idx = u.pathname.indexOf('/api/');
    if (idx === -1) return null;
    return { path: u.pathname.slice(idx), query: u.search.replace(/^\?/, '') };
  }

  /** Method, headers and body bytes of fetch() options (FormData included). */
  async function encodeRequest(opts) {
    const method = ((opts && opts.method) || 'GET').toUpperCase();
    if (
      !opts ||
      opts.body === undefined ||
      opts.body === null ||
      method === 'GET'
    )
      return {
        method,
        headers: headerList(opts && opts.headers),
        body: null,
        text: '',
      };
    const req = new Request('http://localhost/', {
      method,
      body: opts.body,
      headers: opts.headers,
    });
    const body = await req.arrayBuffer();
    const headers = [];
    req.headers.forEach((v, k) => headers.push([k, v]));
    const text = typeof opts.body === 'string' ? opts.body : '';
    return { method, headers, body, text };
  }

  function headerList(h) {
    if (!h) return [];
    if (typeof Headers !== 'undefined' && h instanceof Headers) {
      const out = [];
      h.forEach((v, k) => out.push([k, v]));
      return out;
    }
    if (Array.isArray(h)) return h;
    return Object.entries(h);
  }

  function install(host) {
    const realFetch = root.fetch ? root.fetch.bind(root) : null;
    root.fetch = async function (url, opts) {
      const target =
        typeof url === 'string' || url instanceof URL ? apiPath(url) : null;
      if (!target) return realFetch(url, opts);
      if (opts && opts.signal && opts.signal.aborted)
        throw new DOMException('The operation was aborted.', 'AbortError');
      const enc = await encodeRequest(opts);
      const local = await host.local(enc.method, target.path, enc.text);
      if (local) return local;
      try {
        await host.whenReady();
      } catch (e) {
        return jsonResponse({
          success: false,
          error: `Python did not start: ${errText(e)}`,
        });
      }
      return host.request(
        enc.method,
        target.path,
        target.query,
        enc.headers,
        enc.body,
        opts && opts.signal,
      );
    };
    const RealEventSource = root.EventSource;
    root.EventSource = function (url, config) {
      const target = apiPath(url);
      if (target) return new HostEventSource(host, target.path, target.query);
      return new RealEventSource(url, config);
    };
  }

  const api = { Host, HostEventSource, install, apiPath, encodeRequest };
  root.FPBWS.host = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
