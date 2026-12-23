/*========================================
  FPBInject WebSerial - Static page bootstrap

  Loaded first by the static (no server) build of the workbench:
    1. starts the Python worker (the WebServer itself, py-worker.mjs) and
       puts its page side (ws-host.js) in front of fetch()/EventSource,
       before any workbench module runs;
    2. hides what needs the host (code injection, watch, tutorial);
    3. adds a "choose port" button and reacts to an unplugged device;
    4. adds "Open ELF" to the SYMBOLS panel; the file is kept in IndexedDB
       so it is still there after a reload.
  ========================================*/

(function (root) {
  'use strict';

  const WS = root.FPBWS;
  const doc = root.document;
  const errText = (e) => (e && e.message) || String(e);

  // The worker sits next to this script
  const here =
    (doc.currentScript && doc.currentScript.src) || root.location.href;
  const worker = new root.Worker(new URL('py-worker.mjs', here), {
    type: 'module',
    name: 'fpbinject-python',
  });
  const host = new WS.host.Host(worker);
  WS.host.install(host);
  WS.instance = { host };
  root.FPB_WEBSERIAL = true;
  host.onLog = (text) => root.console.debug(`[python] ${text}`);

  /* Things that need the host. Kept in the page (other modules look them
     up), only hidden. */
  const HIDDEN = [
    '.activity-item[data-section="details-watch"]',
    '.sidebar-section[data-section-id="watch"]',
    '#btn-reinject',
    '.editor-toolbar',
    '#injectProgress',
    '#gdbServerStatus',
    '.status-item:has(#watcherStatus)',
    '#tutorialBtn',
    '#tutorialOverlay',
    // The port list follows plugging in and out by itself
    '#portSelect + button[onclick="refreshPorts()"]',
    // The log file is picked by the browser when recording starts
    '#browseLogFileBtn',
    // "Create Patch" in the symbol context menu
    `#symbolContextMenu .qc-context-item[onclick*="('patch')"]`,
  ];

  const t = (key, fallback) =>
    typeof root.t === 'function' ? root.t(key, fallback) : fallback;

  function addStyle() {
    const style = doc.createElement('style');
    style.id = 'fpbWebSerialStyle';
    style.textContent =
      HIDDEN.map((s) => `html.fpb-webserial ${s}`).join(',\n') +
      ' { display: none !important; }\n' +
      '.ws-badge { margin-left: 8px; padding: 0 6px; font-size: 10px; line-height: 16px;' +
      ' border: 1px solid var(--vscode-focusBorder, #007acc); color: var(--vscode-focusBorder, #007acc); }\n' +
      '.ws-banner { padding: 6px 12px; font-size: 12px; background: var(--vscode-inputValidation-errorBackground, #5a1d1d);' +
      ' color: var(--vscode-foreground, #ccc); border-bottom: 1px solid var(--vscode-inputValidation-errorBorder, #be1100); }\n' +
      '.ws-banner-info { background: var(--vscode-editorInfo-background, #063b49); border-bottom-color: var(--vscode-focusBorder, #007acc); }\n';
    doc.head.appendChild(style);
  }

  function addBadge() {
    const version = doc.getElementById('versionDisplay');
    if (!version || doc.getElementById('wsBadge')) return;
    const badge = doc.createElement('span');
    badge.id = 'wsBadge';
    badge.className = 'ws-badge';
    badge.textContent = 'WebSerial';
    badge.title = t(
      'webserial.badge_title',
      'Browser-only build: the page talks to the serial port itself',
    );
    version.after(badge);
  }

  function addUnsupportedBanner() {
    if (root.navigator && root.navigator.serial) return;
    const banner = doc.createElement('div');
    banner.className = 'ws-banner';
    banner.id = 'wsUnsupported';
    banner.textContent = t(
      'webserial.unsupported',
      'This browser has no Web Serial API. Open the page in Chrome or Edge (version 137 or later) over HTTPS or localhost.',
    );
    doc.body.insertBefore(banner, doc.body.firstChild);
  }

  /** "Starting Python..." until the worker is up; its error if it fails. */
  function addStartBanner() {
    if (host.ready) return;
    const banner = doc.createElement('div');
    banner.className = 'ws-banner ws-banner-info';
    banner.id = 'wsStarting';
    banner.textContent = t(
      'webserial.starting',
      'Starting the FPBInject backend in the browser (first visit downloads about 7 MB)...',
    );
    doc.body.insertBefore(banner, doc.body.firstChild);
    host.whenReady().then(
      () => {
        banner.remove();
        if (typeof root.refreshPorts === 'function') root.refreshPorts();
      },
      (e) => {
        banner.className = 'ws-banner';
        banner.textContent = `${t(
          'webserial.start_failed',
          'The backend could not start in this browser',
        )}: ${errText(e).split('\n')[0]}`;
      },
    );
  }

  /* ---------- port list ----------

     Web Serial only lists ports the user allowed this page to use, and only
     the browser's own chooser can add one. So the list holds the allowed
     ports by name ("CH340 (1A86:7523)"), "+" opens the chooser, the bin
     forgets a port, and Connect with no port opens the chooser itself. The
     list follows plugging and unplugging, so there is no refresh button. */

  const portSelect = () => doc.getElementById('portSelect');

  function makeIconButton(id, icon, title, onClick) {
    const btn = doc.createElement('button');
    btn.id = id;
    btn.type = 'button';
    btn.className = 'vscode-btn icon-only secondary';
    btn.title = title;
    btn.setAttribute('aria-label', title);
    btn.innerHTML = `<i class="codicon ${icon}"></i>`;
    btn.addEventListener('click', onClick);
    return btn;
  }

  function addPortButtons() {
    const select = portSelect();
    if (!select || doc.getElementById('wsPickPort')) return;
    const add = makeIconButton(
      'wsPickPort',
      'codicon-add',
      t('webserial.pick_port', 'Add a serial port'),
      () => pickPort(),
    );
    const forget = makeIconButton(
      'wsForgetPort',
      'codicon-trash',
      t('webserial.forget_port', 'Forget this port'),
      forgetPort,
    );
    const row = select.parentElement;
    row.appendChild(add);
    row.appendChild(forget);
    select.addEventListener('change', updatePortButtons);
    updatePortButtons();
  }

  /** The bin only makes sense for a chosen port, and not while connected. */
  function updatePortButtons() {
    const select = portSelect();
    const forget = doc.getElementById('wsForgetPort');
    if (!select || !forget) return;
    const connected = !!(root.FPBState && root.FPBState.isConnected);
    forget.style.display = select.value && !connected ? '' : 'none';
    select.disabled = connected;
  }

  /**
   * The workbench's refreshPorts(), then: an empty list says how to add a
   * port, and the remembered port is selected when it is still allowed.
   */
  function wrapRefreshPorts() {
    const orig = root.refreshPorts;
    if (typeof orig !== 'function' || orig.__ws) return;
    const wrapped = async function () {
      const select = portSelect();
      const keep = select ? select.value : '';
      await orig.apply(this, arguments);
      if (select) {
        const values = [...select.options].map((o) => o.value).filter(Boolean);
        if (!values.length) {
          select.innerHTML = '';
          const opt = doc.createElement('option');
          opt.value = '';
          opt.textContent = t(
            'webserial.no_ports',
            'No serial ports detected. Click + to add one.',
          );
          select.appendChild(opt);
        } else if (values.includes(keep)) {
          select.value = keep;
        }
      }
      updatePortButtons();
    };
    wrapped.__ws = true;
    root.refreshPorts = wrapped;
  }

  /** Open the browser's chooser; returns the label of the chosen port. */
  async function pickPort() {
    if (!root.navigator || !root.navigator.serial) return '';
    let port;
    try {
      port = await root.navigator.serial.requestPort();
    } catch (e) {
      return ''; // chooser closed without a choice
    }
    await host.refreshPorts();
    const entry = host.ports.find((p) => p.port === port);
    const select = portSelect();
    if (entry && select) select.value = entry.label;
    if (typeof root.refreshPorts === 'function') await root.refreshPorts();
    if (entry && select) select.value = entry.label;
    updatePortButtons();
    return entry ? entry.label : '';
  }

  async function forgetPort() {
    const select = portSelect();
    const label = select && select.value;
    if (!label) return;
    await host.forgetPort(label);
    if (typeof root.refreshPorts === 'function') await root.refreshPorts();
  }

  /** Connect with no port chosen yet: open the chooser first (same click). */
  function wrapToggleConnect() {
    const orig = root.toggleConnect;
    if (typeof orig !== 'function' || orig.__ws) return;
    const wrapped = async function () {
      const state = root.FPBState;
      const select = portSelect();
      if (state && !state.isConnected && select && !select.value) {
        if (!(await pickPort())) return;
      }
      const res = await orig.apply(this, arguments);
      updatePortButtons();
      return res;
    };
    wrapped.__ws = true;
    root.toggleConnect = wrapped;
  }

  /** Keep the port controls in step with connect/disconnect. */
  function wrapConnectionHandlers() {
    ['handleConnected', 'handleDisconnected'].forEach((name) => {
      const orig = root[name];
      if (typeof orig !== 'function' || orig.__ws) return;
      const wrapped = function () {
        const res = orig.apply(this, arguments);
        updatePortButtons();
        return res;
      };
      wrapped.__ws = true;
      root[name] = wrapped;
    });
  }

  /* ---------- ELF file (SYMBOLS panel) ---------- */

  const DB_NAME = 'fpbinject-webserial';
  const DB_STORE = 'files';
  const ELF_KEY = 'elf';

  function withStore(mode, fn) {
    return new Promise((resolve, reject) => {
      if (!root.indexedDB) {
        resolve(null);
        return;
      }
      const open = root.indexedDB.open(DB_NAME, 1);
      open.onupgradeneeded = () => open.result.createObjectStore(DB_STORE);
      open.onerror = () => reject(open.error);
      open.onblocked = () => reject(new Error('IndexedDB is blocked'));
      open.onsuccess = () => {
        const db = open.result;
        // Every way out settles the promise and closes the database: a
        // quota error aborts the transaction without an error event
        const fail = (err) => {
          db.close();
          reject(err || new Error('IndexedDB transaction aborted'));
        };
        let req = null;
        let tx;
        try {
          tx = db.transaction(DB_STORE, mode);
          req = fn(tx.objectStore(DB_STORE));
        } catch (e) {
          fail(e);
          return;
        }
        tx.oncomplete = () => {
          db.close();
          resolve(req ? req.result : null);
        };
        tx.onerror = () => fail(tx.error);
        tx.onabort = () => fail(tx.error);
      };
    });
  }

  // The bytes are kept so the ELF loads even without the file permission;
  // the handle (when there is one) lets the ELF watcher follow rebuilds
  const saveElf = (name, data, handle = null, lastModified = 0) =>
    withStore('readwrite', (s) =>
      s.put({ name, data, handle, lastModified }, ELF_KEY),
    ).catch(() => null);
  const forgetElf = () =>
    withStore('readwrite', (s) => s.delete(ELF_KEY)).catch(() => null);
  const savedElf = () =>
    withStore('readonly', (s) => s.get(ELF_KEY)).catch(() => null);

  function showElfState() {
    const label = doc.getElementById('wsElfName');
    const close = doc.getElementById('wsElfClose');
    if (!label) return;
    const elf = host.elf;
    if (elf) {
      label.textContent = elf.name;
      label.title =
        `${elf.symbolCount} symbols` +
        (elf.buildTime ? `, built ${elf.buildTime}` : '');
      label.style.opacity = '1';
    } else {
      label.textContent = t('webserial.no_elf', 'No ELF loaded');
      label.title = '';
      label.style.opacity = '0.7';
    }
    if (close) close.style.display = elf ? '' : 'none';
    const search = doc.getElementById('symbolSearch');
    if (search && search.value && typeof root.searchSymbols === 'function') {
      root.searchSymbols();
    }
  }

  async function useElf(name, data, persist) {
    try {
      await host.whenReady();
      await host.loadElf(data, name);
    } catch (e) {
      root.alert(
        `${t('webserial.elf_error', 'Cannot read the ELF file')}: ${errText(e)}`,
      );
      return;
    }
    // The panel shows the loaded ELF even if saving the copy fails or hangs
    showElfState();
    if (persist) {
      host.elfSource = null; // a plain file: nothing to watch
      await saveElf(name, data);
    }
  }

  async function onElfFile(file) {
    if (!file) return;
    await useElf(file.name, new Uint8Array(await file.arrayBuffer()), true);
  }

  /** Pick the ELF with a file handle, so it can be re-read after a rebuild. */
  /**
   * Load the ELF from a file handle. The copy in IndexedDB (tens of MB with
   * debug info) is written only when the file changed since it was saved.
   */
  async function onElfHandle(handle, saved = null) {
    try {
      await host.whenReady();
      await host.loadElfHandle(handle);
    } catch (e) {
      root.alert(
        `${t('webserial.elf_error', 'Cannot read the ELF file')}: ${errText(e)}`,
      );
      return;
    }
    showElfState();
    const src = host.elfSource;
    if (!saved || saved.lastModified !== src.lastModified) {
      await saveElf(host.elf.name, host.elf.bytes, handle, src.lastModified);
    }
  }

  async function chooseElf(input) {
    if (typeof root.showOpenFilePicker !== 'function') {
      input.click();
      return;
    }
    let handles;
    try {
      handles = await root.showOpenFilePicker({ multiple: false });
    } catch (e) {
      return; // picker closed
    }
    if (handles && handles[0]) await onElfHandle(handles[0]);
  }

  /** The ELF of the last visit: from its file if still allowed, else the copy. */
  async function restoreElf(rec) {
    if (!rec || host.elf) return;
    if (rec.handle) {
      try {
        if (
          (await rec.handle.queryPermission({ mode: 'read' })) === 'granted'
        ) {
          await onElfHandle(rec.handle, rec);
          return;
        }
      } catch (e) {
        /* fall back to the stored copy */
      }
    }
    if (!rec.data) return;
    await useElf(rec.name, rec.data, false);
    if (rec.handle) {
      // Watch it once the user allows reading the file again (next "Open ELF")
      host.elfSource = {
        handle: rec.handle,
        lastModified: rec.lastModified,
        ignored: null,
      };
    }
  }

  function addElfPanel() {
    const search = doc.getElementById('symbolSearch');
    if (!search || doc.getElementById('wsElfRow')) return;
    const row = doc.createElement('div');
    row.id = 'wsElfRow';
    row.className = 'flex-row';
    row.style.cssText =
      'gap: 4px; align-items: center; padding: 4px 8px; font-size: 11px;' +
      ' border-bottom: 1px solid var(--vscode-panel-border)';
    row.innerHTML =
      '<button id="wsElfOpen" class="vscode-btn secondary" style="font-size: 10px"></button>' +
      '<span id="wsElfName" style="flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap"></span>' +
      '<button id="wsElfClose" class="vscode-btn icon-only secondary"><i class="codicon codicon-close"></i></button>' +
      '<input id="wsElfInput" type="file" style="display: none" />';
    const box = search.parentElement;
    box.parentElement.insertBefore(row, box);

    const input = doc.getElementById('wsElfInput');
    const open = doc.getElementById('wsElfOpen');
    open.textContent = t('webserial.open_elf', 'Open ELF');
    open.addEventListener('click', () => chooseElf(input));
    input.addEventListener('change', () => {
      onElfFile(input.files && input.files[0]);
      input.value = '';
    });
    const close = doc.getElementById('wsElfClose');
    close.title = t('webserial.close_elf', 'Close the ELF file');
    close.addEventListener('click', async () => {
      await host.unloadElf().catch(() => {});
      await forgetElf();
      showElfState();
    });

    // Dropping a file on the SYMBOLS panel loads it too
    const section = row.closest('.sidebar-section');
    if (section) {
      section.addEventListener('dragover', (e) => {
        if (e.dataTransfer && [...e.dataTransfer.types].includes('Files')) {
          e.preventDefault();
        }
      });
      section.addEventListener('drop', (e) => {
        const file = e.dataTransfer && e.dataTransfer.files[0];
        if (!file) return;
        e.preventDefault();
        // Chrome/Edge give a file handle for a dropped file: keep watching it
        const item = e.dataTransfer.items && e.dataTransfer.items[0];
        if (item && typeof item.getAsFileSystemHandle === 'function') {
          item
            .getAsFileSystemHandle()
            .then((h) =>
              h && h.kind === 'file' ? onElfHandle(h) : onElfFile(file),
            )
            .catch(() => onElfFile(file));
          return;
        }
        onElfFile(file);
      });
    }
    showElfState();
    savedElf().then(restoreElf);
  }

  /** Patching needs the compiler: say so instead of opening a patch tab. */
  function blockPatchTab() {
    if (typeof root.openManualPatchTab !== 'function') return;
    root.openManualPatchTab = function () {
      root.alert(
        t(
          'webserial.no_inject',
          'Code injection needs the FPBInject server (compiler). The WebSerial build can view and edit memory only.',
        ),
      );
    };
  }

  host.onUnexpectedClose = () => {
    const state = root.FPBState;
    if (
      state &&
      state.isConnected &&
      typeof root.handleDisconnected === 'function'
    ) {
      root.handleDisconnected();
    }
  };

  if (root.navigator && root.navigator.serial) {
    root.navigator.serial.addEventListener('connect', () => {
      if (typeof root.refreshPorts === 'function') root.refreshPorts();
    });
    root.navigator.serial.addEventListener('disconnect', () => {
      if (typeof root.refreshPorts === 'function') root.refreshPorts();
    });
  }

  // A recording in progress reaches its file before the tab goes away
  root.addEventListener('pagehide', () => {
    if (host.recorder) host.recorder.commit();
  });

  doc.documentElement.classList.add('fpb-webserial');
  addStyle();
  doc.addEventListener('DOMContentLoaded', () => {
    // Before app.js's DOMContentLoaded handler, which calls refreshPorts()
    wrapRefreshPorts();
    wrapToggleConnect();
    wrapConnectionHandlers();
    blockPatchTab();
    addBadge();
    addPortButtons();
    addElfPanel();
    addUnsupportedBanner();
    addStartBanner();
  });
})(window);
