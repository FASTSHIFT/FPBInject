/**
 * Additional behaviour tests for features/quick-commands.js
 * (drag & drop, macro execution/abort, macro editor, menus, export/import).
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
const { browserGlobals, getDocumentEventListeners } = require('./mocks');
const makeHelpers = require('./helpers');

module.exports = function (w) {
  const H = makeHelpers(w);
  const { swapGlobals, spy, makeElement, flush } = H;
  const doc = browserGlobals.document;
  const store = browserGlobals.localStorage;
  const el = (id) => doc.getElementById(id);

  const CMD_KEY = 'fpbinject-quick-commands';
  const META_KEY = 'fpbinject-quick-command-groups';

  const seed = (cmds) => store.setItem(CMD_KEY, JSON.stringify(cmds));
  const seedMeta = (meta) => store.setItem(META_KEY, JSON.stringify(meta));
  const stored = () => JSON.parse(store.getItem(CMD_KEY) || '[]');
  const storedMeta = () => JSON.parse(store.getItem(META_KEY) || '[]');

  const single = (id, extra) =>
    Object.assign(
      {
        id,
        name: id,
        type: 'single',
        command: id,
        appendNewline: true,
        order: 0,
        group: null,
      },
      extra || {},
    );

  const fire = (type, e) =>
    (getDocumentEventListeners()[type] || []).forEach((h) => h(e || {}));

  function dataTransfer() {
    return { effectAllowed: '', dropEffect: '', setData: spy() };
  }

  function stubRadios(isMacro) {
    const macro = makeElement('r-macro', { checked: !!isMacro });
    const singleR = makeElement('r-single', { checked: !isMacro });
    const orig = doc.querySelector;
    doc.querySelector = (sel) =>
      sel.includes('value="macro"')
        ? macro
        : sel.includes('value="single"')
          ? singleR
          : orig.call(doc, sel);
    return {
      macro,
      single: singleR,
      restore: () => {
        doc.querySelector = orig;
      },
    };
  }

  function stepEl(cmd, delay, nl) {
    const c = makeElement('sc', { value: cmd });
    const d = makeElement('sd', { value: String(delay) });
    const n = makeElement('sn', { checked: nl });
    const s = makeElement('step');
    s.querySelector = (sel) =>
      ({
        '.qc-step-cmd': c,
        '.qc-step-delay': d,
        '.qc-step-nl-check': n,
      })[sel] || null;
    return s;
  }

  function menuEvent(x, y) {
    return {
      preventDefault() {},
      stopPropagation() {},
      clientX: x,
      clientY: y,
    };
  }

  /* ---------------------------------------------------------------- */
  describe('Quick command escape display (extra)', () => {
    it('escapes backslash and carriage return for display', () => {
      assertEqual(w.escapeCommandForDisplay('a\\b'), 'a\\\\b');
      assertEqual(w.escapeCommandForDisplay('x\ry'), 'x\\ry');
      assertEqual(w.escapeCommandForDisplay('\x03'), '\\x03');
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Quick command list context menus (extra)', () => {
    it('right click on an item or a group opens the matching menu', () => {
      seed([single('qc_a'), single('qc_b', { group: 'Tools', order: 1 })]);
      const itemMenu = spy();
      const groupMenu = spy();
      const restore = swapGlobals({
        showQcContextMenu: itemMenu,
        showGroupContextMenu: groupMenu,
      });
      try {
        w.renderQuickCommands();
        const list = el('quickCommandList');
        const group = list.children.find((c) => c.className === 'qc-group');
        const item = list.children.find((c) => c.className === 'qc-item');
        let prevented = 0;
        const ev = { preventDefault: () => prevented++ };
        group.oncontextmenu(ev);
        item.oncontextmenu(ev);
        assertEqual(prevented, 2);
        assertDeepEqual(groupMenu.calls, [[ev, 'Tools']]);
        assertDeepEqual(itemMenu.calls, [[ev, 'qc_a']]);
      } finally {
        restore();
      }
    });

    function clampMenu(menuId, show) {
      const menu = el(menuId);
      menu.getBoundingClientRect = () => ({
        right: 5000,
        bottom: 5000,
        width: 150,
        height: 80,
      });
      show();
      assertEqual(menu.style.display, 'block');
      assertEqual(menu.style.left, 1200 - 150 - 4 + 'px');
      assertEqual(menu.style.top, 1000 - 80 - 4 + 'px');
    }

    it('item menu is moved back into the viewport', () => {
      clampMenu('qcContextMenu', () =>
        w.showQcContextMenu(menuEvent(1100, 900), 'qc_a'),
      );
    });

    it('group menu is moved back into the viewport', () => {
      clampMenu('qcGroupContextMenu', () =>
        w.showGroupContextMenu(menuEvent(1100, 900), 'Tools'),
      );
    });

    it('section menu is moved back into the viewport', () => {
      clampMenu('qcSectionMenu', () =>
        w.showQuickCommandMenu(menuEvent(1100, 900)),
      );
    });

    it('menus stay where they were opened when they fit', () => {
      const menu = el('qcContextMenu');
      menu.getBoundingClientRect = () => ({
        right: 100,
        bottom: 100,
        width: 50,
        height: 50,
      });
      w.showQcContextMenu(menuEvent(12, 34), 'qc_a');
      assertEqual(menu.style.left, '12px');
      assertEqual(menu.style.top, '34px');
    });

    it('opening one menu hides the others', () => {
      el('qcGroupContextMenu').style.display = 'block';
      w.showQcContextMenu(menuEvent(1, 2), 'qc_a');
      assertEqual(el('qcGroupContextMenu').style.display, 'none');
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Move to group (extra)', () => {
    it('the picker lists groups, marks the current one and clamps', () => {
      seed([
        single('qc_a', { group: 'Alpha' }),
        single('qc_b', { group: 'Beta', order: 1 }),
      ]);
      w.showQcContextMenu(menuEvent(30, 40), 'qc_a');
      const menu = el('qcGroupPickerMenu');
      menu.getBoundingClientRect = () => ({
        right: 5000,
        bottom: 5000,
        width: 100,
        height: 60,
      });
      w.moveToGroup('qc_a');
      assertEqual(menu.style.display, 'block');
      assertEqual(menu.style.left, 1200 - 100 - 4 + 'px');
      assertEqual(menu.style.top, 1000 - 60 - 4 + 'px');
      const html = menu.innerHTML;
      assertContains(html, "assignCommandGroup('qc_a', 'Alpha')");
      assertContains(html, "assignCommandGroup('qc_a', 'Beta')");
      assertContains(html, "assignCommandGroup('qc_a', null)");
      assertContains(html, "createGroupForCommand('qc_a')");
      // Alpha is the current group: its icon is a check mark
      assertTrue(
        html.indexOf('codicon-check') < html.indexOf("'Beta'"),
        'check mark belongs to the first (current) group',
      );
    });

    it('the picker uses the position of the last opened menu', () => {
      seed([single('qc_a')]);
      w.showQcContextMenu(menuEvent(30, 40), 'qc_a');
      const menu = el('qcGroupPickerMenu');
      menu.getBoundingClientRect = () => ({
        right: 10,
        bottom: 10,
        width: 5,
        height: 5,
      });
      w.moveToGroup('qc_a');
      assertEqual(menu.style.left, '30px');
      assertEqual(menu.style.top, '40px');
      // an ungrouped command gets the check mark on "No Group"
      assertTrue(
        menu.innerHTML.indexOf('codicon-check') <
          menu.innerHTML.indexOf('No Group'),
      );
    });

    it('unknown command ids are ignored', () => {
      seed([single('qc_a')]);
      el('qcGroupPickerMenu').innerHTML = 'untouched';
      w.moveToGroup('missing');
      assertEqual(el('qcGroupPickerMenu').innerHTML, 'untouched');
    });

    function withoutPicker() {
      const orig = doc.getElementById;
      doc.getElementById = (id) =>
        id === 'qcGroupPickerMenu' ? null : orig.call(doc, id);
      return () => {
        doc.getElementById = orig;
      };
    }

    it('without a picker element a prompt asks for the group name', () => {
      seed([
        single('qc_a', { group: 'Alpha' }),
        single('qc_b', { group: 'Beta', order: 1 }),
      ]);
      const asked = [];
      const restoreP = swapGlobals({
        prompt: (msg, def) => {
          asked.push([msg, def]);
          return '  Gamma ';
        },
      });
      const restoreD = withoutPicker();
      try {
        w.moveToGroup('qc_a');
      } finally {
        restoreD();
        restoreP();
      }
      assertContains(asked[0][0], '1. Alpha');
      assertContains(asked[0][0], '2. Beta');
      assertEqual(asked[0][1], 'Alpha');
      assertEqual(stored()[0].group, 'Gamma');
      assertTrue(storedMeta().some((g) => g.name === 'Gamma'));
    });

    it('an empty answer ungroups and a cancelled prompt changes nothing', () => {
      seed([single('qc_a', { group: 'Alpha' })]);
      const restoreD = withoutPicker();
      let restoreP = swapGlobals({ prompt: () => '' });
      try {
        w.moveToGroup('qc_a');
        assertEqual(stored()[0].group, null);
      } finally {
        restoreP();
      }
      seed([single('qc_a', { group: 'Alpha' })]);
      restoreP = swapGlobals({ prompt: () => null });
      try {
        w.moveToGroup('qc_a');
      } finally {
        restoreP();
        restoreD();
      }
      assertEqual(stored()[0].group, 'Alpha');
    });

    it('the prompt fallback works without any groups and for unknown ids', () => {
      seed([single('qc_a')]);
      const asked = [];
      const restoreD = withoutPicker();
      const restoreP = swapGlobals({
        prompt: (msg) => {
          asked.push(msg);
          return 'First';
        },
      });
      try {
        w.moveToGroup('missing');
        assertEqual(asked.length, 0);
        w.moveToGroup('qc_a');
      } finally {
        restoreP();
        restoreD();
      }
      assertFalse(asked[0].includes('1.'));
      assertEqual(stored()[0].group, 'First');
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Command drag and drop', () => {
    function item(id, parent) {
      const it_ = makeElement('item-' + id, { dataset: { id } });
      it_.parentElement = parent || null;
      return it_;
    }

    it('dragging marks the item, reorders over a sibling and stores the order', () => {
      seed([
        single('qc_a', { order: 0 }),
        single('qc_b', { order: 1 }),
        single('qc_c', { order: 2 }),
      ]);
      const inserted = [];
      const parent = { insertBefore: (a, b) => inserted.push([a, b]) };
      const a = item('qc_a', parent);
      const b = item('qc_b', parent);
      b.nextSibling = { sibling: true };
      global.setupCommandDrag(a);
      global.setupCommandDrag(b);
      const dt = dataTransfer();
      a.dispatchEvent({ type: 'dragstart', dataTransfer: dt });
      assertTrue(a.classList.contains('qc-dragging'));
      assertEqual(dt.effectAllowed, 'move');
      assertDeepEqual(dt.setData.calls, [['text/plain', 'qc_a']]);

      let prevented = 0;
      const over = (target, y) =>
        target.dispatchEvent({
          type: 'dragover',
          clientY: y,
          preventDefault: () => prevented++,
          dataTransfer: dt,
        });
      over(b, 10); // above the middle (rect: top 0, height 100)
      over(b, 90); // below the middle
      over(a, 10); // over itself: ignored
      assertEqual(prevented, 3);
      assertEqual(inserted.length, 2);
      assertDeepEqual(inserted[0], [a, b]);
      assertDeepEqual(inserted[1], [a, b.nextSibling]);
      assertEqual(dt.dropEffect, 'move');

      // After the drop the DOM order is b, a (b is in a group), c
      const c = item('qc_c', parent);
      const group = makeElement('grp', { dataset: { groupName: 'Tools' } });
      b.closest = (sel) => (sel === '.qc-group' ? group : null);
      a.closest = () => null;
      c.closest = () => null;
      el('quickCommandList').querySelectorAll = (sel) =>
        sel === '.qc-item' ? [b, a, c] : [];
      a.dispatchEvent({ type: 'dragend' });
      assertFalse(a.classList.contains('qc-dragging'));
      const byId = Object.fromEntries(stored().map((c_) => [c_.id, c_]));
      assertEqual(byId.qc_b.order, 0);
      assertEqual(byId.qc_b.group, 'Tools');
      assertEqual(byId.qc_a.order, 1);
      assertEqual(byId.qc_a.group, null);
      assertEqual(byId.qc_c.order, 2);

      // the drag is over: dragover no longer moves anything
      over(b, 10);
      assertEqual(inserted.length, 2);
    });

    it('dropping a command on a group moves it into that group', () => {
      seed([single('qc_a'), single('qc_b', { group: 'Tools', order: 1 })]);
      const a = item('qc_a', { insertBefore() {} });
      global.setupCommandDrag(a);
      const itemsEl = makeElement('items');
      itemsEl.contains = spy(() => false);
      const group = makeElement('grp', { dataset: { groupName: 'Tools' } });
      group.querySelector = (sel) =>
        sel === '.qc-group-header'
          ? makeElement('hdr')
          : sel === '.qc-group-items'
            ? itemsEl
            : null;
      global.setupGroupDrag(group);
      a.dispatchEvent({ type: 'dragstart', dataTransfer: dataTransfer() });
      const dt = dataTransfer();
      group.dispatchEvent({
        type: 'dragover',
        clientY: 0,
        preventDefault() {},
        dataTransfer: dt,
      });
      assertEqual(dt.dropEffect, 'move');
      assertEqual(itemsEl.children.length, 1);
      assertEqual(itemsEl.children[0], a);
      assertEqual(stored().find((c) => c.id === 'qc_a').group, 'Tools');
      // already inside: nothing is appended twice
      itemsEl.contains = () => true;
      group.dispatchEvent({
        type: 'dragover',
        clientY: 0,
        preventDefault() {},
        dataTransfer: dt,
      });
      assertEqual(itemsEl.children.length, 1);
      el('quickCommandList').querySelectorAll = () => [];
      a.dispatchEvent({ type: 'dragend' });
    });
  });

  describe('Group drag and drop', () => {
    function groupEl(name, parent) {
      const g = makeElement('g-' + name, { dataset: { groupName: name } });
      g.parentElement = parent;
      g.nextSibling = { after: name };
      g.querySelector = (sel) =>
        sel === '.qc-group-header' ? makeElement('hdr') : null;
      global.setupGroupDrag(g);
      return g;
    }

    it('only the drag handle starts a group drag', () => {
      const g = groupEl('One', { insertBefore() {} });
      const dt = dataTransfer();
      g.dispatchEvent({
        type: 'dragstart',
        target: { classList: { contains: () => false } },
        dataTransfer: dt,
      });
      assertFalse(g.classList.contains('qc-dragging'));
      assertEqual(dt.setData.calls.length, 0);
    });

    it('groups are reordered by position and the order is stored', () => {
      seedMeta([
        { name: 'One', order: 0 },
        { name: 'Two', order: 1 },
      ]);
      const inserted = [];
      const parent = { insertBefore: (a, b) => inserted.push([a, b]) };
      const one = groupEl('One', parent);
      const two = groupEl('Two', parent);
      const dt = dataTransfer();
      one.dispatchEvent({
        type: 'dragstart',
        target: {
          classList: { contains: (c) => c === 'qc-group-drag-handle' },
        },
        dataTransfer: dt,
      });
      assertTrue(one.classList.contains('qc-dragging'));
      assertDeepEqual(dt.setData.calls, [['text/plain', 'One']]);
      const over = (g, y) =>
        g.dispatchEvent({
          type: 'dragover',
          clientY: y,
          preventDefault() {},
          dataTransfer: dt,
        });
      over(two, 10);
      over(two, 90);
      over(one, 10); // itself: ignored
      assertEqual(inserted.length, 2);
      assertDeepEqual(inserted[0], [one, two]);
      assertDeepEqual(inserted[1], [one, two.nextSibling]);
      // the user dropped One after Two
      el('quickCommandList').querySelectorAll = (sel) =>
        sel === '.qc-group' ? [two, one, groupEl('Unknown', parent)] : [];
      one.dispatchEvent({ type: 'dragend' });
      assertFalse(one.classList.contains('qc-dragging'));
      assertDeepEqual(storedMeta(), [
        { name: 'One', order: 1 },
        { name: 'Two', order: 0 },
      ]);
    });

    it('persist helpers do nothing without a list element', () => {
      seed([single('qc_a')]);
      seedMeta([{ name: 'G', order: 3 }]);
      const orig = doc.getElementById;
      doc.getElementById = (id) =>
        id === 'quickCommandList' ? null : orig.call(doc, id);
      try {
        w.persistCommandOrder();
        w.persistGroupOrder();
      } finally {
        doc.getElementById = orig;
      }
      assertEqual(stored()[0].order, 0);
      assertEqual(storedMeta()[0].order, 3);
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Command execution feedback and abort (extra)', () => {
    it('marks the item as executing while the command is sent', async () => {
      w.FPBState.isConnected = true;
      seed([single('qc_x', { command: 'ls' })]);
      const itemEl = makeElement('qc-item');
      const origQ = doc.querySelector;
      doc.querySelector = (sel) =>
        sel === '.qc-item[data-id="qc_x"]' ? itemEl : origQ.call(doc, sel);
      let during = null;
      const sent = [];
      const restore = swapGlobals({
        sendTerminalCommand: async (data) => {
          during = itemEl.classList.contains('executing');
          sent.push(data);
        },
      });
      try {
        await w.executeQuickCommand('qc_x');
      } finally {
        restore();
        doc.querySelector = origQ;
      }
      assertTrue(during);
      assertDeepEqual(sent, ['ls\n']);
      assertFalse(itemEl.classList.contains('executing'));
    });

    it('stopping a macro during a delay cancels the remaining steps', async () => {
      w.FPBState.isConnected = true;
      seed([
        {
          id: 'm1',
          name: 'macro',
          type: 'macro',
          order: 0,
          steps: [
            { command: 'one', delay: 0, appendNewline: true },
            { command: 'two', delay: 500, appendNewline: true },
            { command: 'three', delay: 0, appendNewline: true },
          ],
        },
      ]);
      const sent = [];
      const timers = [];
      const cleared = [];
      const restore = swapGlobals({
        sendTerminalCommand: async (data) => {
          sent.push(data);
        },
        setTimeout: (fn, ms) => {
          timers.push({ fn, ms });
          return 900 + timers.length;
        },
        clearTimeout: (id) => cleared.push(id),
      });
      let done = false;
      try {
        const p = w.executeQuickCommand('m1').then(() => {
          done = true;
        });
        await flush();
        assertDeepEqual(sent, ['one\n']);
        assertEqual(timers[0].ms, 500);
        assertFalse(done);
        w.stopMacroExecution();
        await p;
      } finally {
        restore();
      }
      assertDeepEqual(cleared, [901]);
      assertDeepEqual(sent, ['one\n']);
      // the mutex was released: a new run is possible
      const restore2 = swapGlobals({
        sendTerminalCommand: async (data) => {
          sent.push(data);
        },
      });
      try {
        await w.executeQuickCommand('m1');
      } finally {
        restore2();
      }
      assertEqual(sent.length, 4);
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Macro step dragging', () => {
    it('dragging a step handle reorders over other steps', () => {
      const inserted = [];
      const parent = { insertBefore: (a, b) => inserted.push([a, b]) };
      const mk = (name) => {
        const handle = makeElement('h-' + name);
        const s = makeElement('s-' + name);
        s.querySelector = (sel) => (sel === '.qc-step-drag' ? handle : null);
        s.parentElement = parent;
        s.nextSibling = { after: name };
        global.setupStepDrag(s);
        return { s, handle };
      };
      const a = mk('a');
      const b = mk('b');
      const noHandle = makeElement('plain');
      noHandle.querySelector = () => null;
      global.setupStepDrag(noHandle);
      assertEqual(Object.keys(noHandle._eventListeners).length, 0);

      let prevented = 0;
      a.handle.dispatchEvent({
        type: 'mousedown',
        preventDefault: () => prevented++,
      });
      assertEqual(prevented, 1);
      assertTrue(a.s.classList.contains('qc-step-dragging'));
      const over = (t, y) =>
        t.s.dispatchEvent({
          type: 'dragover',
          clientY: y,
          preventDefault() {},
        });
      over(b, 10);
      over(b, 90);
      over(a, 50);
      assertDeepEqual(inserted[0], [a.s, b.s]);
      assertDeepEqual(inserted[1], [a.s, b.s.nextSibling]);
      assertEqual(inserted.length, 2);
      // finish the drag through the document mouseup handler
      w.initStepDragListeners();
      fire('mouseup');
      assertFalse(a.s.classList.contains('qc-step-dragging'));
      over(b, 10);
      assertEqual(inserted.length, 2);
    });

    it('moving the mouse over a step list re-inserts the dragged step', () => {
      const stepList = el('qcStepList');
      const handle = makeElement('stable');
      const dragged = makeElement('dragged');
      dragged.querySelector = () => handle;
      const c1 = makeElement('c1');
      c1.getBoundingClientRect = () => ({ top: 0, bottom: 100, height: 100 });
      const c2 = makeElement('c2');
      c2.getBoundingClientRect = () => ({ top: 100, bottom: 200, height: 100 });
      c2.nextSibling = { after: 'c2' };
      stepList.appendChild(c1);
      stepList.appendChild(dragged);
      stepList.appendChild(c2);
      const inserted = [];
      stepList.insertBefore = (a, b) => inserted.push([a, b]);
      global.setupStepDrag(dragged);
      w.initStepDragListeners();
      // nothing is dragged yet
      fire('mousemove', { clientY: 150 });
      assertEqual(inserted.length, 0);
      handle.dispatchEvent({ type: 'mousedown', preventDefault() {} });
      fire('mousemove', { clientY: 120 }); // inside c2, above its middle
      fire('mousemove', { clientY: 180 }); // inside c2, below its middle
      fire('mousemove', { clientY: 900 }); // outside every step
      assertEqual(inserted.length, 2);
      assertDeepEqual(inserted[0], [dragged, c2]);
      assertDeepEqual(inserted[1], [dragged, c2.nextSibling]);
      fire('mouseup');
      assertFalse(dragged.classList.contains('qc-step-dragging'));
    });

    it('mouseup updates the macro summary', () => {
      const stepList = el('qcStepList');
      stepList.appendChild(stepEl('a', 500, true));
      stepList.appendChild(stepEl('b', 1500, true));
      const stable = makeElement('stable2');
      const s = makeElement('s');
      s.querySelector = () => stable;
      global.setupStepDrag(s);
      stable.dispatchEvent({ type: 'mousedown', preventDefault() {} });
      w.initStepDragListeners();
      fire('mouseup');
      assertContains(el('qcMacroSummary').textContent, '2 commands');
      assertContains(el('qcMacroSummary').textContent, '2.0s');
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Macro save and editor (extra)', () => {
    it('saves a new macro from the step list', () => {
      w.closeQuickCommandEditor();
      seed([]);
      const radios = stubRadios(true);
      el('qcName').value = '  Boot  ';
      el('qcGroup').value = '__new__';
      el('qcNewGroup').value = ' Startup ';
      const stepList = el('qcStepList');
      stepList.appendChild(stepEl('reset', 0, true));
      stepList.appendChild(stepEl('start', '250', false));
      stepList.appendChild(stepEl('x', '-5', true));
      try {
        w.saveQuickCommand();
      } finally {
        radios.restore();
      }
      const saved = stored();
      assertEqual(saved.length, 1);
      assertEqual(saved[0].type, 'macro');
      assertEqual(saved[0].name, 'Boot');
      assertEqual(saved[0].group, 'Startup');
      assertEqual(saved[0].command, null);
      assertDeepEqual(saved[0].steps, [
        { command: 'reset', delay: 0, appendNewline: true },
        { command: 'start', delay: 250, appendNewline: false },
        { command: 'x', delay: 0, appendNewline: true },
      ]);
      assertTrue(storedMeta().some((g) => g.name === 'Startup'));
    });

    it('an unnamed macro is called Macro', () => {
      w.closeQuickCommandEditor();
      seed([]);
      const radios = stubRadios(true);
      el('qcName').value = '';
      el('qcGroup').value = '';
      el('qcStepList').appendChild(stepEl('go', 0, true));
      try {
        w.saveQuickCommand();
      } finally {
        radios.restore();
      }
      assertEqual(stored()[0].name, 'Macro');
      assertEqual(stored()[0].group, null);
    });

    it('a macro without steps is not saved', () => {
      w.closeQuickCommandEditor();
      seed([single('qc_a')]);
      const radios = stubRadios(true);
      el('qcName').value = 'Empty';
      el('qcStepList')._children = [];
      try {
        w.saveQuickCommand();
      } finally {
        radios.restore();
      }
      assertEqual(stored().length, 1);
    });

    it('editing a macro rewrites it in place', () => {
      w.closeQuickCommandEditor();
      seed([
        {
          id: 'm1',
          name: 'Old',
          type: 'macro',
          order: 0,
          group: null,
          steps: [{ command: 'a', delay: 0, appendNewline: true }],
        },
      ]);
      const radios = stubRadios(true);
      try {
        w.openQuickCommandEditor('m1');
        assertEqual(el('quickCommandEditorTitle').textContent, 'Edit Command');
        assertEqual(el('qcName').value, 'Old');
        assertTrue(el('quickCommandEditorModal').classList.contains('show'));
        el('qcStepList')._children = [stepEl('b', 100, true)];
        el('qcName').value = 'Renamed';
        w.saveQuickCommand();
      } finally {
        radios.restore();
      }
      const saved = stored();
      assertEqual(saved.length, 1);
      assertEqual(saved[0].id, 'm1');
      assertEqual(saved[0].name, 'Renamed');
      assertDeepEqual(saved[0].steps, [
        { command: 'b', delay: 100, appendNewline: true },
      ]);
      assertFalse(el('quickCommandEditorModal').classList.contains('show'));
    });

    it('saving while editing a command that no longer exists changes nothing', () => {
      w.closeQuickCommandEditor();
      seed([single('qc_a')]);
      const radios = stubRadios(false);
      try {
        w.openQuickCommandEditor('gone');
        el('qcName').value = 'Ghost';
        w.saveQuickCommand();
      } finally {
        radios.restore();
        w.closeQuickCommandEditor();
      }
      assertDeepEqual(
        stored().map((c) => c.id),
        ['qc_a'],
      );
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Export dialog checkboxes (extra)', () => {
    function exportModel() {
      const modal = el('qcExportModal');
      const box = (props) => makeElement('cb', props);
      const group = box({ checked: true });
      group.getAttribute = (n) => (n === 'data-export-group' ? 'G' : null);
      const lone = box({ checked: true });
      lone.getAttribute = (n) => (n === 'data-export-group' ? 'H' : null);
      const items = {
        G: [box({ checked: true }), box({ checked: true })],
        H: [box({ checked: false })],
      };
      const selectAll = box({ checked: true });
      const all = [...items.G, ...items.H];
      modal.querySelectorAll = (sel) => {
        if (sel === 'input[type="checkbox"]')
          return [selectAll, group, lone, ...all];
        if (sel === 'input[data-export-group]') return [group, lone];
        if (sel === 'input[data-export-id]') return all;
        const m = sel.match(/data-export-group-name="([^"]+)"/);
        return m ? items[m[1]] : [];
      };
      modal.querySelector = (sel) =>
        sel === '.qc-export-select-all input' ? selectAll : null;
      return { group, lone, items, selectAll, all };
    }

    it('Select All checks every box and updates the counter', () => {
      const m = exportModel();
      m.all.forEach((b) => {
        b.checked = false;
        b.indeterminate = true;
      });
      w.onExportSelectAll(true);
      assertTrue(m.all.every((b) => b.checked && b.indeterminate === false));
      assertEqual(el('qcExportBtn').disabled, false);
      assertContains(el('qcExportCount').textContent, '3 / 3');
      w.onExportSelectAll(false);
      assertTrue(m.all.every((b) => !b.checked));
      assertEqual(el('qcExportBtn').disabled, true);
      assertContains(el('qcExportCount').textContent, '0 / 3');
    });

    it('group checkboxes show unchecked, checked or partial state', () => {
      const m = exportModel();
      // G: 2 of 2 checked, H: 0 of 1 checked
      w.onExportItemToggle();
      assertTrue(m.group.checked);
      assertFalse(m.group.indeterminate);
      assertFalse(m.lone.checked);
      assertFalse(m.lone.indeterminate);
      // partially checked group
      m.items.G[1].checked = false;
      w.onExportItemToggle();
      assertFalse(m.group.checked);
      assertTrue(m.group.indeterminate);
      // everything unchecked: Select All is cleared
      m.items.G[0].checked = false;
      w.onExportItemToggle();
      assertFalse(m.selectAll.checked);
      assertFalse(m.selectAll.indeterminate);
      assertContains(el('qcExportCount').textContent, '0 / 3');
    });

    it('Select All is partial while only some commands are checked', () => {
      const m = exportModel();
      w.onExportItemToggle();
      assertFalse(m.selectAll.checked);
      assertTrue(m.selectAll.indeterminate);
      m.items.H[0].checked = true;
      w.onExportItemToggle();
      assertTrue(m.selectAll.checked);
      assertFalse(m.selectAll.indeterminate);
    });

    it('toggling a group applies to its commands', () => {
      const m = exportModel();
      m.group.checked = false;
      w.onExportGroupToggle(m.group);
      assertTrue(m.items.G.every((b) => !b.checked));
      assertContains(el('qcExportCount').textContent, '0 / 3');
    });

    it('the export dialog lists groups in meta order', () => {
      seed([
        single('qc_a', { group: 'Alpha' }),
        single('qc_b', { group: 'Beta', order: 1 }),
        single('qc_c', { order: 2 }),
      ]);
      seedMeta([
        { name: 'Beta', order: 0 },
        { name: 'Alpha', order: 1 },
      ]);
      w.openExportDialog();
      const html = el('qcExportList').innerHTML;
      assertTrue(html.indexOf('Beta') < html.indexOf('Alpha'));
      assertTrue(html.indexOf('Alpha') < html.indexOf('(Ungrouped)'));
      assertTrue(el('qcExportModal').classList.contains('show'));
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Import dialog and file reading (extra)', () => {
    function pickFile(text, alertBox) {
      const spyEl = [];
      const origCreate = doc.createElement;
      doc.createElement = function (tag) {
        const e = origCreate.call(doc, tag);
        if (tag === 'input') {
          e.click = () => {};
          spyEl.push(e);
        }
        return e;
      };
      const restore = swapGlobals({
        FileReader: class {
          readAsText(file) {
            this.onload({ target: { result: file.text } });
          }
        },
        alert: (m) => alertBox.push(m),
      });
      try {
        w.importQuickCommands();
        spyEl[0].onchange({ target: { files: [{ text }] } });
      } finally {
        restore();
        doc.createElement = origCreate;
      }
      return spyEl[0];
    }

    it('a valid file opens the import dialog with a preview', () => {
      seed([single('dup', { name: 'dup', command: 'x' })]);
      const alerts = [];
      const data = {
        version: 2,
        groups: [
          { name: 'B', order: 1 },
          { name: 'A', order: 0 },
        ],
        commands: [
          single('n1', { name: 'new1', group: 'B' }),
          single('n2', { name: 'new2', group: 'A' }),
          single('dup2', { name: 'dup', command: 'x' }),
        ],
      };
      const modal = el('qcImportModal');
      const list = el('qcImportList');
      const skipBtn = makeElement('skip');
      list.querySelectorAll = (sel) =>
        sel === '.qc-import-skip-btn' ? [skipBtn] : [];
      const radios = [
        makeElement('r1', { value: 'per_item', checked: false }),
        makeElement('r2', { value: 'skip_all', checked: true }),
      ];
      modal.querySelectorAll = (sel) =>
        sel === 'input[name="qcImportStrategy"]' ? radios : [];
      pickFile(JSON.stringify(data), alerts);
      assertEqual(alerts.length, 0);
      assertTrue(modal.classList.contains('show'));
      assertEqual(modal._importData.incoming.length, 3);
      assertEqual(modal._importData.conflicts.length, 1);
      assertEqual(modal._importData.conflicts[0].incoming.id, 'dup2');
      const html = list.innerHTML;
      assertTrue(html.indexOf('new2') < html.indexOf('new1'));
      assertContains(html, 'qc-import-conflict-icon');
      assertContains(html, '(Ungrouped)');
      assertTrue(skipBtn.classList.contains('active'));
      assertTrue(radios[0].checked);
      assertFalse(radios[1].checked);
      assertContains(el('qcImportSummary').textContent, 'Conflicts: 1');
    });

    it('rejects a file with the wrong structure, an empty list or bad JSON', () => {
      const alerts = [];
      pickFile(JSON.stringify({ items: [] }), alerts);
      pickFile(JSON.stringify({ commands: [] }), alerts);
      pickFile('{not json', alerts);
      assertEqual(alerts.length, 3);
      assertContains(alerts[0], 'Invalid file format');
      assertContains(alerts[1], 'No commands to import');
      assertContains(alerts[2], 'Failed to import');
    });

    it('does nothing when no file was chosen', () => {
      const origCreate = doc.createElement;
      let input = null;
      doc.createElement = function (tag) {
        const e = origCreate.call(doc, tag);
        if (tag === 'input') {
          e.click = () => {};
          input = e;
        }
        return e;
      };
      try {
        w.importQuickCommands();
      } finally {
        doc.createElement = origCreate;
      }
      assertEqual(input.type, 'file');
      assertEqual(input.accept, '.json');
      input.onchange({ target: { files: [] } });
      assertEqual(el('qcImportModal')._importData, undefined);
    });

    it('executing the import reports how many commands were added', () => {
      seed([single('dup', { name: 'dup', command: 'x' })]);
      const data = {
        groups: [{ name: 'Fresh', order: 0 }],
        commands: [
          single('n1', { name: 'new1', group: 'Fresh' }),
          single('dup2', { name: 'dup', command: 'x' }),
        ],
      };
      const modal = el('qcImportModal');
      const list = el('qcImportList');
      w.openImportDialog(data);
      list.querySelector = (sel) =>
        sel.includes('data-import-id="dup2"')
          ? { dataset: { conflictAction: 'overwrite' } }
          : sel.includes('data-import-id="n1"')
            ? { checked: true }
            : null;
      const notify = spy();
      const restore = swapGlobals({ showNotification: notify });
      try {
        w.executeImport();
      } finally {
        restore();
      }
      assertEqual(stored().length, 2);
      assertTrue(
        stored().some((c) => c.name === 'new1' && c.group === 'Fresh'),
      );
      assertTrue(storedMeta().some((g) => g.name === 'Fresh'));
      assertDeepEqual(notify.calls, [['Imported 2 commands', 'success']]);
      assertFalse(modal.classList.contains('show'));
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Keyboard and init (extra)', () => {
    it('Escape closes the menus unless typing in a field', () => {
      global.initQuickCommandKeyboard();
      const menu = el('qcContextMenu');
      menu.style.display = 'block';
      fire('keydown', { key: 'Escape', target: { tagName: 'INPUT' } });
      assertEqual(menu.style.display, 'block');
      fire('keydown', { key: 'Escape', target: { tagName: 'TEXTAREA' } });
      fire('keydown', { key: 'Escape', target: { tagName: 'SELECT' } });
      assertEqual(menu.style.display, 'block');
      fire('keydown', { key: 'a', target: { tagName: 'DIV' } });
      assertEqual(menu.style.display, 'block');
      fire('keydown', { key: 'Escape', target: { tagName: 'DIV' } });
      assertEqual(menu.style.display, 'none');
    });

    it('initQuickCommands renders the list and registers its listeners', () => {
      seed([single('qc_a')]);
      w.initQuickCommands();
      assertEqual(el('quickCommandList').children.length, 1);
      const l = getDocumentEventListeners();
      assertTrue((l.keydown || []).length >= 1);
      assertTrue((l.mousemove || []).length >= 1);
      assertTrue((l.mouseup || []).length >= 1);
    });
  });
};
