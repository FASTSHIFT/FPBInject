/*========================================
  FPBInject WebSerial - Python runtime (worker side)

  Runs the FPBInject WebServer's own Python code (Flask app, fl protocol,
  file transfer, symbol routes) in Pyodide, in a Web Worker. The page talks
  to it over a message port:

    page -> worker  {t:'req', id, method, path, query, headers, body}
                    {t:'abort', id}
                    {t:'ret', cid, ok, value | error}   answer to a 'call'
                    {t:'rx', link, data} {t:'lost', link}  serial port input
                    {t:'put', cid, path, data}           write a file (ELF)
    worker -> page  {t:'head', id, status, headers} {t:'chunk', id, data}
                    {t:'end', id} {t:'fail', id, error}
                    {t:'call', cid, name, args} {t:'post', name, args}
                    {t:'done', cid, error?} {t:'ready'} {t:'boot-error', error}
                    {t:'log', text}

  Python reaches this side through the JavaScript module `fpb_host`
  (see static/py/fpb_browser/host.py for what each member does).

  `startRuntime()` is shared by the real worker (py-worker.mjs) and the
  Node tests, which pass their own port and file loader.
  ========================================*/

/** Bytes received from one serial link, read by the pyserial stand-in. */
export class RxBuffer {
  constructor() {
    this.parts = [];
    this.size = 0;
    this.closed = false;
    this._waiters = [];
  }

  push(bytes) {
    if (!bytes || !bytes.length) return;
    this.parts.push(bytes);
    this.size += bytes.length;
    this._wake(true);
  }

  /** Up to `n` bytes (fewer, or none, when fewer are waiting). */
  take(n) {
    const out = new Uint8Array(Math.max(0, Math.min(n, this.size)));
    let pos = 0;
    while (pos < out.length) {
      const part = this.parts[0];
      const k = Math.min(part.length, out.length - pos);
      out.set(part.subarray(0, k), pos);
      pos += k;
      if (k === part.length) this.parts.shift();
      else this.parts[0] = part.subarray(k);
    }
    this.size -= out.length;
    return out;
  }

  clear() {
    this.parts = [];
    this.size = 0;
  }

  /** Resolves true when bytes arrive or the link closes, false after `ms`. */
  wait(ms) {
    if (this.size || this.closed) return Promise.resolve(true);
    return new Promise((resolve) => {
      let timer = null;
      const waiter = (v) => {
        if (timer !== null) clearTimeout(timer);
        resolve(v);
      };
      this._waiters.push(waiter);
      if (ms >= 0) {
        timer = setTimeout(() => {
          this._waiters = this._waiters.filter((w) => w !== waiter);
          resolve(false);
        }, ms);
      }
    });
  }

  close() {
    this.closed = true;
    this._wake(true);
  }

  _wake(v) {
    const waiters = this._waiters;
    this._waiters = [];
    waiters.forEach((w) => w(v));
  }
}

/** A promise that `wake()` resolves true, or a timer resolves false. */
export function waiter(ms) {
  let settled = false;
  let resolve;
  let timer = null;
  const promise = new Promise((r) => (resolve = r));
  if (ms >= 0) {
    timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      resolve(false);
    }, ms);
  }
  return {
    promise,
    wake() {
      if (settled) return false;
      settled = true;
      if (timer !== null) clearTimeout(timer);
      resolve(true);
      return true;
    },
  };
}

/**
 * Start Pyodide and the WebServer.
 *
 * @param {object} o
 * @param {Function} o.loadPyodide - from pyodide.mjs
 * @param {string} o.indexURL - directory of the Pyodide files
 * @param {object} o.manifest - static/py/manifest.json (wheels, sources)
 * @param {(name) => Promise<Uint8Array>} o.fetchAsset - file next to the manifest
 * @param {object} o.port - MessagePort-like ({postMessage, onmessage})
 * @param {object} o.FPBWS - the ws-elf.js / ws-dwarf.js / ws-elf-api.js namespace
 * @param {boolean} [o.persist] - keep the config in IndexedDB (IDBFS)
 */
