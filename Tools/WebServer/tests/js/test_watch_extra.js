/**
 * Additional behaviour tests for features/watch.js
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

  const NODE_SEL = (id) =>
    `.watch-tree-node[data-watch-id="${id}"][data-depth="0"]`;

  function failingFetch(message) {
    global.fetch = async () => {
      throw new Error(message);
    };
  }

  /** Make document.querySelector answer for selectors in `map`. */
  function stubQuery(map) {
    const orig = doc.querySelector;
    doc.querySelector = (sel) =>
      Object.prototype.hasOwnProperty.call(map, sel)
        ? map[sel]
        : orig.call(doc, sel);
    return () => {
      doc.querySelector = orig;
    };
  }

  const SCALAR = {
    success: true,
    addr: '0x20000010',
    size: 4,
    type_name: 'uint32_t',
    is_aggregate: false,
    hex_data: '01000000',
  };

  const STRUCT = {
    success: true,
    addr: '0x20000100',
    size: 8,
    type_name: 'struct cfg',
    is_aggregate: true,
    hex_data: '0100000000100020',
    struct_layout: [
      { name: 'count', offset: 0, size: 4, type_name: 'int' },
      { name: 'next', offset: 4, size: 4, type_name: 'int *' },
    ],
  };

  /* ---------------------------------------------------------------- */
  describe('Watch API error handling', () => {
    [
      ['watchEvaluate', () => w.watchEvaluate('x', true)],
      ['watchDeref', () => w.watchDeref('0x1', 'int *')],
      ['watchAdd', () => w.watchAdd('x')],
      ['watchRemove', () => w.watchRemove(1)],
      ['watchGetList', () => w.watchGetList()],
      ['watchClear', () => w.watchClear()],
    ].forEach(([name, call]) => {
      it(`${name} returns the failure instead of throwing`, async () => {
        failingFetch('link down');
        const r = await call();
        assertFalse(r.success);
        assertEqual(r.error, 'link down');
      });
    });

    it('watchDeref defaults max_size to 256 and forwards the type', async () => {
      setFetchResponse('/api/watch_expr/deref', { success: true });
      await w.watchDeref('0x2000', 'int *');
      const body = JSON.parse(postsTo('/api/watch_expr/deref')[0].options.body);
      assertDeepEqual(body, {
        addr: '0x2000',
        type_name: 'int *',
        max_size: 256,
      });
      await w.watchDeref('0x2000', 'int *', 64);
      const body2 = JSON.parse(
        postsTo('/api/watch_expr/deref')[1].options.body,
      );
      assertEqual(body2.max_size, 64);
    });

    it('_saveWatchesToStorage warns when storage refuses the write', () => {
      const warnings = [];
      const origWarn = console.warn;
      console.warn = (...a) => warnings.push(a.join(' '));
      const origSet = browserGlobals.localStorage.setItem;
      browserGlobals.localStorage.setItem = () => {
        throw new Error('quota');
      };
      try {
        w._saveWatchesToStorage();
      } finally {
        browserGlobals.localStorage.setItem = origSet;
        console.warn = origWarn;
      }
      assertEqual(warnings.length, 1);
      assertContains(warnings[0], 'Failed to save watch expressions');
      assertContains(warnings[0], 'quota');
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Watch value rendering (extra)', () => {
    it('shows the raw hex bytes when nothing can be decoded', () => {
      const restore = swapGlobals({ _decodeFieldValue: () => '' });
      try {
        const html = w._renderWatchValue({
          hex_data: 'aabbcc',
          size: 3,
          type_name: 'unknown_t',
        });
        assertContains(html, 'class="watch-hex"');
        assertContains(html, 'aa bb cc');
        assertFalse(html.includes('watch-decoded'));
      } finally {
        restore();
      }
    });

    it('shows decoded value with the hex as a hint', () => {
      const restore = swapGlobals({ _decodeFieldValue: () => '42' });
      try {
        const html = w._renderWatchValue({
          hex_data: '2a000000',
          size: 4,
          type_name: 'int',
        });
        assertContains(html, '<span class="watch-decoded">42</span>');
        assertContains(html, '(2a 00 00 00)');
      } finally {
        restore();
      }
    });

    it('pointer members get a dereference button unless they are null', () => {
      const restore = swapGlobals({
        _extractFieldHex: (hex, off, size) => hex.substr(off * 2, size * 2),
        _decodeFieldValue: (hex, off) => (off === 0 ? '1' : '0x20001000'),
      });
      try {
        const html = w._buildWatchTreeNode(7, 'cfg', 'cfg', STRUCT, 0);
        assertContains(html, "watchDerefField('7.1', '0x20001000', 'int *')");
        assertContains(html, 'title="Dereference"');
        assertContains(html, 'data-editable="true"');
        // the pointer field itself is not editable, the int field is
        assertContains(html, 'data-addr="0x20000100"');
        assertFalse(html.includes('data-addr="0x20000104"'));
      } finally {
        restore();
      }
      const restoreNull = swapGlobals({
        _extractFieldHex: (hex, off, size) => hex.substr(off * 2, size * 2),
        _decodeFieldValue: () => '0x00000000',
      });
      try {
        const html = w._buildWatchTreeNode(7, 'cfg', 'cfg', STRUCT, 0);
        assertFalse(html.includes('watchDerefField'));
      } finally {
        restoreNull();
      }
    });

    it('the struct table lists every field with a pointer button', () => {
      const html = w._renderWatchStructTable(
        '0100000000100020',
        STRUCT.struct_layout,
      );
      assertContains(html, 'class="watch-field-name">count<');
      assertContains(html, 'class="watch-field-name">next<');
      const buttons = html.split('watch-deref-btn').length - 1;
      assertEqual(buttons, 1);
    });
  });

  /* ---------------------------------------------------------------- */
  describe('watchDerefField / watchRenderAll (extra)', () => {
    it('logs the reason when a dereference fails', async () => {
      const term = newTerm();
      setFetchResponse('/api/watch_expr/deref', {
        success: false,
        error: 'bad address',
      });
      await w.watchDerefField('1.1', '0x0', 'int *');
      assertContains(outText(term), 'Deref failed: bad address');
      assertEqual(postsTo('/api/watch_expr/add').length, 0);
    });

    it('adds a pointer expression when a dereference succeeds', async () => {
      newTerm();
      setFetchResponse('/api/watch_expr/deref', { success: true });
      setFetchResponse('/api/watch_expr/add', { success: true, id: 55 });
      setFetchResponse('/api/watch_expr/list', { success: true, watches: [] });
      await w.watchDerefField('1.1', '0x20001000', 'int *');
      const body = JSON.parse(postsTo('/api/watch_expr/add')[0].options.body);
      assertEqual(body.expr, '*(int *)0x20001000');
    });

    it('watchRenderAll renders cached entries and evaluates the others', async () => {
      w._watchDataCache.clear();
      w._watchDataCache.set(1, { expr: 'cached_var', data: SCALAR });
      setFetchResponse('/api/watch_expr/list', {
        success: true,
        watches: [
          { id: 1, expr: 'cached_var' },
          { id: 2, expr: 'fresh_var' },
        ],
      });
      setFetchResponse(
        '/api/watch_expr/evaluate',
        Object.assign({}, SCALAR, {
          hex_data: '02000000',
        }),
      );
      await w.watchRenderAll();
      const panel = el('watchPanel');
      assertContains(panel.innerHTML, 'cached_var');
      assertContains(panel.innerHTML, 'fresh_var');
      const evals = postsTo('/api/watch_expr/evaluate');
      assertEqual(evals.length, 1);
      assertEqual(JSON.parse(evals[0].options.body).expr, 'fresh_var');
      assertEqual(w._watchDataCache.get(2).data.hex_data, '02000000');
      w._watchDataCache.clear();
    });

    it('watchRenderAll leaves the panel alone when listing fails', async () => {
      const panel = el('watchPanel');
      panel.innerHTML = 'untouched';
      setFetchResponse('/api/watch_expr/list', { success: false });
      await w.watchRenderAll();
      assertEqual(panel.innerHTML, 'untouched');
    });
    it('watchRenderAll copes with a list reply that has no watches', async () => {
      const panel = el('watchPanel');
      panel.innerHTML = 'untouched';
      setFetchResponse('/api/watch_expr/list', { success: true });
      await w.watchRenderAll();
      assertContains(panel.innerHTML, 'No watch expressions');
    });
  });

  /* ---------------------------------------------------------------- */
  describe('watchRefreshOne / watchRefreshAll (extra)', () => {
    it('highlights a changed value for a moment', async () => {
      w._watchDataCache.clear();
      w._watchDataCache.set(5, { expr: 'v', data: SCALAR });
      setFetchResponse(
        '/api/watch_expr/evaluate',
        Object.assign({}, SCALAR, {
          hex_data: '02000000',
        }),
      );
      const valueEl = makeElement('val');
      const restoreQ = stubQuery({
        '.watch-node-value[data-node-id="5"]': valueEl,
      });
      const timers = [];
      const restoreT = swapGlobals({
        setTimeout: (fn, ms) => {
          timers.push({ fn, ms });
          return timers.length;
        },
      });
      try {
        await w.watchRefreshOne(5, 'v');
        assertEqual(timers.length, 1);
        assertEqual(timers[0].ms, 50);
        timers[0].fn();
        assertTrue(valueEl.classList.contains('changed'));
        assertEqual(timers[1].ms, 1000);
        timers[1].fn();
        assertFalse(valueEl.classList.contains('changed'));
      } finally {
        restoreT();
        restoreQ();
      }
      w._watchDataCache.clear();
    });

    it('does not highlight an unchanged value', async () => {
      w._watchDataCache.clear();
      w._watchDataCache.set(5, { expr: 'v', data: SCALAR });
      setFetchResponse('/api/watch_expr/evaluate', SCALAR);
      const timers = [];
      const restoreT = swapGlobals({
        setTimeout: (fn, ms) => timers.push({ fn, ms }),
      });
      try {
        await w.watchRefreshOne(5, 'v');
      } finally {
        restoreT();
      }
      assertEqual(timers.length, 0);
      w._watchDataCache.clear();
    });

    it('replaces the rendered node and drops its old children', async () => {
      w._watchDataCache.clear();
      let childrenRemoved = 0;
      const parent = makeElement('par');
      parent.querySelector = (sel) =>
        sel === '.watch-tree-children[data-parent="9"]'
          ? { remove: () => childrenRemoved++ }
          : null;
      const node = makeElement('node', { parentElement: parent });
      const restoreQ = stubQuery({ [NODE_SEL(9)]: node });
      setFetchResponse('/api/watch_expr/evaluate', SCALAR);
      try {
        await w.watchRefreshOne(9, 'counter');
      } finally {
        restoreQ();
      }
      assertEqual(childrenRemoved, 1);
      assertContains(node.outerHTML, 'data-watch-id="9"');
      assertContains(node.outerHTML, 'counter');
      assertContains(node.outerHTML, 'data-editable="true"');
      w._watchDataCache.clear();
    });

    it('replaces a node that has no children container', async () => {
      w._watchDataCache.clear();
      const parent = makeElement('par2');
      parent.querySelector = () => null;
      const node = makeElement('node2', { parentElement: parent });
      const restoreQ = stubQuery({ [NODE_SEL(3)]: node });
      setFetchResponse('/api/watch_expr/evaluate', SCALAR);
      try {
        await w.watchRefreshOne(3, 'x');
      } finally {
        restoreQ();
      }
      assertContains(node.outerHTML, 'data-watch-id="3"');
      w._watchDataCache.clear();
    });

    it('watchRefreshAll evaluates each listed watch', async () => {
      w._watchDataCache.clear();
      setFetchResponse('/api/watch_expr/list', {
        success: true,
        watches: [
          { id: 1, expr: 'a' },
          { id: 2, expr: 'b' },
        ],
      });
      setFetchResponse('/api/watch_expr/evaluate', SCALAR);
      await w.watchRefreshAll();
      const exprs = postsTo('/api/watch_expr/evaluate').map(
        (c) => JSON.parse(c.options.body).expr,
      );
      assertDeepEqual(exprs, ['a', 'b']);
      assertEqual(w._watchDataCache.get(2).expr, 'b');
      w._watchDataCache.clear();
    });

    it('watchRefreshAll does nothing when listing fails', async () => {
      setFetchResponse('/api/watch_expr/list', { success: false });
      await w.watchRefreshAll();
      assertEqual(postsTo('/api/watch_expr/evaluate').length, 0);
    });
    it('watchRefreshAll copes with a list reply that has no watches', async () => {
      setFetchResponse('/api/watch_expr/list', { success: true });
      await w.watchRefreshAll();
      assertEqual(postsTo('/api/watch_expr/evaluate').length, 0);
    });
  });

  /* ---------------------------------------------------------------- */
  describe('watchRemoveEntry (extra)', () => {
    it('removes node and children and shows the empty message', async () => {
      w._watchDataCache.set(4, { expr: 'gone', data: SCALAR });
      w._watchExpandedState.set('4', true);
      let childrenRemoved = 0;
      let nodeRemoved = 0;
      const parent = makeElement('p4');
      parent.querySelector = () => ({ remove: () => childrenRemoved++ });
      const node = makeElement('n4', {
        parentElement: parent,
        remove: () => nodeRemoved++,
      });
      const restoreQ = stubQuery({ [NODE_SEL(4)]: node });
      const panel = el('watchPanel');
      panel.querySelectorAll = () => [];
      setFetchResponse('/api/watch_expr/remove', { success: true });
      try {
        await w.watchRemoveEntry(4);
      } finally {
        restoreQ();
      }
      assertEqual(childrenRemoved, 1);
      assertEqual(nodeRemoved, 1);
      assertFalse(w._watchExpandedState.has('4'));
      assertEqual(
        JSON.parse(postsTo('/api/watch_expr/remove')[0].options.body).id,
        4,
      );
      assertContains(panel.innerHTML, 'watch-empty');
      assertContains(panel.innerHTML, 'No watch expressions');
    });

    it('keeps the panel when other watches remain, and stops its timer', async () => {
      const cleared = [];
      const restoreG = swapGlobals({
        clearInterval: (id) => cleared.push(id),
      });
      w._watchAutoTimers.set(6, 321);
      const panel = el('watchPanel');
      panel.innerHTML = 'rows';
      panel.querySelectorAll = () => [{}];
      setFetchResponse('/api/watch_expr/remove', { success: true });
      try {
        await w.watchRemoveEntry(6);
      } finally {
        restoreG();
      }
      assertEqual(panel.innerHTML, 'rows');
      assertDeepEqual(cleared, [321]);
      assertFalse(w._watchAutoTimers.has(6));
    });
  });

  /* ---------------------------------------------------------------- */
  describe('watchStartEditExpr', () => {
    function setup(opts) {
      const o = opts || {};
      const nameSpan = makeElement('nm', { textContent: 'old_expr' });
      nameSpan.replaceWith = spy();
      const parent = makeElement('par');
      parent.querySelector = () => null;
      const node = makeElement('node', { parentElement: parent });
      node.querySelector = (sel) =>
        sel === '.watch-node-name' && !o.noName ? nameSpan : null;
      const restoreQ = stubQuery({ [NODE_SEL(11)]: o.noNode ? null : node });
      const origCreate = doc.createElement;
      let input = null;
      doc.createElement = function (tag) {
        const e = origCreate.call(doc, tag);
        if (tag === 'input') {
          input = e;
          e.replaceWith = spy();
          e.select = spy();
          e.focus = spy();
          e.blur = spy();
        }
        return e;
      };
      w._watchDataCache.clear();
      w._watchDataCache.set(11, { expr: 'old_expr', data: SCALAR });
      return {
        nameSpan,
        node,
        getInput: () => input,
        restore: () => {
          doc.createElement = origCreate;
          restoreQ();
        },
      };
    }

    it('swaps the name for a focused input holding the expression', () => {
      const s = setup();
      try {
        w.watchStartEditExpr(11, 'old_expr');
        const input = s.getInput();
        assertEqual(input.type, 'text');
        assertEqual(input.className, 'watch-node-name-input');
        assertEqual(input.value, 'old_expr');
        assertEqual(s.nameSpan.replaceWith.calls[0][0], input);
        assertEqual(input.focus.calls.length, 1);
        assertEqual(input.select.calls.length, 1);
      } finally {
        s.restore();
      }
    });

    it('does nothing when the node or its name is missing', () => {
      const a = setup({ noNode: true });
      try {
        w.watchStartEditExpr(11, 'old_expr');
        assertEqual(a.getInput(), null);
      } finally {
        a.restore();
      }
      const b = setup({ noName: true });
      try {
        w.watchStartEditExpr(11, 'old_expr');
        assertEqual(b.getInput(), null);
      } finally {
        b.restore();
      }
    });

    it('Enter blurs the input and Escape cancels without committing', async () => {
      const s = setup();
      try {
        w.watchStartEditExpr(11, 'old_expr');
        const input = s.getInput();
        let prevented = 0;
        const ev = (key) => ({
          type: 'keydown',
          key,
          preventDefault: () => prevented++,
        });
        input.dispatchEvent(ev('Enter'));
        assertEqual(prevented, 1);
        assertEqual(input.blur.calls.length, 1);
        input.dispatchEvent(ev('a'));
        assertEqual(prevented, 1);
        input.value = 'new_expr';
        input.dispatchEvent(ev('Escape'));
        assertEqual(prevented, 2);
        assertEqual(input.replaceWith.calls.length, 1);
        assertEqual(input.replaceWith.calls[0][0], s.nameSpan);
        assertEqual(s.nameSpan.replaceWith.calls.length, 1);
        // The blur handler was removed by Escape: nothing is committed
        input.dispatchEvent({ type: 'blur' });
        await flush();
        assertEqual(postsTo('/api/watch_expr/remove').length, 0);
      } finally {
        s.restore();
      }
    });

    it('committing an unchanged or empty expression restores the name', async () => {
      const s = setup();
      try {
        w.watchStartEditExpr(11, 'old_expr');
        const input = s.getInput();
        input.value = '  old_expr ';
        input.dispatchEvent({ type: 'blur' });
        await flush();
        assertEqual(input.replaceWith.calls[0][0], s.nameSpan);
        input.value = '   ';
        input.dispatchEvent({ type: 'blur' });
        await flush();
        assertEqual(input.replaceWith.calls.length, 2);
        assertEqual(getFetchCalls().length, 0);
      } finally {
        s.restore();
      }
    });

    it('committing a new expression replaces the watch and its node', async () => {
      const s = setup();
      setFetchResponse('/api/watch_expr/remove', { success: true });
      setFetchResponse('/api/watch_expr/add', { success: true, id: 12 });
      setFetchResponse('/api/watch_expr/evaluate', SCALAR);
      w._watchExpandedState.set('11', true);
      try {
        w.watchStartEditExpr(11, 'old_expr');
        const input = s.getInput();
        input.value = ' new_expr ';
        input.dispatchEvent({ type: 'blur' });
        await flush();
        const rem = JSON.parse(
          postsTo('/api/watch_expr/remove')[0].options.body,
        );
        assertEqual(rem.id, 11);
        const add = JSON.parse(postsTo('/api/watch_expr/add')[0].options.body);
        assertEqual(add.expr, 'new_expr');
        assertFalse(w._watchDataCache.has(11));
        assertEqual(w._watchDataCache.get(12).expr, 'new_expr');
        assertFalse(w._watchExpandedState.has('11'));
        assertContains(s.node.outerHTML, 'data-watch-id="12"');
        assertContains(s.node.outerHTML, 'new_expr');
      } finally {
        s.restore();
      }
      w._watchDataCache.clear();
    });

    it('a refused new expression puts the old name back', async () => {
      const s = setup();
      setFetchResponse('/api/watch_expr/remove', { success: true });
      setFetchResponse('/api/watch_expr/add', {
        success: false,
        error: 'syntax',
      });
      try {
        w.watchStartEditExpr(11, 'old_expr');
        const input = s.getInput();
        s.nameSpan.textContent = 'edited';
        input.value = 'bad(';
        input.dispatchEvent({ type: 'blur' });
        await flush();
        assertEqual(s.nameSpan.textContent, 'old_expr');
        assertEqual(input.replaceWith.calls[0][0], s.nameSpan);
        assertEqual(postsTo('/api/watch_expr/evaluate').length, 0);
      } finally {
        s.restore();
      }
    });
  });

  /* ---------------------------------------------------------------- */
  describe('watchAddFromInput (extra)', () => {
    it('logs the server error and keeps the typed text', async () => {
      const term = newTerm();
      const input = el('watchExprInput');
      input.value = 'oops';
      setFetchResponse('/api/watch_expr/add', {
        success: false,
        error: 'unknown symbol',
      });
      await w.watchAddFromInput();
      assertContains(outText(term), 'Watch add failed: unknown symbol');
      assertEqual(input.value, 'oops');
      assertEqual(postsTo('/api/watch_expr/evaluate').length, 0);
    });

    it('appends the new node to the panel and removes the placeholder', async () => {
      w._watchDataCache.clear();
      const input = el('watchExprInput');
      input.value = 'g_total';
      setFetchResponse('/api/watch_expr/add', { success: true, id: 31 });
      setFetchResponse('/api/watch_expr/evaluate', SCALAR);
      const panel = el('watchPanel');
      let placeholderRemoved = 0;
      const inserted = [];
      panel.querySelector = (sel) =>
        sel === '.watch-empty' ? { remove: () => placeholderRemoved++ } : null;
      panel.insertAdjacentHTML = (pos, html) => inserted.push([pos, html]);
      await w.watchAddFromInput();
      assertEqual(placeholderRemoved, 1);
      assertEqual(inserted.length, 1);
      assertEqual(inserted[0][0], 'beforeend');
      assertContains(inserted[0][1], 'data-watch-id="31"');
      assertContains(inserted[0][1], 'g_total');
      w._watchDataCache.clear();
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Inline value edit on double click', () => {
    function handler() {
      const hs = makeHelpers.loadTimeHandlers('dblclick');
      assertTrue(hs.length > 0);
      // The watch panel handler is the one that calls startInlineEdit with a
      // watch-node selector; both handlers are driven with the same event.
      return hs;
    }

    function editable(data) {
      return makeElement('v', {
        dataset: Object.assign(
          {
            addr: '0x20000010',
            size: '4',
            type: 'uint32_t',
            watchId: '8',
            watchExpr: 'counter',
          },
          data || {},
        ),
      });
    }

    function fire(valueEl) {
      const flags = { prevented: 0, stopped: 0, selector: null };
      const ev = {
        type: 'dblclick',
        target: {
          closest: (sel) => {
            if (sel.startsWith('.watch-node-value')) {
              flags.selector = sel;
              return valueEl;
            }
            return null;
          },
        },
        preventDefault: () => flags.prevented++,
        stopPropagation: () => flags.stopped++,
      };
      handler().forEach((h) => h(ev));
      return flags;
    }

    it('opens an inline editor with the field description', () => {
      const edit = spy();
      const restore = swapGlobals({ startInlineEdit: edit });
      const valueEl = editable();
      let flags;
      try {
        flags = fire(valueEl);
      } finally {
        restore();
      }
      assertEqual(flags.selector, '.watch-node-value[data-editable="true"]');
      assertEqual(flags.prevented, 1);
      assertEqual(flags.stopped, 1);
      assertEqual(edit.calls.length, 1);
      assertEqual(edit.calls[0][0], valueEl);
      assertEqual(edit.calls[0][1].type, 'uint32_t');
      assertEqual(edit.calls[0][1].size, 4);
    });

    it('commit writes the bytes to device memory', async () => {
      const edit = spy();
      const restore = swapGlobals({ startInlineEdit: edit });
      try {
        fire(editable());
      } finally {
        restore();
      }
      setFetchResponse('/api/memory/write', { success: true });
      const result = await edit.calls[0][1].onCommit('2a000000');
      assertTrue(result.success);
      const call = postsTo('/api/memory/write')[0];
      assertDeepEqual(JSON.parse(call.options.body), {
        addr: '0x20000010',
        hex_data: '2a000000',
      });
    });

    it('success refreshes the owning watch expression', async () => {
      w._watchDataCache.clear();
      const edit = spy();
      const restore = swapGlobals({ startInlineEdit: edit });
      try {
        fire(editable());
      } finally {
        restore();
      }
      setFetchResponse('/api/watch_expr/evaluate', SCALAR);
      edit.calls[0][1].onSuccess();
      await flush();
      const evals = postsTo('/api/watch_expr/evaluate');
      assertEqual(evals.length, 1);
      assertEqual(JSON.parse(evals[0].options.body).expr, 'counter');
      assertEqual(w._watchDataCache.get(8).expr, 'counter');
      w._watchDataCache.clear();
    });

    it('success without a watch id does not refresh anything', async () => {
      const edit = spy();
      const restore = swapGlobals({ startInlineEdit: edit });
      try {
        fire(editable({ watchId: undefined }));
      } finally {
        restore();
      }
      edit.calls[0][1].onSuccess();
      await flush();
      assertEqual(postsTo('/api/watch_expr/evaluate').length, 0);
    });

    it('ignores double clicks elsewhere or on fields without an address', () => {
      const edit = spy();
      const restore = swapGlobals({ startInlineEdit: edit });
      let flags;
      try {
        flags = fire(null);
        assertEqual(flags.prevented, 0);
        flags = fire(editable({ addr: '' }));
        assertEqual(flags.prevented, 0);
      } finally {
        restore();
      }
      assertEqual(edit.calls.length, 0);
    });
  });
};
