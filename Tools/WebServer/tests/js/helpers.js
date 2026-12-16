/**
 * Shared helpers for the *_extra test files (not a test file itself, so the
 * runner does not auto-load it).
 */
const {
  MockTerminal,
  getFetchCalls,
  createMockElement,
  getDocumentEventListeners,
} = require('./mocks');

// Document listeners registered while the application scripts were loaded.
// resetMocks() wipes them before the first test, so they are copied once by
// test_00_load_listeners.js, which sorts (and therefore runs) first.
let loadTimeListeners = null;

function captureLoadTimeListeners() {
  if (loadTimeListeners) return;
  const live = getDocumentEventListeners();
  loadTimeListeners = {};
  Object.keys(live).forEach((type) => {
    loadTimeListeners[type] = live[type].slice();
  });
}

/** Handlers registered for `type` at script load time. */
function loadTimeHandlers(type) {
  return (loadTimeListeners && loadTimeListeners[type]) || [];
}

module.exports = function makeHelpers(w) {
  // Drain pending promise continuations. Only microtask turns are used: the
  // suite never yields to the event loop, so no real timer is involved.
  async function flush() {
    for (let i = 0; i < 100; i++) await Promise.resolve();
  }

  function newTerm() {
    const term = new MockTerminal();
    w.FPBState.toolTerminal = term;
    return term;
  }

  function outText(term) {
    return term._writes.map((x) => x.msg).join('\n');
  }

  function callsTo(prefix) {
    return getFetchCalls().filter((c) => c.url.startsWith(prefix));
  }

  function postsTo(url) {
    return getFetchCalls().filter(
      (c) => c.url === url && c.options && c.options.method === 'POST',
    );
  }

  /**
   * Temporarily replace globals. Returns a restore function that puts the
   * previous property (or its absence) back.
   * @param {Object} map - name -> replacement value
   */
  function swapGlobals(map) {
    const saved = {};
    Object.keys(map).forEach((name) => {
      saved[name] = Object.getOwnPropertyDescriptor(global, name);
      Object.defineProperty(global, name, {
        value: map[name],
        writable: true,
        configurable: true,
        enumerable: true,
      });
    });
    return function restore() {
      Object.keys(saved).forEach((name) => {
        if (saved[name]) Object.defineProperty(global, name, saved[name]);
        else delete global[name];
      });
    };
  }

  /** Records calls made to a stub. */
  function spy(impl) {
    const fn = function (...args) {
      fn.calls.push(args);
      return impl ? impl.apply(this, args) : undefined;
    };
    fn.calls = [];
    return fn;
  }

  function makeElement(id, props) {
    return Object.assign(createMockElement(id), props || {});
  }

  return {
    loadTimeHandlers,
    flush,
    newTerm,
    outText,
    callsTo,
    postsTo,
    swapGlobals,
    spy,
    makeElement,
  };
};

module.exports.captureLoadTimeListeners = captureLoadTimeListeners;
module.exports.loadTimeHandlers = loadTimeHandlers;
