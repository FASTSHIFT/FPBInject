/**
 * Additional behaviour tests for ui/sidebar.js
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
  const { makeElement, spy } = H;
  const doc = browserGlobals.document;
  const store = browserGlobals.localStorage;

  /** Answer querySelectorAll / querySelector for chosen selectors. */
  function stubDom(all, one) {
    const origAll = doc.querySelectorAll;
    const origOne = doc.querySelector;
    doc.querySelectorAll = (sel) =>
      Object.prototype.hasOwnProperty.call(all || {}, sel)
        ? all[sel]
        : origAll.call(doc, sel);
    doc.querySelector = (sel) =>
      Object.prototype.hasOwnProperty.call(one || {}, sel)
        ? one[sel]
        : origOne.call(doc, sel);
    return () => {
      doc.querySelectorAll = origAll;
      doc.querySelector = origOne;
    };
  }

  function detailsEl(id, open) {
    const d = doc.getElementById(id);
    d.tagName = 'DETAILS';
    d.open = !!open;
    return d;
  }

  function activityItem(section) {
    return makeElement('act-' + section, { dataset: { section } });
  }

  /* ---------------------------------------------------------------- */
  describe('Sidebar section state (extra)', () => {
    it('loadSidebarState opens and closes the saved sections', () => {
      const a = detailsEl('details-a', false);
      const b = detailsEl('details-b', true);
      store.setItem(
        'fpbinject-sidebar-state',
        JSON.stringify({
          'details-a': true,
          'details-b': false,
          missing: true,
        }),
      );
      w.loadSidebarState();
      assertTrue(a.open);
      assertFalse(b.open);
    });

    it('loadSidebarState skips elements that are not details', () => {
      const div = doc.getElementById('details-notreally');
      div.tagName = 'DIV';
      div.open = false;
      store.setItem(
        'fpbinject-sidebar-state',
        JSON.stringify({ 'details-notreally': true }),
      );
      w.loadSidebarState();
      assertFalse(div.open);
    });

    it('toggling a section saves all states and highlights its activity item', () => {
      const a = detailsEl('details-a', true);
      const b = detailsEl('details-b', false);
      const items = [activityItem('details-a'), activityItem('details-b')];
      items[1].classList.add('active');
      const restore = stubDom(
        { '.activity-item[data-section]': items },
        { 'details[id^="details-"][open]': a },
      );
      try {
        w.setupSidebarStateListeners();
        assertEqual(a._eventListeners.toggle.length, 1);
        assertEqual(b._eventListeners.toggle.length, 1);
        a.dispatchEvent({ type: 'toggle' });
      } finally {
        restore();
      }
      assertDeepEqual(JSON.parse(store.getItem('fpbinject-sidebar-state')), {
        'details-a': true,
        'details-b': false,
      });
      assertTrue(items[0].classList.contains('active'));
      assertFalse(items[1].classList.contains('active'));
    });

    it('with no open section no activity item stays active', () => {
      const items = [activityItem('details-a'), activityItem('details-b')];
      items[0].classList.add('active');
      const restore = stubDom(
        { '.activity-item[data-section]': items },
        { 'details[id^="details-"][open]': null },
      );
      try {
        w.syncActivityBarState();
      } finally {
        restore();
      }
      assertFalse(items[0].classList.contains('active'));
      assertFalse(items[1].classList.contains('active'));
    });

    it('activateSection opens the target, closes the others and saves', () => {
      const a = detailsEl('details-a', true);
      const b = detailsEl('details-b', false);
      let scrolled = null;
      b.scrollIntoView = (o) => {
        scrolled = o;
      };
      const items = [activityItem('details-a'), activityItem('details-b')];
      items[0].classList.add('active');
      const restore = stubDom({ '.activity-item[data-section]': items });
      try {
        w.activateSection('details-b');
      } finally {
        restore();
      }
      assertFalse(a.open);
      assertTrue(b.open);
      assertDeepEqual(scrolled, { behavior: 'smooth', block: 'start' });
      assertFalse(items[0].classList.contains('active'));
      assertTrue(items[1].classList.contains('active'));
      assertEqual(
        JSON.parse(store.getItem('fpbinject-sidebar-state'))['details-b'],
        true,
      );
    });

    it('saveSidebarState warns when storage refuses the write', () => {
      const warnings = [];
      const origWarn = console.warn;
      console.warn = (...a) => warnings.push(a.join(' '));
      const origSet = store.setItem;
      store.setItem = () => {
        throw new Error('quota');
      };
      try {
        w.saveSidebarState();
      } finally {
        store.setItem = origSet;
        console.warn = origWarn;
      }
      assertEqual(warnings.length, 1);
      assertContains(warnings[0], 'Failed to save sidebar state');
    });
  });

  /* ---------------------------------------------------------------- */
  describe('updateDisabledState details (extra)', () => {
    function buildPanel() {
      const refreshBtn = makeElement('refresh');
      const portControl = {
        querySelector: (sel) => (sel === 'button' ? refreshBtn : null),
      };
      doc.getElementById('portSelect').closest = (sel) =>
        sel === '.config-item-control' ? portControl : null;
      const infoBtns = [makeElement('b1'), makeElement('b2')];
      const slotItems = [makeElement('s1')];
      const info = doc.getElementById('deviceInfoContent');
      info.querySelectorAll = (sel) =>
        sel === 'button' ? infoBtns : sel === '.slot-item' ? slotItems : [];
      const slotBtns = [makeElement('sb1'), makeElement('sb2')];
      const restore = stubDom({ '#slotContainer .slot-btn': slotBtns });
      return { refreshBtn, infoBtns, slotItems, slotBtns, info, restore };
    }

    it('disconnected: refresh enabled, device controls disabled', () => {
      const p = buildPanel();
      try {
        w.FPBState.isConnected = false;
        w.updateDisabledState();
        assertFalse(p.refreshBtn.disabled);
        assertEqual(p.refreshBtn.style.opacity, '1');
        assertEqual(p.info.style.opacity, '0.5');
        assertTrue(p.infoBtns.every((b) => b.disabled));
        assertEqual(p.slotItems[0].style.pointerEvents, 'none');
        assertTrue(p.slotBtns.every((b) => b.disabled));
        assertEqual(doc.getElementById('injectBtn').disabled, true);
        assertEqual(doc.getElementById('slotContainer').style.opacity, '0.6');
        assertEqual(
          doc.getElementById('slotContainer').style.pointerEvents,
          'none',
        );
        assertEqual(doc.getElementById('baudrate').disabled, false);
      } finally {
        p.restore();
      }
    });

    it('connected: refresh locked, device controls enabled', () => {
      const p = buildPanel();
      try {
        w.FPBState.isConnected = true;
        w.updateDisabledState();
        assertTrue(p.refreshBtn.disabled);
        assertEqual(p.refreshBtn.style.opacity, '0.5');
        assertEqual(p.info.style.opacity, '1');
        assertFalse(p.infoBtns.some((b) => b.disabled));
        assertEqual(p.slotItems[0].style.pointerEvents, 'auto');
        assertFalse(p.slotBtns.some((b) => b.disabled));
        assertEqual(doc.getElementById('injectBtn').disabled, false);
        assertEqual(
          doc.getElementById('slotContainer').style.pointerEvents,
          'auto',
        );
        assertEqual(doc.getElementById('baudrate').disabled, true);
        assertEqual(doc.getElementById('baudrate').style.opacity, '0.5');
      } finally {
        p.restore();
      }
    });

    it('a port control without a refresh button is tolerated', () => {
      doc.getElementById('portSelect').closest = () => ({
        querySelector: () => null,
      });
      w.FPBState.isConnected = true;
      w.updateDisabledState();
      assertTrue(doc.getElementById('dataBits').disabled);
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Sidebar section heights (extra)', () => {
    it('loadSidebarSectionHeights applies the saved heights', () => {
      const content = makeElement('content');
      const restore = stubDom(null, {
        '.sidebar-section[data-section-id="device"] .sidebar-content': content,
      });
      store.setItem(
        'fpbinject-sidebar-section-heights',
        JSON.stringify({ device: '240px', gone: '10px' }),
      );
      try {
        w.loadSidebarSectionHeights();
      } finally {
        restore();
      }
      assertEqual(content.style.height, '240px');
    });

    it('saveSidebarSectionHeight merges into the stored heights', () => {
      store.setItem(
        'fpbinject-sidebar-section-heights',
        JSON.stringify({ device: '240px' }),
      );
      w.saveSidebarSectionHeight('config', '180px');
      assertDeepEqual(
        JSON.parse(store.getItem('fpbinject-sidebar-section-heights')),
        { device: '240px', config: '180px' },
      );
    });

    it('saveSidebarSectionHeight warns on corrupt stored data', () => {
      store.setItem('fpbinject-sidebar-section-heights', '{broken');
      const warnings = [];
      const origWarn = console.warn;
      console.warn = (...a) => warnings.push(a.join(' '));
      try {
        w.saveSidebarSectionHeight('config', '180px');
      } finally {
        console.warn = origWarn;
      }
      assertEqual(warnings.length, 1);
      assertContains(warnings[0], 'Failed to save sidebar section height');
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Sidebar section drag resize (extra)', () => {
    function build(opts) {
      const o = opts || {};
      const content = makeElement('content', { offsetHeight: 300 });
      const handle = makeElement('handle');
      const section = makeElement('section', {
        dataset: { sectionId: 'device' },
      });
      section.querySelector = (sel) =>
        sel === '.sidebar-content' ? (o.noContent ? null : content) : handle;
      handle.closest = () => (o.noSection ? null : section);
      const restore = stubDom({
        '.sidebar-section-resize-handle': [handle],
      });
      w.setupSidebarSectionResize();
      return { content, handle, section, restore };
    }
    const fire = (type, e) =>
      (getDocumentEventListeners()[type] || []).forEach((h) => h(e || {}));

    it('dragging resizes the content and mouseup stores the height', () => {
      const t = build();
      const body = doc.body;
      try {
        let prevented = 0;
        t.handle.dispatchEvent({
          type: 'mousedown',
          clientY: 100,
          preventDefault: () => prevented++,
        });
        assertEqual(prevented, 1);
        assertTrue(t.handle.classList.contains('resizing'));
        assertEqual(body.style.cursor, 'ns-resize');
        assertEqual(body.style.userSelect, 'none');
        fire('mousemove', { clientY: 150 });
        assertEqual(t.content.style.height, '350px');
        // below the minimum and above 60% of the window: ignored
        fire('mousemove', { clientY: -150 });
        assertEqual(t.content.style.height, '350px');
        fire('mousemove', { clientY: 900 });
        assertEqual(t.content.style.height, '350px');
        fire('mouseup');
        assertFalse(t.handle.classList.contains('resizing'));
        assertEqual(body.style.cursor, '');
        assertEqual(body.style.userSelect, '');
        assertDeepEqual(
          JSON.parse(store.getItem('fpbinject-sidebar-section-heights')),
          { device: '350px' },
        );
        // the drag is over: further moves do nothing
        fire('mousemove', { clientY: 200 });
        assertEqual(t.content.style.height, '350px');
      } finally {
        t.restore();
        body.style.cursor = '';
        body.style.userSelect = '';
      }
    });

    it('mouseup without any movement stores nothing', () => {
      const t = build();
      try {
        t.handle.dispatchEvent({
          type: 'mousedown',
          clientY: 100,
          preventDefault() {},
        });
        fire('mouseup');
        assertEqual(store.getItem('fpbinject-sidebar-section-heights'), null);
        assertFalse(t.handle.classList.contains('resizing'));
      } finally {
        t.restore();
      }
    });

    it('mouseup and mousemove without a drag are ignored', () => {
      const t = build();
      try {
        fire('mousemove', { clientY: 500 });
        fire('mouseup');
        assertEqual(t.content.style.height, '');
      } finally {
        t.restore();
      }
    });

    it('handles outside a section or without content get no listener', () => {
      const a = build({ noSection: true });
      try {
        assertEqual(Object.keys(a.handle._eventListeners).length, 0);
      } finally {
        a.restore();
      }
      const b = build({ noContent: true });
      try {
        assertEqual(Object.keys(b.handle._eventListeners).length, 0);
      } finally {
        b.restore();
      }
    });
  });
};
