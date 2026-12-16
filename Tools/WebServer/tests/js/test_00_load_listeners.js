/**
 * Snapshot of the document listeners the application registered at load time.
 * Must sort first among the test files: later tests reset the mocks, which
 * drops these listeners. See helpers.js (loadTimeHandlers).
 */
const { describe, it, assertTrue } = require('./framework');
const helpers = require('./helpers');

helpers.captureLoadTimeListeners();

module.exports = function () {
  describe('Load-time document listeners', () => {
    ['dblclick', 'click', 'DOMContentLoaded', 'i18n:translated'].forEach(
      (type) => {
        it(`handlers for "${type}" were registered while loading`, () => {
          assertTrue(helpers.loadTimeHandlers(type).length > 0);
        });
      },
    );
  });
};