export async function startRuntime(o) {
  const port = o.port;
  const send = (msg, transfer) => port.postMessage(msg, transfer || []);
  const log = (text) => send({ t: 'log', text: String(text) });
  const pending = new Map(); // cid -> {resolve, reject}
  const requests = new Map(); // id -> {aborted}
  const rx = new Map(); // link -> RxBuffer
  let nextCid = 1;
  let py = null;
  let handle = null;
  let syncTimer = null;

  const call = (name, args) =>
    new Promise((resolve, reject) => {
      const cid = nextCid++;
      pending.set(cid, { resolve, reject });
      send({ t: 'call', cid, name, args: toPlain(args) });
    });

  /** Save /persist (the config) to IndexedDB a little after a change. */
  const scheduleSync = () => {
    if (!o.persist || syncTimer !== null) return;
    syncTimer = setTimeout(() => {
      syncTimer = null;
      py.FS.syncfs(false, (err) => {
        if (err) log(`Saving the settings failed: ${err}`);
      });
    }, 300);
  };

  const elfApi = new o.FPBWS.elfApi.ElfApi((path) => ({
    bytes: py.FS.readFile(path),
    mtime: py.FS.stat(path).mtime.valueOf(),
  }));

  const host = {
    waiter,
    spawn(fn) {
      setTimeout(() => {
        fn.callPromising()
          .catch((e) => log(`Python task failed: ${e}`))
          .finally(() => fn.destroy());
      }, 0);
    },
    call,
    post: (name, args) => send({ t: 'post', name, args: toPlain(args) }),
    rx: (link) => {
      if (!rx.has(link)) rx.set(link, new RxBuffer());
      return rx.get(link);
    },
    elf: elfApi,
    head: (id, status, headers) =>
      send({ t: 'head', id, status, headers: toPlain(headers) }),
    chunk: (id, data) => {
      const bytes = toBytes(data);
      send({ t: 'chunk', id, data: bytes }, [bytes.buffer]);
    },
    end: (id) => {
      requests.delete(id);
      send({ t: 'end', id });
    },
    fail: (id, error) => {
      requests.delete(id);
      send({ t: 'fail', id, error: String(error) });
    },
    aborted: (id) => !!(requests.get(id) || {}).aborted,
  };

  port.onmessage = (ev) => {
    const m = ev.data || {};
    switch (m.t) {
      case 'req': {
        if (!handle) {
          send({ t: 'fail', id: m.id, error: 'Python is still starting' });
          return;
        }
        requests.set(m.id, { aborted: false });
        const req = {
          id: m.id,
          method: m.method,
          path: m.path,
          query: m.query || '',
          headers: m.headers || [],
          body: m.body ? new Uint8Array(m.body) : undefined,
        };
        handle
          .callPromising(req)
          .catch((e) => host.fail(m.id, e))
          .finally(() => {
            if (m.method !== 'GET') scheduleSync();
          });
        return;
      }
      case 'abort': {
        const r = requests.get(m.id);
        if (r) r.aborted = true;
        return;
      }
      case 'ret': {
        const p = pending.get(m.cid);
        if (!p) return;
        pending.delete(m.cid);
        if (m.ok) p.resolve(m.value);
        else p.reject(new Error(m.error || 'failed'));
        return;
      }
      case 'rx':
        host.rx(m.link).push(new Uint8Array(m.data));
        return;
      case 'lost':
        host.rx(m.link).close();
        return;
      case 'put':
        try {
          const dir = m.path.slice(0, m.path.lastIndexOf('/')) || '/';
          py.FS.mkdirTree(dir);
          py.FS.writeFile(m.path, new Uint8Array(m.data));
          send({ t: 'done', cid: m.cid });
        } catch (e) {
          send({ t: 'done', cid: m.cid, error: String(e) });
        }
        return;
      default:
    }
  };

  try {
    py = await o.loadPyodide({
      indexURL: o.indexURL,
      stdout: log,
      stderr: log,
    });
    await py.loadPackage(o.manifest.pyodide_packages, {
      messageCallback: () => {},
    });
    const site = py.runPython('import site; site.getsitepackages()[0]');
    for (const wheel of o.manifest.wheels) {
      py.unpackArchive(await o.fetchAsset(wheel), 'wheel', {
        extractDir: site,
      });
    }
    py.unpackArchive(await o.fetchAsset(o.manifest.sources), 'zip', {
      extractDir: site,
    });
    py.FS.mkdirTree('/persist');
    if (o.persist) {
      py.FS.mount(py.FS.filesystems.IDBFS, {}, '/persist');
      await new Promise((resolve) => py.FS.syncfs(true, () => resolve()));
    }
    py.registerJsModule('fpb_host', host);
    const boot = py.pyimport('fpb_browser.boot');
    await boot.start.callPromising(host, '/persist/config.json');
    handle = boot.handle;
    send({ t: 'ready' });
  } catch (e) {
    send({ t: 'boot-error', error: String((e && e.stack) || e) });
    throw e;
  }
  return { py, host, elfApi };
}

function toBytes(data) {
  if (data instanceof Uint8Array) return data.slice();
  if (data && typeof data.toJs === 'function') return toBytes(data.toJs());
  if (typeof data === 'string') return new TextEncoder().encode(data);
  return new Uint8Array(data);
}

/** Structured-clone-safe copy of a value that may hold Python proxies. */
function toPlain(v) {
  if (v && typeof v.toJs === 'function') {
    const out = v.toJs({ dict_converter: Object.fromEntries });
    if (typeof v.destroy === 'function') v.destroy();
    return toPlain(out);
  }
  if (Array.isArray(v)) return v.map(toPlain);
  if (v instanceof Uint8Array) return v;
  if (v instanceof Map)
    return Object.fromEntries([...v].map(([k, x]) => [k, toPlain(x)]));
  if (v && typeof v === 'object') {
    const out = {};
    for (const k of Object.keys(v)) out[k] = toPlain(v[k]);
    return out;
  }
  return v;
}
