/**
 * Additional behaviour tests for features/transfer.js
 * (stream events, directory rendering, context menu, text/preview tabs,
 * folder upload and the UI handlers).
 */
const {
  describe,
  it,
  assertEqual,
  assertTrue,
  assertFalse,
  assertContains,
  assertDeepEqual,
} = require('./framework');
const {
  browserGlobals,
  resetMocks,
  MockTerminal,
  setFetchResponse,
  getFetchCalls,
  createMockElement,
  createMockAceEditor,
} = require('./mocks');

module.exports = function (w) {
  const sse = (obj) => 'data: ' + JSON.stringify(obj) + '\n\n';
  // Drain pending promise continuations. Only microtask turns are used: the
  // suite never yields to the event loop, so no real timer is involved.
  const flush = async () => {
    for (let i = 0; i < 100; i++) await Promise.resolve();
  };

  // Replace AbortController with one the test can abort without going through
  // cancelTransfer (which also drops the module's reference to it).
  function installAbortSpy() {
    const made = [];
    const Orig = global.AbortController;
    global.AbortController = class {
      constructor() {
        this.signal = { aborted: false };
        made.push(this);
      }
      abort() {
        this.signal.aborted = true;
      }
    };
    return {
      made,
      restore: () => {
        global.AbortController = Orig;
      },
    };
  }
  function abortAfterResponse(spy) {
    global.fetch = async (url, opts) => {
      const r = await browserGlobals.fetch(url, opts);
      spy.made[spy.made.length - 1].abort();
      return r;
    };
  }
  function neverRespondingFetch() {
    const calls = [];
    global.fetch = (url, opts) => {
      calls.push({ url, opts });
      if (url === '/api/transfer/cancel')
        return browserGlobals.fetch(url, opts);
      return new Promise(() => {});
    };
    return calls;
  }

  function newTerm() {
    const term = new MockTerminal();
    w.FPBState.toolTerminal = term;
    return term;
  }
  function outText(term) {
    return term._writes.map((x) => x.msg).join('\n');
  }
  function captureAlert() {
    const box = { messages: [] };
    box.orig = global.alert;
    global.alert = (m) => box.messages.push(m);
    box.restore = () => {
      global.alert = box.orig;
    };
    return box;
  }
  function rejectingFetch(err) {
    global.fetch = () => Promise.reject(err);
  }
  function abortError() {
    const e = new Error('aborted');
    e.name = 'AbortError';
    return e;
  }
  function installAce() {
    const made = [];
    const orig = global.ace;
    global.ace = {
      edit: () => {
        const ed = createMockAceEditor();
        ed._handlers = {};
        ed.on = (ev, fn) => {
          ed._handlers[ev] = fn;
        };
        ed.commands = {
          addCommand: (c) => {
            ed._command = c;
          },
        };
        made.push(ed);
        return ed;
      },
    };
    return {
      made,
      restore: () => {
        global.ace = orig;
      },
    };
  }
  function cleanupTabs() {
    w.FPBState.editorTabs = [];
    w.FPBState.aceEditors.clear();
    w.FPBState.isConnected = false;
    w.FPBState.toolTerminal = null;
    w.transferSelectedFiles = [];
  }

  /* ---------------------------------------------------------------- */
  describe('CRC alerts (transfer extra)', () => {
    it('showCrcWarning uses showNotification when available', () => {
      const term = newTerm();
      const seen = [];
      global.showNotification = (m, kind) => seen.push([m, kind]);
      try {
        w.showCrcWarning('bad block');
      } finally {
        delete global.showNotification;
      }
      assertDeepEqual(seen, [['bad block', 'warning']]);
      assertContains(outText(term), 'bad block');
      w.FPBState.toolTerminal = null;
    });

    it('showCrcWarning falls back to console.warn', () => {
      const term = newTerm();
      const calls = [];
      const orig = console.warn;
      console.warn = (...a) => calls.push(a);
      try {
        w.showCrcWarning('late crc');
      } finally {
        console.warn = orig;
      }
      assertEqual(calls.length, 1);
      assertEqual(calls[0][1], 'late crc');
      assertContains(outText(term), '[WARN]');
      w.FPBState.toolTerminal = null;
    });
  });

  /* ---------------------------------------------------------------- */
  describe('uploadFileToDevice stream events', () => {
    it('forwards progress, log, crc_warning and crc error result', async () => {
      const term = newTerm();
      const box = captureAlert();
      const warnings = [];
      const origWarn = console.warn;
      console.warn = (...a) => warnings.push(a);
      setFetchResponse('/api/transfer/upload', {
        _stream: [
          sse({
            type: 'progress',
            uploaded: 5,
            total: 10,
            percent: 50,
            speed: 100,
            eta: 2,
            stats: { retry_count: 1 },
          }),
          sse({ type: 'log', message: 'resend block 3' }),
          sse({ type: 'crc_warning', message: 'crc mismatch fixed' }),
          sse({
            type: 'result',
            success: false,
            error: 'bad crc',
            crc_error: true,
          }),
        ],
      });
      const prog = [];
      let result;
      try {
        result = await w.uploadFileToDevice(
          new Blob(['0123456789']),
          '/data/up.bin',
          (...a) => prog.push(a),
        );
      } finally {
        box.restore();
        console.warn = origWarn;
      }
      assertFalse(result.success);
      assertTrue(result.crc_error);
      assertDeepEqual(prog, [[5, 10, 50, 100, 2, { retry_count: 1 }]]);
      assertContains(outText(term), 'resend block 3');
      assertContains(outText(term), 'crc mismatch fixed');
      assertEqual(warnings.length, 1);
      assertEqual(box.messages.length, 1);
      assertContains(box.messages[0], 'bad crc');
      assertFalse(w.isTransferInProgress());
      w.FPBState.toolTerminal = null;
    });

    it('sends the file and remote path as form data', async () => {
      setFetchResponse('/api/transfer/upload', {
        _stream: [sse({ type: 'result', success: true })],
      });
      await w.uploadFileToDevice(new Blob(['abc']), '/data/x.bin', null);
      const call = getFetchCalls().find(
        (c) => c.url === '/api/transfer/upload',
      );
      assertTrue(!!call);
      assertEqual(call.options.method, 'POST');
      assertEqual(call.options.body.get('remote_path'), '/data/x.bin');
      assertTrue(call.options.body.get('file') !== null);
    });

    it('ignores unparsable lines and lines without a data prefix', async () => {
      setFetchResponse('/api/transfer/upload', {
        _stream: [
          ': keep-alive\n\n',
          'data: {not json}\n\n',
          sse({ type: 'result', success: true, size: 3 }),
        ],
      });
      const result = await w.uploadFileToDevice(new Blob(['abc']), '/a', null);
      assertTrue(result.success);
      assertEqual(result.size, 3);
    });

    it('reports a stream that ends without a result', async () => {
      setFetchResponse('/api/transfer/upload', {
        _stream: [
          sse({ type: 'progress', uploaded: 1, total: 2, percent: 50 }),
        ],
      });
      const result = await w.uploadFileToDevice(new Blob(['ab']), '/a', null);
      assertFalse(result.success);
      assertEqual(result.error, 'Stream ended unexpectedly');
    });

    it('resolves as cancelled when the request is aborted', async () => {
      rejectingFetch(abortError());
      const result = await w.uploadFileToDevice(new Blob(['ab']), '/a', null);
      assertFalse(result.success);
      assertTrue(result.cancelled);
      assertEqual(result.error, 'Transfer cancelled');
      assertFalse(w.isTransferInProgress());
    });

    it('rejects on any other network error', async () => {
      rejectingFetch(new Error('network down'));
      let caught = null;
      try {
        await w.uploadFileToDevice(new Blob(['ab']), '/a', null);
      } catch (e) {
        caught = e;
      }
      assertTrue(caught !== null);
      assertEqual(caught.message, 'network down');
      assertFalse(w.isTransferInProgress());
    });

    it('stops reading and reports cancelled once the signal is aborted', async () => {
      const spy = installAbortSpy();
      abortAfterResponse(spy);
      setFetchResponse('/api/transfer/upload', {
        _stream: [sse({ type: 'result', success: true })],
      });
      let result;
      try {
        result = await w.uploadFileToDevice(new Blob(['x']), '/a', null);
      } finally {
        spy.restore();
      }
      assertFalse(result.success);
      assertTrue(result.cancelled);
      assertEqual(result.error, 'Transfer cancelled');
    });

    it('cancelTransfer notifies the backend, aborts and hides progress', async () => {
      const term = newTerm();
      const bar = browserGlobals.document.getElementById('transferProgress');
      bar.style.display = 'block';
      const calls = neverRespondingFetch();
      const pending = w.uploadFileToDevice(new Blob(['x']), '/a', null);
      assertTrue(w.isTransferInProgress());
      const signal = calls[0].opts.signal;
      assertFalse(signal.aborted);
      await w.cancelTransfer();
      assertTrue(signal.aborted);
      assertFalse(w.isTransferInProgress());
      const cancelCall = calls.find((c) => c.url === '/api/transfer/cancel');
      assertEqual(cancelCall.opts.method, 'POST');
      assertContains(outText(term), 'Transfer cancelled');
      assertEqual(bar.style.display, 'none');
      assertTrue(pending instanceof Promise);
      w.FPBState.toolTerminal = null;
    });

    it('cancelTransfer does nothing when no transfer is running', async () => {
      await w.cancelTransfer();
      assertEqual(
        getFetchCalls().filter((c) => c.url === '/api/transfer/cancel').length,
        0,
      );
    });
  });

  /* ---------------------------------------------------------------- */
  describe('downloadFileFromDevice stream events', () => {
    it('forwards log, crc_warning and crc error result', async () => {
      const term = newTerm();
      const box = captureAlert();
      const origWarn = console.warn;
      console.warn = () => {};
      setFetchResponse('/api/transfer/download', {
        _stream: [
          sse({ type: 'log', message: 'retry chunk 2' }),
          sse({ type: 'crc_warning', message: 'crc soft error' }),
          sse({
            type: 'result',
            success: false,
            error: 'crc failed',
            crc_error: true,
          }),
        ],
      });
      let result;
      try {
        result = await w.downloadFileFromDevice('/data/d.bin', null);
      } finally {
        box.restore();
        console.warn = origWarn;
      }
      assertFalse(result.success);
      assertContains(outText(term), 'retry chunk 2');
      assertContains(outText(term), 'crc soft error');
      assertEqual(box.messages.length, 1);
      assertContains(box.messages[0], 'crc failed');
      w.FPBState.toolTerminal = null;
    });

    it('sends the remote path as JSON', async () => {
      setFetchResponse('/api/transfer/download', {
        _stream: [sse({ type: 'result', success: false, error: 'x' })],
      });
      await w.downloadFileFromDevice('/data/d.bin', null);
      const call = getFetchCalls().find(
        (c) => c.url === '/api/transfer/download',
      );
      assertEqual(JSON.parse(call.options.body).remote_path, '/data/d.bin');
    });

    it('reports the refusal of a busy device', async () => {
      setFetchResponse('/api/transfer/download', {
        error: 'device busy',
        busy: true,
        _ok: false,
        _status: 409,
      });
      const result = await w.downloadFileFromDevice('/data/d.bin', null);
      assertFalse(result.success);
      assertTrue(result.busy);
      assertEqual(result.error, 'device busy');
      assertFalse(w.isTransferInProgress());
    });

    it('reports a stream that ends without a result', async () => {
      setFetchResponse('/api/transfer/download', {
        _stream: [
          sse({ type: 'progress', downloaded: 1, total: 2, percent: 50 }),
        ],
      });
      const result = await w.downloadFileFromDevice('/a', null);
      assertEqual(result.error, 'Stream ended unexpectedly');
    });

    it('resolves as cancelled on AbortError and rejects other errors', async () => {
      rejectingFetch(abortError());
      const r = await w.downloadFileFromDevice('/a', null);
      assertTrue(r.cancelled);
      rejectingFetch(new Error('link lost'));
      let caught = null;
      try {
        await w.downloadFileFromDevice('/a', null);
      } catch (e) {
        caught = e;
      }
      assertEqual(caught.message, 'link lost');
      assertFalse(w.isTransferInProgress());
    });

    it('stops reading and reports cancelled once the signal is aborted', async () => {
      const spy = installAbortSpy();
      abortAfterResponse(spy);
      setFetchResponse('/api/transfer/download', {
        _stream: [sse({ type: 'result', success: false, error: 'x' })],
      });
      let result;
      try {
        result = await w.downloadFileFromDevice('/a', null);
      } finally {
        spy.restore();
      }
      assertTrue(result.cancelled);
      assertEqual(result.error, 'Transfer cancelled');
    });
  });

  /* ---------------------------------------------------------------- */
  describe('refreshDeviceFiles rendering', () => {
    function prepare(path) {
      resetMocks();
      const input = browserGlobals.document.getElementById('devicePath');
      input.value = path;
      return browserGlobals.document.getElementById('deviceFileList');
    }

    it('renders directories first, sorted, with sizes for files', async () => {
      const list = prepare('/');
      setFetchResponse('/api/transfer/list', {
        success: true,
        entries: [
          { name: 'zeta.txt', type: 'file', size: 2048 },
          { name: 'alpha.bin', type: 'file', size: 12 },
          { name: 'logs', type: 'dir' },
          { name: 'cfg', type: 'dir' },
        ],
      });
      await w.refreshDeviceFiles();
      const names = list.children.map((c) => c.dataset.path);
      assertDeepEqual(names, ['/cfg', '/logs', '/alpha.bin', '/zeta.txt']);
      assertDeepEqual(
        list.children.map((c) => c.dataset.type),
        ['dir', 'dir', 'file', 'file'],
      );
      assertContains(list.children[0].innerHTML, 'codicon-folder');
      assertContains(list.children[2].innerHTML, 'codicon-file');
      assertContains(list.children[2].innerHTML, '12 B');
      assertContains(list.children[3].innerHTML, '2.0 KB');
      assertFalse(list.children[0].innerHTML.includes('file-size'));
      assertTrue(list.classList.contains('nav-back'));
      assertEqual(list.dataset.currentPath, '/');
      const call = getFetchCalls().find((c) =>
        c.url.startsWith('/api/transfer/list'),
      );
      assertEqual(call.url, '/api/transfer/list?path=%2F');
    });

    it('adds a parent entry below the root and navigates up on dblclick', async () => {
      const list = prepare('/data/logs');
      setFetchResponse('/api/transfer/list', {
        success: true,
        entries: [{ name: 'a.txt', type: 'file', size: 1 }],
      });
      await w.refreshDeviceFiles();
      const parent = list.children[0];
      assertEqual(parent.dataset.path, '/data');
      assertEqual(parent.dataset.type, 'dir');
      assertContains(parent.innerHTML, '..');
      assertEqual(list.children[1].dataset.path, '/data/logs/a.txt');
      browserGlobals.document.getElementById('devicePath').value = '/data/logs';
      getFetchCalls().length = 0;
      parent.ondblclick();
      await flush();
      assertEqual(
        browserGlobals.document.getElementById('devicePath').value,
        '/data',
      );
      assertTrue(
        getFetchCalls().some(
          (c) => c.url === '/api/transfer/list?path=%2Fdata',
        ),
      );
    });

    it('parent of a top-level directory is the root', async () => {
      const list = prepare('/data');
      setFetchResponse('/api/transfer/list', { success: true, entries: [] });
      await w.refreshDeviceFiles();
      assertEqual(list.children[0].dataset.path, '/');
    });

    it('marks navigation into a subdirectory as forward', async () => {
      const list = prepare('/data');
      list.dataset.currentPath = '/';
      setFetchResponse('/api/transfer/list', { success: true, entries: [] });
      await w.refreshDeviceFiles();
      assertTrue(list.classList.contains('nav-forward'));
      assertFalse(list.classList.contains('nav-back'));
      assertEqual(list.dataset.currentPath, '/data');
    });

    it('shows an empty marker for an empty root', async () => {
      const list = prepare('/');
      setFetchResponse('/api/transfer/list', { success: true, entries: [] });
      await w.refreshDeviceFiles();
      assertContains(list.innerHTML, 'class="empty"');
      assertContains(list.innerHTML, 'No files');
    });

    it('shows the error text when listing fails', async () => {
      const list = prepare('/data');
      setFetchResponse('/api/transfer/list', {
        success: false,
        error: 'no such dir',
      });
      await w.refreshDeviceFiles();
      assertContains(list.innerHTML, 'class="error"');
      assertContains(list.innerHTML, 'no such dir');
      assertEqual(list.children.length, 0);
    });

    it('falls back to a generic message when the error has no text', async () => {
      const list = prepare('/data');
      setFetchResponse('/api/transfer/list', { success: false });
      await w.refreshDeviceFiles();
      assertContains(list.innerHTML, 'Failed to list');
    });

    it('shows and removes a loading overlay over an existing listing', async () => {
      const list = prepare('/');
      let removed = 0;
      const appended = [];
      list.querySelector = (sel) => {
        if (sel === '.device-file-item') return {};
        if (sel === '.loading-overlay')
          return {
            remove: () => {
              removed++;
            },
          };
        return null;
      };
      const origAppend = list.appendChild.bind(list);
      list.appendChild = (c) => {
        appended.push(c.className);
        return origAppend(c);
      };
      setFetchResponse('/api/transfer/list', { success: true, entries: [] });
      await w.refreshDeviceFiles();
      assertTrue(appended.includes('loading-overlay'));
      assertEqual(list.style.position, 'relative');
      assertEqual(removed, 1);
    });

    it('double-click on a directory entry navigates into it', async () => {
      const list = prepare('/');
      setFetchResponse('/api/transfer/list', {
        success: true,
        entries: [{ name: 'sub', type: 'dir' }],
      });
      await w.refreshDeviceFiles();
      getFetchCalls().length = 0;
      list.children[0].ondblclick();
      await flush();
      assertEqual(
        browserGlobals.document.getElementById('devicePath').value,
        '/sub',
      );
      assertTrue(
        getFetchCalls().some((c) => c.url === '/api/transfer/list?path=%2Fsub'),
      );
    });

    it('click selects an entry and right-click selects it when unselected', async () => {
      const list = prepare('/');
      setFetchResponse('/api/transfer/list', {
        success: true,
        entries: [
          { name: 'a.txt', type: 'file', size: 1 },
          { name: 'b.txt', type: 'file', size: 1 },
        ],
      });
      await w.refreshDeviceFiles();
      const [a, b] = list.children;
      a.onclick({});
      assertDeepEqual(w.transferSelectedFiles, [
        { path: '/a.txt', type: 'file' },
      ]);
      assertTrue(a.classList.contains('selected'));
      const ev = {
        preventDefault() {},
        stopPropagation() {},
        clientX: 5,
        clientY: 6,
      };
      b.oncontextmenu(ev);
      assertDeepEqual(w.transferSelectedFiles, [
        { path: '/b.txt', type: 'file' },
      ]);
      const menu = browserGlobals.document.getElementById(
        'transferContextMenu',
      );
      assertEqual(menu.style.display, 'block');
      assertEqual(menu.style.left, '5px');
      assertEqual(menu.style.top, '6px');
      // Right-click on the item that is already selected keeps the selection
      b.oncontextmenu(ev);
      assertDeepEqual(w.transferSelectedFiles, [
        { path: '/b.txt', type: 'file' },
      ]);
      w.transferSelectedFiles = [];
    });

    it('right-click on empty space clears the selection', async () => {
      const list = prepare('/');
      setFetchResponse('/api/transfer/list', { success: true, entries: [] });
      await w.refreshDeviceFiles();
      w.transferSelectedFiles = [{ path: '/a', type: 'file' }];
      const cleared = [];
      list.querySelectorAll = () => [
        { classList: { remove: (c) => cleared.push(c) } },
      ];
      const menu = browserGlobals.document.getElementById(
        'transferContextMenu',
      );
      menu.style.display = 'none';
      list.oncontextmenu({
        target: list,
        preventDefault() {},
        stopPropagation() {},
        clientX: 1,
        clientY: 2,
      });
      assertDeepEqual(w.transferSelectedFiles, []);
      assertDeepEqual(cleared, ['selected']);
      assertEqual(menu.style.display, 'block');
    });

    it('right-click on an empty-marker child also opens the menu', async () => {
      const list = prepare('/');
      setFetchResponse('/api/transfer/list', { success: true, entries: [] });
      await w.refreshDeviceFiles();
      const menu = browserGlobals.document.getElementById(
        'transferContextMenu',
      );
      menu.style.display = 'none';
      list.oncontextmenu({
        target: { classList: { contains: (c) => c === 'empty' } },
        preventDefault() {},
        stopPropagation() {},
        clientX: 1,
        clientY: 2,
      });
      assertEqual(menu.style.display, 'block');
    });

    it('right-click on something else leaves the menu closed', async () => {
      const list = prepare('/');
      setFetchResponse('/api/transfer/list', { success: true, entries: [] });
      await w.refreshDeviceFiles();
      const menu = browserGlobals.document.getElementById(
        'transferContextMenu',
      );
      menu.style.display = 'none';
      list.oncontextmenu({
        target: { classList: { contains: () => false } },
        preventDefault() {},
        stopPropagation() {},
        clientX: 1,
        clientY: 2,
      });
      assertEqual(menu.style.display, 'none');
    });
  });

  /* ---------------------------------------------------------------- */
  describe('openDeviceEntry dispatch', () => {
    function connect() {
      resetMocks();
      newTerm();
      w.FPBState.isConnected = true;
      w.FPBState.editorTabs = [];
      setFetchResponse('/api/transfer/stat', { success: false, error: 'x' });
      setFetchResponse('/api/transfer/download', {
        _stream: [sse({ type: 'result', success: false, error: 'x' })],
      });
    }

    it('an image file is downloaded for preview', async () => {
      connect();
      w.openDeviceEntry('/img/a.png', 'a.png', 'file');
      await flush();
      assertTrue(
        getFetchCalls().some((c) => c.url === '/api/transfer/download'),
      );
      assertFalse(
        getFetchCalls().some((c) => c.url.includes('/api/transfer/stat')),
      );
      cleanupTabs();
    });

    it('a failed LVGL conversion logs the error and opens no tab', async () => {
      connect();
      setFetchResponse('/api/transfer/download', {
        _stream: [
          sse({ type: 'result', success: true, data: 'AAEC', size: 3 }),
        ],
      });
      setFetchResponse('/api/convert/lvgl-to-png', {
        success: false,
        error: 'conversion refused',
      });
      const term = w.FPBState.toolTerminal;
      await w.previewDeviceImage('/img/a.bin', 'a.bin', true);
      const conv = getFetchCalls().find(
        (c) => c.url === '/api/convert/lvgl-to-png',
      );
      assertTrue(!!conv);
      assertEqual(JSON.parse(conv.options.body).data, 'AAEC');
      assertContains(outText(term), 'LVGL convert failed: conversion refused');
      assertEqual(w.FPBState.editorTabs.length, 0);
      cleanupTabs();
    });

    it('any other file opens in the text editor path (stat first)', async () => {
      connect();
      w.openDeviceEntry('/etc/conf.dat', 'conf.dat', 'file');
      await flush();
      assertTrue(
        getFetchCalls().some((c) => c.url.startsWith('/api/transfer/stat')),
      );
      cleanupTabs();
    });

    it('openDeviceEntry routes .bin files to the LVGL preview', async () => {
      connect();
      setFetchResponse('/api/transfer/download', {
        _stream: [
          sse({ type: 'result', success: true, data: 'AAEC', size: 3 }),
        ],
      });
      setFetchResponse('/api/convert/lvgl-to-png', {
        success: false,
        error: 'e',
      });
      w.openDeviceEntry('/img/b.bin', 'b.bin', 'file');
      await flush();
      assertTrue(
        getFetchCalls().some((c) => c.url === '/api/convert/lvgl-to-png'),
      );
      cleanupTabs();
    });

    it('context action open on a single file opens it by basename', async () => {
      connect();
      w.transferSelectedFiles = [{ path: '/etc/sys.cfg', type: 'file' }];
      w.transferContextAction('open');
      await flush();
      const stat = getFetchCalls().find((c) =>
        c.url.startsWith('/api/transfer/stat'),
      );
      assertContains(stat.url, encodeURIComponent('/etc/sys.cfg'));
      cleanupTabs();
    });
  });

  /* ---------------------------------------------------------------- */
  describe('showTransferContextMenu item states', () => {
    function buildMenu() {
      resetMocks();
      const menu = browserGlobals.document.getElementById(
        'transferContextMenu',
      );
      const items = {};
      const keys = {
        '[onclick*="\'open\'"]': 'open',
        '[onclick*="download"]': 'download',
        '[onclick*="preview"]': 'preview',
        '[onclick*="rename"]': 'rename',
        '[onclick*="openAsText"]': 'openAsText',
        '[onclick*="delete"]': 'delete',
      };
      Object.keys(keys).forEach((sel) => {
        items[keys[sel]] = createMockElement(keys[sel]);
      });
      // A stale 'disabled' flag must be cleared on every show
      items.delete.classList.add('disabled');
      menu.querySelectorAll = () => Object.values(items);
      menu.querySelector = (sel) => (keys[sel] ? items[keys[sel]] : null);
      return { menu, items };
    }
    function show(menu) {
      menu.style.display = 'none';
      w.showTransferContextMenu({
        preventDefault() {},
        stopPropagation() {},
        clientX: 10,
        clientY: 20,
      });
    }
    function disabled(items) {
      return Object.keys(items)
        .filter((k) => items[k].classList.contains('disabled'))
        .sort();
    }

    it('nothing selected disables every selection-bound item', () => {
      const { menu, items } = buildMenu();
      w.transferSelectedFiles = [];
      show(menu);
      assertDeepEqual(disabled(items), [
        'delete',
        'download',
        'open',
        'openAsText',
        'preview',
        'rename',
      ]);
      assertEqual(menu.style.display, 'block');
    });

    it('a single image file enables open, download, preview, rename, text, delete', () => {
      const { menu, items } = buildMenu();
      w.transferSelectedFiles = [{ path: '/pics/a.PNG', type: 'file' }];
      show(menu);
      assertDeepEqual(disabled(items), []);
      w.transferSelectedFiles = [];
    });

    it('a single non-image file disables only preview', () => {
      const { menu, items } = buildMenu();
      w.transferSelectedFiles = [{ path: '/etc/a.txt', type: 'file' }];
      show(menu);
      assertDeepEqual(disabled(items), ['preview']);
      w.transferSelectedFiles = [];
    });

    it('a single directory disables download, preview and open-as-text', () => {
      const { menu, items } = buildMenu();
      w.transferSelectedFiles = [{ path: '/etc', type: 'dir' }];
      show(menu);
      assertDeepEqual(disabled(items), ['download', 'openAsText', 'preview']);
      w.transferSelectedFiles = [];
    });

    it('a multi selection disables open, preview, rename and open-as-text', () => {
      const { menu, items } = buildMenu();
      w.transferSelectedFiles = [
        { path: '/a.png', type: 'file' },
        { path: '/b.png', type: 'file' },
      ];
      show(menu);
      assertDeepEqual(disabled(items), [
        'open',
        'openAsText',
        'preview',
        'rename',
      ]);
      w.transferSelectedFiles = [];
    });

    it('moves the menu back inside the viewport', () => {
      const { menu } = buildMenu();
      menu.getBoundingClientRect = () => ({
        right: 5000,
        bottom: 5000,
        width: 150,
        height: 80,
      });
      show(menu);
      assertEqual(menu.style.left, 1200 - 150 - 4 + 'px');
      assertEqual(menu.style.top, 1000 - 80 - 4 + 'px');
    });

    it('does nothing when the menu element is missing', () => {
      resetMocks();
      const orig = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) =>
        id === 'transferContextMenu'
          ? null
          : orig.call(browserGlobals.document, id);
      let prevented = 0;
      try {
        w.showTransferContextMenu({
          preventDefault() {
            prevented++;
          },
          stopPropagation() {},
          clientX: 1,
          clientY: 1,
        });
      } finally {
        browserGlobals.document.getElementById = orig;
      }
      assertEqual(prevented, 1);
    });
  });

  /* ---------------------------------------------------------------- */
  // Shared helpers for the sections below
  function progressBar() {
    const bar = browserGlobals.document.getElementById('transferProgress');
    const parts = {};
    ['fill', 'text', 'speed', 'eta', 'stats', 'loss'].forEach((k) => {
      parts[k] = createMockElement('progress-' + k);
    });
    const map = {
      '.progress-fill': parts.fill,
      '.progress-text': parts.text,
      '.progress-speed': parts.speed,
      '.progress-eta': parts.eta,
      '.progress-stats': parts.stats,
      '.progress-loss': parts.loss,
    };
    bar.querySelector = (sel) => map[sel] || null;
    return { bar, parts };
  }
  function callsTo(prefix) {
    return getFetchCalls().filter((c) => c.url.startsWith(prefix));
  }
  function b64(text) {
    return Buffer.from(text, 'utf8').toString('base64');
  }
  function fetchRejectingFor(fragment, err) {
    global.fetch = (url, opts) => {
      if (!url.includes(fragment)) return browserGlobals.fetch(url, opts);
      getFetchCalls().push({ url, options: opts });
      return Promise.reject(err);
    };
  }
  function addToolbar() {
    // closeTab() hides the toolbar of the last closed tab
    const bar = browserGlobals.document.getElementById('editorToolbarMock');
    bar.classList.add('editor-toolbar');
    return bar;
  }
  function spyCreateElement() {
    const created = [];
    const orig = browserGlobals.document.createElement;
    browserGlobals.document.createElement = function (tag) {
      const el = orig.call(browserGlobals.document, tag);
      created.push(el);
      return el;
    };
    return {
      created,
      restore: () => {
        browserGlobals.document.createElement = orig;
      },
    };
  }
  function stubPrompt(value) {
    const calls = [];
    const orig = global.prompt;
    global.prompt = (msg, def) => {
      calls.push([msg, def]);
      return value;
    };
    return {
      calls,
      restore: () => {
        global.prompt = orig;
      },
    };
  }
  function stubConfirm(answers) {
    const asked = [];
    const orig = global.confirm;
    global.confirm = (msg) => {
      asked.push(msg);
      return answers.length ? answers.shift() : true;
    };
    return {
      asked,
      restore: () => {
        global.confirm = orig;
      },
    };
  }
  async function enterDir(path) {
    resetMocks();
    browserGlobals.document.getElementById('devicePath').value = path;
    setFetchResponse('/api/transfer/list', { success: true, entries: [] });
    await w.refreshDeviceFiles();
    getFetchCalls().length = 0;
  }
  function textTab(id, extra) {
    const tab = Object.assign(
      {
        id,
        type: 'textfile',
        title: 'note.txt',
        remotePath: '/data/note.txt',
        originalContent: 'old',
        dirty: false,
        closable: true,
      },
      extra || {},
    );
    w.FPBState.editorTabs = [tab];
    return tab;
  }

  /* ---------------------------------------------------------------- */
  describe('updateTabDirtyState (DOM)', () => {
    function withTab() {
      const dot = createMockElement('dot');
      const close = createMockElement('close');
      const tabEl = createMockElement('tab');
      tabEl.querySelector = (sel) =>
        sel === '.tab-dirty-indicator'
          ? dot
          : sel === '.tab-close'
            ? close
            : null;
      tabEl.setAttribute('data-tab', 't1');
      const orig = browserGlobals.document.querySelectorAll;
      browserGlobals.document.querySelectorAll = (sel) =>
        sel === '.editor-tabs-header .tab'
          ? [tabEl]
          : orig.call(browserGlobals.document, sel);
      return { dot, close };
    }

    it('marks the tab dirty: dot visible, close button flagged', () => {
      const { dot, close } = withTab();
      w.FPBState.editorTabs = [{ id: 't1', dirty: false }];
      w.updateTabDirtyState('t1', true);
      assertTrue(w.FPBState.editorTabs[0].dirty);
      assertEqual(dot.style.display, 'inline');
      assertTrue(close.classList.contains('dirty'));
      w.FPBState.editorTabs = [];
    });

    it('clears the dirty marks again', () => {
      const { dot, close } = withTab();
      w.FPBState.editorTabs = [{ id: 't1', dirty: true }];
      close.classList.add('dirty');
      w.updateTabDirtyState('t1', false);
      assertFalse(w.FPBState.editorTabs[0].dirty);
      assertEqual(dot.style.display, 'none');
      assertFalse(close.classList.contains('dirty'));
      w.FPBState.editorTabs = [];
    });

    it('ignores unknown tab ids', () => {
      w.FPBState.editorTabs = [{ id: 'other', dirty: false }];
      w.updateTabDirtyState('missing', true);
      assertFalse(w.FPBState.editorTabs[0].dirty);
      w.FPBState.editorTabs = [];
    });
  });

  /* ---------------------------------------------------------------- */
  describe('openDeviceTextFile success path', () => {
    async function openOk(content, name) {
      const ace = installAce();
      newTerm();
      w.FPBState.isConnected = true;
      w.FPBState.editorTabs = [];
      setFetchResponse('/api/transfer/stat', {
        success: true,
        stat: { size: content.length },
      });
      setFetchResponse('/api/transfer/download', {
        _stream: [
          sse({
            type: 'progress',
            downloaded: 4,
            total: content.length,
            percent: 50,
            speed: 10,
            eta: 1,
            stats: { packet_loss_rate: 1.5, retry_count: 2 },
          }),
          sse({
            type: 'result',
            success: true,
            data: b64(content),
            size: content.length,
          }),
        ],
      });
      await w.openDeviceTextFile('/data/' + name, name);
      return ace;
    }

    it('creates the tab, the DOM nodes and an editor holding the text', async () => {
      const { parts } = progressBar();
      const ace = await openOk('print(1)\n', 'run.py');
      try {
        const tab = w.FPBState.editorTabs[0];
        assertEqual(tab.id, 'textfile__data_run_py');
        assertEqual(tab.type, 'textfile');
        assertEqual(tab.title, 'run.py');
        assertEqual(tab.remotePath, '/data/run.py');
        assertEqual(tab.originalContent, 'print(1)\n');
        assertFalse(tab.dirty);
        const header =
          browserGlobals.document.getElementById('editorTabsHeader');
        const div = header.children[0];
        assertEqual(div.getAttribute('data-tab'), tab.id);
        assertContains(div.innerHTML, 'run.py');
        const content = browserGlobals.document.querySelector(
          '.editor-tabs-content',
        );
        assertEqual(content.children[0].id, 'tabContent_' + tab.id);
        assertContains(content.children[0].innerHTML, '/data/run.py');
        assertEqual(w.FPBState.activeEditorTab, tab.id);
        const ed = w.FPBState.aceEditors.get(tab.id);
        assertEqual(ed.getValue(), 'print(1)\n');
        assertEqual(ed.session._mode, 'ace/mode/python');
        assertContains(parts.text.textContent, '50.0% (4 B/9 B)');
        assertContains(parts.loss.textContent, 'Loss: 1.5%');
        assertContains(parts.loss.textContent, 'Retries: 2');
        assertContains(outText(w.FPBState.toolTerminal), 'run.py (9 B)');
      } finally {
        ace.restore();
        cleanupTabs();
      }
    });

    it('editor changes toggle the dirty flag and Ctrl+S saves to the device', async () => {
      const ace = await openOk('abc', 'a.txt');
      try {
        const tab = w.FPBState.editorTabs[0];
        const ed = ace.made[0];
        ed.setValue('abcd');
        ed._handlers.change();
        assertTrue(tab.dirty);
        ed._handlers.change();
        assertTrue(tab.dirty);
        ed.setValue('abc');
        ed._handlers.change();
        assertFalse(tab.dirty);
        assertEqual(ed._command.name, 'saveToDevice');
        assertEqual(ed._command.bindKey.win, 'Ctrl-S');
        ed.setValue('saved text');
        setFetchResponse('/api/transfer/upload', {
          _stream: [sse({ type: 'result', success: true })],
        });
        getFetchCalls().length = 0;
        ed._command.exec();
        await flush();
        const up = callsTo('/api/transfer/upload');
        assertEqual(up.length, 1);
        assertEqual(up[0].options.body.get('remote_path'), '/data/a.txt');
        assertEqual(tab.originalContent, 'saved text');
      } finally {
        ace.restore();
        cleanupTabs();
      }
    });

    it('tab click activates it and middle click closes it', async () => {
      const ace = await openOk('x', 'm.txt');
      addToolbar();
      try {
        const tab = w.FPBState.editorTabs[0];
        const div =
          browserGlobals.document.getElementById('editorTabsHeader')
            .children[0];
        w.FPBState.activeEditorTab = null;
        div.onclick();
        assertEqual(w.FPBState.activeEditorTab, tab.id);
        let prevented = 0;
        div.onmousedown({
          button: 0,
          preventDefault: () => prevented++,
          stopPropagation() {},
        });
        assertEqual(w.FPBState.editorTabs.length, 1);
        assertEqual(prevented, 0);
        div.onmousedown({
          button: 1,
          preventDefault: () => prevented++,
          stopPropagation() {},
        });
        assertEqual(prevented, 1);
        assertEqual(w.FPBState.editorTabs.length, 0);
        assertFalse(w.FPBState.aceEditors.has(tab.id));
      } finally {
        ace.restore();
        cleanupTabs();
      }
    });

    it('a second open of the same file reuses the tab', async () => {
      const ace = await openOk('x', 'r.txt');
      try {
        getFetchCalls().length = 0;
        await w.openDeviceTextFile('/data/r.txt', 'r.txt');
        assertEqual(w.FPBState.editorTabs.length, 1);
        assertEqual(getFetchCalls().length, 0);
      } finally {
        ace.restore();
        cleanupTabs();
      }
    });

    it('large file: choosing download saves it locally and restores the selection', async () => {
      const term = newTerm();
      w.FPBState.isConnected = true;
      w.FPBState.editorTabs = [];
      const conf = stubConfirm([true]);
      const made = spyCreateElement();
      setFetchResponse('/api/transfer/stat', {
        success: true,
        stat: { size: 500000 },
      });
      setFetchResponse('/api/transfer/download', {
        _stream: [
          sse({ type: 'result', success: true, data: b64('zz'), size: 2 }),
        ],
      });
      w.transferSelectedFiles = [{ path: '/keep', type: 'file' }];
      try {
        await w.openDeviceTextFile('/data/big.log', 'big.log');
      } finally {
        conf.restore();
        made.restore();
      }
      assertEqual(conf.asked.length, 1);
      assertContains(conf.asked[0], 'big.log');
      const dl = callsTo('/api/transfer/download');
      assertEqual(JSON.parse(dl[0].options.body).remote_path, '/data/big.log');
      assertTrue(
        made.created.some(
          (el) => el.tagName === 'A' && el.download === 'big.log',
        ),
      );
      assertEqual(w.FPBState.editorTabs.length, 0);
      assertDeepEqual(w.transferSelectedFiles, [
        { path: '/keep', type: 'file' },
      ]);
      assertContains(outText(term), 'Download complete: big.log');
      cleanupTabs();
    });

    it('large file: declining the download but forcing open loads it', async () => {
      const ace = installAce();
      newTerm();
      w.FPBState.isConnected = true;
      w.FPBState.editorTabs = [];
      const conf = stubConfirm([false, true]);
      setFetchResponse('/api/transfer/stat', {
        success: true,
        stat: { size: 200000 },
      });
      setFetchResponse('/api/transfer/download', {
        _stream: [
          sse({ type: 'result', success: true, data: b64('big'), size: 3 }),
        ],
      });
      try {
        await w.openDeviceTextFile('/data/big.txt', 'big.txt');
        assertEqual(conf.asked.length, 2);
        assertEqual(w.FPBState.editorTabs.length, 1);
        assertEqual(w.FPBState.editorTabs[0].originalContent, 'big');
      } finally {
        conf.restore();
        ace.restore();
        cleanupTabs();
      }
    });

    it('logs an open error when the download request fails', async () => {
      const term = newTerm();
      w.FPBState.isConnected = true;
      w.FPBState.editorTabs = [];
      setFetchResponse('/api/transfer/stat', {
        success: true,
        stat: { size: 5 },
      });
      fetchRejectingFor('/api/transfer/download', new Error('link dropped'));
      await w.openDeviceTextFile('/data/e.txt', 'e.txt');
      assertContains(outText(term), 'Open error: Error: link dropped');
      assertEqual(w.FPBState.editorTabs.length, 0);
      cleanupTabs();
    });
  });

  /* ---------------------------------------------------------------- */
  describe('saveDeviceTextFile / refreshTextFileTab', () => {
    function withEditor(id, text) {
      const ed = createMockAceEditor();
      ed.setValue(text);
      w.FPBState.aceEditors.set(id, ed);
      return ed;
    }

    it('uploads the editor content under the tab file name', async () => {
      const term = newTerm();
      const { parts } = progressBar();
      w.FPBState.isConnected = true;
      const tab = textTab('textfile_s1', { dirty: true });
      withEditor('textfile_s1', 'fresh content');
      setFetchResponse('/api/transfer/upload', {
        _stream: [
          sse({
            type: 'progress',
            uploaded: 6,
            total: 13,
            percent: 46.2,
            speed: 1,
            eta: 1,
          }),
          sse({ type: 'result', success: true }),
        ],
      });
      await w.saveDeviceTextFile('textfile_s1');
      const up = callsTo('/api/transfer/upload');
      assertEqual(up.length, 1);
      assertEqual(up[0].options.body.get('remote_path'), '/data/note.txt');
      const sent = up[0].options.body.get('file');
      assertEqual(sent.name, 'note.txt');
      assertEqual(await sent.text(), 'fresh content');
      assertEqual(tab.originalContent, 'fresh content');
      assertFalse(tab.dirty);
      assertContains(parts.text.textContent, '46.2% (6 B/13 B)');
      assertContains(outText(term), 'Saved: note.txt');
      cleanupTabs();
    });

    it('keeps the tab dirty and logs when the device refuses', async () => {
      const term = newTerm();
      w.FPBState.isConnected = true;
      const tab = textTab('textfile_s2', { dirty: true });
      withEditor('textfile_s2', 'edited');
      setFetchResponse('/api/transfer/upload', {
        _stream: [sse({ type: 'result', success: false, error: 'disk full' })],
      });
      await w.saveDeviceTextFile('textfile_s2');
      assertEqual(tab.originalContent, 'old');
      assertTrue(tab.dirty);
      assertContains(outText(term), 'Save failed: disk full');
      cleanupTabs();
    });

    it('logs the exception when the request throws', async () => {
      const term = newTerm();
      w.FPBState.isConnected = true;
      textTab('textfile_s3');
      withEditor('textfile_s3', 'x');
      fetchRejectingFor('/api/transfer/upload', new Error('socket closed'));
      await w.saveDeviceTextFile('textfile_s3');
      assertContains(outText(term), 'Save failed: socket closed');
      cleanupTabs();
    });

    it('refresh reloads the content into the editor and clears dirty', async () => {
      const term = newTerm();
      const { parts } = progressBar();
      w.FPBState.isConnected = true;
      const tab = textTab('textfile_r1', { dirty: true });
      const ed = withEditor('textfile_r1', 'local edit');
      const conf = stubConfirm([true]);
      setFetchResponse('/api/transfer/download', {
        _stream: [
          sse({ type: 'progress', downloaded: 3, total: 6, percent: 50 }),
          sse({ type: 'result', success: true, data: b64('device'), size: 6 }),
        ],
      });
      try {
        await w.refreshTextFileTab('textfile_r1');
      } finally {
        conf.restore();
      }
      assertContains(conf.asked[0], 'note.txt');
      assertEqual(ed.getValue(), 'device');
      assertEqual(tab.originalContent, 'device');
      assertFalse(tab.dirty);
      assertContains(parts.text.textContent, '50.0% (3 B/6 B)');
      assertContains(outText(term), 'Refreshed: note.txt');
      cleanupTabs();
    });

    it('refresh stops when the user keeps the unsaved edits', async () => {
      newTerm();
      w.FPBState.isConnected = true;
      textTab('textfile_r2', { dirty: true });
      const ed = withEditor('textfile_r2', 'local edit');
      const conf = stubConfirm([false]);
      try {
        await w.refreshTextFileTab('textfile_r2');
      } finally {
        conf.restore();
      }
      assertEqual(callsTo('/api/transfer/download').length, 0);
      assertEqual(ed.getValue(), 'local edit');
      cleanupTabs();
    });

    it('refresh logs an error when the request throws', async () => {
      const term = newTerm();
      w.FPBState.isConnected = true;
      textTab('textfile_r3');
      fetchRejectingFor('/api/transfer/download', new Error('boom'));
      await w.refreshTextFileTab('textfile_r3');
      assertContains(outText(term), 'Refresh error: Error: boom');
      cleanupTabs();
    });
  });

  /* ---------------------------------------------------------------- */
  describe('previewDeviceImage / refreshPreviewTab', () => {
    function previewTab(id, extra) {
      const tab = Object.assign(
        {
          id,
          type: 'preview',
          title: 'pic.png',
          remotePath: '/img/pic.png',
          blobUrl: 'blob:old',
          closable: true,
        },
        extra || {},
      );
      w.FPBState.editorTabs = [tab];
      return tab;
    }

    it('creates a preview tab with the image element', async () => {
      const term = newTerm();
      w.FPBState.isConnected = true;
      w.FPBState.editorTabs = [];
      setFetchResponse('/api/transfer/download', {
        _stream: [
          sse({ type: 'result', success: true, data: 'iVBORw0KGgo=', size: 8 }),
        ],
      });
      await w.previewDeviceImage('/img/pic.png', 'pic.png');
      const tab = w.FPBState.editorTabs[0];
      assertEqual(tab.id, 'preview__img_pic_png');
      assertEqual(tab.type, 'preview');
      assertTrue(tab.blobUrl.startsWith('blob:'));
      const content = browserGlobals.document.querySelector(
        '.editor-tabs-content',
      );
      assertContains(content.children[0].innerHTML, tab.blobUrl);
      assertContains(content.children[0].innerHTML, 'alt="pic.png"');
      assertEqual(w.FPBState.activeEditorTab, tab.id);
      assertContains(outText(term), 'Preview: pic.png');
      cleanupTabs();
    });

    it('the preview tab closes on middle click and activates on click', async () => {
      newTerm();
      w.FPBState.isConnected = true;
      w.FPBState.editorTabs = [];
      setFetchResponse('/api/transfer/download', {
        _stream: [
          sse({ type: 'result', success: true, data: 'iVBORw0KGgo=', size: 8 }),
        ],
      });
      await w.previewDeviceImage('/img/pic.png', 'pic.png');
      addToolbar();
      const tab = w.FPBState.editorTabs[0];
      const div =
        browserGlobals.document.getElementById('editorTabsHeader').children[0];
      w.FPBState.activeEditorTab = null;
      div.onclick();
      assertEqual(w.FPBState.activeEditorTab, tab.id);
      let prevented = 0;
      div.onmousedown({
        button: 1,
        preventDefault: () => prevented++,
        stopPropagation() {},
      });
      assertEqual(prevented, 1);
      assertEqual(w.FPBState.editorTabs.length, 0);
      cleanupTabs();
    });

    it('LVGL image: converts through the backend and opens the PNG', async () => {
      newTerm();
      w.FPBState.isConnected = true;
      w.FPBState.editorTabs = [];
      setFetchResponse('/api/transfer/download', {
        _stream: [
          sse({ type: 'result', success: true, data: 'AAEC', size: 3 }),
        ],
      });
      setFetchResponse('/api/convert/lvgl-to-png', {
        success: true,
        data: 'iVBORw0KGgo=',
      });
      await w.previewDeviceImage('/img/a.bin', 'a.bin', true);
      const conv = callsTo('/api/convert/lvgl-to-png')[0];
      assertEqual(JSON.parse(conv.options.body).data, 'AAEC');
      assertEqual(w.FPBState.editorTabs.length, 1);
      assertEqual(w.FPBState.editorTabs[0].type, 'preview');
      cleanupTabs();
    });

    it('LVGL image: offers the installer page when the converter is missing', async () => {
      newTerm();
      w.FPBState.isConnected = true;
      w.FPBState.editorTabs = [];
      setFetchResponse('/api/transfer/download', {
        _stream: [
          sse({ type: 'result', success: true, data: 'AAEC', size: 3 }),
        ],
      });
      setFetchResponse('/api/convert/lvgl-to-png', {
        success: false,
        error: 'icu tool not installed',
      });
      const opened = [];
      w.open = (...a) => opened.push(a);
      const conf = stubConfirm([true]);
      try {
        await w.previewDeviceImage('/img/a.bin', 'a.bin', true);
        assertEqual(opened.length, 1);
        assertEqual(opened[0][1], '_blank');
        assertContains(opened[0][0], 'https://');
        conf.asked.length = 0;
        conf.restore();
        const no = stubConfirm([false]);
        try {
          await w.previewDeviceImage('/img/a.bin', 'a.bin', true);
          assertEqual(no.asked.length, 1);
        } finally {
          no.restore();
        }
        assertEqual(opened.length, 1);
        assertEqual(w.FPBState.editorTabs.length, 0);
      } finally {
        delete w.open;
        cleanupTabs();
      }
    });

    it('logs a preview error when the request throws', async () => {
      const term = newTerm();
      w.FPBState.isConnected = true;
      w.FPBState.editorTabs = [];
      fetchRejectingFor('/api/transfer/download', new Error('no route'));
      await w.previewDeviceImage('/img/pic.png', 'pic.png');
      assertContains(outText(term), 'Preview error: Error: no route');
      assertEqual(w.FPBState.editorTabs.length, 0);
      cleanupTabs();
    });

    it('refresh swaps the image source and revokes the old blob URL', async () => {
      newTerm();
      w.FPBState.isConnected = true;
      const tab = previewTab('preview_r1');
      const img = createMockElement('img');
      const holder = browserGlobals.document.getElementById(
        'tabContent_preview_r1',
      );
      holder.querySelector = (sel) => (sel === 'img' ? img : null);
      const revoked = [];
      const origRevoke = URL.revokeObjectURL;
      URL.revokeObjectURL = (u) => revoked.push(u);
      setFetchResponse('/api/transfer/download', {
        _stream: [
          sse({ type: 'progress', downloaded: 2, total: 8, percent: 25 }),
          sse({ type: 'result', success: true, data: 'iVBORw0KGgo=', size: 8 }),
        ],
      });
      try {
        await w.refreshPreviewTab('preview_r1');
      } finally {
        URL.revokeObjectURL = origRevoke;
      }
      assertDeepEqual(revoked, ['blob:old']);
      assertTrue(tab.blobUrl.startsWith('blob:'));
      assertEqual(img.src, tab.blobUrl);
      cleanupTabs();
    });

    it('refresh logs an error when the request throws', async () => {
      const term = newTerm();
      w.FPBState.isConnected = true;
      previewTab('preview_r2');
      fetchRejectingFor('/api/transfer/download', new Error('gone'));
      await w.refreshPreviewTab('preview_r2');
      assertContains(outText(term), 'Refresh error: Error: gone');
      cleanupTabs();
    });

    it('convertLvglToPng reports an exception message', async () => {
      const r = await w.convertLvglToPng({});
      assertFalse(r.success);
      assertContains(r.error, 'arrayBuffer');
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Folder upload flow', () => {
    function fileOf(name, text) {
      return new File([text], name);
    }

    it('creates parent directories once, uploads each file and refreshes', async () => {
      const term = newTerm();
      await enterDir('/');
      const { parts } = progressBar();
      setFetchResponse('/api/transfer/mkdir', { success: true });
      setFetchResponse('/api/transfer/upload', {
        _stream: [
          sse({
            type: 'progress',
            uploaded: 3,
            total: 3,
            percent: 100,
            speed: 5,
            eta: 0,
          }),
          sse({ type: 'result', success: true }),
        ],
      });
      const files = [
        { file: fileOf('a.txt', 'aaa'), relativePath: 'a.txt' },
        { file: fileOf('b.txt', 'bbbb'), relativePath: 'sub/b.txt' },
        { file: fileOf('c.txt', 'cc'), relativePath: 'sub/c.txt' },
      ];
      await w.uploadFolderFiles(files, '/proj', 'proj');
      const mk = callsTo('/api/transfer/mkdir').map(
        (c) => JSON.parse(c.options.body).path,
      );
      assertDeepEqual(mk, ['/proj', '/proj/sub']);
      const up = callsTo('/api/transfer/upload').map((c) =>
        c.options.body.get('remote_path'),
      );
      assertDeepEqual(up, [
        '/proj/a.txt',
        '/proj/sub/b.txt',
        '/proj/sub/c.txt',
      ]);
      assertContains(parts.text.textContent, 'Folder: ');
      assertContains(outText(term), 'Folder upload complete: proj (3/3 files');
      assertTrue(callsTo('/api/transfer/list').length >= 1);
      cleanupTabs();
    });

    it('counts a rejected file but continues with the next one', async () => {
      const term = newTerm();
      await enterDir('/');
      setFetchResponse('/api/transfer/mkdir', { success: true });
      let n = 0;
      global.fetch = (url, opts) => {
        if (url === '/api/transfer/upload') {
          n++;
          if (n === 1) {
            return Promise.resolve({
              ok: true,
              status: 200,
              headers: { get: () => 'text/event-stream' },
              body: {
                getReader: () => {
                  let sent = false;
                  return {
                    read: async () => {
                      if (sent) return { done: true };
                      sent = true;
                      return {
                        done: false,
                        value: new TextEncoder().encode(
                          sse({
                            type: 'result',
                            success: false,
                            error: 'no space',
                          }),
                        ),
                      };
                    },
                  };
                },
              },
            });
          }
          return Promise.reject(new Error('socket reset'));
        }
        return browserGlobals.fetch(url, opts);
      };
      await w.uploadFolderFiles(
        [
          { file: fileOf('a', 'a'), relativePath: 'a' },
          { file: fileOf('b', 'b'), relativePath: 'b' },
        ],
        '/d',
        'd',
      );
      const text = outText(term);
      assertContains(text, 'Failed to upload a: no space');
      assertContains(text, 'Upload error for b: Error: socket reset');
      assertContains(text, 'Folder upload complete: d (0/2 files');
      cleanupTabs();
    });

    it('stops and skips the refresh when the upload is cancelled', async () => {
      const term = newTerm();
      await enterDir('/');
      setFetchResponse('/api/transfer/mkdir', { success: true });
      fetchRejectingFor('/api/transfer/upload', abortError());
      await w.uploadFolderFiles(
        [
          { file: fileOf('a', 'a'), relativePath: 'a' },
          { file: fileOf('b', 'b'), relativePath: 'b' },
        ],
        '/d',
        'd',
      );
      assertContains(outText(term), 'Folder upload cancelled');
      // Only the first file was attempted
      assertEqual(callsTo('/api/transfer/upload').length, 1);
      assertEqual(callsTo('/api/transfer/list').length, 0);
      cleanupTabs();
    });

    it('an empty dropped folder is only created', async () => {
      const term = newTerm();
      await enterDir('/');
      setFetchResponse('/api/transfer/mkdir', { success: true });
      const dirEntry = {
        name: 'empty',
        isDirectory: true,
        createReader: () => ({ readEntries: (ok) => ok([]) }),
      };
      await w.uploadFolderEntry(dirEntry, '/');
      assertContains(outText(term), 'Folder is empty: empty');
      assertEqual(
        JSON.parse(callsTo('/api/transfer/mkdir')[0].options.body).path,
        '/empty',
      );
      cleanupTabs();
    });

    it('uploadFolderToDevice groups the picked files by top folder', async () => {
      newTerm();
      await enterDir('/data');
      w.FPBState.isConnected = true;
      const spy = spyCreateElement();
      setFetchResponse('/api/transfer/mkdir', { success: true });
      setFetchResponse('/api/transfer/upload', {
        _stream: [sse({ type: 'result', success: true })],
      });
      let clicked = 0;
      try {
        await w.uploadFolderToDevice();
      } finally {
        spy.restore();
      }
      const input = spy.created.find((el) => el.tagName === 'INPUT');
      assertTrue(input.webkitdirectory);
      assertEqual(input.type, 'file');
      assertTrue(typeof input.onchange === 'function');
      const mk = (name, rel) => {
        const f = fileOf(name, 'x');
        if (rel) Object.defineProperty(f, 'webkitRelativePath', { value: rel });
        return f;
      };
      input.files = [
        mk('a.txt', 'one/a.txt'),
        mk('b.txt', 'one/deep/b.txt'),
        mk('c.txt', 'two/c.txt'),
        mk('stray.txt', ''),
      ];
      await input.onchange();
      const up = callsTo('/api/transfer/upload').map((c) =>
        c.options.body.get('remote_path'),
      );
      assertDeepEqual(up, [
        '/data/one/a.txt',
        '/data/one/deep/b.txt',
        '/data/two/c.txt',
      ]);
      const before = getFetchCalls().length;
      input.files = [];
      await input.onchange();
      assertEqual(getFetchCalls().length, before);
      assertEqual(clicked, 0);
      cleanupTabs();
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Upload / download UI handlers', () => {
    it('uploadToDevice uploads each picked file below the current directory', async () => {
      const term = newTerm();
      await enterDir('/data');
      w.FPBState.isConnected = true;
      const spy = spyCreateElement();
      try {
        await w.uploadToDevice();
      } finally {
        spy.restore();
      }
      const input = spy.created.find((el) => el.tagName === 'INPUT');
      assertTrue(input.multiple);
      assertEqual(input.type, 'file');
      setFetchResponse('/api/transfer/upload', {
        _stream: [
          sse({
            type: 'result',
            success: true,
            avg_speed: 2048,
            stats: { retry_count: 2 },
          }),
        ],
      });
      input.files = [new File(['1'], 'one.bin'), new File(['2'], 'two.bin')];
      await input.onchange();
      const up = callsTo('/api/transfer/upload').map((c) =>
        c.options.body.get('remote_path'),
      );
      assertDeepEqual(up, ['/data/one.bin', '/data/two.bin']);
      assertContains(
        outText(term),
        'Upload complete: /data/one.bin (2.0 KB/s) [retries: 2]',
      );
      input.files = null;
      const before = getFetchCalls().length;
      await input.onchange();
      assertEqual(getFetchCalls().length, before);
      cleanupTabs();
    });

    it('uploadDroppedFile reports a cancelled upload', async () => {
      const term = newTerm();
      await enterDir('/');
      fetchRejectingFor('/api/transfer/upload', abortError());
      await w.uploadDroppedFile(new File(['1'], 'c.bin'));
      assertContains(outText(term), 'Upload cancelled: c.bin');
      cleanupTabs();
    });

    it('uploadDroppedFile alerts with the message of a thrown error', async () => {
      const term = newTerm();
      const box = captureAlert();
      await enterDir('/');
      fetchRejectingFor('/api/transfer/upload', new Error('wire cut'));
      try {
        await w.uploadDroppedFile(new File(['1'], 'e.bin'));
      } finally {
        box.restore();
      }
      assertContains(outText(term), 'Upload error: Error: wire cut');
      assertEqual(box.messages.length, 1);
      assertContains(box.messages[0], 'e.bin');
      assertContains(box.messages[0], 'wire cut');
      cleanupTabs();
    });

    it('handleDrop falls back to plain files when no entries are offered', async () => {
      newTerm();
      await enterDir('/');
      w.FPBState.isConnected = true;
      setFetchResponse('/api/transfer/upload', {
        _stream: [sse({ type: 'result', success: true })],
      });
      await w.handleDrop({
        dataTransfer: {
          items: [],
          files: [new File(['1'], 'p.bin'), new File(['2'], 'q.bin')],
        },
      });
      const up = callsTo('/api/transfer/upload').map((c) =>
        c.options.body.get('remote_path'),
      );
      assertDeepEqual(up, ['/p.bin', '/q.bin']);
      cleanupTabs();
    });

    function selectFiles(list) {
      w.transferSelectedFiles = list;
    }

    it('downloadFromDevice refuses folders with an alert', async () => {
      newTerm();
      w.FPBState.isConnected = true;
      const box = captureAlert();
      selectFiles([
        { path: '/d', type: 'dir' },
        { path: '/f', type: 'file' },
      ]);
      try {
        await w.downloadFromDevice();
      } finally {
        box.restore();
      }
      assertEqual(box.messages.length, 1);
      assertContains(box.messages[0], 'Folder download');
      assertEqual(callsTo('/api/transfer/download').length, 0);
      cleanupTabs();
    });

    it('downloadFromDevice with nothing selected logs an error', async () => {
      const term = newTerm();
      w.FPBState.isConnected = true;
      selectFiles([]);
      await w.downloadFromDevice();
      assertContains(outText(term), 'Please select file(s) to download');
      assertEqual(callsTo('/api/transfer/download').length, 0);
      cleanupTabs();
    });

    it('downloadFromDevice saves each file under its own name with a counter', async () => {
      const term = newTerm();
      w.FPBState.isConnected = true;
      const spy = spyCreateElement();
      const urls = [];
      const origCreate = URL.createObjectURL;
      const origRevoke = URL.revokeObjectURL;
      URL.createObjectURL = (b) => {
        urls.push(b.size);
        return 'blob:x' + urls.length;
      };
      const revoked = [];
      URL.revokeObjectURL = (u) => revoked.push(u);
      setFetchResponse('/api/transfer/download', {
        _stream: [
          sse({ type: 'progress', downloaded: 1, total: 2, percent: 50 }),
          sse({
            type: 'result',
            success: true,
            data: b64('hi'),
            size: 2,
            avg_speed: 1500,
            stats: { crc_errors: 1 },
          }),
        ],
      });
      selectFiles([
        { path: '/data/one.txt', type: 'file' },
        { path: '/data/two.txt', type: 'file' },
      ]);
      try {
        await w.downloadFromDevice();
      } finally {
        spy.restore();
        URL.createObjectURL = origCreate;
        URL.revokeObjectURL = origRevoke;
      }
      const anchors = spy.created.filter((el) => el.tagName === 'A');
      assertDeepEqual(
        anchors.map((a) => a.download),
        ['one.txt', 'two.txt'],
      );
      assertDeepEqual(
        anchors.map((a) => a.href),
        ['blob:x1', 'blob:x2'],
      );
      assertDeepEqual(urls, [2, 2]);
      assertDeepEqual(revoked, ['blob:x1', 'blob:x2']);
      const text = outText(term);
      assertContains(text, '[1/2] Starting download: /data/one.txt');
      assertContains(
        text,
        '[2/2] Download complete: two.txt (1.5 KB/s) [CRC errors: 1]',
      );
      assertEqual(
        browserGlobals.document.getElementById('transferCancelBtn').style
          .display,
        'none',
      );
      cleanupTabs();
    });

    it('downloadFromDevice stops the batch when a download is cancelled', async () => {
      const term = newTerm();
      w.FPBState.isConnected = true;
      fetchRejectingFor('/api/transfer/download', abortError());
      selectFiles([
        { path: '/a', type: 'file' },
        { path: '/b', type: 'file' },
      ]);
      await w.downloadFromDevice();
      assertEqual(callsTo('/api/transfer/download').length, 1);
      assertContains(outText(term), '[1/2] Download cancelled: a');
      cleanupTabs();
    });

    it('downloadFromDevice alerts on a failed download', async () => {
      const term = newTerm();
      const box = captureAlert();
      w.FPBState.isConnected = true;
      setFetchResponse('/api/transfer/download', {
        _stream: [
          sse({
            type: 'result',
            success: false,
            error: 'read error',
            stats: { retry_count: 3 },
          }),
        ],
      });
      selectFiles([{ path: '/a.bin', type: 'file' }]);
      try {
        await w.downloadFromDevice();
      } finally {
        box.restore();
      }
      assertContains(outText(term), 'Download failed: read error');
      assertEqual(box.messages.length, 1);
      assertContains(box.messages[0], 'a.bin');
      assertContains(box.messages[0], 'Retries: 3');
      cleanupTabs();
    });

    it('downloadFromDevice alerts with the message of a thrown error', async () => {
      const term = newTerm();
      const box = captureAlert();
      w.FPBState.isConnected = true;
      fetchRejectingFor('/api/transfer/download', new Error('wire cut'));
      selectFiles([{ path: '/a.bin', type: 'file' }]);
      try {
        await w.downloadFromDevice();
      } finally {
        box.restore();
      }
      assertContains(outText(term), 'Download error: Error: wire cut');
      assertContains(box.messages[0], 'wire cut');
      cleanupTabs();
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Delete / mkdir / rename handlers', () => {
    it('deleteFromDevice with nothing selected logs an error', async () => {
      const term = newTerm();
      w.FPBState.isConnected = true;
      w.transferSelectedFiles = [];
      await w.deleteFromDevice();
      assertContains(outText(term), 'Please select a file to delete');
      assertEqual(callsTo('/api/transfer/delete').length, 0);
      cleanupTabs();
    });

    it('deleteFromDevice does nothing when the confirmation is declined', async () => {
      newTerm();
      w.FPBState.isConnected = true;
      w.transferSelectedFiles = [{ path: '/a', type: 'file' }];
      const conf = stubConfirm([false]);
      try {
        await w.deleteFromDevice();
      } finally {
        conf.restore();
      }
      assertEqual(conf.asked.length, 1);
      assertContains(conf.asked[0], '/a');
      assertEqual(callsTo('/api/transfer/delete').length, 0);
      cleanupTabs();
    });

    it('createDeviceDir builds the path from the current directory', async () => {
      newTerm();
      await enterDir('/data');
      w.FPBState.isConnected = true;
      const p = stubPrompt('newdir');
      setFetchResponse('/api/transfer/mkdir', { success: true });
      try {
        await w.createDeviceDir();
      } finally {
        p.restore();
      }
      const mk = callsTo('/api/transfer/mkdir');
      assertEqual(JSON.parse(mk[0].options.body).path, '/data/newdir');
      assertTrue(callsTo('/api/transfer/list').length >= 1);
      cleanupTabs();
    });

    it('createDeviceDir at the root and without refresh on failure', async () => {
      newTerm();
      await enterDir('/');
      w.FPBState.isConnected = true;
      const p = stubPrompt('top');
      setFetchResponse('/api/transfer/mkdir', {
        success: false,
        error: 'exists',
      });
      try {
        await w.createDeviceDir();
      } finally {
        p.restore();
      }
      assertEqual(
        JSON.parse(callsTo('/api/transfer/mkdir')[0].options.body).path,
        '/top',
      );
      assertEqual(callsTo('/api/transfer/list').length, 0);
      cleanupTabs();
    });

    it('createDeviceDir ignores an empty name', async () => {
      newTerm();
      w.FPBState.isConnected = true;
      const p = stubPrompt('');
      try {
        await w.createDeviceDir();
      } finally {
        p.restore();
      }
      assertEqual(callsTo('/api/transfer/mkdir').length, 0);
      cleanupTabs();
    });

    it('renameOnDevice renames inside the parent directory and refreshes', async () => {
      newTerm();
      await enterDir('/data');
      w.FPBState.isConnected = true;
      w.transferSelectedFiles = [{ path: '/data/old.txt', type: 'file' }];
      const p = stubPrompt('new.txt');
      setFetchResponse('/api/transfer/rename', { success: true });
      try {
        await w.renameOnDevice();
      } finally {
        p.restore();
      }
      assertEqual(p.calls[0][1], 'old.txt');
      const body = JSON.parse(callsTo('/api/transfer/rename')[0].options.body);
      assertDeepEqual(body, {
        old_path: '/data/old.txt',
        new_path: '/data/new.txt',
      });
      assertTrue(callsTo('/api/transfer/list').length >= 1);
      cleanupTabs();
    });

    it('renameOnDevice at the root', async () => {
      newTerm();
      await enterDir('/');
      w.FPBState.isConnected = true;
      w.transferSelectedFiles = [{ path: '/old', type: 'dir' }];
      const p = stubPrompt('fresh');
      setFetchResponse('/api/transfer/rename', { success: true });
      try {
        await w.renameOnDevice();
      } finally {
        p.restore();
      }
      const body = JSON.parse(callsTo('/api/transfer/rename')[0].options.body);
      assertDeepEqual(body, { old_path: '/old', new_path: '/fresh' });
      cleanupTabs();
    });

    it('renameOnDevice does nothing when the name is unchanged', async () => {
      newTerm();
      w.FPBState.isConnected = true;
      w.transferSelectedFiles = [{ path: '/same.txt', type: 'file' }];
      const p = stubPrompt('same.txt');
      try {
        await w.renameOnDevice();
      } finally {
        p.restore();
      }
      assertEqual(callsTo('/api/transfer/rename').length, 0);
      cleanupTabs();
    });

    it('transferLastSelectedItem exposes the Shift-select anchor', () => {
      const item = createMockElement('anchor');
      item.dataset = { path: '/x', type: 'file' };
      w.selectDeviceFile(item, { ctrlKey: true });
      assertEqual(w.transferLastSelectedItem, item);
      w.transferLastSelectedItem = null;
      assertEqual(w.transferLastSelectedItem, null);
      w.transferSelectedFiles = [];
    });
  });
};
