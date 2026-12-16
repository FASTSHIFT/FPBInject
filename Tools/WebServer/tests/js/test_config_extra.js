/**
 * Additional behaviour tests for features/config.js and core/config-schema.js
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
  setFetchResponse,
  getFetchCalls,
} = require('./mocks');
const makeHelpers = require('./helpers');

module.exports = function (w) {
  const H = makeHelpers(w);
  const { newTerm, outText, postsTo, swapGlobals, spy, makeElement, flush } = H;
  const doc = browserGlobals.document;
  const el = (id) => doc.getElementById(id);

  const SCHEMA = {
    schema: [
      {
        key: 'auto_compile',
        config_type: 'boolean',
        label: 'Auto compile',
        group: 'g',
        order: 1,
        default: false,
      },
      {
        key: 'watch_dirs',
        config_type: 'path_list',
        label: 'Watch dirs',
        group: 'g',
        order: 2,
        default: [],
        depends_on: 'auto_compile',
      },
      {
        key: 'serial_tx_fragment_delay',
        config_type: 'number',
        label: 'Delay',
        group: 'g',
        order: 3,
        default: 0.005,
        ui_multiplier: 1000,
      },
      {
        key: 'upload_chunk_size',
        config_type: 'number',
        label: 'Chunk',
        group: 'g',
        order: 4,
        default: 128,
        ui_multiplier: 1,
      },
      {
        key: 'elf_path',
        config_type: 'file_path',
        label: 'ELF',
        group: 'g',
        order: 5,
        default: '/default.elf',
      },
      {
        key: 'patch_mode',
        config_type: 'select',
        label: 'Mode',
        group: 'g',
        order: 6,
        default: 'trampoline',
        options: [
          ['trampoline', 'Trampoline'],
          ['direct', 'Direct'],
        ],
      },
    ],
    groups: { g: 'General' },
    group_order: ['g'],
  };

  function useSchema(schema) {
    w.resetConfigSchema();
    setFetchResponse('/api/config/schema', schema || SCHEMA);
  }

  /* ---------------------------------------------------------------- */
  describe('loadConfig population (config extra)', () => {
    function stubs(extra) {
      const calls = {
        lang: spy(),
        theme: spy(),
        start: spy(),
        tutorial: spy(),
        conn: spy(),
      };
      const restore = swapGlobals(
        Object.assign(
          {
            changeLanguage: calls.lang,
            setTheme: calls.theme,
            startAutoInjectPolling: calls.start,
            startTutorial: calls.tutorial,
            checkConnectionStatus: async () => {
              calls.conn();
            },
          },
          extra || {},
        ),
      );
      return { calls, restore };
    }

    const FULL = {
      port: '/dev/ttyNEW',
      baudrate: 115200,
      data_bits: 7,
      parity: 'E',
      stop_bits: 2,
      flow_control: 'rtscts',
      dtr_on_connect: false,
      rts_on_connect: true,
      auto_compile: true,
      watch_dirs: ['/src/a', '/src/b'],
      serial_tx_fragment_delay: 0.01,
      upload_chunk_size: 256,
      elf_path: '/work/fw.elf',
      patch_mode: 'direct',
      ui_language: 'zh-CN',
      ui_theme: 'light',
      log_file_enabled: true,
    };

    it('fills the connection fields and the schema-driven fields', async () => {
      useSchema();
      setFetchResponse('/api/config', FULL);
      const { calls, restore } = stubs();
      newTerm();
      const portSelect = el('portSelect');
      portSelect.options = [{ value: '/dev/ttyOLD' }];
      try {
        await w.loadConfig();
      } finally {
        restore();
      }
      // unknown port is appended as a new option and selected
      assertEqual(portSelect.children.length, 1);
      assertEqual(portSelect.children[0].value, '/dev/ttyNEW');
      assertEqual(portSelect.children[0].textContent, '/dev/ttyNEW');
      assertEqual(portSelect.value, '/dev/ttyNEW');
      assertEqual(el('baudrate').value, 115200);
      assertEqual(el('dataBits').value, 7);
      assertEqual(el('parity').value, 'E');
      assertEqual(el('stopBits').value, 2);
      assertEqual(el('flowControl').value, 'rtscts');
      assertFalse(el('dtrOnConnect').checked);
      assertTrue(el('rtsOnConnect').checked);
      assertTrue(el('autoCompile').checked);
      assertEqual(el('serialTxFragmentDelay').value, 10);
      assertEqual(el('uploadChunkSize').value, 256);
      assertEqual(el('elfPath').value, '/work/fw.elf');
      assertEqual(el('patchMode').value, 'direct');
      assertEqual(el('watchDirsList').children.length, 2);
      assertContains(el('watchDirsList').children[1].innerHTML, '/src/b');
      assertEqual(el('watchDirsSection').style.display, 'block');
      // side effects
      assertDeepEqual(calls.lang.calls, [['zh-CN']]);
      assertDeepEqual(calls.theme.calls, [['light']]);
      assertEqual(calls.start.calls.length, 1);
      assertEqual(calls.conn.calls.length, 1);
      assertEqual(el('watcherStatus').textContent, 'Watcher: On');
      assertEqual(el('watcherIcon').className, 'codicon codicon-eye');
      assertTrue(el('logFilePath').disabled);
    });

    it('keeps an already listed port without adding an option', async () => {
      useSchema();
      setFetchResponse('/api/config', { port: '/dev/ttyOLD' });
      const { restore } = stubs();
      newTerm();
      const portSelect = el('portSelect');
      portSelect.options = [{ value: '/dev/ttyX' }, { value: '/dev/ttyOLD' }];
      try {
        await w.loadConfig();
      } finally {
        restore();
      }
      assertEqual(portSelect.children.length, 0);
      assertEqual(portSelect.value, '/dev/ttyOLD');
    });

    it('uses schema defaults for missing values and hides dependants', async () => {
      useSchema();
      setFetchResponse('/api/config', { auto_compile: false });
      const { calls, restore } = stubs();
      newTerm();
      try {
        await w.loadConfig();
      } finally {
        restore();
      }
      assertEqual(el('serialTxFragmentDelay').value, 5);
      assertEqual(el('uploadChunkSize').value, 128);
      assertEqual(el('elfPath').value, '/default.elf');
      assertEqual(el('patchMode').value, 'trampoline');
      assertEqual(el('watchDirsSection').style.display, 'none');
      assertEqual(calls.start.calls.length, 0);
      assertEqual(el('watcherStatus').textContent, 'Watcher: Off');
      assertFalse(el('logFilePath').disabled);
    });

    it('does not switch language or theme when they already match', async () => {
      useSchema();
      browserGlobals.localStorage.setItem('fpbinject_ui_language', 'fr');
      browserGlobals.localStorage.setItem('fpbinject-theme', 'light');
      setFetchResponse('/api/config', { ui_language: 'fr', ui_theme: 'light' });
      const { calls, restore } = stubs();
      newTerm();
      try {
        await w.loadConfig();
      } finally {
        restore();
      }
      assertEqual(calls.lang.calls.length, 0);
      assertEqual(calls.theme.calls.length, 0);
    });

    it('leaves language detection alone when the server says auto', async () => {
      useSchema();
      setFetchResponse('/api/config', { ui_language: 'auto' });
      const { calls, restore } = stubs();
      newTerm();
      try {
        await w.loadConfig();
      } finally {
        restore();
      }
      assertEqual(calls.lang.calls.length, 0);
    });

    it('starts the tutorial on the first launch only', async () => {
      useSchema();
      browserGlobals.localStorage.setItem(
        'fpbinject_tutorial_completed',
        'true',
      );
      setFetchResponse('/api/config', { first_launch: true });
      const a = stubs();
      newTerm();
      try {
        await w.loadConfig();
      } finally {
        a.restore();
      }
      assertEqual(a.calls.tutorial.calls.length, 1);
      assertEqual(
        browserGlobals.localStorage.getItem('fpbinject_tutorial_completed'),
        null,
      );
      setFetchResponse('/api/config', { first_launch: false });
      const b = stubs();
      try {
        await w.loadConfig();
      } finally {
        b.restore();
      }
      assertEqual(b.calls.tutorial.calls.length, 0);
    });

    it('stops quietly when the response is not ok or not JSON', async () => {
      useSchema();
      const { calls, restore } = stubs();
      newTerm();
      const origFetch = global.fetch;
      let mode = 'notok';
      global.fetch = async (url, opts) => {
        if (url === '/api/config') {
          return mode === 'notok'
            ? { ok: false, status: 500, headers: { get: () => null } }
            : {
                ok: true,
                status: 200,
                headers: { get: () => 'text/html' },
                json: async () => ({ port: '/dev/never' }),
              };
        }
        return origFetch(url, opts);
      };
      try {
        await w.loadConfig();
        mode = 'html';
        await w.loadConfig();
      } finally {
        restore();
      }
      assertEqual(el('portSelect').value, '');
      assertEqual(calls.conn.calls.length, 0);
    });

    it('warns instead of throwing when the request fails', async () => {
      useSchema();
      const { restore } = stubs();
      const warnings = [];
      const origWarn = console.warn;
      console.warn = (...a) => warnings.push(a.join(' '));
      const origFetch = global.fetch;
      global.fetch = async (url, opts) => {
        if (url === '/api/config') throw new Error('offline');
        return origFetch(url, opts);
      };
      try {
        await w.loadConfig();
      } finally {
        console.warn = origWarn;
        restore();
      }
      assertEqual(warnings.length, 1);
      assertContains(warnings[0], 'Config load skipped');
      assertContains(warnings[0], 'offline');
    });
  });

  /* ---------------------------------------------------------------- */
  describe('saveConfig payload and side effects (config extra)', () => {
    function fillForm() {
      el('autoCompile').checked = true;
      el('serialTxFragmentDelay').value = '10';
      el('uploadChunkSize').value = '512';
      el('elfPath').value = '/work/a.elf';
      el('patchMode').value = 'direct';
      const list = el('watchDirsList');
      list.querySelectorAll = () => [
        { value: ' /one ' },
        { value: '' },
        { value: '/two' },
      ];
    }
    async function save(silent) {
      setFetchResponse('/api/config', { success: true });
      await w.loadConfigSchema();
      await w.saveConfig(silent);
      return JSON.parse(postsTo('/api/config')[0].options.body);
    }

    it('serialises each field type, reversing the UI multiplier', async () => {
      useSchema();
      newTerm();
      fillForm();
      const body = await save(true);
      assertEqual(body.auto_compile, true);
      assertEqual(body.serial_tx_fragment_delay, 0.01);
      assertEqual(body.upload_chunk_size, 512);
      assertEqual(body.elf_path, '/work/a.elf');
      assertEqual(body.patch_mode, 'direct');
      assertDeepEqual(body.watch_dirs, ['/one', '/two']);
    });

    it('keeps zero and falls back to the default only for non-numbers', async () => {
      useSchema();
      newTerm();
      fillForm();
      el('serialTxFragmentDelay').value = '0';
      el('uploadChunkSize').value = 'abc';
      const body = await save(true);
      assertEqual(body.serial_tx_fragment_delay, 0);
      assertEqual(body.upload_chunk_size, 128);
    });

    it('a default used for a blank number is not divided by the UI multiplier', async () => {
      useSchema();
      newTerm();
      fillForm();
      el('serialTxFragmentDelay').value = '';
      const body = await save(true);
      // the default is 0.005 s on the server; 5 ms in the UI would give 0.000005
      assertEqual(body.serial_tx_fragment_delay, 0.005);
    });
    it('switches language and theme when the form differs from storage', async () => {
      useSchema({
        schema: [
          {
            key: 'ui_language',
            config_type: 'select',
            default: 'en',
            options: [],
          },
          {
            key: 'ui_theme',
            config_type: 'select',
            default: 'dark',
            options: [],
          },
        ],
        groups: {},
        group_order: [],
      });
      newTerm();
      el('uiLanguage').value = 'zh-CN';
      el('uiTheme').value = 'light';
      const lang = spy();
      const theme = spy();
      const restore = swapGlobals({ changeLanguage: lang, setTheme: theme });
      try {
        await save(true);
      } finally {
        restore();
      }
      assertDeepEqual(lang.calls, [['zh-CN']]);
      assertDeepEqual(theme.calls, [['light']]);
    });

    it('does not switch when the form matches storage', async () => {
      useSchema({
        schema: [
          {
            key: 'ui_language',
            config_type: 'select',
            default: 'en',
            options: [],
          },
          {
            key: 'ui_theme',
            config_type: 'select',
            default: 'dark',
            options: [],
          },
        ],
        groups: {},
        group_order: [],
      });
      newTerm();
      el('uiLanguage').value = 'en';
      el('uiTheme').value = 'dark';
      const lang = spy();
      const theme = spy();
      const restore = swapGlobals({ changeLanguage: lang, setTheme: theme });
      try {
        await save(true);
      } finally {
        restore();
      }
      assertEqual(lang.calls.length, 0);
      assertEqual(theme.calls.length, 0);
    });

    it('re-detects the browser language for "auto"', async () => {
      useSchema({
        schema: [
          {
            key: 'ui_language',
            config_type: 'select',
            default: 'auto',
            options: [],
          },
        ],
        groups: {},
        group_order: [],
      });
      newTerm();
      el('uiLanguage').value = 'auto';
      const lang = spy();
      const restore = swapGlobals({
        changeLanguage: lang,
        navigator: { language: 'de-DE', clipboard: null },
      });
      try {
        await save(true);
      } finally {
        restore();
      }
      assertDeepEqual(lang.calls, [['de-DE']]);
    });

    it('logs the server message when saving is refused', async () => {
      useSchema();
      const term = newTerm();
      setFetchResponse('/api/config', { success: false, message: 'read-only' });
      await w.loadConfigSchema();
      await w.saveConfig(false);
      assertContains(outText(term), 'Save failed: Error: read-only');
    });

    it('uses a generic message when the refusal has no text', async () => {
      useSchema();
      const term = newTerm();
      setFetchResponse('/api/config', { success: false });
      await w.loadConfigSchema();
      await w.saveConfig(false);
      assertContains(outText(term), 'Save failed: Error: Save failed');
    });

    it('logs when the request itself fails', async () => {
      useSchema();
      const term = newTerm();
      await w.loadConfigSchema();
      const origFetch = global.fetch;
      global.fetch = async (url, opts) => {
        if (url === '/api/config') throw new Error('no route');
        return origFetch(url, opts);
      };
      await w.saveConfig(true);
      assertContains(outText(term), 'Save failed: Error: no route');
    });

    it('onGhidraPathChange saves the configuration', async () => {
      useSchema();
      newTerm();
      await w.loadConfigSchema();
      setFetchResponse('/api/config', { success: true });
      w.onGhidraPathChange();
      await flush();
      assertEqual(postsTo('/api/config').length, 1);
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Watch directory handlers (legacy fallbacks)', () => {
    const noSchemaFns = () =>
      swapGlobals({
        updatePathList: undefined,
        getPathListValues: undefined,
        addPathListItem: undefined,
        addPathListItemElement: undefined,
      });

    it('updateWatchDirsList delegates to the path list when available', () => {
      const list = el('watchDirsList');
      w.updateWatchDirsList(['/x', '/y']);
      assertEqual(list.children.length, 2);
      w.updateWatchDirsList(null);
      assertEqual(list.children.length, 0);
    });

    it('updateWatchDirsList renders legacy rows without the path list', () => {
      const restore = noSchemaFns();
      try {
        const list = el('watchDirsList');
        list.innerHTML = 'stale';
        w.updateWatchDirsList(['/x', '/y']);
        assertEqual(list.children.length, 2);
        assertEqual(list.children[0].className, 'watch-dir-item');
        assertContains(list.children[0].innerHTML, 'value="/x"');
        assertContains(list.children[1].innerHTML, 'removeWatchDir(this)');
        w.updateWatchDirsList([]);
        assertEqual(list.children.length, 0);
      } finally {
        restore();
      }
    });

    it('updateWatchDirsList without a list element does nothing', () => {
      const restore = noSchemaFns();
      const orig = doc.getElementById;
      doc.getElementById = (id) =>
        id === 'watchDirsList' ? null : orig.call(doc, id);
      try {
        w.updateWatchDirsList(['/x']);
        w.addWatchDirItem('/x');
      } finally {
        doc.getElementById = orig;
        restore();
      }
    });

    it('getWatchDirs trims and drops empty legacy inputs', () => {
      const restore = noSchemaFns();
      const orig = doc.querySelectorAll;
      doc.querySelectorAll = (sel) =>
        sel === '#watchDirsList .watch-dir-item input'
          ? [{ value: ' /a ' }, { value: '   ' }, { value: '/b' }]
          : [];
      try {
        assertDeepEqual(w.getWatchDirs(), ['/a', '/b']);
      } finally {
        doc.querySelectorAll = orig;
        restore();
      }
    });

    it('addWatchDir opens the directory browser and adds the pick', async () => {
      const open = spy();
      const restore = swapGlobals({
        updatePathList: undefined,
        getPathListValues: undefined,
        addPathListItem: undefined,
        addPathListItemElement: undefined,
        openFileBrowser: open,
      });
      // no path_list item: the saving code needs getPathListValues otherwise
      useSchema({
        schema: [{ key: 'elf_path', config_type: 'text', default: '' }],
        groups: {},
        group_order: [],
      });
      await w.loadConfigSchema();
      setFetchResponse('/api/config', { success: true });
      try {
        w.addWatchDir();
        assertEqual(open.calls.length, 1, 'open');
        assertEqual(w.FPBState.fileBrowserMode, 'dir');
        assertEqual(w.FPBState.fileBrowserFilter, '');
        w.FPBState.fileBrowserCallback('/picked');
        assertEqual(el('watchDirsList').children.length, 1, 'children');
        assertContains(el('watchDirsList').children[0].innerHTML, '/picked');
        await flush();
        assertEqual(postsTo('/api/config').length, 1, 'posts');
      } finally {
        restore();
      }
    });

    it('addWatchDir uses the path list picker when available', () => {
      const open = spy();
      const restore = swapGlobals({ openFileBrowser: open });
      try {
        w.addWatchDir();
        assertEqual(open.calls.length, 1);
        w.FPBState.fileBrowserCallback('/via/list');
        assertContains(el('watchDirsList').children[0].innerHTML, '/via/list');
      } finally {
        restore();
      }
    });

    it('browseWatchDir stores the picked directory and saves', async () => {
      useSchema();
      await w.loadConfigSchema();
      setFetchResponse('/api/config', { success: true });
      const open = spy();
      const restore = swapGlobals({ openFileBrowser: open });
      const input = makeElement('in', { value: '/current' });
      const row = { querySelector: () => input };
      const btn = { closest: () => row };
      try {
        w.browseWatchDir(btn);
        assertDeepEqual(open.calls, [['/current']]);
        w.FPBState.fileBrowserCallback('/changed');
        assertEqual(input.value, '/changed');
        await flush();
        assertEqual(postsTo('/api/config').length, 1);
        input.value = '';
        w.browseWatchDir(btn);
        assertEqual(open.calls[1][0], '~');
      } finally {
        restore();
      }
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Log file recording handlers', () => {
    function setupLogFile(opts) {
      resetMocks();
      newTerm();
      el('logFileEnabled').checked = opts.enabled;
      el('logFilePath').value = opts.path === undefined ? '' : opts.path;
      el('logFileAppend').checked = true;
      el('logFileTimestamp').checked = false;
    }

    it('starts recording with the default path when none is entered', async () => {
      setupLogFile({ enabled: true });
      const term = w.FPBState.toolTerminal;
      setFetchResponse('/api/log_file/status', { enabled: false });
      setFetchResponse('/api/log_file/start', { success: true });
      await w.onLogFileEnabledChange();
      assertEqual(el('logFilePath').value, '~/fpb_console.log');
      const start = postsTo('/api/log_file/start')[0];
      assertDeepEqual(JSON.parse(start.options.body), {
        path: '~/fpb_console.log',
        append: true,
        timestamp: false,
      });
      assertContains(outText(term), 'Log recording started: ~/fpb_console.log');
      assertTrue(el('logFilePath').disabled);
      assertEqual(postsTo('/api/log_file/stop').length, 0);
    });

    it('does nothing more when the same file is already recorded', async () => {
      setupLogFile({ enabled: true, path: '/tmp/x.log' });
      setFetchResponse('/api/log_file/status', {
        enabled: true,
        path: '/tmp/x.log',
      });
      await w.onLogFileEnabledChange();
      assertEqual(postsTo('/api/log_file/start').length, 0);
      assertEqual(postsTo('/api/log_file/stop').length, 0);
      assertTrue(el('logFilePath').disabled);
    });

    it('stops the running recording before starting another file', async () => {
      setupLogFile({ enabled: true, path: '/tmp/new.log' });
      setFetchResponse('/api/log_file/status', {
        enabled: true,
        path: '/tmp/old.log',
      });
      setFetchResponse('/api/log_file/start', { success: true });
      await w.onLogFileEnabledChange();
      const order = getFetchCalls()
        .map((c) => c.url)
        .filter((u) => u.startsWith('/api/log_file/'));
      assertDeepEqual(order, [
        '/api/log_file/status',
        '/api/log_file/stop',
        '/api/log_file/start',
      ]);
    });

    it('unchecks the box and logs when the server refuses', async () => {
      setupLogFile({ enabled: true, path: '/tmp/x.log' });
      const term = w.FPBState.toolTerminal;
      setFetchResponse('/api/log_file/status', { enabled: false });
      setFetchResponse('/api/log_file/start', {
        success: false,
        error: 'permission denied',
      });
      await w.onLogFileEnabledChange();
      assertFalse(el('logFileEnabled').checked);
      assertContains(outText(term), 'permission denied');
      assertFalse(el('logFilePath').disabled);
    });

    it('unchecks the box and logs when the request throws', async () => {
      setupLogFile({ enabled: true, path: '/tmp/x.log' });
      const term = w.FPBState.toolTerminal;
      global.fetch = async () => {
        throw new Error('server away');
      };
      await w.onLogFileEnabledChange();
      assertFalse(el('logFileEnabled').checked);
      assertContains(
        outText(term),
        'Failed to start log recording: Error: server away',
      );
    });

    it('stops recording and re-enables the path input', async () => {
      setupLogFile({ enabled: false, path: '/tmp/x.log' });
      const term = w.FPBState.toolTerminal;
      el('logFilePath').disabled = true;
      setFetchResponse('/api/log_file/stop', { success: true });
      await w.onLogFileEnabledChange();
      assertEqual(postsTo('/api/log_file/stop').length, 1);
      assertContains(outText(term), 'Log recording stopped');
      assertFalse(el('logFilePath').disabled);
    });

    it('logs the server error when stopping fails', async () => {
      setupLogFile({ enabled: false });
      const term = w.FPBState.toolTerminal;
      setFetchResponse('/api/log_file/stop', {
        success: false,
        error: 'not recording',
      });
      await w.onLogFileEnabledChange();
      assertContains(outText(term), 'not recording');
    });

    it('logs when the stop request throws', async () => {
      setupLogFile({ enabled: false });
      const term = w.FPBState.toolTerminal;
      global.fetch = async () => {
        throw new Error('gone');
      };
      await w.onLogFileEnabledChange();
      assertContains(
        outText(term),
        'Failed to stop log recording: Error: gone',
      );
    });

    it('updateLogFilePathState toggles the browse button too', () => {
      const btn = el('browseLogFileBtn');
      w.updateLogFilePathState(true);
      assertTrue(btn.disabled);
      assertEqual(btn.style.opacity, '0.5');
      assertEqual(btn.style.cursor, 'not-allowed');
      w.updateLogFilePathState(false);
      assertFalse(btn.disabled);
      assertEqual(btn.style.opacity, '1');
      assertEqual(btn.style.cursor, 'pointer');
    });

    it('onLogFilePathChange saves only while not recording', async () => {
      useSchema();
      await w.loadConfigSchema();
      setFetchResponse('/api/config', { success: true });
      el('logFileEnabled').checked = true;
      await w.onLogFilePathChange();
      assertEqual(postsTo('/api/config').length, 0);
      el('logFileEnabled').checked = false;
      await w.onLogFilePathChange();
      await flush();
      assertEqual(postsTo('/api/config').length, 1);
    });

    it('browseLogFile refuses while recording', () => {
      const open = spy();
      const restore = swapGlobals({ openFileBrowser: open });
      el('logFileEnabled').checked = true;
      try {
        w.browseLogFile();
      } finally {
        restore();
      }
      assertEqual(open.calls.length, 0);
    });

    it('browseLogFile opens the parent dir and normalises the pick', async () => {
      useSchema();
      await w.loadConfigSchema();
      setFetchResponse('/api/config', { success: true });
      const open = spy();
      const restore = swapGlobals({ openFileBrowser: open });
      el('logFileEnabled').checked = false;
      el('logFilePath').value = '/var/log/app.log';
      try {
        w.browseLogFile();
        assertDeepEqual(open.calls, [['/var/log']]);
        assertEqual(w.FPBState.fileBrowserMode, 'dir');
        w.FPBState.fileBrowserCallback('/data');
        assertEqual(el('logFilePath').value, '/data/console.log');
        w.FPBState.fileBrowserCallback('/data/');
        assertEqual(el('logFilePath').value, '/data/console.log');
        w.FPBState.fileBrowserCallback('/data/mine.log');
        assertEqual(el('logFilePath').value, '/data/mine.log');
        await flush();
        assertEqual(postsTo('/api/config').length, 3);
        el('logFilePath').value = 'plain.log';
        w.browseLogFile();
        assertEqual(open.calls[1][0], '~');
      } finally {
        restore();
      }
    });
  });

  /* ---------------------------------------------------------------- */
  describe('config-schema rendering and i18n (extra)', () => {
    function i18nOn(map) {
      return swapGlobals({
        isI18nReady: () => true,
        t: (key, fallback) =>
          Object.prototype.hasOwnProperty.call(map, key)
            ? map[key]
            : typeof fallback === 'string'
              ? fallback
              : key,
      });
    }

    it('getConfigLabel uses the translation when one exists', () => {
      const restore = i18nOn({ 'config.labels.elf_path': 'Translated ELF' });
      try {
        assertEqual(
          w.getConfigLabel({ key: 'elf_path', label: 'ELF' }),
          'Translated ELF',
        );
        assertEqual(
          w.getConfigLabel({ key: 'other', label: 'Other' }),
          'Other',
        );
      } finally {
        restore();
      }
    });

    it('translated tooltips, group labels and the add title are rendered', async () => {
      const restore = i18nOn({
        'tooltips.elf_path': 'Tip text',
        'config.groups.g': 'Gruppe',
        'buttons.add': 'Plus',
      });
      useSchema();
      const container = el('configContainer');
      try {
        await w.renderConfigPanel('configContainer');
      } finally {
        restore();
      }
      assertContains(container.innerHTML, 'title="Tip text"');
      assertContains(container.innerHTML, 'Gruppe');
      assertContains(container.innerHTML, 'title="Plus"');
    });

    it('untranslated group labels fall back to the schema text', async () => {
      const restore = i18nOn({});
      useSchema();
      const container = el('configContainer');
      try {
        await w.renderConfigPanel('configContainer');
      } finally {
        restore();
      }
      assertContains(container.innerHTML, '>General<');
    });

    it('renders items of a group in their declared order', async () => {
      useSchema({
        schema: [
          {
            key: 'b_item',
            config_type: 'text',
            label: 'Second',
            group: 'g',
            order: 2,
            default: '',
          },
          {
            key: 'a_item',
            config_type: 'text',
            label: 'First',
            group: 'g',
            order: 1,
            default: '',
          },
        ],
        groups: { g: 'G' },
        group_order: ['g'],
      });
      await w.renderConfigPanel('configContainer');
      const html = el('configContainer').innerHTML;
      assertTrue(html.indexOf('id="aItem"') < html.indexOf('id="bItem"'));
    });

    it('reports a missing container', async () => {
      useSchema();
      const errors = [];
      const orig = console.error;
      console.error = (...a) => errors.push(a.join(' '));
      const origGet = doc.getElementById;
      doc.getElementById = (id) =>
        id === 'noSuchContainer' ? null : origGet.call(doc, id);
      try {
        await w.renderConfigPanel('noSuchContainer');
      } finally {
        console.error = orig;
        doc.getElementById = origGet;
      }
      assertEqual(errors.length, 1);
      assertContains(errors[0], 'Container noSuchContainer not found');
    });

    it('a dependent section follows its controlling checkbox', async () => {
      useSchema();
      el('autoCompile').checked = false;
      await w.renderConfigPanel('configContainer');
      const section = el('watchDirsSection');
      assertEqual(section.style.display, 'none');
      el('autoCompile').checked = true;
      el('autoCompile').dispatchEvent({ type: 'change' });
      assertEqual(section.style.display, 'block');
      el('autoCompile').checked = false;
      el('autoCompile').dispatchEvent({ type: 'change' });
      assertEqual(section.style.display, 'none');
    });
  });

  /* ---------------------------------------------------------------- */
  describe('config-schema values and handlers (extra)', () => {
    it('loadConfigValues fills a path list from the server data', async () => {
      useSchema();
      setFetchResponse('/api/config', { watch_dirs: ['/p/one', '/p/two'] });
      await w.loadConfigValues();
      assertEqual(el('watchDirsList').children.length, 2);
      assertContains(el('watchDirsList').children[0].innerHTML, '/p/one');
    });

    it('loadConfigValues warns when the data cannot be parsed', async () => {
      useSchema();
      const warnings = [];
      const orig = console.warn;
      console.warn = (...a) => warnings.push(a.join(' '));
      global.fetch = async (url) => {
        if (url === '/api/config/schema') {
          return { ok: true, status: 200, json: async () => SCHEMA };
        }
        return {
          ok: true,
          status: 200,
          json: async () => {
            throw new Error('bad json');
          },
        };
      };
      try {
        await w.loadConfigValues();
      } finally {
        console.warn = orig;
      }
      assertEqual(warnings.length, 1);
      assertContains(warnings[0], 'Config load failed');
    });

    it('saveConfigValues posts the form and logs a refusal', async () => {
      useSchema();
      const term = newTerm();
      await w.loadConfigSchema();
      el('elfPath').value = '/x.elf';
      el('autoCompile').checked = true;
      setFetchResponse('/api/config', { success: false, message: 'denied' });
      await w.saveConfigValues(false);
      const body = JSON.parse(postsTo('/api/config')[0].options.body);
      assertEqual(body.elf_path, '/x.elf');
      assertEqual(body.auto_compile, true);
      assertContains(outText(term), 'Save failed: Error: denied');
      setFetchResponse('/api/config', { success: true });
      await w.saveConfigValues(false);
      assertContains(outText(term), 'Configuration saved');
    });

    it('saveConfigValues keeps zero and does not scale a default', async () => {
      useSchema();
      newTerm();
      await w.loadConfigSchema();
      setFetchResponse('/api/config', { success: true });
      el('serialTxFragmentDelay').value = '0';
      await w.saveConfigValues(true);
      assertEqual(
        JSON.parse(postsTo('/api/config')[0].options.body)
          .serial_tx_fragment_delay,
        0,
      );
      el('serialTxFragmentDelay').value = 'abc';
      await w.saveConfigValues(true);
      assertEqual(
        JSON.parse(postsTo('/api/config')[1].options.body)
          .serial_tx_fragment_delay,
        0.005,
      );
      el('serialTxFragmentDelay').value = '10';
      await w.saveConfigValues(true);
      assertEqual(
        JSON.parse(postsTo('/api/config')[2].options.body)
          .serial_tx_fragment_delay,
        0.01,
      );
    });
    it('saveConfigValues is silent on success when asked to be', async () => {
      useSchema();
      const term = newTerm();
      await w.loadConfigSchema();
      setFetchResponse('/api/config', { success: true });
      await w.saveConfigValues(true);
      assertFalse(outText(term).includes('Configuration saved'));
    });

    function handlerCase(key, handlerName) {
      it(`onConfigItemChange('${key}') delegates to ${handlerName}`, async () => {
        useSchema();
        await w.loadConfigSchema();
        const handler = spy();
        const restore = swapGlobals({ [handlerName]: handler });
        try {
          w.onConfigItemChange(key);
          await flush();
        } finally {
          restore();
        }
        assertEqual(handler.calls.length, 1);
        assertEqual(postsTo('/api/config').length, 0);
      });
      it(`onConfigItemChange('${key}') saves directly without ${handlerName}`, async () => {
        useSchema();
        await w.loadConfigSchema();
        setFetchResponse('/api/config', { success: true });
        const restore = swapGlobals({ [handlerName]: undefined });
        try {
          w.onConfigItemChange(key);
          await flush();
        } finally {
          restore();
        }
        assertEqual(postsTo('/api/config').length, 1);
      });
    }
    handlerCase('auto_compile', 'onAutoCompileChange');
    handlerCase('log_file_enabled', 'onLogFileEnabledChange');
    handlerCase('log_file_path', 'onLogFilePathChange');
    handlerCase('verify_crc', 'onVerifyCrcChange');
    handlerCase('enable_decompile', 'onEnableDecompileChange');
    handlerCase('ghidra_path', 'onGhidraPathChange');

    it('onConfigItemChange falls back to saveConfigValues without saveConfig', async () => {
      useSchema();
      await w.loadConfigSchema();
      setFetchResponse('/api/config', { success: true });
      const restore = swapGlobals({ saveConfig: undefined });
      try {
        w.onConfigItemChange('elf_path');
        await flush();
      } finally {
        restore();
      }
      assertEqual(postsTo('/api/config').length, 1);
    });

    it('addPathListItem picks a directory, adds it and saves', async () => {
      useSchema();
      await w.loadConfigSchema();
      setFetchResponse('/api/config', { success: true });
      const open = spy();
      const restore = swapGlobals({ openFileBrowser: open });
      try {
        w.addPathListItem('watch_dirs');
        assertEqual(w.FPBState.fileBrowserMode, 'dir');
        w.FPBState.fileBrowserCallback('/added');
        await flush();
      } finally {
        restore();
      }
      assertEqual(el('watchDirsList').children.length, 1);
      assertContains(el('watchDirsList').children[0].innerHTML, '/added');
      assertEqual(postsTo('/api/config').length, 1);
    });

    it('browsePathListItem writes the pick into the input and saves', async () => {
      useSchema();
      await w.loadConfigSchema();
      setFetchResponse('/api/config', { success: true });
      const open = spy();
      const restore = swapGlobals({ openFileBrowser: open });
      const input = makeElement('pin', { value: '/start' });
      const btn = { parentElement: { querySelector: () => input } };
      try {
        w.browsePathListItem(btn, 'watch_dirs');
        assertDeepEqual(open.calls, [['/start']]);
        assertEqual(w.FPBState.fileBrowserMode, 'dir');
        assertEqual(w.FPBState.fileBrowserFilter, '');
        w.FPBState.fileBrowserCallback('/end');
        await flush();
      } finally {
        restore();
      }
      assertEqual(input.value, '/end');
      assertEqual(postsTo('/api/config').length, 1);
    });

    it('removePathListItem removes the row and saves', async () => {
      useSchema();
      await w.loadConfigSchema();
      setFetchResponse('/api/config', { success: true });
      let removed = 0;
      w.removePathListItem(
        {
          parentElement: {
            remove: () => {
              removed++;
            },
          },
        },
        'watch_dirs',
      );
      await flush();
      assertEqual(removed, 1);
      assertEqual(postsTo('/api/config').length, 1);
    });
  });

  /* ---------------------------------------------------------------- */
  describe('copyGdbCommand (extra)', () => {
    function fakeNavigator(writeText) {
      return { language: 'en', clipboard: { writeText } };
    }

    it('copies the composed command and shows it as a toast', async () => {
      el('externalGdbPort').value = '4444';
      el('elfPath').value = '/w/fw.elf';
      const written = [];
      const toast = spy();
      const restore = swapGlobals({
        navigator: fakeNavigator((t) => {
          written.push(t);
          return Promise.resolve();
        }),
        showToast: toast,
      });
      try {
        w.copyGdbCommand();
        await flush();
      } finally {
        restore();
      }
      const cmd = 'gdb-multiarch /w/fw.elf -ex "target remote :4444"';
      assertDeepEqual(written, [cmd]);
      assertDeepEqual(toast.calls, [[cmd, 'success']]);
    });

    it('uses defaults for empty fields', async () => {
      el('externalGdbPort').value = '';
      el('elfPath').value = '';
      const written = [];
      const restore = swapGlobals({
        navigator: fakeNavigator((t) => {
          written.push(t);
          return Promise.resolve();
        }),
      });
      try {
        w.copyGdbCommand();
        await flush();
      } finally {
        restore();
      }
      assertDeepEqual(written, [
        'gdb-multiarch /path/to/firmware.elf -ex "target remote :3333"',
      ]);
    });

    it('falls back to a temporary input and execCommand when the clipboard rejects', async () => {
      el('externalGdbPort').value = '3333';
      el('elfPath').value = '/a.elf';
      const toast = spy();
      const exec = spy();
      const appended = [];
      const removed = [];
      const origAppend = doc.body.appendChild;
      const origRemove = doc.body.removeChild;
      doc.body.appendChild = (c) => {
        appended.push(c);
        return c;
      };
      doc.body.removeChild = (c) => {
        removed.push(c);
        return c;
      };
      const origCreate = doc.createElement;
      doc.createElement = function (tag) {
        const e = origCreate.call(doc, tag);
        e.select = spy();
        return e;
      };
      doc.execCommand = exec;
      const restore = swapGlobals({
        navigator: fakeNavigator(() => Promise.reject(new Error('denied'))),
        showToast: toast,
      });
      try {
        w.copyGdbCommand();
        await flush();
      } finally {
        restore();
        doc.body.appendChild = origAppend;
        doc.body.removeChild = origRemove;
        doc.createElement = origCreate;
        delete doc.execCommand;
      }
      const cmd = 'gdb-multiarch /a.elf -ex "target remote :3333"';
      assertEqual(appended.length, 1);
      assertEqual(appended[0].value, cmd);
      assertEqual(appended[0].select.calls.length, 1);
      assertDeepEqual(exec.calls, [['copy']]);
      assertEqual(removed[0], appended[0]);
      assertDeepEqual(toast.calls, [[cmd, 'success']]);
    });
  });

  /* ---------------------------------------------------------------- */
  describe('translateConfigSchema (extra)', () => {
    it('does nothing without i18next or without a schema', () => {
      const header = makeElement('hdr', { textContent: 'orig' });
      header.setAttribute('data-group', 'g');
      header.classList.add('config-group-header');
      w.resetConfigSchema();
      const restore = swapGlobals({ i18next: { t: () => 'X' } });
      try {
        global.translateConfigSchema();
        assertEqual(header.textContent, 'orig');
      } finally {
        restore();
      }
      const restore2 = swapGlobals({ i18next: undefined });
      try {
        global.translateConfigSchema();
        assertEqual(header.textContent, 'orig');
      } finally {
        restore2();
      }
    });

    it('translates headers, labels and tooltips that have translations', async () => {
      useSchema();
      await w.loadConfigSchema();
      const header = makeElement('hdr2', { textContent: 'General' });
      header.setAttribute('data-group', 'g');
      header.classList.add('config-group-header');
      doc.getElementById('hdr2');
      const noGroup = makeElement('hdr3', { textContent: 'keep' });
      noGroup.classList.add('config-group-header');
      const label = makeElement('lbl', { textContent: 'ELF' });
      const item = makeElement('itm');
      const holder = makeElement('holder');
      holder.closest = (sel) => (sel === '.config-item' ? item : null);
      const origQS = doc.querySelector;
      const origQSA = doc.querySelectorAll;
      doc.querySelector = (sel) => {
        if (sel === 'label[for="elfPath"]') return label;
        if (sel === '.config-item [id="elfPath"]') return holder;
        return null;
      };
      doc.querySelectorAll = (sel) =>
        sel === '.config-group-header' ? [header, noGroup] : [];
      const map = {
        'config.groups.g': 'Gruppe',
        'config.labels.elf_path': 'ELF-Datei',
        'tooltips.elf_path': 'Hinweis',
      };
      const restore = swapGlobals({
        i18next: { t: (k) => (k in map ? map[k] : k) },
      });
      try {
        global.translateConfigSchema();
      } finally {
        restore();
        doc.querySelector = origQS;
        doc.querySelectorAll = origQSA;
      }
      assertEqual(header.textContent, 'Gruppe');
      assertEqual(noGroup.textContent, 'keep');
      assertEqual(label.textContent, 'ELF-Datei');
      assertEqual(item.getAttribute('title'), 'Hinweis');
    });

    it('leaves untranslated entries untouched', async () => {
      useSchema();
      await w.loadConfigSchema();
      const header = makeElement('hdr4', { textContent: 'General' });
      header.setAttribute('data-group', 'g');
      const label = makeElement('lbl2', { textContent: 'ELF' });
      const item = makeElement('itm2');
      const holder = makeElement('holder2');
      holder.closest = () => item;
      const origQS = doc.querySelector;
      const origQSA = doc.querySelectorAll;
      doc.querySelector = (sel) =>
        sel === 'label[for="elfPath"]'
          ? label
          : sel === '.config-item [id="elfPath"]'
            ? holder
            : null;
      doc.querySelectorAll = (sel) =>
        sel === '.config-group-header' ? [header] : [];
      const restore = swapGlobals({ i18next: { t: (k) => k } });
      try {
        global.translateConfigSchema();
      } finally {
        restore();
        doc.querySelector = origQS;
        doc.querySelectorAll = origQSA;
      }
      assertEqual(header.textContent, 'General');
      assertEqual(label.textContent, 'ELF');
      assertEqual(item.getAttribute('title'), null);
    });
  });

  // Leave no cached schema behind for later test files
  describe('config extra cleanup', () => {
    it('resets the cached schema', async () => {
      w.resetConfigSchema();
      assertEqual(w.getConfigSchema(), null);
    });
  });
};
