/**
 * Additional behaviour tests for features/symbols.js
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
const { browserGlobals, setFetchResponse, getFetchCalls } = require('./mocks');
const makeHelpers = require('./helpers');

module.exports = function (w) {
  const H = makeHelpers(w);
  const { newTerm, outText, postsTo, swapGlobals, spy, makeElement, flush } = H;
  const doc = browserGlobals.document;
  const el = (id) => doc.getElementById(id);
  const sse = (obj) => 'data: ' + JSON.stringify(obj) + '\n\n';

  function addToolbar() {
    // closeTab() hides the toolbar of the last closed tab
    el('editorToolbarMock').classList.add('editor-toolbar');
  }

  function cleanup() {
    w.FPBState.editorTabs = [];
    w.FPBState.aceEditors.clear();
    w.FPBState.toolTerminal = null;
    w._symTabDataCache.clear();
    w._symDerefState.clear();
    w._autoReadTimers.clear();
  }

  const VALUE = {
    success: true,
    name: 'g_total',
    addr: '0x20000000',
    size: 4,
    section: '.data',
    hex_data: '2a000000',
    c_type: 'int',
    decoded_value: '42',
  };

  /* ---------------------------------------------------------------- */
  describe('Symbol value tab (extra)', () => {
    it('shows the error text in the tab when the request throws', async () => {
      const term = newTerm();
      w.FPBState.editorTabs = [];
      global.fetch = async () => {
        throw new Error('backend offline');
      };
      await w.openSymbolValueTab('g_total', 'variable');
      const content = el('tabContent_symval_g_total');
      // the content element is created through document.createElement and
      // appended to the editor content area
      const holder = doc.querySelector('.editor-tabs-content');
      const created = holder.children[0];
      assertContains(created.innerHTML, 'backend offline');
      assertContains(created.innerHTML, 'codicon-error');
      assertContains(outText(term), 'Failed to load symbol value');
      assertTrue(content !== undefined);
      cleanup();
    });

    it('shows the backend error text in the tab', async () => {
      const term = newTerm();
      w.FPBState.editorTabs = [];
      setFetchResponse('/api/symbols/value', {
        success: false,
        error: 'symbol <gone> not found',
      });
      await w.openSymbolValueTab('gone', 'variable');
      const created = doc.querySelector('.editor-tabs-content').children[0];
      assertContains(created.innerHTML, 'symbol &lt;gone&gt; not found');
      assertContains(outText(term), 'Failed to load symbol value');
      assertEqual(w.FPBState.editorTabs.length, 1);
      cleanup();
    });

    it('a successful load renders the value and caches the data', async () => {
      newTerm();
      w.FPBState.editorTabs = [];
      setFetchResponse('/api/symbols/value', VALUE);
      await w.openSymbolValueTab('g_total', 'variable');
      const call = getFetchCalls().find((c) =>
        c.url.startsWith('/api/symbols/value'),
      );
      assertEqual(call.url, '/api/symbols/value?name=g_total');
      const created = doc.querySelector('.editor-tabs-content').children[0];
      assertContains(created.innerHTML, 'sym-tree-view');
      assertEqual(w._symTabDataCache.get('g_total').isConst, false);
      assertEqual(w.FPBState.editorTabs[0].title, 'g_total [var]');
      cleanup();
    });

    it('middle click on the tab header closes the tab', async () => {
      newTerm();
      w.FPBState.editorTabs = [];
      setFetchResponse('/api/symbols/value', VALUE);
      await w.openSymbolValueTab('g_total', 'variable');
      addToolbar();
      const header = el('editorTabsHeader').children[0];
      let prevented = 0;
      header.onmousedown({
        button: 0,
        preventDefault: () => prevented++,
        stopPropagation() {},
      });
      assertEqual(w.FPBState.editorTabs.length, 1);
      header.onmousedown({
        button: 1,
        preventDefault: () => prevented++,
        stopPropagation() {},
      });
      assertEqual(prevented, 1);
      assertEqual(w.FPBState.editorTabs.length, 0);
      cleanup();
    });

    it('a scalar value is shown as a one-node tree', () => {
      const html = w._renderSymbolValueContent(VALUE, false);
      assertContains(html, 'data-sym-name="g_total"');
      assertContains(html, 'g_total');
      assertContains(html, '>42<');
      assertContains(html, 'data-editable="true"');
    });

    it('a pointer value does not get the scalar tree', () => {
      const html = w._renderSymbolValueContent(
        Object.assign({}, VALUE, {
          is_pointer: true,
          hex_data: '00000000',
        }),
        false,
      );
      assertContains(html, 'sym-pointer-null');
      assertFalse(html.includes('sym-tree-view'));
    });
  });

  /* ---------------------------------------------------------------- */
  describe('GDB value summaries (extra)', () => {
    it('_getExpandableSummary describes arrays, small and large structs', () => {
      assertEqual(global._getExpandableSummary(null), '{...}');
      assertEqual(global._getExpandableSummary('text'), '{...}');
      assertEqual(global._getExpandableSummary([1, 2, 3]), '[3]');
      assertEqual(
        global._getExpandableSummary({ a: 1, b: 'x' }),
        '{a = 1, b = x}',
      );
      // three short members are still listed in full
      assertEqual(
        global._getExpandableSummary({ a: 1, b: 2, c: 3 }),
        '{a = 1, b = 2, c = 3}',
      );
      assertEqual(
        global._getExpandableSummary({ a: 1, b: 2, c: 3, d: 4 }),
        '{4 fields}',
      );
      assertEqual(
        global._getExpandableSummary({
          first: 'a_rather_long_value_number_one',
          second: 'another_rather_long_value_two',
        }),
        '{2 fields}',
      );
    });

    it('_renderExpandableChildren ignores tagged and scalar values', () => {
      assertEqual(global._renderExpandableChildren({ _kind: 'ptr' }, 1), '');
      assertEqual(global._renderExpandableChildren('x', 1), '');
      assertEqual(global._renderExpandableChildren(null, 1), '');
      assertContains(global._renderExpandableChildren({ a: 1 }, 1), 'a');
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Symbol tree interaction (extra)', () => {
    function treeNode(open) {
      const children = makeElement('children');
      children.style.display = open ? 'block' : 'none';
      const toggle = makeElement('toggle');
      const node = makeElement('node');
      node.querySelector = (sel) =>
        sel === ':scope > .sym-tree-children'
          ? children
          : sel === ':scope > .sym-tree-row > .sym-tree-toggle'
            ? toggle
            : null;
      node.hasAttribute = (n) => n === 'data-expandable';
      return { node, children, toggle };
    }

    it('_toggleTreeNode opens and closes a node', () => {
      const t = treeNode(false);
      global._toggleTreeNode(t.node);
      assertEqual(t.children.style.display, 'block');
      assertTrue(t.toggle.classList.contains('expanded'));
      global._toggleTreeNode(t.node);
      assertEqual(t.children.style.display, 'none');
      assertFalse(t.toggle.classList.contains('expanded'));
    });

    it('_toggleTreeNode tolerates missing node, children or toggle', () => {
      global._toggleTreeNode(null);
      const noChildren = makeElement('plain');
      noChildren.querySelector = () => null;
      global._toggleTreeNode(noChildren);
      const t = treeNode(false);
      t.node.querySelector = (sel) =>
        sel === ':scope > .sym-tree-children' ? t.children : null;
      global._toggleTreeNode(t.node);
      assertEqual(t.children.style.display, 'block');
    });

    function clickHandlers() {
      const hs = makeHelpers.loadTimeHandlers('click');
      assertTrue(hs.length > 0);
      return hs;
    }

    it('a click on an expandable row toggles its node', () => {
      const t = treeNode(false);
      const row = { parentElement: t.node };
      clickHandlers().forEach((h) =>
        h({ target: { closest: (s) => (s === '.sym-tree-row' ? row : null) } }),
      );
      assertEqual(t.children.style.display, 'block');
    });

    it('clicks elsewhere or on leaf rows do nothing', () => {
      const t = treeNode(false);
      t.node.hasAttribute = () => false;
      clickHandlers().forEach((h) => {
        h({ target: { closest: () => null } });
        h({ target: { closest: () => ({ parentElement: t.node }) } });
        h({ target: { closest: () => ({ parentElement: null }) } });
      });
      assertEqual(t.children.style.display, 'none');
    });

    function dblclick(valueEl) {
      const ev = {
        type: 'dblclick',
        target: {
          closest: (sel) =>
            sel === '.sym-tree-value[data-editable="true"]' ? valueEl : null,
        },
        prevented: 0,
        preventDefault() {
          this.prevented++;
        },
        stopPropagation() {},
      };
      makeHelpers.loadTimeHandlers('dblclick').forEach((h) => h(ev));
      return ev;
    }

    function editableValue(symName) {
      const view = symName ? { dataset: { symName } } : null;
      return makeElement('val', {
        dataset: { offset: '8', size: '2', type: 'short' },
        closest: (sel) => (sel === '.sym-tree-view' ? view : null),
      });
    }

    it('double click on an editable value opens the inline editor', async () => {
      const edit = spy();
      const restore = swapGlobals({ startInlineEdit: edit });
      let ev;
      try {
        ev = dblclick(editableValue('g_total'));
      } finally {
        restore();
      }
      assertEqual(ev.prevented, 1);
      assertEqual(edit.calls.length, 1);
      const opts = edit.calls[0][1];
      assertEqual(opts.type, 'short');
      assertEqual(opts.size, 2);
      setFetchResponse('/api/symbols/write', { success: true });
      const res = await opts.onCommit('0100');
      assertTrue(res.success);
      assertDeepEqual(
        JSON.parse(postsTo('/api/symbols/write')[0].options.body),
        {
          name: 'g_total',
          offset: 8,
          hex_data: '0100',
        },
      );
    });

    it('after a successful edit the symbol is read again', () => {
      const edit = spy();
      const read = spy();
      const restore = swapGlobals({
        startInlineEdit: edit,
        readSymbolFromDevice: read,
      });
      try {
        dblclick(editableValue('g_total'));
        edit.calls[0][1].onSuccess();
        w._symDerefState.set('g_total', true);
        edit.calls[0][1].onSuccess();
      } finally {
        restore();
        cleanup();
      }
      assertDeepEqual(read.calls, [
        ['g_total', false],
        ['g_total', true],
      ]);
    });

    it('double click outside a symbol tree is ignored', () => {
      const edit = spy();
      const restore = swapGlobals({ startInlineEdit: edit });
      let ev;
      try {
        dblclick(null);
        ev = dblclick(editableValue(null));
      } finally {
        restore();
      }
      assertEqual(ev.prevented, 0);
      assertEqual(edit.calls.length, 0);
    });

    it('_onDerefToggle remembers the choice and reads the symbol', () => {
      const read = spy();
      const restore = swapGlobals({ readSymbolFromDevice: read });
      try {
        w._onDerefToggle('g_ptr', true);
      } finally {
        restore();
      }
      assertEqual(w._symDerefState.get('g_ptr'), true);
      assertDeepEqual(read.calls, [['g_ptr', true]]);
      cleanup();
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Symbol click handlers (extra)', () => {
    function run(handler, name, addr, type) {
      const disasm = spy();
      const patch = spy();
      const value = spy();
      const restore = swapGlobals({
        openDisassembly: disasm,
        openManualPatchTab: patch,
        openSymbolValueTab: value,
      });
      try {
        handler(name, addr, type);
      } finally {
        restore();
      }
      return { disasm, patch, value };
    }

    it('single click: functions open the disassembly, data opens the value', () => {
      let r = run(w.onSymbolClick, 'main', '0x08000000', 'function');
      assertDeepEqual(r.disasm.calls, [['main', '0x08000000']]);
      assertEqual(r.value.calls.length, 0);
      r = run(w.onSymbolClick, 'g_total', '0x20000000', 'variable');
      assertDeepEqual(r.value.calls, [['g_total', 'variable']]);
      assertEqual(r.disasm.calls.length, 0);
      r = run(w.onSymbolClick, 'k_tab', '0x08010000', 'const');
      assertDeepEqual(r.value.calls, [['k_tab', 'const']]);
    });

    it('double click: functions open a patch tab, data opens the value', () => {
      let r = run(w.onSymbolDblClick, 'main', '0x08000000', 'function');
      assertDeepEqual(r.patch.calls, [['main', '0x08000000']]);
      r = run(w.onSymbolDblClick, 'main', '', 'function');
      assertDeepEqual(r.patch.calls, [['main', null]]);
      r = run(w.onSymbolDblClick, 'g_total', '0x20000000', 'variable');
      assertDeepEqual(r.value.calls, [['g_total', 'variable']]);
      assertEqual(r.patch.calls.length, 0);
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Symbol context menu actions (extra)', () => {
    function openMenu(name, addr, type) {
      w.showSymbolContextMenu(
        {
          preventDefault() {},
          stopPropagation() {},
          clientX: 1100,
          clientY: 900,
        },
        name,
        addr,
        type,
      );
    }

    it('the menu is moved back inside the viewport', () => {
      const menu = el('symbolContextMenu');
      menu.getBoundingClientRect = () => ({
        right: 5000,
        bottom: 5000,
        width: 160,
        height: 90,
      });
      openMenu('g_total', '0x20000000', 'variable');
      assertEqual(menu.style.display, 'block');
      assertEqual(menu.style.left, 1200 - 160 - 4 + 'px');
      assertEqual(menu.style.top, 1000 - 90 - 4 + 'px');
      assertContains(menu.innerHTML, "symbolContextAction('value')");
      assertContains(menu.innerHTML, "symbolContextAction('copy-addr')");
      w.hideSymbolContextMenu();
      assertEqual(menu.style.display, 'none');
    });

    it('function menus offer disassembly and patch creation', () => {
      openMenu('main', '0x08000000', 'function');
      const html = el('symbolContextMenu').innerHTML;
      assertContains(html, "symbolContextAction('disasm')");
      assertContains(html, "symbolContextAction('patch')");
      assertFalse(html.includes("symbolContextAction('value')"));
      w.symbolContextAction('copy-name');
    });

    function runAction(action, name, addr, type) {
      const disasm = spy();
      const patch = spy();
      const value = spy();
      const restore = swapGlobals({
        openDisassembly: disasm,
        openManualPatchTab: patch,
        openSymbolValueTab: value,
      });
      openMenu(name, addr, type);
      try {
        w.symbolContextAction(action);
      } finally {
        restore();
      }
      return { disasm, patch, value };
    }

    it('disasm opens the disassembly of the symbol', () => {
      const r = runAction('disasm', 'main', '0x08000000', 'function');
      assertDeepEqual(r.disasm.calls, [['main', '0x08000000']]);
      assertEqual(r.patch.calls.length, 0);
    });

    it('patch opens a manual patch tab, with null for a missing address', () => {
      let r = runAction('patch', 'main', '0x08000000', 'function');
      assertDeepEqual(r.patch.calls, [['main', '0x08000000']]);
      r = runAction('patch', 'main', '', 'function');
      assertDeepEqual(r.patch.calls, [['main', null]]);
    });

    it('value opens the value tab with the symbol type', () => {
      const r = runAction('value', 'k_tab', '0x08010000', 'const');
      assertDeepEqual(r.value.calls, [['k_tab', 'const']]);
    });

    it('an action without an open menu does nothing', () => {
      const disasm = spy();
      const restore = swapGlobals({ openDisassembly: disasm });
      try {
        w.symbolContextAction('disasm');
        w.symbolContextAction('disasm');
      } finally {
        restore();
      }
      assertEqual(disasm.calls.length, 0);
    });

    it('copy-name writes the name through the clipboard API', async () => {
      const term = newTerm();
      const written = [];
      const restore = swapGlobals({
        navigator: {
          language: 'en',
          clipboard: {
            writeText: (t) => {
              written.push(t);
              return Promise.resolve();
            },
          },
        },
      });
      try {
        openMenu('g_total', '0x20000000', 'variable');
        w.symbolContextAction('copy-name');
        openMenu('g_total', '0x20000000', 'variable');
        w.symbolContextAction('copy-addr');
        await flush();
      } finally {
        restore();
      }
      assertDeepEqual(written, ['g_total', '0x20000000']);
      assertContains(outText(term), 'Copied: g_total');
      assertContains(outText(term), 'Copied: 0x20000000');
      cleanup();
    });

    it('without a clipboard API a temporary textarea and execCommand are used', () => {
      const term = newTerm();
      const exec = spy();
      const body = doc.body;
      const added = [];
      const removed = [];
      const origAppend = body.appendChild;
      const origRemove = body.removeChild;
      body.appendChild = (c) => {
        added.push(c);
        return c;
      };
      body.removeChild = (c) => {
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
      const restore = swapGlobals({ navigator: { language: 'en' } });
      try {
        openMenu('g_total', '0x20000000', 'variable');
        w.symbolContextAction('copy-addr');
      } finally {
        restore();
        body.appendChild = origAppend;
        body.removeChild = origRemove;
        doc.createElement = origCreate;
        delete doc.execCommand;
      }
      assertEqual(added.length, 1);
      assertEqual(added[0].value, '0x20000000');
      assertEqual(added[0].select.calls.length, 1);
      assertDeepEqual(exec.calls, [['copy']]);
      assertEqual(removed[0], added[0]);
      assertContains(outText(term), 'Copied: 0x20000000');
      cleanup();
    });

    it('a failing legacy copy is reported as a warning', () => {
      const term = newTerm();
      const restore = swapGlobals({ navigator: { language: 'en' } });
      try {
        openMenu('g_total', '0x20000000', 'variable');
        w.symbolContextAction('copy-name');
      } finally {
        restore();
      }
      assertContains(outText(term), 'Copy failed');
      cleanup();
    });
  });

  /* ---------------------------------------------------------------- */
  describe('readSymbolFromDevice (extra)', () => {
    function progressElements() {
      const text = el('injectProgressText');
      const texts = [];
      Object.defineProperty(text, 'textContent', {
        configurable: true,
        get: () => texts[texts.length - 1],
        set: (v) => texts.push(v),
      });
      const fill = el('injectProgressFill');
      const widths = [];
      const backgrounds = [];
      let width = '';
      fill.style = {
        get width() {
          return width;
        },
        set width(v) {
          width = v;
          widths.push(v);
        },
        set background(v) {
          backgrounds.push(v);
        },
      };
      return {
        text,
        texts,
        fill,
        widths,
        backgrounds,
        bar: el('injectProgress'),
      };
    }

    it('shows progress while reading and refreshes the open tab', async () => {
      const term = newTerm();
      w.FPBState.editorTabs = [];
      const p = progressElements();
      const content = el('tabContent_symval_g_total');
      const btn = el('symAutoReadBtn_g_total');
      w._autoReadTimers.set('g_total', 1);
      setFetchResponse('/api/symbols/read/stream', {
        _stream: [
          sse({ type: 'status', symbol: 'g_total', size: 4 }),
          sse({ type: 'progress', percent: 50, read: 2, total: 4 }),
          sse(
            Object.assign({ type: 'result' }, VALUE, {
              deref_data: { size: 8, type_name: 'int', addr: '0x20000100' },
            }),
          ),
        ],
      });
      await w.readSymbolFromDevice('g_total', false);
      const call = getFetchCalls().find(
        (c) => c.url === '/api/symbols/read/stream',
      );
      assertDeepEqual(JSON.parse(call.options.body), {
        name: 'g_total',
        deref: false,
      });
      assertTrue(
        p.texts.some((t) => t.includes('g_total') && t.includes('4 bytes')),
      );
      assertTrue(p.texts.some((t) => t.includes('50%')));
      assertTrue(p.widths.includes('50%'));
      assertEqual(p.bar.style.display, 'none');
      assertContains(content.innerHTML, 'sym-tree-view');
      assertTrue(btn.classList.contains('active'));
      assertEqual(w._symTabDataCache.get('g_total').data.size, 4);
      assertContains(el('symStatus_g_total').textContent, 'Last read');
      const out = outText(term);
      assertContains(out, 'Read 4 bytes from device for g_total');
      assertContains(out, 'Read 8 bytes (deref int) at 0x20000100');
      cleanup();
    });

    it('takes the deref flag from the checkbox when none is given', async () => {
      newTerm();
      el('symDerefToggle_g_ptr').checked = true;
      setFetchResponse('/api/symbols/read/stream', {
        _stream: [
          sse({ type: 'result', success: true, size: 4, hex_data: '00' }),
        ],
      });
      await w.readSymbolFromDevice('g_ptr');
      const call = getFetchCalls().find(
        (c) => c.url === '/api/symbols/read/stream',
      );
      assertEqual(JSON.parse(call.options.body).deref, true);
      cleanup();
    });

    it('the remembered deref state wins over the checkbox', async () => {
      newTerm();
      el('symDerefToggle_g_ptr').checked = true;
      w._symDerefState.set('g_ptr', false);
      setFetchResponse('/api/symbols/read/stream', {
        _stream: [
          sse({ type: 'result', success: true, size: 4, hex_data: '00' }),
        ],
      });
      await w.readSymbolFromDevice('g_ptr');
      const call = getFetchCalls().find(
        (c) => c.url === '/api/symbols/read/stream',
      );
      assertEqual(JSON.parse(call.options.body).deref, false);
      cleanup();
    });

    it('a device error is shown in red and logged', async () => {
      const term = newTerm();
      const p = progressElements();
      setFetchResponse('/api/symbols/read/stream', {
        _stream: [sse({ type: 'result', success: false, error: 'timeout' })],
      });
      await w.readSymbolFromDevice('g_total', false);
      assertContains(outText(term), 'Read failed: timeout');
      assertContains(el('symStatus_g_total').textContent, 'Error: timeout');
      // red while the error is shown, reset when the bar is hidden again
      assertDeepEqual(p.backgrounds.slice(-2), ['#f44336', '']);
      assertEqual(p.bar.style.display, 'none');
      cleanup();
    });

    it('a failed request is shown as a read exception', async () => {
      const term = newTerm();
      const p = progressElements();
      setFetchResponse('/api/symbols/read/stream', {
        _ok: false,
        _status: 503,
      });
      await w.readSymbolFromDevice('g_total', false);
      assertContains(outText(term), 'Read exception');
      assertContains(el('symStatus_g_total').textContent, 'HTTP 503');
      assertTrue(p.backgrounds.includes('#f44336'));
      cleanup();
    });
  });

  /* ---------------------------------------------------------------- */
  describe('writeSymbolToDevice (extra)', () => {
    function hexTab(text) {
      const content = el('tabContent_symval_g_total');
      const dump = makeElement('dump', { textContent: text });
      content.querySelector = (sel) => (sel === '.sym-hex-dump' ? dump : null);
      return content;
    }
    const DUMP = '0x20000000: 2a 00 00 00  *...\n';

    it('writes the hex bytes shown in the dump', async () => {
      const term = newTerm();
      hexTab(DUMP);
      setFetchResponse('/api/symbols/write', { success: true });
      await w.writeSymbolToDevice('g_total');
      const body = JSON.parse(postsTo('/api/symbols/write')[0].options.body);
      assertDeepEqual(body, { name: 'g_total', hex_data: '2a000000' });
      assertContains(el('symStatus_g_total').textContent, 'Written at');
      assertContains(outText(term), 'Wrote to device for g_total');
      cleanup();
    });

    it('reports a missing dump and invalid hex without writing', async () => {
      const term = newTerm();
      const content = el('tabContent_symval_g_total');
      content.querySelector = () => null;
      await w.writeSymbolToDevice('g_total');
      assertContains(outText(term), 'No hex data to write');
      hexTab('0x20000000: zz yy  ..\n');
      await w.writeSymbolToDevice('g_total');
      assertContains(outText(term), 'Invalid hex data');
      assertEqual(postsTo('/api/symbols/write').length, 0);
      cleanup();
    });

    it('shows the device error and keeps the status line', async () => {
      const term = newTerm();
      hexTab(DUMP);
      setFetchResponse('/api/symbols/write', {
        success: false,
        error: 'locked',
      });
      await w.writeSymbolToDevice('g_total');
      assertContains(outText(term), 'Write failed: locked');
      assertContains(el('symStatus_g_total').textContent, 'Error: locked');
      cleanup();
    });

    it('shows an exception message when the request throws', async () => {
      const term = newTerm();
      hexTab(DUMP);
      global.fetch = async () => {
        throw new Error('bus error');
      };
      await w.writeSymbolToDevice('g_total');
      assertContains(outText(term), 'Write exception');
      assertContains(el('symStatus_g_total').textContent, 'Error: bus error');
      cleanup();
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Memory view and re-render (extra)', () => {
    it('logs an exception when the memory read request throws', async () => {
      const term = newTerm();
      w.FPBState.editorTabs = [];
      global.fetch = async () => {
        throw new Error('no link');
      };
      await w.readMemoryAddress('0x20000000', 16);
      assertContains(outText(term), 'Memory read exception');
      assertEqual(w.FPBState.editorTabs.length, 0);
      cleanup();
    });

    it('the memory tab closes on middle click', async () => {
      newTerm();
      w.FPBState.editorTabs = [];
      setFetchResponse('/api/memory/read', {
        success: true,
        addr: '0x20000000',
        size: 4,
        hex_data: '01020304',
      });
      await w.readMemoryAddress('0x20000000', 4);
      addToolbar();
      assertEqual(w.FPBState.editorTabs[0].type, 'memory-viewer');
      const header = el('editorTabsHeader').children[0];
      header.onmousedown({
        button: 1,
        preventDefault() {},
        stopPropagation() {},
      });
      assertEqual(w.FPBState.editorTabs.length, 0);
      cleanup();
    });

    it('_rerenderSymbolTabs redraws cached viewers and keeps the scroll offset', () => {
      w.FPBState.editorTabs = [
        { id: 'symval_a', type: 'var-viewer', symName: 'a' },
        { id: 'symval_b', type: 'const-viewer', symName: 'b' },
        { id: 'symval_c', type: 'var-viewer', symName: 'c' },
        { id: 'asm_d', type: 'asm', symName: 'd' },
        { id: 'symval_e', type: 'var-viewer', symName: 'e' },
      ];
      w._symTabDataCache.set('a', { data: VALUE, isConst: false });
      w._symTabDataCache.set('b', {
        data: Object.assign({}, VALUE, { name: 'b' }),
        isConst: true,
      });
      w._symTabDataCache.set('d', { data: VALUE, isConst: false });
      w._symTabDataCache.set('e', { data: VALUE, isConst: false });
      w._autoReadTimers.set('a', 1);
      const oldContainer = { scrollTop: 120 };
      const newContainer = { scrollTop: 0 };
      const a = el('tabContent_symval_a');
      let rendered = false;
      a.querySelector = (sel) =>
        sel === '.sym-viewer-container'
          ? rendered
            ? newContainer
            : oldContainer
          : null;
      Object.defineProperty(a, 'innerHTML', {
        configurable: true,
        get: () => a._innerHTML,
        set: (v) => {
          rendered = true;
          a._innerHTML = v;
        },
      });
      const btn = el('symAutoReadBtn_a');
      const b = el('tabContent_symval_b');
      // tab "e" has a cache entry but its content element is gone
      const origGet = doc.getElementById;
      doc.getElementById = (id) =>
        id === 'tabContent_symval_e' ? null : origGet.call(doc, id);
      try {
        w._rerenderSymbolTabs();
      } finally {
        doc.getElementById = origGet;
      }
      assertContains(a.innerHTML, 'sym-tree-view');
      assertEqual(newContainer.scrollTop, 120);
      assertTrue(btn.classList.contains('active'));
      assertContains(b.innerHTML, 'sym-tree-view');
      // tab "c" has no cached data and "d" is not a symbol viewer
      assertEqual(el('tabContent_symval_c').innerHTML, '');
      cleanup();
    });
  });
};
