/**
 * Additional behaviour tests for features/tutorial.js
 * (highlighting, gate polling, dragging and modal placement).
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
  const { swapGlobals, spy, makeElement } = H;
  const doc = browserGlobals.document;
  const el = (id) => doc.getElementById(id);
  const stepIndex = (id) => w.TUTORIAL_STEPS.findIndex((s) => s.id === id);

  function stopTutorial() {
    w.finishTutorial();
  }

  /** Capture the gate poll callback instead of running a real interval. */
  function captureInterval() {
    const cap = { fn: null, ms: null, cleared: [] };
    const restore = swapGlobals({
      setInterval: (fn, ms) => {
        cap.fn = fn;
        cap.ms = ms;
        return 4242;
      },
      clearInterval: (id) => cap.cleared.push(id),
    });
    cap.restore = restore;
    return cap;
  }

  /* ---------------------------------------------------------------- */
  describe('Tutorial highlighting (extra)', () => {
    it('highlightElement dims the other sections and clearHighlight undoes it', () => {
      const target = el('hl-target');
      const sectionA = el('hl-sec-a');
      const sectionB = el('hl-sec-b');
      let scrolled = null;
      target.closest = () => sectionA;
      target.scrollIntoView = (o) => {
        scrolled = o;
      };
      const origAll = doc.querySelectorAll;
      doc.querySelectorAll = (sel) =>
        sel === '.sidebar .sidebar-section'
          ? [sectionA, sectionB]
          : origAll.call(doc, sel);
      try {
        global.highlightElement('#hl-target');
        assertFalse(sectionA.classList.contains('tutorial-dimmed'));
        assertTrue(sectionB.classList.contains('tutorial-dimmed'));
        assertTrue(target.classList.contains('tutorial-highlight-target'));
        assertDeepEqual(scrolled, { behavior: 'smooth', block: 'center' });
        global.clearHighlight();
        assertFalse(sectionB.classList.contains('tutorial-dimmed'));
        assertFalse(target.classList.contains('tutorial-highlight-target'));
      } finally {
        doc.querySelectorAll = origAll;
      }
    });

    it('highlightElement with an unknown selector highlights nothing', () => {
      const other = el('hl-other');
      other.classList.add('tutorial-highlight-target');
      global.highlightElement('#does-not-exist');
      // clearHighlight ran first, but only touches tracked elements
      assertTrue(other.classList.contains('tutorial-highlight-target'));
    });

    it('a pending connection step blinks the port selector until connected', () => {
      const port = el('portSelect');
      el('details-connection');
      w.FPBState.isConnected = false;
      w.startTutorial();
      w.tutorialGoTo(stepIndex('connection'));
      assertTrue(port.classList.contains('tutorial-highlight-target'));
      // leaving the step removes the blink again
      w.tutorialGoTo(stepIndex('welcome'));
      assertFalse(port.classList.contains('tutorial-highlight-target'));
      // when the gate is already satisfied nothing blinks
      w.FPBState.isConnected = true;
      w.tutorialGoTo(stepIndex('connection'));
      assertFalse(port.classList.contains('tutorial-highlight-target'));
      stopTutorial();
    });

    it('config gate fields are guided until they are filled', () => {
      const elf = el('elfPath');
      const db = el('compileCommandsPath');
      let scrollCount = 0;
      db.scrollIntoView = () => scrollCount++;
      elf.value = '/work/fw.elf';
      db.value = '';
      db.classList.add('tutorial-field-guide');
      elf.classList.add('tutorial-field-guide');
      global.highlightConfigGateFields();
      assertFalse(elf.classList.contains('tutorial-field-guide'));
      assertTrue(db.classList.contains('tutorial-field-guide'));
      assertEqual(scrollCount, 1);
      global.clearConfigGateHighlights();
      assertFalse(db.classList.contains('tutorial-field-guide'));
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Tutorial gate polling (extra)', () => {
    it('keeps waiting while the gate is closed and advances once it opens', () => {
      const cap = captureInterval();
      try {
        w.FPBState.isConnected = false;
        w.startTutorial();
        w.tutorialGoTo(stepIndex('connection'));
        assertEqual(cap.ms, 500);
        const body = el('tutorialBody');
        const next = el('tutorialNextBtn');
        assertTrue(next.disabled);
        assertContains(body.innerHTML, 'tutorial-gate-banner');
        const before = body.innerHTML;
        cap.fn();
        assertEqual(body.innerHTML, before);
        assertEqual(cap.cleared.length, 0);
        w.FPBState.isConnected = true;
        cap.fn();
        assertFalse(next.disabled);
        assertContains(body.innerHTML, 'tutorial-connect-status');
        assertFalse(body.innerHTML.includes('tutorial-gate-banner'));
        assertTrue(cap.cleared.includes(4242));
      } finally {
        cap.restore();
        stopTutorial();
      }
    });

    it('a poll tick after the tutorial was closed stops the timer', () => {
      const cap = captureInterval();
      try {
        w.FPBState.isConnected = false;
        w.startTutorial();
        w.tutorialGoTo(stepIndex('connection'));
        const tick = cap.fn;
        w.finishTutorial();
        assertDeepEqual(cap.cleared, [4242]);
        el('tutorialBody').innerHTML = 'closed';
        w.FPBState.isConnected = true; // would pass the gate if it still ran
        tick();
        // a stale tick neither re-renders nor clears the timer a second time
        assertEqual(el('tutorialBody').innerHTML, 'closed');
        assertDeepEqual(cap.cleared, [4242]);
        assertFalse(el('tutorialOverlay').classList.contains('show'));
      } finally {
        cap.restore();
      }
    });

    it('the config step refreshes its field guides and checklist on each tick', () => {
      const cap = captureInterval();
      const origCreate = doc.createElement;
      doc.createElement = function (tag) {
        const e = origCreate.call(doc, tag);
        if (tag === 'div') {
          Object.defineProperty(e, 'firstElementChild', {
            get: () => ({ marker: 'fresh-checklist', html: e.innerHTML }),
          });
        }
        return e;
      };
      const replaced = [];
      const checklist = el('old-checklist');
      checklist.replaceWith = (n) => replaced.push(n);
      checklist.classList.add('tutorial-gate-checklist');
      el('elfPath').value = '';
      try {
        w.startTutorial();
        w.tutorialGoTo(stepIndex('config'));
        el('elfPath').value = '/work/fw.elf';
        cap.fn();
      } finally {
        doc.createElement = origCreate;
        cap.restore();
        stopTutorial();
      }
      assertEqual(replaced.length, 1);
      assertEqual(replaced[0].marker, 'fresh-checklist');
      assertContains(replaced[0].html, 'tutorial-gate-checklist');
      assertContains(replaced[0].html, 'done');
      // the field that is now filled lost its guide
      assertFalse(el('elfPath').classList.contains('tutorial-field-guide'));
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Tutorial arrow and placement (extra)', () => {
    it('the gate arrow points left when its target element does not exist', () => {
      const arrow = el('gate-arrow-x');
      arrow.classList.add('tutorial-gate-arrow');
      w.startTutorial();
      w.tutorialGoTo(stepIndex('hello_inject'));
      arrow.style.transform = '';
      w.updateGateBannerArrow();
      assertEqual(arrow.style.transform, 'rotate(180deg)');
      stopTutorial();
    });

    it('the modal is placed left of a target that touches the right edge', () => {
      const modal = el('tut-modal-x');
      modal.classList.add('tutorial-modal');
      modal.getBoundingClientRect = () => ({
        left: 0,
        top: 0,
        right: 300,
        bottom: 200,
        width: 300,
        height: 200,
      });
      const target = el('place-target');
      target.getBoundingClientRect = () => ({
        left: 1000,
        right: 1100,
        top: 100,
        bottom: 150,
        width: 100,
        height: 50,
      });
      w.positionModalNearTarget('#place-target');
      // x = 1000 - 16 - 300; y = 100 + 50 / 2 - 200 / 2
      assertEqual(modal.style.left, '684px');
      assertEqual(modal.style.top, '25px');
      assertTrue(modal.classList.contains('tutorial-modal-positioned'));
    });

    it('a dragged modal keeps its place when the next step is positioned', () => {
      const modal = el('tut-modal-y');
      modal.classList.add('tutorial-modal');
      const header = el('tut-header-y');
      header.classList.add('tutorial-header');
      modal.getBoundingClientRect = () => ({
        left: 50,
        top: 60,
        width: 200,
        height: 100,
      });
      global.initTutorialDrag();
      header.dispatchEvent({
        type: 'mousedown',
        target: { tagName: 'DIV' },
        clientX: 70,
        clientY: 90,
        preventDefault() {},
      });
      const leftBefore = modal.style.left;
      el('place-target-y').getBoundingClientRect = () => ({
        left: 10,
        right: 20,
        top: 10,
        bottom: 20,
        width: 10,
        height: 10,
      });
      w.positionModalNearTarget('#place-target-y');
      assertEqual(modal.style.left, leftBefore);
      // mouseup ends the drag so later moves are ignored
      const listeners = getDocumentEventListeners();
      (listeners.mouseup || []).forEach((h) => h({}));
      // the user drag flag is reset by the next rendered step
      w.startTutorial();
      stopTutorial();
    });
  });

  /* ---------------------------------------------------------------- */
  describe('Tutorial dragging (extra)', () => {
    function setup() {
      const modal = el('drag-modal');
      modal.classList.add('tutorial-modal');
      modal.getBoundingClientRect = () => ({
        left: 50,
        top: 60,
        width: 200,
        height: 100,
      });
      const header = el('drag-header');
      header.classList.add('tutorial-header');
      global.initTutorialDrag();
      const listeners = () => getDocumentEventListeners();
      const fire = (type, e) => (listeners()[type] || []).forEach((h) => h(e));
      return { modal, header, fire };
    }
    const down = (header, tag) =>
      header.dispatchEvent({
        type: 'mousedown',
        target: { tagName: tag || 'DIV' },
        clientX: 70,
        clientY: 90,
        preventDefault: spy(),
      });

    it('mousedown on the header switches the modal to fixed positioning', () => {
      const t = setup();
      let prevented = 0;
      t.header.dispatchEvent({
        type: 'mousedown',
        target: { tagName: 'DIV' },
        clientX: 70,
        clientY: 90,
        preventDefault: () => prevented++,
      });
      assertEqual(prevented, 1);
      assertEqual(t.modal.style.transition, 'none');
      assertEqual(t.modal.style.position, 'fixed');
      assertEqual(t.modal.style.left, '50px');
      assertEqual(t.modal.style.top, '60px');
      assertEqual(t.modal.style.margin, '0');
    });

    it('mouse moves follow the pointer and stay inside the window', () => {
      const t = setup();
      down(t.header);
      // pointer offset inside the modal is (20, 30)
      t.fire('mousemove', { clientX: 220, clientY: 330 });
      assertEqual(t.modal.style.left, '200px');
      assertEqual(t.modal.style.top, '300px');
      t.fire('mousemove', { clientX: 5000, clientY: 5000 });
      assertEqual(t.modal.style.left, 1200 - 200 + 'px');
      assertEqual(t.modal.style.top, 1000 - 100 + 'px');
      t.fire('mousemove', { clientX: -500, clientY: -500 });
      assertEqual(t.modal.style.left, '0px');
      assertEqual(t.modal.style.top, '0px');
    });

    it('mouseup ends the drag and restores the transition', () => {
      const t = setup();
      down(t.header);
      t.fire('mousemove', { clientX: 220, clientY: 330 });
      t.fire('mouseup', {});
      assertEqual(t.modal.style.transition, '');
      t.fire('mousemove', { clientX: 400, clientY: 400 });
      assertEqual(t.modal.style.left, '200px');
    });

    it('moves without a started drag are ignored', () => {
      const t = setup();
      t.modal.style.left = '77px';
      t.fire('mousemove', { clientX: 400, clientY: 400 });
      assertEqual(t.modal.style.left, '77px');
    });

    it('pressing a button or select in the header does not start a drag', () => {
      const t = setup();
      down(t.header, 'BUTTON');
      down(t.header, 'SELECT');
      assertEqual(t.modal.style.position, '');
      t.fire('mousemove', { clientX: 400, clientY: 400 });
      assertEqual(t.modal.style.left, '');
    });

    it('without header or modal no listeners are attached', () => {
      const header = el('lonely-header');
      header.classList.add('tutorial-header');
      global.initTutorialDrag();
      assertEqual(Object.keys(header._eventListeners).length, 0);
    });
  });
};
