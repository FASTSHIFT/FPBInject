/**
 * Tests for features/transfer.js
 */
const {
  describe,
  it,
  assertEqual,
  assertTrue,
  assertFalse,
  assertContains,
} = require('./framework');
const {
  browserGlobals,
  resetMocks,
  MockTerminal,
  setFetchResponse,
  getFetchCalls,
  createMockElement,
  getElement,
} = require('./mocks');

module.exports = function (w) {
  describe('Transfer Functions (features/transfer.js)', () => {
    it('listDeviceDirectory is a function', () =>
      assertTrue(typeof w.listDeviceDirectory === 'function'));
    it('statDeviceFile is a function', () =>
      assertTrue(typeof w.statDeviceFile === 'function'));
    it('createDeviceDirectory is a function', () =>
      assertTrue(typeof w.createDeviceDirectory === 'function'));
    it('deleteDeviceFile is a function', () =>
      assertTrue(typeof w.deleteDeviceFile === 'function'));
    it('uploadFileToDevice is a function', () =>
      assertTrue(typeof w.uploadFileToDevice === 'function'));
    it('downloadFileFromDevice is a function', () =>
      assertTrue(typeof w.downloadFileFromDevice === 'function'));
    it('refreshDeviceFiles is a function', () =>
      assertTrue(typeof w.refreshDeviceFiles === 'function'));
    it('selectDeviceFile is a function', () =>
      assertTrue(typeof w.selectDeviceFile === 'function'));
    it('uploadToDevice is a function', () =>
      assertTrue(typeof w.uploadToDevice === 'function'));
    it('uploadFolderToDevice is a function', () =>
      assertTrue(typeof w.uploadFolderToDevice === 'function'));
    it('downloadFromDevice is a function', () =>
      assertTrue(typeof w.downloadFromDevice === 'function'));
    it('deleteFromDevice is a function', () =>
      assertTrue(typeof w.deleteFromDevice === 'function'));
    it('createDeviceDir is a function', () =>
      assertTrue(typeof w.createDeviceDir === 'function'));
    it('updateTransferProgress is a function', () =>
      assertTrue(typeof w.updateTransferProgress === 'function'));
    it('hideTransferProgress is a function', () =>
      assertTrue(typeof w.hideTransferProgress === 'function'));
    it('formatSpeed is a function', () =>
      assertTrue(typeof w.formatSpeed === 'function'));
    it('formatETA is a function', () =>
      assertTrue(typeof w.formatETA === 'function'));
    it('showCrcWarning is a function', () =>
      assertTrue(typeof w.showCrcWarning === 'function'));
    it('showCrcError is a function', () =>
      assertTrue(typeof w.showCrcError === 'function'));
    // Cancel function
    it('cancelTransfer is a function', () =>
      assertTrue(typeof w.cancelTransfer === 'function'));
    it('isTransferInProgress is a function', () =>
      assertTrue(typeof w.isTransferInProgress === 'function'));
    it('updateTransferControls is a function', () =>
      assertTrue(typeof w.updateTransferControls === 'function'));
    // Drag and drop functions
    it('initTransferDragDrop is a function', () =>
      assertTrue(typeof w.initTransferDragDrop === 'function'));
    it('preventDefaults is a function', () =>
      assertTrue(typeof w.preventDefaults === 'function'));
    it('highlightDropZone is a function', () =>
      assertTrue(typeof w.highlightDropZone === 'function'));
    it('handleDragEnter is a function', () =>
      assertTrue(typeof w.handleDragEnter === 'function'));
    it('handleDragLeave is a function', () =>
      assertTrue(typeof w.handleDragLeave === 'function'));
    it('handleDragOver is a function', () =>
      assertTrue(typeof w.handleDragOver === 'function'));
    it('handleDrop is a function', () =>
      assertTrue(typeof w.handleDrop === 'function'));
    it('uploadDroppedFile is a function', () =>
      assertTrue(typeof w.uploadDroppedFile === 'function'));
    it('resetDragState is a function', () =>
      assertTrue(typeof w.resetDragState === 'function'));
    it('formatTransferStats is a function', () =>
      assertTrue(typeof w.formatTransferStats === 'function'));
    // Folder upload functions
    it('getFileFromEntry is a function', () =>
      assertTrue(typeof w.getFileFromEntry === 'function'));
    it('readDirectoryEntries is a function', () =>
      assertTrue(typeof w.readDirectoryEntries === 'function'));
    it('collectFilesFromEntry is a function', () =>
      assertTrue(typeof w.collectFilesFromEntry === 'function'));
    it('uploadFolderEntry is a function', () =>
      assertTrue(typeof w.uploadFolderEntry === 'function'));
    it('uploadFolderFiles is a function', () =>
      assertTrue(typeof w.uploadFolderFiles === 'function'));
    // Text editor functions
    it('_isTextFile is a function', () =>
      assertTrue(typeof w._isTextFile === 'function'));
    it('_getAceMode is a function', () =>
      assertTrue(typeof w._getAceMode === 'function'));
    it('openDeviceTextFile is a function', () =>
      assertTrue(typeof w.openDeviceTextFile === 'function'));
    it('saveDeviceTextFile is a function', () =>
      assertTrue(typeof w.saveDeviceTextFile === 'function'));
    it('downloadTextFileLocal is a function', () =>
      assertTrue(typeof w.downloadTextFileLocal === 'function'));
    it('confirmLargeFile is a function', () =>
      assertTrue(typeof w.confirmLargeFile === 'function'));
    it('updateTabDirtyState is a function', () =>
      assertTrue(typeof w.updateTabDirtyState === 'function'));
    it('TEXT_FILE_SIZE_LIMIT is 102400', () =>
      assertEqual(w.TEXT_FILE_SIZE_LIMIT, 102400));
    it('refreshTextFileTab is a function', () =>
      assertTrue(typeof w.refreshTextFileTab === 'function'));
    it('refreshPreviewTab is a function', () =>
      assertTrue(typeof w.refreshPreviewTab === 'function'));
    it('formatFileSize is a function', () =>
      assertTrue(typeof w.formatFileSize === 'function'));
  });

  describe('formatTransferStats Function', () => {
    it('returns empty string for null stats', () => {
      assertEqual(w.formatTransferStats(null), '');
    });

    it('returns empty string for undefined stats', () => {
      assertEqual(w.formatTransferStats(undefined), '');
    });

    it('formats packet loss rate', () => {
      const stats = { packet_loss_rate: 2.5, retry_count: 0, crc_errors: 0 };
      const result = w.formatTransferStats(stats);
      assertTrue(result.includes('loss: 2.5%'));
    });

    it('formats retry count', () => {
      const stats = { packet_loss_rate: 0, retry_count: 3, crc_errors: 0 };
      const result = w.formatTransferStats(stats);
      assertTrue(result.includes('retries: 3'));
    });

    it('formats CRC errors', () => {
      const stats = { packet_loss_rate: 0, retry_count: 0, crc_errors: 2 };
      const result = w.formatTransferStats(stats);
      assertTrue(result.includes('CRC errors: 2'));
    });

    it('formats multiple stats', () => {
      const stats = { packet_loss_rate: 1.5, retry_count: 2, crc_errors: 1 };
      const result = w.formatTransferStats(stats);
      assertTrue(result.includes('loss: 1.5%'));
      assertTrue(result.includes('retries: 2'));
      assertTrue(result.includes('CRC errors: 1'));
    });

    it('returns empty string when all stats are zero', () => {
      const stats = { packet_loss_rate: 0, retry_count: 0, crc_errors: 0 };
      const result = w.formatTransferStats(stats);
      assertEqual(result, '');
    });
  });

  describe('listDeviceDirectory Function', () => {
    it('is async function', () => {
      assertTrue(w.listDeviceDirectory.constructor.name === 'AsyncFunction');
    });

    it('fetches directory contents', async () => {
      w.FPBState.toolTerminal = new MockTerminal();
      setFetchResponse('/api/transfer/list', {
        success: true,
        entries: [
          { name: 'file1.txt', type: 'file', size: 100 },
          { name: 'dir1', type: 'dir' },
        ],
      });
      const result = await w.listDeviceDirectory('/');
      assertTrue(result.success);
      assertEqual(result.entries.length, 2);
      w.FPBState.toolTerminal = null;
    });

    it('handles fetch exception', async () => {
      const mockTerm = new MockTerminal();
      w.FPBState.toolTerminal = mockTerm;
      const origFetch = browserGlobals.fetch;
      browserGlobals.fetch = async () => {
        throw new Error('Network error');
      };
      global.fetch = browserGlobals.fetch;
      const result = await w.listDeviceDirectory('/');
      assertTrue(!result.success);
      browserGlobals.fetch = origFetch;
      global.fetch = origFetch;
      w.FPBState.toolTerminal = null;
    });
  });

  describe('statDeviceFile Function', () => {
    it('is async function', () => {
      assertTrue(w.statDeviceFile.constructor.name === 'AsyncFunction');
    });

    it('fetches file stats', async () => {
      w.FPBState.toolTerminal = new MockTerminal();
      setFetchResponse('/api/transfer/stat', {
        success: true,
        stat: { size: 1024, modified: '2024-01-01' },
      });
      const result = await w.statDeviceFile('/test.txt');
      assertTrue(result.success);
      w.FPBState.toolTerminal = null;
    });

    it('handles fetch exception', async () => {
      const mockTerm = new MockTerminal();
      w.FPBState.toolTerminal = mockTerm;
      const origFetch = browserGlobals.fetch;
      browserGlobals.fetch = async () => {
        throw new Error('Network error');
      };
      global.fetch = browserGlobals.fetch;
      const result = await w.statDeviceFile('/test.txt');
      assertTrue(!result.success);
      browserGlobals.fetch = origFetch;
      global.fetch = origFetch;
      w.FPBState.toolTerminal = null;
    });
  });

  describe('createDeviceDirectory Function', () => {
    it('is async function', () => {
      assertTrue(w.createDeviceDirectory.constructor.name === 'AsyncFunction');
    });

    it('creates directory on success', async () => {
      w.FPBState.toolTerminal = new MockTerminal();
      setFetchResponse('/api/transfer/mkdir', { success: true });
      const result = await w.createDeviceDirectory('/newdir');
      assertTrue(result.success);
      w.FPBState.toolTerminal = null;
    });

    it('handles creation failure', async () => {
      const mockTerm = new MockTerminal();
      w.FPBState.toolTerminal = mockTerm;
      setFetchResponse('/api/transfer/mkdir', {
        success: false,
        error: 'Permission denied',
      });
      const result = await w.createDeviceDirectory('/newdir');
      assertTrue(!result.success);
      assertTrue(
        mockTerm._writes.some((wr) => wr.msg && wr.msg.includes('ERROR')),
      );
      w.FPBState.toolTerminal = null;
    });

    it('handles fetch exception', async () => {
      const mockTerm = new MockTerminal();
      w.FPBState.toolTerminal = mockTerm;
      const origFetch = browserGlobals.fetch;
      browserGlobals.fetch = async () => {
        throw new Error('Network error');
      };
      global.fetch = browserGlobals.fetch;
      const result = await w.createDeviceDirectory('/newdir');
      assertTrue(!result.success);
      browserGlobals.fetch = origFetch;
      global.fetch = origFetch;
      w.FPBState.toolTerminal = null;
    });
  });

  describe('deleteDeviceFile Function', () => {
    it('is async function', () => {
      assertTrue(w.deleteDeviceFile.constructor.name === 'AsyncFunction');
    });

    it('deletes file on success', async () => {
      w.FPBState.toolTerminal = new MockTerminal();
      setFetchResponse('/api/transfer/delete', { success: true });
      const result = await w.deleteDeviceFile('/test.txt');
      assertTrue(result.success);
      w.FPBState.toolTerminal = null;
    });

    it('handles deletion failure', async () => {
      const mockTerm = new MockTerminal();
      w.FPBState.toolTerminal = mockTerm;
      setFetchResponse('/api/transfer/delete', {
        success: false,
        error: 'File not found',
      });
      const result = await w.deleteDeviceFile('/test.txt');
      assertTrue(!result.success);
      w.FPBState.toolTerminal = null;
    });

    it('handles fetch exception', async () => {
      const mockTerm = new MockTerminal();
      w.FPBState.toolTerminal = mockTerm;
      const origFetch = browserGlobals.fetch;
      browserGlobals.fetch = async () => {
        throw new Error('Network error');
      };
      global.fetch = browserGlobals.fetch;
      const result = await w.deleteDeviceFile('/test.txt');
      assertTrue(!result.success);
      browserGlobals.fetch = origFetch;
      global.fetch = origFetch;
      w.FPBState.toolTerminal = null;
    });
  });

  describe('uploadFileToDevice Function', () => {
    it('is async function', () => {
      assertTrue(w.uploadFileToDevice.constructor.name === 'AsyncFunction');
    });
    it('reports the refusal of a busy device, not a dead stream', async () => {
      resetMocks();
      setFetchResponse('/api/transfer/upload', {
        success: false,
        error: 'Cannot start upload: list in progress',
        busy: true,
        _ok: false,
        _status: 409,
      });
      const result = await w.uploadFileToDevice(
        new Blob(['x']),
        '/data/a.bin',
        () => {},
      );
      assertFalse(result.success);
      assertTrue(result.busy);
      assertContains(result.error, 'list in progress');
    });
    it('falls back to the HTTP status when the refusal has no text', async () => {
      resetMocks();
      setFetchResponse('/api/transfer/upload', { _ok: false, _status: 500 });
      const result = await w.uploadFileToDevice(
        new Blob(['x']),
        '/data/a.bin',
        () => {},
      );
      assertFalse(result.success);
      assertContains(result.error, 'HTTP 500');
    });
    it('still reads a normal event stream', async () => {
      resetMocks();
      setFetchResponse('/api/transfer/upload', {
        _stream: ['data: {"type":"result","success":true}\n'],
      });
      const result = await w.uploadFileToDevice(
        new Blob(['x']),
        '/data/a.bin',
        () => {},
      );
      assertTrue(result.success);
    });
  });

  describe('readTransferRefusal / isTransferStream', () => {
    it('isTransferStream is true only for an event stream', () => {
      const sse = {
        headers: { get: () => 'text/event-stream; charset=utf-8' },
      };
      const json = { headers: { get: () => 'application/json' } };
      assertTrue(w.isTransferStream(sse));
      assertFalse(w.isTransferStream(json));
      assertFalse(w.isTransferStream({}));
    });
    it('readTransferRefusal survives a body that is not JSON', async () => {
      const r = await w.readTransferRefusal({
        status: 502,
        json: async () => {
          throw new Error('not json');
        },
      });
      assertFalse(r.success);
      assertFalse(r.busy);
      assertContains(r.error, 'HTTP 502');
    });
  });

  describe('downloadFileFromDevice Function', () => {
    it('is async function', () => {
      assertTrue(w.downloadFileFromDevice.constructor.name === 'AsyncFunction');
    });
    it('reports progress and decodes a result split over many reads', async () => {
      resetMocks();
      const bytes = new Uint8Array(30000);
      for (let i = 0; i < bytes.length; i++) bytes[i] = i % 251;
      const b64 = Buffer.from(bytes).toString('base64');
      const progress = (n) =>
        'data: ' +
        JSON.stringify({
          type: 'progress',
          downloaded: n,
          total: bytes.length,
          percent: Math.round((n / bytes.length) * 100),
          speed: 1,
          eta: 1,
          stats: {},
        }) +
        '\n\n';
      const wire =
        progress(10000) +
        progress(20000) +
        'data: ' +
        JSON.stringify({
          type: 'result',
          success: true,
          data: b64,
          size: bytes.length,
        }) +
        '\n\n';
      // 700-byte reads cut events and the long result line at arbitrary places
      const pieces = [];
      for (let i = 0; i < wire.length; i += 700) {
        pieces.push(wire.slice(i, i + 700));
      }
      assertTrue(pieces.length > 40);
      setFetchResponse('/api/transfer/download', { _stream: pieces });
      const seen = [];
      const result = await w.downloadFileFromDevice('/data/a.bin', (done) =>
        seen.push(done),
      );
      assertTrue(result.success);
      assertEqual(seen.length, 2);
      assertEqual(seen[0], 10000);
      assertEqual(seen[1], 20000);
      assertEqual(result.blob.size, bytes.length);
    });
  });

  describe('refreshDeviceFiles Function', () => {
    it('is async function', () => {
      assertTrue(w.refreshDeviceFiles.constructor.name === 'AsyncFunction');
    });

    it('handles missing fileList element', () => {
      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return null;
        return origGetById.call(browserGlobals.document, id);
      };
      // Should not throw
      w.refreshDeviceFiles();
      browserGlobals.document.getElementById = origGetById;
    });
  });

  describe('selectDeviceFile Function', () => {
    it('adds selected class to item', () => {
      const item = browserGlobals.document.createElement('div');
      item.className = 'device-file-item';
      item.dataset = { path: '/test.txt', type: 'file' };
      browserGlobals.document.querySelectorAll = () => [];
      w.selectDeviceFile(item, {});
      assertTrue(item.classList.contains('selected'));
    });

    it('removes selected class from previous item', () => {
      const item1 = browserGlobals.document.createElement('div');
      item1.className = 'device-file-item';
      item1.classList.add('selected');
      item1.dataset = { path: '/test1.txt', type: 'file' };

      browserGlobals.document.querySelectorAll = (sel) => {
        if (sel === '.device-file-item.selected') return [item1];
        return [];
      };

      const item2 = browserGlobals.document.createElement('div');
      item2.className = 'device-file-item';
      item2.dataset = { path: '/test2.txt', type: 'file' };

      w.selectDeviceFile(item2, {});
      assertTrue(!item1.classList.contains('selected'));
      assertTrue(item2.classList.contains('selected'));
    });

    it('supports Ctrl+click multi-select', () => {
      const item1 = browserGlobals.document.createElement('div');
      item1.className = 'device-file-item';
      item1.dataset = { path: '/test1.txt', type: 'file' };

      const item2 = browserGlobals.document.createElement('div');
      item2.className = 'device-file-item';
      item2.dataset = { path: '/test2.txt', type: 'file' };

      browserGlobals.document.querySelectorAll = () => [];

      // First select
      w.selectDeviceFile(item1, {});
      assertTrue(item1.classList.contains('selected'));

      // Ctrl+click second item
      w.selectDeviceFile(item2, { ctrlKey: true });
      assertTrue(item1.classList.contains('selected'));
      assertTrue(item2.classList.contains('selected'));
    });

    it('toggles selection on Ctrl+click same item', () => {
      const item = browserGlobals.document.createElement('div');
      item.className = 'device-file-item';
      item.dataset = { path: '/test.txt', type: 'file' };

      browserGlobals.document.querySelectorAll = () => [];

      // First select
      w.selectDeviceFile(item, {});
      assertTrue(item.classList.contains('selected'));

      // Ctrl+click same item to deselect
      w.selectDeviceFile(item, { ctrlKey: true });
      assertTrue(!item.classList.contains('selected'));
    });

    it('supports Shift+click range selection', () => {
      const fileList = browserGlobals.document.createElement('div');
      fileList.id = 'deviceFileList';

      const items = [];
      for (let i = 0; i < 5; i++) {
        const item = browserGlobals.document.createElement('div');
        item.className = 'device-file-item';
        item.dataset = { path: `/file${i}.txt`, type: 'file' };
        items.push(item);
        fileList.appendChild(item);
      }

      // Mock querySelectorAll to return items
      fileList.querySelectorAll = (sel) => {
        if (sel === '.device-file-item') return items;
        return [];
      };

      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return fileList;
        return null;
      };
      browserGlobals.document.querySelectorAll = () => [];

      // First click to set anchor
      w.selectDeviceFile(items[1], {});
      assertTrue(items[1].classList.contains('selected'));

      // Shift+click to select range [1, 3]
      w.selectDeviceFile(items[3], { shiftKey: true });
      assertTrue(!items[0].classList.contains('selected'));
      assertTrue(items[1].classList.contains('selected'));
      assertTrue(items[2].classList.contains('selected'));
      assertTrue(items[3].classList.contains('selected'));
      assertTrue(!items[4].classList.contains('selected'));
    });

    it('supports Shift+click reverse range selection', () => {
      const fileList = browserGlobals.document.createElement('div');
      fileList.id = 'deviceFileList';

      const items = [];
      for (let i = 0; i < 5; i++) {
        const item = browserGlobals.document.createElement('div');
        item.className = 'device-file-item';
        item.dataset = { path: `/file${i}.txt`, type: 'file' };
        items.push(item);
        fileList.appendChild(item);
      }

      // Mock querySelectorAll to return items
      fileList.querySelectorAll = (sel) => {
        if (sel === '.device-file-item') return items;
        return [];
      };

      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return fileList;
        return null;
      };
      browserGlobals.document.querySelectorAll = () => [];

      // First click at index 3
      w.selectDeviceFile(items[3], {});

      // Shift+click at index 1 (reverse direction)
      w.selectDeviceFile(items[1], { shiftKey: true });
      assertTrue(!items[0].classList.contains('selected'));
      assertTrue(items[1].classList.contains('selected'));
      assertTrue(items[2].classList.contains('selected'));
      assertTrue(items[3].classList.contains('selected'));
      assertTrue(!items[4].classList.contains('selected'));
    });

    it('supports Shift+Ctrl+click to add range to selection', () => {
      const fileList = browserGlobals.document.createElement('div');
      fileList.id = 'deviceFileList';

      const items = [];
      for (let i = 0; i < 6; i++) {
        const item = browserGlobals.document.createElement('div');
        item.className = 'device-file-item';
        item.dataset = { path: `/file${i}.txt`, type: 'file' };
        items.push(item);
        fileList.appendChild(item);
      }

      // Mock querySelectorAll to return items
      fileList.querySelectorAll = (sel) => {
        if (sel === '.device-file-item') return items;
        return [];
      };

      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return fileList;
        return null;
      };
      browserGlobals.document.querySelectorAll = () => [];

      // Select first item
      w.selectDeviceFile(items[0], {});

      // Ctrl+click to add item 5
      w.selectDeviceFile(items[5], { ctrlKey: true });
      assertTrue(items[0].classList.contains('selected'));
      assertTrue(items[5].classList.contains('selected'));

      // Shift+Ctrl+click to add range [5, 3] to existing selection
      w.selectDeviceFile(items[3], { shiftKey: true, ctrlKey: true });
      assertTrue(items[0].classList.contains('selected')); // Still selected
      assertTrue(items[3].classList.contains('selected'));
      assertTrue(items[4].classList.contains('selected'));
      assertTrue(items[5].classList.contains('selected'));
    });

    it('treats Shift+click as normal click when no anchor exists', () => {
      // Reset the anchor by simulating fresh state
      w.transferLastSelectedItem = null;

      const fileList = browserGlobals.document.createElement('div');
      fileList.id = 'deviceFileList';

      const item = browserGlobals.document.createElement('div');
      item.className = 'device-file-item';
      item.dataset = { path: '/file.txt', type: 'file' };
      fileList.appendChild(item);

      // Mock querySelectorAll to return items
      fileList.querySelectorAll = (sel) => {
        if (sel === '.device-file-item') return [item];
        return [];
      };

      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return fileList;
        return null;
      };
      browserGlobals.document.querySelectorAll = () => [];

      // Shift+click without anchor should act as normal click
      w.selectDeviceFile(item, { shiftKey: true });
      // Item should be selected (falls back to normal click behavior)
      assertTrue(item.classList.contains('selected'));
    });
  });

  describe('formatFileSize Function', () => {
    it('formats bytes', () => {
      assertEqual(w.formatFileSize(500), '500 B');
    });
    it('formats kilobytes', () => {
      const result = w.formatFileSize(2048);
      assertTrue(result.includes('KB'));
    });
    it('formats megabytes', () => {
      const result = w.formatFileSize(2 * 1024 * 1024);
      assertTrue(result.includes('MB'));
    });
    it('handles zero', () => {
      assertEqual(w.formatFileSize(0), '0 B');
    });
    it('formats exactly 1KB', () => {
      const result = w.formatFileSize(1024);
      assertTrue(result.includes('KB'));
    });
    it('formats exactly 1MB', () => {
      const result = w.formatFileSize(1024 * 1024);
      assertTrue(result.includes('MB'));
    });
    it('formats 1023 bytes as B', () => {
      assertEqual(w.formatFileSize(1023), '1023 B');
    });
  });

  describe('formatSpeed Function', () => {
    it('formats bytes per second', () => {
      assertEqual(w.formatSpeed(500), '500 B/s');
    });

    it('formats kilobytes per second', () => {
      const result = w.formatSpeed(2048);
      assertTrue(result.includes('KB/s'));
    });

    it('formats megabytes per second', () => {
      const result = w.formatSpeed(2 * 1024 * 1024);
      assertTrue(result.includes('MB/s'));
    });

    it('handles zero', () => {
      assertEqual(w.formatSpeed(0), '0 B/s');
    });
  });

  describe('formatETA Function', () => {
    it('formats less than 1 second', () => {
      assertEqual(w.formatETA(0.5), '<1s');
    });

    it('formats seconds', () => {
      assertEqual(w.formatETA(30), '30s');
    });

    it('formats minutes and seconds', () => {
      const result = w.formatETA(90);
      assertTrue(result.includes('m'));
      assertTrue(result.includes('s'));
    });

    it('formats hours and minutes', () => {
      const result = w.formatETA(3700);
      assertTrue(result.includes('h'));
      assertTrue(result.includes('m'));
    });
  });

  describe('CRC Verification Functions', () => {
    it('showCrcWarning writes to output', () => {
      w.FPBState.toolTerminal = new MockTerminal();
      w.showCrcWarning('Test CRC warning');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Test CRC warning'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });

    it('showCrcError writes to output', () => {
      w.FPBState.toolTerminal = new MockTerminal();
      // Mock alert to prevent blocking
      const originalAlert = browserGlobals.alert;
      let alertCalled = false;
      browserGlobals.alert = (msg) => {
        alertCalled = true;
      };
      // Also mock global alert since code uses bare 'alert' call
      const origGlobalAlert = global.alert;
      global.alert = browserGlobals.alert;
      w.showCrcError('Test CRC error');
      global.alert = origGlobalAlert;
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Test CRC error'),
        ),
      );
      assertTrue(alertCalled);
      browserGlobals.alert = originalAlert;
      w.FPBState.toolTerminal = null;
    });
  });

  describe('updateTransferProgress Function', () => {
    it('updates progress bar display', () => {
      w.updateTransferProgress(50, '50%');
      const progressBar =
        browserGlobals.document.getElementById('transferProgress');
      assertEqual(progressBar.style.display, 'block');
    });

    it('updates progress fill width', () => {
      const progressBar =
        browserGlobals.document.getElementById('transferProgress');
      const progressFill = browserGlobals.document.createElement('div');
      progressFill.className = 'progress-fill';
      progressBar.querySelector = (sel) => {
        if (sel === '.progress-fill') return progressFill;
        return null;
      };

      w.updateTransferProgress(75, '75%');
      assertEqual(progressFill.style.width, '75%');
    });

    it('updates progress text', () => {
      const progressBar =
        browserGlobals.document.getElementById('transferProgress');
      const progressText = browserGlobals.document.createElement('span');
      progressText.className = 'progress-text';
      progressBar.querySelector = (sel) => {
        if (sel === '.progress-text') return progressText;
        return null;
      };

      w.updateTransferProgress(25, '25% (256/1024)');
      assertEqual(progressText.textContent, '25% (256/1024)');
    });

    it('uses default text when not provided', () => {
      const progressBar =
        browserGlobals.document.getElementById('transferProgress');
      const progressText = browserGlobals.document.createElement('span');
      progressBar.querySelector = (sel) => {
        if (sel === '.progress-text') return progressText;
        return null;
      };
      w.updateTransferProgress(50);
      assertEqual(progressText.textContent, '50.0%');
    });

    it('handles missing progress bar', () => {
      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'transferProgress') return null;
        return origGetById.call(browserGlobals.document, id);
      };
      // Should not throw
      w.updateTransferProgress(50, '50%');
      browserGlobals.document.getElementById = origGetById;
    });

    it('updates speed and ETA', () => {
      // Reset throttle timer so update is not skipped
      w._lastSpeedUpdateTime = 0;
      const progressBar =
        browserGlobals.document.getElementById('transferProgress');
      const progressSpeed = browserGlobals.document.createElement('span');
      const progressEta = browserGlobals.document.createElement('span');
      progressBar.querySelector = (sel) => {
        if (sel === '.progress-speed') return progressSpeed;
        if (sel === '.progress-eta') return progressEta;
        return null;
      };

      w.updateTransferProgress(50, '50%', 1024, 30);
      assertTrue(progressSpeed.textContent.includes('KB/s'));
      assertTrue(progressEta.textContent.includes('ETA'));
    });

    it('updates packet loss stats when provided', () => {
      const progressBar =
        browserGlobals.document.getElementById('transferProgress');
      const progressStats = browserGlobals.document.createElement('div');
      progressStats.className = 'progress-stats';
      progressStats.style.display = 'none';
      const progressLoss = browserGlobals.document.createElement('span');
      progressLoss.className = 'progress-loss';
      progressBar.querySelector = (sel) => {
        if (sel === '.progress-stats') return progressStats;
        if (sel === '.progress-loss') return progressLoss;
        return null;
      };

      const stats = { packet_loss_rate: 2.5, retry_count: 3 };
      w.updateTransferProgress(50, '50%', 1024, 30, stats);
      assertEqual(progressStats.style.display, 'block');
      assertTrue(progressLoss.textContent.includes('Loss: 2.5%'));
      assertTrue(progressLoss.textContent.includes('Retries: 3'));
    });

    it('shows stats even when loss rate and retries are zero', () => {
      const progressBar =
        browserGlobals.document.getElementById('transferProgress');
      const progressStats = browserGlobals.document.createElement('div');
      progressStats.className = 'progress-stats';
      progressStats.style.display = 'none';
      const progressLoss = browserGlobals.document.createElement('span');
      progressLoss.className = 'progress-loss';
      progressBar.querySelector = (sel) => {
        if (sel === '.progress-stats') return progressStats;
        if (sel === '.progress-loss') return progressLoss;
        return null;
      };

      const stats = { packet_loss_rate: 0, retry_count: 0 };
      w.updateTransferProgress(50, '50%', 1024, 30, stats);
      assertEqual(progressStats.style.display, 'block');
      assertTrue(progressLoss.textContent.includes('Loss: 0.0%'));
    });

    it('shows stats with only loss rate (no retries text)', () => {
      const progressBar =
        browserGlobals.document.getElementById('transferProgress');
      const progressStats = browserGlobals.document.createElement('div');
      progressStats.className = 'progress-stats';
      progressStats.style.display = 'none';
      const progressLoss = browserGlobals.document.createElement('span');
      progressLoss.className = 'progress-loss';
      progressBar.querySelector = (sel) => {
        if (sel === '.progress-stats') return progressStats;
        if (sel === '.progress-loss') return progressLoss;
        return null;
      };

      const stats = { packet_loss_rate: 1.5, retry_count: 0 };
      w.updateTransferProgress(50, '50%', 1024, 30, stats);
      assertEqual(progressStats.style.display, 'block');
      assertTrue(progressLoss.textContent.includes('Loss: 1.5%'));
      assertFalse(progressLoss.textContent.includes('Retries'));
    });

    it('shows stats with retries (includes loss rate)', () => {
      const progressBar =
        browserGlobals.document.getElementById('transferProgress');
      const progressStats = browserGlobals.document.createElement('div');
      progressStats.className = 'progress-stats';
      progressStats.style.display = 'none';
      const progressLoss = browserGlobals.document.createElement('span');
      progressLoss.className = 'progress-loss';
      progressBar.querySelector = (sel) => {
        if (sel === '.progress-stats') return progressStats;
        if (sel === '.progress-loss') return progressLoss;
        return null;
      };

      const stats = { packet_loss_rate: 0, retry_count: 5 };
      w.updateTransferProgress(50, '50%', 1024, 30, stats);
      assertEqual(progressStats.style.display, 'block');
      assertTrue(progressLoss.textContent.includes('Loss: 0.0%'));
      assertTrue(progressLoss.textContent.includes('Retries: 5'));
    });
  });

  describe('hideTransferProgress Function', () => {
    it('hides progress bar', () => {
      const progressBar =
        browserGlobals.document.getElementById('transferProgress');
      progressBar.style.display = 'block';
      w.hideTransferProgress();
      assertEqual(progressBar.style.display, 'none');
    });

    it('hides stats display', () => {
      const progressBar =
        browserGlobals.document.getElementById('transferProgress');
      const progressStats = browserGlobals.document.createElement('div');
      progressStats.className = 'progress-stats';
      progressStats.style.display = 'block';
      progressBar.querySelector = (sel) => {
        if (sel === '.progress-stats') return progressStats;
        return null;
      };
      w.hideTransferProgress();
      assertEqual(progressStats.style.display, 'none');
    });

    it('handles missing progress bar', () => {
      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'transferProgress') return null;
        return origGetById.call(browserGlobals.document, id);
      };
      // Should not throw
      w.hideTransferProgress();
      browserGlobals.document.getElementById = origGetById;
    });
  });

  describe('uploadToDevice Function', () => {
    it('is async function', () => {
      assertTrue(w.uploadToDevice.constructor.name === 'AsyncFunction');
    });

    it('returns early if not connected', () => {
      w.FPBState.isConnected = false;
      const mockTerm = new MockTerminal();
      w.FPBState.toolTerminal = mockTerm;
      w.uploadToDevice();
      assertTrue(
        mockTerm._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });

    it('creates file input element', () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();

      let inputCreated = false;
      const origCreateElement = browserGlobals.document.createElement;
      browserGlobals.document.createElement = (tag) => {
        if (tag === 'input') {
          inputCreated = true;
          return {
            type: '',
            files: [],
            click: () => {},
            onchange: null,
          };
        }
        return origCreateElement.call(browserGlobals.document, tag);
      };

      w.uploadToDevice();
      assertTrue(inputCreated);

      browserGlobals.document.createElement = origCreateElement;
      w.FPBState.toolTerminal = null;
      w.FPBState.isConnected = false;
    });
  });

  describe('downloadFromDevice Function', () => {
    it('is async function', () => {
      assertTrue(w.downloadFromDevice.constructor.name === 'AsyncFunction');
    });

    it('returns early if not connected', () => {
      w.FPBState.isConnected = false;
      const mockTerm = new MockTerminal();
      w.FPBState.toolTerminal = mockTerm;
      w.downloadFromDevice();
      assertTrue(
        mockTerm._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });

    it('shows alert if directory selected', () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      browserGlobals.document.querySelectorAll = () => [];
      // Select a directory
      const item = browserGlobals.document.createElement('div');
      item.className = 'device-file-item';
      item.dataset = { path: '/testdir', type: 'dir' };
      w.selectDeviceFile(item, {});
      let alertCalled = false;
      const origAlert = global.alert;
      global.alert = () => {
        alertCalled = true;
      };
      w.downloadFromDevice();
      assertTrue(alertCalled);
      global.alert = origAlert;
      w.FPBState.toolTerminal = null;
      w.FPBState.isConnected = false;
    });
  });

  describe('deleteFromDevice Function', () => {
    it('is async function', () => {
      assertTrue(w.deleteFromDevice.constructor.name === 'AsyncFunction');
    });

    it('returns early if not connected', () => {
      w.FPBState.isConnected = false;
      const mockTerm = new MockTerminal();
      w.FPBState.toolTerminal = mockTerm;
      w.deleteFromDevice();
      assertTrue(
        mockTerm._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });

    it('cancels on confirm rejection', () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      const item = browserGlobals.document.createElement('div');
      item.className = 'device-file-item';
      item.dataset = { path: '/test.txt', type: 'file' };
      w.selectDeviceFile(item);
      browserGlobals.confirm = () => false;
      w.deleteFromDevice();
      // Should not throw, just return early
      w.FPBState.toolTerminal = null;
      w.FPBState.isConnected = false;
      browserGlobals.confirm = () => true;
    });

    it('deletes every selected item (multi-select)', async () => {
      resetMocks();
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      setFetchResponse('/api/transfer/delete', { success: true });
      browserGlobals.confirm = () => true;

      w.transferSelectedFiles = [
        { path: '/a.txt', type: 'file' },
        { path: '/b.txt', type: 'file' },
        { path: '/sub', type: 'dir' },
      ];

      await w.deleteFromDevice();

      const deleteCalls = getFetchCalls().filter((c) =>
        c.url.includes('/api/transfer/delete'),
      );
      // One backend call per selected item (regression: used to delete only
      // the first).
      assertEqual(deleteCalls.length, 3);
      const bodies = deleteCalls.map((c) => JSON.parse(c.options.body).path);
      assertTrue(bodies.includes('/a.txt'));
      assertTrue(bodies.includes('/b.txt'));
      assertTrue(bodies.includes('/sub'));

      w.FPBState.toolTerminal = null;
      w.FPBState.isConnected = false;
    });

    it('single confirm covers the whole batch', async () => {
      resetMocks();
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      setFetchResponse('/api/transfer/delete', { success: true });

      // The module calls the global `confirm`, wired at startup; override
      // that (not browserGlobals.confirm, which is copied by value once).
      let confirmCount = 0;
      const prevConfirm = global.confirm;
      global.confirm = () => {
        confirmCount++;
        return true;
      };

      w.transferSelectedFiles = [
        { path: '/x.txt', type: 'file' },
        { path: '/y.txt', type: 'file' },
      ];
      await w.deleteFromDevice();

      // Exactly one confirmation for the batch, not one per file.
      assertEqual(confirmCount, 1);

      global.confirm = prevConfirm;
      w.FPBState.toolTerminal = null;
      w.FPBState.isConnected = false;
    });

    it('continues attempting all items even when deletes fail', async () => {
      resetMocks();
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      browserGlobals.confirm = () => true;

      // Every delete fails; the loop must still attempt each selected item
      // rather than aborting on the first failure.
      setFetchResponse('/api/transfer/delete', {
        success: false,
        error: 'busy',
      });

      w.transferSelectedFiles = [
        { path: '/1.bin', type: 'file' },
        { path: '/2.bin', type: 'file' },
      ];
      await w.deleteFromDevice();

      const deleteCalls = getFetchCalls().filter((c) =>
        c.url.includes('/api/transfer/delete'),
      );
      assertEqual(deleteCalls.length, 2);

      w.FPBState.toolTerminal = null;
      w.FPBState.isConnected = false;
    });
  });

  describe('createDeviceDir Function', () => {
    it('is async function', () => {
      assertTrue(w.createDeviceDir.constructor.name === 'AsyncFunction');
    });

    it('returns early if not connected', () => {
      w.FPBState.isConnected = false;
      const mockTerm = new MockTerminal();
      w.FPBState.toolTerminal = mockTerm;
      w.createDeviceDir();
      assertTrue(
        mockTerm._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });

    it('returns early if prompt cancelled', () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      browserGlobals.prompt = () => null;
      w.createDeviceDir();
      // Should not throw, just return early
      w.FPBState.toolTerminal = null;
      w.FPBState.isConnected = false;
      browserGlobals.prompt = () => 'test';
    });
  });

  describe('isTransferInProgress Function', () => {
    it('returns false initially', () => {
      // Cancel any existing transfer first to reset state
      w.cancelTransfer();
      assertFalse(w.isTransferInProgress());
    });
  });

  describe('cancelTransfer Function', () => {
    it('does nothing when no transfer active', () => {
      w.FPBState.toolTerminal = new MockTerminal();
      // Should not throw
      w.cancelTransfer();
      w.FPBState.toolTerminal = null;
    });
  });

  describe('updateTransferControls Function', () => {
    it('shows cancel button when transfer active', () => {
      const cancelBtn = browserGlobals.document.createElement('button');
      cancelBtn.id = 'transferCancelBtn';
      cancelBtn.style.display = 'none';

      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'transferCancelBtn') return cancelBtn;
        return origGetById.call(browserGlobals.document, id);
      };

      w.updateTransferControls(true);
      assertEqual(cancelBtn.style.display, 'flex');

      browserGlobals.document.getElementById = origGetById;
    });

    it('hides cancel button when show is false', () => {
      const cancelBtn = browserGlobals.document.createElement('button');
      cancelBtn.id = 'transferCancelBtn';
      cancelBtn.style.display = 'flex';

      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'transferCancelBtn') return cancelBtn;
        return origGetById.call(browserGlobals.document, id);
      };

      w.updateTransferControls(false);
      assertEqual(cancelBtn.style.display, 'none');

      browserGlobals.document.getElementById = origGetById;
    });

    it('handles missing cancel button gracefully', () => {
      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'transferCancelBtn') return null;
        return origGetById.call(browserGlobals.document, id);
      };

      // Should not throw
      w.updateTransferControls(true);
      browserGlobals.document.getElementById = origGetById;
    });
  });

  describe('initTransferDragDrop Function', () => {
    it('handles missing drop zone', () => {
      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return null;
        return origGetById.call(browserGlobals.document, id);
      };

      // Should not throw
      w.initTransferDragDrop();
      browserGlobals.document.getElementById = origGetById;
    });

    it('adds event listeners to drop zone', () => {
      const dropZone = browserGlobals.document.createElement('div');
      dropZone.id = 'deviceFileList';
      const listeners = {};
      dropZone.addEventListener = (event, handler) => {
        if (!listeners[event]) listeners[event] = [];
        listeners[event].push(handler);
      };

      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return dropZone;
        return origGetById.call(browserGlobals.document, id);
      };

      w.initTransferDragDrop();

      assertTrue('dragenter' in listeners);
      assertTrue('dragover' in listeners);
      assertTrue('dragleave' in listeners);
      assertTrue('drop' in listeners);

      browserGlobals.document.getElementById = origGetById;
    });
  });

  describe('handleDragEnter Function', () => {
    it('increments drag count and highlights', () => {
      w.resetDragState();
      const dropZone = browserGlobals.document.createElement('div');
      dropZone.id = 'deviceFileList';

      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return dropZone;
        return origGetById.call(browserGlobals.document, id);
      };

      w.handleDragEnter({});
      assertTrue(dropZone.classList.contains('drag-over'));

      browserGlobals.document.getElementById = origGetById;
    });
  });

  describe('handleDragLeave Function', () => {
    it('decrements drag count and removes highlight when zero', () => {
      w.resetDragState();
      const dropZone = browserGlobals.document.createElement('div');
      dropZone.id = 'deviceFileList';
      dropZone.classList.add('drag-over');

      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return dropZone;
        return origGetById.call(browserGlobals.document, id);
      };

      // First enter, then leave
      w.handleDragEnter({});
      w.handleDragLeave({});
      assertFalse(dropZone.classList.contains('drag-over'));

      browserGlobals.document.getElementById = origGetById;
    });

    it('keeps highlight when nested elements involved', () => {
      w.resetDragState();
      const dropZone = browserGlobals.document.createElement('div');
      dropZone.id = 'deviceFileList';

      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return dropZone;
        return origGetById.call(browserGlobals.document, id);
      };

      // Enter twice (parent + child), leave once (child)
      w.handleDragEnter({});
      w.handleDragEnter({});
      w.handleDragLeave({});
      assertTrue(dropZone.classList.contains('drag-over'));

      // Leave again (parent)
      w.handleDragLeave({});
      assertFalse(dropZone.classList.contains('drag-over'));

      browserGlobals.document.getElementById = origGetById;
    });
  });

  describe('handleDragOver Function', () => {
    it('keeps highlight active', () => {
      w.resetDragState();
      const dropZone = browserGlobals.document.createElement('div');
      dropZone.id = 'deviceFileList';

      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return dropZone;
        return origGetById.call(browserGlobals.document, id);
      };

      w.handleDragOver({});
      assertTrue(dropZone.classList.contains('drag-over'));

      browserGlobals.document.getElementById = origGetById;
    });
  });

  describe('preventDefaults Function', () => {
    it('calls preventDefault and stopPropagation', () => {
      let preventDefaultCalled = false;
      let stopPropagationCalled = false;
      const mockEvent = {
        preventDefault: () => {
          preventDefaultCalled = true;
        },
        stopPropagation: () => {
          stopPropagationCalled = true;
        },
      };

      w.preventDefaults(mockEvent);
      assertTrue(preventDefaultCalled);
      assertTrue(stopPropagationCalled);
    });
  });

  describe('highlightDropZone Function', () => {
    it('adds drag-over class when highlight is true', () => {
      const dropZone = browserGlobals.document.createElement('div');
      dropZone.id = 'deviceFileList';

      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return dropZone;
        return origGetById.call(browserGlobals.document, id);
      };

      w.highlightDropZone(true);
      assertTrue(dropZone.classList.contains('drag-over'));

      browserGlobals.document.getElementById = origGetById;
    });

    it('removes drag-over class when highlight is false', () => {
      const dropZone = browserGlobals.document.createElement('div');
      dropZone.id = 'deviceFileList';
      dropZone.classList.add('drag-over');

      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return dropZone;
        return origGetById.call(browserGlobals.document, id);
      };

      w.highlightDropZone(false);
      assertFalse(dropZone.classList.contains('drag-over'));

      browserGlobals.document.getElementById = origGetById;
    });

    it('handles missing drop zone', () => {
      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return null;
        return origGetById.call(browserGlobals.document, id);
      };

      // Should not throw
      w.highlightDropZone(true);
      browserGlobals.document.getElementById = origGetById;
    });
  });

  describe('handleDrop Function', () => {
    it('resets drag state and shows error if not connected', () => {
      w.resetDragState();
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = new MockTerminal();

      const dropZone = browserGlobals.document.createElement('div');
      dropZone.id = 'deviceFileList';
      dropZone.classList.add('drag-over');

      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return dropZone;
        return origGetById.call(browserGlobals.document, id);
      };

      const mockEvent = {
        dataTransfer: { files: [] },
      };

      w.handleDrop(mockEvent);

      // Should remove highlight
      assertFalse(dropZone.classList.contains('drag-over'));
      // Should show error
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );

      browserGlobals.document.getElementById = origGetById;
      w.FPBState.toolTerminal = null;
    });

    it('returns early if no files dropped', () => {
      w.resetDragState();
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();

      const dropZone = browserGlobals.document.createElement('div');
      dropZone.id = 'deviceFileList';

      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return dropZone;
        return origGetById.call(browserGlobals.document, id);
      };

      const mockEvent = {
        dataTransfer: { files: [] },
      };

      // Should not throw, just return early
      w.handleDrop(mockEvent);

      browserGlobals.document.getElementById = origGetById;
      w.FPBState.toolTerminal = null;
      w.FPBState.isConnected = false;
    });

    it('handles folder drop with webkitGetAsEntry', async () => {
      w.resetDragState();
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();

      const dropZone = browserGlobals.document.createElement('div');
      dropZone.id = 'deviceFileList';

      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return dropZone;
        return origGetById.call(browserGlobals.document, id);
      };

      // Mock directory entry
      const mockDirEntry = {
        isFile: false,
        isDirectory: true,
        name: 'testfolder',
        createReader: () => ({
          readEntries: (callback) => callback([]),
        }),
      };

      const mockEvent = {
        dataTransfer: {
          files: [],
          items: [
            {
              webkitGetAsEntry: () => mockDirEntry,
            },
          ],
        },
      };

      await w.handleDrop(mockEvent);

      browserGlobals.document.getElementById = origGetById;
      w.FPBState.toolTerminal = null;
      w.FPBState.isConnected = false;
    });

    it('handles file drop with webkitGetAsEntry', async () => {
      w.resetDragState();
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();

      const dropZone = browserGlobals.document.createElement('div');
      dropZone.id = 'deviceFileList';

      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return dropZone;
        return origGetById.call(browserGlobals.document, id);
      };

      // Mock file entry
      const mockFile = { name: 'test.txt', size: 100 };
      const mockFileEntry = {
        isFile: true,
        isDirectory: false,
        name: 'test.txt',
        file: (callback) => callback(mockFile),
      };

      const mockEvent = {
        dataTransfer: {
          files: [],
          items: [
            {
              webkitGetAsEntry: () => mockFileEntry,
            },
          ],
        },
      };

      // This will try to upload, but we don't have full mock setup
      // Just verify it doesn't throw
      try {
        await w.handleDrop(mockEvent);
      } catch (e) {
        // Expected - upload will fail without full mock
      }

      browserGlobals.document.getElementById = origGetById;
      w.FPBState.toolTerminal = null;
      w.FPBState.isConnected = false;
    });

    it('handles null entry from webkitGetAsEntry', async () => {
      w.resetDragState();
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();

      const dropZone = browserGlobals.document.createElement('div');
      dropZone.id = 'deviceFileList';

      const origGetById = browserGlobals.document.getElementById;
      browserGlobals.document.getElementById = (id) => {
        if (id === 'deviceFileList') return dropZone;
        return origGetById.call(browserGlobals.document, id);
      };

      const mockEvent = {
        dataTransfer: {
          files: [],
          items: [
            {
              webkitGetAsEntry: () => null,
            },
          ],
        },
      };

      // Should not throw
      await w.handleDrop(mockEvent);

      browserGlobals.document.getElementById = origGetById;
      w.FPBState.toolTerminal = null;
      w.FPBState.isConnected = false;
    });
  });

  describe('uploadDroppedFile Function', () => {
    it('is async function', () => {
      assertTrue(w.uploadDroppedFile.constructor.name === 'AsyncFunction');
    });
    it('returns only after the file list refresh has finished', async () => {
      // The list holds the device. A batch starts its next upload right after
      // this one returns, and the server refuses it (409) while the list runs.
      resetMocks();
      const mockFetch = global.fetch;
      let listDone = false;
      global.fetch = async (url, options) => {
        const res = await mockFetch(url, options);
        if (String(url).includes('/api/transfer/list')) {
          await new Promise((r) => setTimeout(r, 30));
          listDone = true;
        }
        return res;
      };
      setFetchResponse('/api/transfer/upload', {
        _stream: ['data: {"type":"result","success":true}\n'],
      });
      setFetchResponse('/api/transfer/list', { success: true, entries: [] });
      w.FPBState.isConnected = true;
      try {
        await w.uploadDroppedFile(new File(['x'], 'a.bin'));
        assertTrue(listDone);
      } finally {
        global.fetch = mockFetch;
        w.FPBState.isConnected = false;
      }
    });
  });

  describe('showTransferErrorAlert Function', () => {
    it('is a function', () => {
      assertTrue(typeof w.showTransferErrorAlert === 'function');
    });

    it('shows alert with operation and filename', () => {
      let alertMessage = null;
      const origAlert = global.alert;
      global.alert = (msg) => {
        alertMessage = msg;
      };

      w.showTransferErrorAlert('Upload', 'test.txt', 'Connection lost');
      assertTrue(alertMessage !== null);
      assertTrue(alertMessage.includes('Upload'));
      assertTrue(alertMessage.includes('test.txt'));
      assertTrue(alertMessage.includes('Connection lost'));

      global.alert = origAlert;
    });

    it('includes stats in alert message when provided', () => {
      let alertMessage = null;
      const origAlert = global.alert;
      global.alert = (msg) => {
        alertMessage = msg;
      };

      const stats = {
        retry_count: 5,
        crc_errors: 2,
        timeout_errors: 1,
        packet_loss_rate: 3.5,
      };
      w.showTransferErrorAlert(
        'Download',
        'data.bin',
        'Max retries exceeded',
        stats,
      );
      assertTrue(alertMessage !== null);
      assertTrue(alertMessage.includes('Download'));
      assertTrue(alertMessage.includes('data.bin'));
      assertTrue(alertMessage.includes('Retries: 5'));
      assertTrue(alertMessage.includes('CRC errors: 2'));
      assertTrue(alertMessage.includes('Timeout errors: 1'));
      assertTrue(alertMessage.includes('Packet loss: 3.5%'));

      global.alert = origAlert;
    });

    it('handles stats with zero values', () => {
      let alertMessage = null;
      const origAlert = global.alert;
      global.alert = (msg) => {
        alertMessage = msg;
      };

      const stats = {
        retry_count: 0,
        crc_errors: 0,
        timeout_errors: 0,
        packet_loss_rate: 0,
      };
      w.showTransferErrorAlert('Upload', 'file.txt', 'Error', stats);
      assertTrue(alertMessage !== null);
      // Should not include stats section when all are zero
      assertFalse(alertMessage.includes('Transfer Statistics'));

      global.alert = origAlert;
    });

    it('handles null stats', () => {
      let alertMessage = null;
      const origAlert = global.alert;
      global.alert = (msg) => {
        alertMessage = msg;
      };

      w.showTransferErrorAlert('Upload', 'file.txt', 'Error', null);
      assertTrue(alertMessage !== null);
      assertFalse(alertMessage.includes('Transfer Statistics'));

      global.alert = origAlert;
    });
  });

  describe('Folder Upload Functions', () => {
    it('getFileFromEntry returns promise', () => {
      const mockEntry = {
        file: (callback) => callback({ name: 'test.txt', size: 100 }),
      };
      const result = w.getFileFromEntry(mockEntry);
      assertTrue(result instanceof Promise);
    });

    it('getFileFromEntry resolves with file', async () => {
      const mockFile = { name: 'test.txt', size: 100 };
      const mockEntry = {
        file: (callback) => callback(mockFile),
      };
      const result = await w.getFileFromEntry(mockEntry);
      assertEqual(result.name, 'test.txt');
    });

    it('getFileFromEntry resolves null on error', async () => {
      const mockEntry = {
        file: (success, error) => error(new Error('Read error')),
      };
      const result = await w.getFileFromEntry(mockEntry);
      assertEqual(result, null);
    });

    it('readDirectoryEntries returns promise', () => {
      const mockReader = {
        readEntries: (callback) => callback([]),
      };
      const result = w.readDirectoryEntries(mockReader);
      assertTrue(result instanceof Promise);
    });

    it('readDirectoryEntries collects all entries', async () => {
      let callCount = 0;
      const mockReader = {
        readEntries: (callback) => {
          callCount++;
          if (callCount === 1) {
            callback([{ name: 'file1.txt' }, { name: 'file2.txt' }]);
          } else {
            callback([]);
          }
        },
      };
      const result = await w.readDirectoryEntries(mockReader);
      assertEqual(result.length, 2);
    });

    it('readDirectoryEntries handles error', async () => {
      const mockReader = {
        readEntries: (success, error) => error(new Error('Read error')),
      };
      const result = await w.readDirectoryEntries(mockReader);
      assertEqual(result.length, 0);
    });

    it('collectFilesFromEntry handles file entry', async () => {
      const mockFile = { name: 'test.txt', size: 100 };
      const mockEntry = {
        isFile: true,
        isDirectory: false,
        name: 'test.txt',
        file: (callback) => callback(mockFile),
      };
      const result = await w.collectFilesFromEntry(mockEntry);
      assertEqual(result.length, 1);
      assertEqual(result[0].relativePath, 'test.txt');
    });

    it('collectFilesFromEntry handles directory entry', async () => {
      const mockFile = { name: 'inner.txt', size: 50 };
      const mockFileEntry = {
        isFile: true,
        isDirectory: false,
        name: 'inner.txt',
        file: (callback) => callback(mockFile),
      };
      let callCount = 0;
      const mockDirEntry = {
        isFile: false,
        isDirectory: true,
        name: 'subdir',
        createReader: () => ({
          readEntries: (callback) => {
            callCount++;
            if (callCount === 1) callback([mockFileEntry]);
            else callback([]);
          },
        }),
      };
      const result = await w.collectFilesFromEntry(mockDirEntry);
      assertEqual(result.length, 1);
      assertEqual(result[0].relativePath, 'subdir/inner.txt');
    });

    it('collectFilesFromEntry handles nested directories', async () => {
      const mockFile = { name: 'deep.txt', size: 30 };
      const mockDeepFileEntry = {
        isFile: true,
        isDirectory: false,
        name: 'deep.txt',
        file: (callback) => callback(mockFile),
      };
      let innerCallCount = 0;
      const mockInnerDirEntry = {
        isFile: false,
        isDirectory: true,
        name: 'inner',
        createReader: () => ({
          readEntries: (callback) => {
            innerCallCount++;
            if (innerCallCount === 1) callback([mockDeepFileEntry]);
            else callback([]);
          },
        }),
      };
      let outerCallCount = 0;
      const mockOuterDirEntry = {
        isFile: false,
        isDirectory: true,
        name: 'outer',
        createReader: () => ({
          readEntries: (callback) => {
            outerCallCount++;
            if (outerCallCount === 1) callback([mockInnerDirEntry]);
            else callback([]);
          },
        }),
      };
      const result = await w.collectFilesFromEntry(mockOuterDirEntry);
      assertEqual(result.length, 1);
      assertEqual(result[0].relativePath, 'outer/inner/deep.txt');
    });

    it('collectFilesFromEntry with basePath', async () => {
      const mockFile = { name: 'test.txt', size: 100 };
      const mockEntry = {
        isFile: true,
        isDirectory: false,
        name: 'test.txt',
        file: (callback) => callback(mockFile),
      };
      const result = await w.collectFilesFromEntry(mockEntry, 'prefix/');
      assertEqual(result.length, 1);
      assertEqual(result[0].relativePath, 'prefix/test.txt');
    });

    it('uploadFolderToDevice is async function', () => {
      assertTrue(w.uploadFolderToDevice.constructor.name === 'AsyncFunction');
    });

    it('uploadFolderToDevice returns early if not connected', async () => {
      w.FPBState.isConnected = false;
      const mockTerm = new MockTerminal();
      w.FPBState.toolTerminal = mockTerm;
      await w.uploadFolderToDevice();
      assertTrue(
        mockTerm._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });

    it('uploadFolderFiles is async function', () => {
      assertTrue(w.uploadFolderFiles.constructor.name === 'AsyncFunction');
    });

    it('uploadFolderEntry is async function', () => {
      assertTrue(w.uploadFolderEntry.constructor.name === 'AsyncFunction');
    });

    it('uploadFolderEntry collects files without duplicating folder name', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();

      // Mock file inside folder
      const mockFile = { name: 'test.txt', size: 100, slice: () => mockFile };
      const mockFileEntry = {
        isFile: true,
        isDirectory: false,
        name: 'test.txt',
        file: (callback) => callback(mockFile),
      };

      // Mock folder entry with one file
      let readCount = 0;
      const mockDirEntry = {
        isFile: false,
        isDirectory: true,
        name: 'myFolder',
        createReader: () => ({
          readEntries: (callback) => {
            readCount++;
            if (readCount === 1) callback([mockFileEntry]);
            else callback([]);
          },
        }),
      };

      // Track what paths are used for upload via fetch
      setFetchResponse('/api/device/mkdir', { success: true });
      setFetchResponse('/api/device/upload', { success: true });

      await w.uploadFolderEntry(mockDirEntry, '/data');

      // Check fetch calls for the uploaded path
      const uploadCalls = getFetchCalls().filter((c) =>
        c.url.includes('/api/device/upload'),
      );
      // Should upload to /data/myFolder/test.txt, NOT /data/myFolder/myFolder/test.txt
      if (uploadCalls.length > 0) {
        const body = uploadCalls[0].options.body;
        assertTrue(body.get('path').includes('/data/myFolder/test.txt'));
        assertFalse(body.get('path').includes('myFolder/myFolder'));
      }

      w.FPBState.toolTerminal = null;
      w.FPBState.isConnected = false;
    });

    it('uploadFolderEntry handles nested subdirectories correctly', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();

      // Mock file in nested folder
      const mockFile = { name: 'deep.txt', size: 50, slice: () => mockFile };
      const mockFileEntry = {
        isFile: true,
        isDirectory: false,
        name: 'deep.txt',
        file: (callback) => callback(mockFile),
      };

      // Mock inner subdirectory
      let innerReadCount = 0;
      const mockInnerDir = {
        isFile: false,
        isDirectory: true,
        name: 'subdir',
        createReader: () => ({
          readEntries: (callback) => {
            innerReadCount++;
            if (innerReadCount === 1) callback([mockFileEntry]);
            else callback([]);
          },
        }),
      };

      // Mock root folder entry
      let rootReadCount = 0;
      const mockRootDir = {
        isFile: false,
        isDirectory: true,
        name: 'rootFolder',
        createReader: () => ({
          readEntries: (callback) => {
            rootReadCount++;
            if (rootReadCount === 1) callback([mockInnerDir]);
            else callback([]);
          },
        }),
      };

      // Track what paths are used for upload via fetch
      setFetchResponse('/api/device/mkdir', { success: true });
      setFetchResponse('/api/device/upload', { success: true });

      await w.uploadFolderEntry(mockRootDir, '/');

      // Check fetch calls for the uploaded path
      const uploadCalls = getFetchCalls().filter((c) =>
        c.url.includes('/api/device/upload'),
      );
      // Should be /rootFolder/subdir/deep.txt
      if (uploadCalls.length > 0) {
        const body = uploadCalls[0].options.body;
        assertTrue(body.get('path').includes('/rootFolder/subdir/deep.txt'));
      }

      w.FPBState.toolTerminal = null;
      w.FPBState.isConnected = false;
    });
  });

  describe('Rename Functions', () => {
    it('renameDeviceFile is a function', () =>
      assertTrue(typeof w.renameDeviceFile === 'function'));

    it('renameOnDevice is a function', () =>
      assertTrue(typeof w.renameOnDevice === 'function'));

    it('renameDeviceFile is async function', () => {
      assertTrue(w.renameDeviceFile.constructor.name === 'AsyncFunction');
    });

    it('renameOnDevice is async function', () => {
      assertTrue(w.renameOnDevice.constructor.name === 'AsyncFunction');
    });

    it('renameOnDevice returns early if not connected', async () => {
      w.FPBState.isConnected = false;
      const mockTerm = new MockTerminal();
      w.FPBState.toolTerminal = mockTerm;
      await w.renameOnDevice();
      assertTrue(
        mockTerm._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });

    it('renameOnDevice returns early if no file selected', async () => {
      w.FPBState.isConnected = true;
      const mockTerm = new MockTerminal();
      w.FPBState.toolTerminal = mockTerm;
      // Clear any selected file by selecting nothing
      browserGlobals.document.querySelector = () => null;
      await w.renameOnDevice();
      assertTrue(
        mockTerm._writes.some(
          (wr) => wr.msg && wr.msg.includes('select a file'),
        ),
      );
      w.FPBState.toolTerminal = null;
      w.FPBState.isConnected = false;
    });

    it('renameOnDevice returns early if prompt cancelled', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      // Select a file first
      const item = browserGlobals.document.createElement('div');
      item.className = 'device-file-item';
      item.dataset = { path: '/test.txt', type: 'file' };
      w.selectDeviceFile(item);
      // Cancel prompt
      browserGlobals.prompt = () => null;
      await w.renameOnDevice();
      // Should not throw, just return early
      w.FPBState.toolTerminal = null;
      w.FPBState.isConnected = false;
      browserGlobals.prompt = () => 'test';
    });

    it('renameOnDevice returns early if same name entered', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      // Select a file first
      const item = browserGlobals.document.createElement('div');
      item.className = 'device-file-item';
      item.dataset = { path: '/test.txt', type: 'file' };
      w.selectDeviceFile(item);
      // Return same name
      browserGlobals.prompt = () => 'test.txt';
      await w.renameOnDevice();
      // Should not throw, just return early
      w.FPBState.toolTerminal = null;
      w.FPBState.isConnected = false;
      browserGlobals.prompt = () => 'test';
    });

    it('renameOnDevice handles nested path correctly', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      // Select a file in nested path
      const item = browserGlobals.document.createElement('div');
      item.className = 'device-file-item';
      item.dataset = { path: '/data/subdir/test.txt', type: 'file' };
      w.selectDeviceFile(item);
      // Return new name
      browserGlobals.prompt = () => 'newname.txt';
      // Mock fetch to return success
      const origFetch = browserGlobals.fetch;
      browserGlobals.fetch = async () => ({
        ok: true,
        json: async () => ({ success: true, message: 'Renamed' }),
      });
      await w.renameOnDevice();
      browserGlobals.fetch = origFetch;
      w.FPBState.toolTerminal = null;
      w.FPBState.isConnected = false;
      browserGlobals.prompt = () => 'test';
    });

    it('renameOnDevice handles root path correctly', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      // Select a file at root
      const item = browserGlobals.document.createElement('div');
      item.className = 'device-file-item';
      item.dataset = { path: '/rootfile.txt', type: 'file' };
      w.selectDeviceFile(item);
      // Return new name
      browserGlobals.prompt = () => 'newroot.txt';
      // Mock fetch to return success
      const origFetch = browserGlobals.fetch;
      browserGlobals.fetch = async () => ({
        ok: true,
        json: async () => ({ success: true, message: 'Renamed' }),
      });
      await w.renameOnDevice();
      browserGlobals.fetch = origFetch;
      w.FPBState.toolTerminal = null;
      w.FPBState.isConnected = false;
      browserGlobals.prompt = () => 'test';
    });

    it('renameDeviceFile handles success response', async () => {
      w.FPBState.toolTerminal = new MockTerminal();
      const origFetch = browserGlobals.fetch;
      browserGlobals.fetch = async () => ({
        ok: true,
        json: async () => ({ success: true, message: 'Renamed' }),
      });
      const result = await w.renameDeviceFile('/old.txt', '/new.txt');
      assertTrue(result.success);
      browserGlobals.fetch = origFetch;
      w.FPBState.toolTerminal = null;
    });

    it('renameDeviceFile handles error response', async () => {
      w.FPBState.toolTerminal = new MockTerminal();
      setFetchResponse('/api/transfer/rename', {
        success: false,
        error: 'File not found',
      });
      const result = await w.renameDeviceFile('/old.txt', '/new.txt');
      assertFalse(result.success);
      w.FPBState.toolTerminal = null;
    });

    it('renameDeviceFile handles fetch exception', async () => {
      w.FPBState.toolTerminal = new MockTerminal();
      const origFetch = global.fetch;
      global.fetch = async () => {
        throw new Error('Network error');
      };
      const result = await w.renameDeviceFile('/old.txt', '/new.txt');
      assertFalse(result.success);
      assertTrue(result.error.includes('Network error'));
      global.fetch = origFetch;
      w.FPBState.toolTerminal = null;
    });
  });

  describe('F2 Rename Keyboard Shortcut', () => {
    it('handleDeviceFileKeydown is a function', () =>
      assertTrue(typeof w.handleDeviceFileKeydown === 'function'));

    it('F2 key calls renameOnDevice', async () => {
      let renameCalled = false;
      const origRename = w.renameOnDevice;
      w.renameOnDevice = async () => {
        renameCalled = true;
      };

      const event = {
        key: 'F2',
        preventDefault: () => {},
      };
      w.handleDeviceFileKeydown(event);
      assertTrue(renameCalled);

      w.renameOnDevice = origRename;
    });

    it('F2 key calls preventDefault', () => {
      let preventDefaultCalled = false;
      const origRename = w.renameOnDevice;
      w.renameOnDevice = async () => {};

      const event = {
        key: 'F2',
        preventDefault: () => {
          preventDefaultCalled = true;
        },
      };
      w.handleDeviceFileKeydown(event);
      assertTrue(preventDefaultCalled);

      w.renameOnDevice = origRename;
    });

    it('other keys do not trigger rename', () => {
      let renameCalled = false;
      const origRename = w.renameOnDevice;
      w.renameOnDevice = async () => {
        renameCalled = true;
      };

      const keys = ['Enter', 'Escape', 'Delete', 'F1', 'F3', 'a', ' '];
      for (const key of keys) {
        const event = {
          key,
          preventDefault: () => {},
        };
        w.handleDeviceFileKeydown(event);
      }
      assertFalse(renameCalled);

      w.renameOnDevice = origRename;
    });
  });

  describe('Context Menu Functions', () => {
    it('showTransferContextMenu is a function', () =>
      assertTrue(typeof w.showTransferContextMenu === 'function'));

    it('hideTransferContextMenu is a function', () =>
      assertTrue(typeof w.hideTransferContextMenu === 'function'));

    it('transferContextAction is a function', () =>
      assertTrue(typeof w.transferContextAction === 'function'));

    it('openDeviceEntry is a function', () =>
      assertTrue(typeof w.openDeviceEntry === 'function'));

    it('openDeviceEntry on dir navigates devicePath and refreshes', () => {
      const pathInput = browserGlobals.document.getElementById('devicePath');
      pathInput.value = '/';
      // Directory open: sets the path input to the dir and triggers a refresh
      // (refreshDeviceFiles reads devicePath). We assert the path was updated.
      w.openDeviceEntry('/data', 'data', 'dir');
      assertEqual(pathInput.value, '/data');
    });

    it('transferContextAction open on single dir navigates', () => {
      const pathInput = browserGlobals.document.getElementById('devicePath');
      pathInput.value = '/';
      w.transferSelectedFiles = [{ path: '/etc', type: 'dir' }];
      w.transferContextAction('open');
      assertEqual(pathInput.value, '/etc');
    });

    it('showTransferContextMenu shows menu at cursor', () => {
      const menu = browserGlobals.document.getElementById(
        'transferContextMenu',
      );
      menu.style.display = 'none';
      w.showTransferContextMenu({
        preventDefault: () => {},
        stopPropagation: () => {},
        clientX: 100,
        clientY: 200,
      });
      assertEqual(menu.style.display, 'block');
    });

    it('hideTransferContextMenu hides menu', () => {
      const menu = browserGlobals.document.getElementById(
        'transferContextMenu',
      );
      menu.style.display = 'block';
      w.hideTransferContextMenu();
      assertEqual(menu.style.display, 'none');
    });

    it('transferContextAction upload calls uploadToDevice', () => {
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = new MockTerminal();
      w.transferContextAction('upload');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });

    it('transferContextAction download calls downloadFromDevice', () => {
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = new MockTerminal();
      w.transferContextAction('download');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });

    it('transferContextAction delete calls deleteFromDevice', () => {
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = new MockTerminal();
      w.transferContextAction('delete');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });

    it('transferContextAction rename calls renameOnDevice', () => {
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = new MockTerminal();
      w.transferContextAction('rename');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });

    it('transferContextAction newFolder calls createDeviceDir', () => {
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = new MockTerminal();
      w.transferContextAction('newFolder');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });

    it('transferContextAction uploadFolder calls uploadFolderToDevice', () => {
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = new MockTerminal();
      w.transferContextAction('uploadFolder');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });
  });

  describe('Image Preview Functions', () => {
    it('_isImageFile detects png', () =>
      assertTrue(w._isImageFile('photo.png')));

    it('_isImageFile detects jpg', () =>
      assertTrue(w._isImageFile('photo.JPG')));

    it('_isImageFile detects jpeg', () =>
      assertTrue(w._isImageFile('img.jpeg')));

    it('_isImageFile detects gif', () =>
      assertTrue(w._isImageFile('anim.gif')));

    it('_isImageFile detects svg', () =>
      assertTrue(w._isImageFile('icon.svg')));

    it('_isImageFile detects webp', () =>
      assertTrue(w._isImageFile('pic.webp')));

    it('_isImageFile rejects txt', () =>
      assertFalse(w._isImageFile('readme.txt')));

    it('_isImageFile rejects elf', () =>
      assertFalse(w._isImageFile('firmware.elf')));

    it('_isImageFile rejects no extension', () =>
      assertFalse(w._isImageFile('Makefile')));

    it('previewDeviceImage is a function', () =>
      assertTrue(typeof w.previewDeviceImage === 'function'));

    it('previewDeviceImage returns early if not connected', async () => {
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = new MockTerminal();
      await w.previewDeviceImage('/data/test.png', 'test.png');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });

    it('previewDeviceImage downloads and creates tab', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      resetMocks();
      // Mock a successful download with base64 image data
      setFetchResponse('/api/transfer/download', {
        _stream: [
          'data: {"type":"progress","downloaded":4,"total":4,"percent":100}\n',
          'data: {"type":"result","success":true,"data":"iVBORw0KGgo=","size":4}\n',
        ],
      });
      await w.previewDeviceImage('/data/test.png', 'test.png');
      // Should have created a tab
      var tab = w.FPBState.editorTabs.find(
        (t) => t.id && t.id.includes('preview'),
      );
      assertTrue(!!tab, 'Preview tab should be created');
      assertEqual(tab.type, 'preview');
      // Clean up
      w.FPBState.editorTabs = w.FPBState.editorTabs.filter(
        (t) => !t.id.includes('preview'),
      );
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = null;
    });

    it('previewDeviceImage reuses existing tab', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      // Pre-create a tab
      var tabId = 'preview__data_test_png';
      w.FPBState.editorTabs.push({
        id: tabId,
        title: 'test.png',
        type: 'preview',
        closable: true,
      });
      await w.previewDeviceImage('/data/test.png', 'test.png');
      // Should not create a duplicate
      var count = w.FPBState.editorTabs.filter((t) => t.id === tabId).length;
      assertEqual(count, 1);
      // Clean up
      w.FPBState.editorTabs = w.FPBState.editorTabs.filter(
        (t) => t.id !== tabId,
      );
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = null;
    });

    it('previewDeviceImage handles download failure', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      resetMocks();
      setFetchResponse('/api/transfer/download', {
        _stream: [
          'data: {"type":"result","success":false,"error":"File not found"}\n',
        ],
      });
      await w.previewDeviceImage('/data/missing.png', 'missing.png');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Preview failed'),
        ),
      );
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = null;
    });

    it('context menu preview action calls previewDeviceImage', () => {
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = new MockTerminal();
      w.transferSelectedFiles = [{ path: '/data/img.png', type: 'file' }];
      w.transferContextAction('preview');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });
  });

  /* ===========================
     TEXT FILE EDITOR TESTS
     =========================== */

  describe('_isTextFile Function', () => {
    it('recognizes .txt files', () => assertTrue(w._isTextFile('readme.txt')));
    it('recognizes .json files', () =>
      assertTrue(w._isTextFile('config.json')));
    it('recognizes .c files', () => assertTrue(w._isTextFile('main.c')));
    it('recognizes .py files', () => assertTrue(w._isTextFile('script.py')));
    it('recognizes .yaml files', () =>
      assertTrue(w._isTextFile('config.yaml')));
    it('recognizes .md files', () => assertTrue(w._isTextFile('README.md')));
    it('recognizes .sh files', () => assertTrue(w._isTextFile('build.sh')));
    it('recognizes .log files', () => assertTrue(w._isTextFile('debug.log')));
    it('recognizes .ini files', () => assertTrue(w._isTextFile('config.ini')));
    it('recognizes .xml files', () => assertTrue(w._isTextFile('data.xml')));
    it('recognizes .html files', () => assertTrue(w._isTextFile('index.html')));
    it('recognizes .css files', () => assertTrue(w._isTextFile('style.css')));
    it('recognizes .cpp files', () => assertTrue(w._isTextFile('main.cpp')));
    it('is case insensitive', () => assertTrue(w._isTextFile('FILE.TXT')));
    it('rejects .bin files', () => assertFalse(w._isTextFile('data.bin')));
    it('rejects .png files', () => assertFalse(w._isTextFile('image.png')));
    it('rejects .elf files', () => assertFalse(w._isTextFile('firmware.elf')));
    it('rejects files without extension', () =>
      assertFalse(w._isTextFile('Makefile')));
  });

  describe('_getAceMode Function', () => {
    it('returns c_cpp for .c', () =>
      assertEqual(w._getAceMode('main.c'), 'c_cpp'));
    it('returns c_cpp for .h', () =>
      assertEqual(w._getAceMode('header.h'), 'c_cpp'));
    it('returns c_cpp for .cpp', () =>
      assertEqual(w._getAceMode('main.cpp'), 'c_cpp'));
    it('returns c_cpp for .hpp', () =>
      assertEqual(w._getAceMode('header.hpp'), 'c_cpp'));
    it('returns c_cpp for .cc', () =>
      assertEqual(w._getAceMode('main.cc'), 'c_cpp'));
    it('returns c_cpp for .cxx', () =>
      assertEqual(w._getAceMode('main.cxx'), 'c_cpp'));
    it('returns python for .py', () =>
      assertEqual(w._getAceMode('script.py'), 'python'));
    it('returns javascript for .js', () =>
      assertEqual(w._getAceMode('app.js'), 'javascript'));
    it('returns typescript for .ts', () =>
      assertEqual(w._getAceMode('app.ts'), 'typescript'));
    it('returns json for .json', () =>
      assertEqual(w._getAceMode('config.json'), 'json'));
    it('returns xml for .xml', () =>
      assertEqual(w._getAceMode('data.xml'), 'xml'));
    it('returns html for .html', () =>
      assertEqual(w._getAceMode('index.html'), 'html'));
    it('returns css for .css', () =>
      assertEqual(w._getAceMode('style.css'), 'css'));
    it('returns scss for .scss', () =>
      assertEqual(w._getAceMode('style.scss'), 'scss'));
    it('returns less for .less', () =>
      assertEqual(w._getAceMode('style.less'), 'less'));
    it('returns yaml for .yaml', () =>
      assertEqual(w._getAceMode('config.yaml'), 'yaml'));
    it('returns yaml for .yml', () =>
      assertEqual(w._getAceMode('config.yml'), 'yaml'));
    it('returns toml for .toml', () =>
      assertEqual(w._getAceMode('config.toml'), 'toml'));
    it('returns sh for .sh', () =>
      assertEqual(w._getAceMode('build.sh'), 'sh'));
    it('returns sh for .bash', () =>
      assertEqual(w._getAceMode('script.bash'), 'sh'));
    it('returns markdown for .md', () =>
      assertEqual(w._getAceMode('README.md'), 'markdown'));
    it('returns sql for .sql', () =>
      assertEqual(w._getAceMode('query.sql'), 'sql'));
    it('returns lua for .lua', () =>
      assertEqual(w._getAceMode('script.lua'), 'lua'));
    it('returns ruby for .rb', () =>
      assertEqual(w._getAceMode('app.rb'), 'ruby'));
    it('returns golang for .go', () =>
      assertEqual(w._getAceMode('main.go'), 'golang'));
    it('returns rust for .rs', () =>
      assertEqual(w._getAceMode('lib.rs'), 'rust'));
    it('returns java for .java', () =>
      assertEqual(w._getAceMode('Main.java'), 'java'));
    it('returns ini for .ini', () =>
      assertEqual(w._getAceMode('config.ini'), 'ini'));
    it('returns ini for .cfg', () =>
      assertEqual(w._getAceMode('config.cfg'), 'ini'));
    it('returns ini for .conf', () =>
      assertEqual(w._getAceMode('nginx.conf'), 'ini'));
    it('returns cmake for .cmake', () =>
      assertEqual(w._getAceMode('CMakeLists.cmake'), 'cmake'));
    it('returns makefile for .mk', () =>
      assertEqual(w._getAceMode('rules.mk'), 'makefile'));
    it('returns assembly for .s', () =>
      assertEqual(w._getAceMode('startup.s'), 'assembly_x86'));
    it('returns assembly for .asm', () =>
      assertEqual(w._getAceMode('boot.asm'), 'assembly_x86'));
    it('returns svg for .svg', () =>
      assertEqual(w._getAceMode('icon.svg'), 'svg'));
    it('returns text for unknown', () =>
      assertEqual(w._getAceMode('data.bin'), 'text'));
    it('returns html for .htm', () =>
      assertEqual(w._getAceMode('page.htm'), 'html'));
  });

  describe('confirmLargeFile Function', () => {
    it('returns download when first confirm is true', () => {
      const origConfirm = browserGlobals.confirm;
      browserGlobals.confirm = () => true;
      global.confirm = browserGlobals.confirm;
      const result = w.confirmLargeFile('big.txt', 200000);
      assertEqual(result, 'download');
      browserGlobals.confirm = origConfirm;
      global.confirm = origConfirm;
    });

    it('returns open when first false, second true', () => {
      const origConfirm = browserGlobals.confirm;
      let callCount = 0;
      browserGlobals.confirm = () => {
        callCount++;
        return callCount > 1; // first false, second true
      };
      global.confirm = browserGlobals.confirm;
      const result = w.confirmLargeFile('big.txt', 200000);
      assertEqual(result, 'open');
      browserGlobals.confirm = origConfirm;
      global.confirm = origConfirm;
    });

    it('returns cancel when both confirms are false', () => {
      const origConfirm = browserGlobals.confirm;
      browserGlobals.confirm = () => false;
      global.confirm = browserGlobals.confirm;
      const result = w.confirmLargeFile('big.txt', 200000);
      assertEqual(result, 'cancel');
      browserGlobals.confirm = origConfirm;
      global.confirm = origConfirm;
    });
  });

  describe('updateTabDirtyState Function', () => {
    it('sets dirty flag on tab info', () => {
      w.FPBState.editorTabs = [
        { id: 'textfile_test', type: 'textfile', dirty: false },
      ];
      w.updateTabDirtyState('textfile_test', true);
      assertTrue(w.FPBState.editorTabs[0].dirty);
      w.FPBState.editorTabs = [];
    });

    it('clears dirty flag on tab info', () => {
      w.FPBState.editorTabs = [
        { id: 'textfile_test', type: 'textfile', dirty: true },
      ];
      w.updateTabDirtyState('textfile_test', false);
      assertFalse(w.FPBState.editorTabs[0].dirty);
      w.FPBState.editorTabs = [];
    });

    it('handles missing tab gracefully', () => {
      w.FPBState.editorTabs = [];
      // Should not throw
      w.updateTabDirtyState('nonexistent', true);
    });
  });

  describe('openDeviceTextFile Function', () => {
    it('is async function', () =>
      assertTrue(w.openDeviceTextFile.constructor.name === 'AsyncFunction'));

    it('returns early when not connected', async () => {
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = new MockTerminal();
      await w.openDeviceTextFile('/data/test.txt', 'test.txt');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });

    it('switches to existing tab if already open', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      w.FPBState.editorTabs = [
        { id: 'textfile__data_test_txt', title: 'test.txt', type: 'textfile' },
      ];
      await w.openDeviceTextFile('/data/test.txt', 'test.txt');
      assertEqual(w.FPBState.activeEditorTab, 'textfile__data_test_txt');
      w.FPBState.editorTabs = [];
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = null;
    });

    it('returns early when stat fails', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      w.FPBState.editorTabs = [];
      setFetchResponse('/api/transfer/stat', {
        success: false,
        error: 'Not found',
      });
      await w.openDeviceTextFile('/data/missing.txt', 'missing.txt');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Failed to stat'),
        ),
      );
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = null;
    });

    it('cancels when user chooses cancel for large file', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      w.FPBState.editorTabs = [];
      setFetchResponse('/api/transfer/stat', {
        success: true,
        stat: { size: 200000 },
      });
      const origConfirm = browserGlobals.confirm;
      browserGlobals.confirm = () => false;
      global.confirm = browserGlobals.confirm;
      await w.openDeviceTextFile('/data/big.txt', 'big.txt');
      // No tab should be created
      assertEqual(w.FPBState.editorTabs.length, 0);
      browserGlobals.confirm = origConfirm;
      global.confirm = origConfirm;
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = null;
    });

    it('handles download failure', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      w.FPBState.editorTabs = [];
      w.FPBState.aceEditors = new Map();
      setFetchResponse('/api/transfer/stat', {
        success: true,
        stat: { size: 100 },
      });
      // Mock downloadFileFromDevice to return failure via SSE stream
      setFetchResponse('/api/transfer/download', {
        _stream: [
          'data: {"type":"result","success":false,"error":"Read failed"}\n',
        ],
      });
      await w.openDeviceTextFile('/data/fail.txt', 'fail.txt');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('failed'),
        ),
      );
      assertEqual(w.FPBState.editorTabs.length, 0);
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = null;
    });
  });

  describe('saveDeviceTextFile Function', () => {
    it('is async function', () =>
      assertTrue(w.saveDeviceTextFile.constructor.name === 'AsyncFunction'));

    it('returns error when not connected', async () => {
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = new MockTerminal();
      await w.saveDeviceTextFile('textfile_test');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });

    it('returns error for non-textfile tab', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      w.FPBState.editorTabs = [{ id: 'tab1', type: 'asm' }];
      await w.saveDeviceTextFile('tab1');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('No text file tab'),
        ),
      );
      w.FPBState.editorTabs = [];
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = null;
    });

    it('returns error when editor not found', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      w.FPBState.editorTabs = [
        {
          id: 'textfile_test',
          type: 'textfile',
          title: 'test.txt',
          remotePath: '/test.txt',
        },
      ];
      w.FPBState.aceEditors.clear();
      await w.saveDeviceTextFile('textfile_test');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Editor not found'),
        ),
      );
      w.FPBState.editorTabs = [];
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = null;
    });
  });

  describe('downloadTextFileLocal Function', () => {
    it('is a function', () =>
      assertTrue(typeof w.downloadTextFileLocal === 'function'));

    it('triggers browser download', () => {
      w.FPBState.toolTerminal = new MockTerminal();
      w.FPBState.editorTabs = [
        { id: 'textfile_test', type: 'textfile', title: 'test.txt' },
      ];
      w.FPBState.aceEditors.set('textfile_test', {
        getValue: () => 'file content',
      });
      w.downloadTextFileLocal('textfile_test');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Downloaded'),
        ),
      );
      w.FPBState.aceEditors.delete('textfile_test');
      w.FPBState.editorTabs = [];
      w.FPBState.toolTerminal = null;
    });

    it('handles missing tab gracefully', () => {
      w.FPBState.editorTabs = [];
      // Should not throw
      w.downloadTextFileLocal('nonexistent');
    });

    it('handles missing editor gracefully', () => {
      w.FPBState.toolTerminal = new MockTerminal();
      w.FPBState.editorTabs = [
        { id: 'textfile_noed', type: 'textfile', title: 'noed.txt' },
      ];
      w.FPBState.aceEditors.clear();
      w.downloadTextFileLocal('textfile_noed');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Downloaded'),
        ),
      );
      w.FPBState.editorTabs = [];
      w.FPBState.toolTerminal = null;
    });
  });

  describe('Text Editor Context Menu', () => {
    it('openAsText action calls openDeviceTextFile', () => {
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = new MockTerminal();
      w.transferSelectedFiles = [{ path: '/data/config.ini', type: 'file' }];
      w.transferContextAction('openAsText');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });

    it('openAsText does nothing with no selection', () => {
      w.FPBState.toolTerminal = new MockTerminal();
      w.transferSelectedFiles = [];
      w.transferContextAction('openAsText');
      // No error logged since no selection
      w.FPBState.toolTerminal = null;
    });

    it('openAsText does nothing with multiple selection', () => {
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = new MockTerminal();
      w.transferSelectedFiles = [
        { path: '/a.txt', type: 'file' },
        { path: '/b.txt', type: 'file' },
      ];
      w.transferContextAction('openAsText');
      // Should not call openDeviceTextFile with multiple selection
      assertFalse(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });
  });

  describe('refreshTextFileTab Function', () => {
    it('is async function', () =>
      assertTrue(w.refreshTextFileTab.constructor.name === 'AsyncFunction'));

    it('returns early when not connected', async () => {
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = new MockTerminal();
      await w.refreshTextFileTab('textfile_test');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });

    it('returns early for non-textfile tab', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      w.FPBState.editorTabs = [{ id: 'tab1', type: 'asm' }];
      await w.refreshTextFileTab('tab1');
      // Should not log anything (just returns)
      w.FPBState.editorTabs = [];
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = null;
    });

    it('prompts confirm if dirty', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      w.FPBState.editorTabs = [
        {
          id: 'textfile_dirty',
          type: 'textfile',
          title: 'dirty.txt',
          remotePath: '/dirty.txt',
          dirty: true,
        },
      ];
      const origConfirm = browserGlobals.confirm;
      browserGlobals.confirm = () => false;
      global.confirm = browserGlobals.confirm;
      await w.refreshTextFileTab('textfile_dirty');
      // Should not proceed since user cancelled
      w.FPBState.editorTabs = [];
      browserGlobals.confirm = origConfirm;
      global.confirm = origConfirm;
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = null;
    });

    it('returns early for missing tab', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      w.FPBState.editorTabs = [];
      await w.refreshTextFileTab('nonexistent');
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = null;
    });

    it('handles download failure', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      w.FPBState.editorTabs = [
        {
          id: 'textfile_rf',
          type: 'textfile',
          title: 'rf.txt',
          remotePath: '/rf.txt',
          dirty: false,
        },
      ];
      setFetchResponse('/api/transfer/download', {
        _stream: [
          'data: {"type":"result","success":false,"error":"Read failed"}\n',
        ],
      });
      await w.refreshTextFileTab('textfile_rf');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Refresh failed'),
        ),
      );
      w.FPBState.editorTabs = [];
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = null;
    });

    it('updates editor content on success', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      const mockEditor = {
        _value: 'old content',
        setValue: function (v) {
          this._value = v;
        },
        getValue: function () {
          return this._value;
        },
      };
      w.FPBState.editorTabs = [
        {
          id: 'textfile_rs',
          type: 'textfile',
          title: 'rs.txt',
          remotePath: '/rs.txt',
          dirty: false,
          originalContent: 'old content',
        },
      ];
      w.FPBState.aceEditors.set('textfile_rs', mockEditor);

      // Mock successful download with base64 text data
      const b64 = btoa('new content from device');
      setFetchResponse('/api/transfer/download', {
        _stream: [
          `data: {"type":"result","success":true,"data":"${b64}","size":22}\n`,
        ],
      });
      await w.refreshTextFileTab('textfile_rs');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Refreshed'),
        ),
      );
      assertFalse(w.FPBState.editorTabs[0].dirty);
      w.FPBState.aceEditors.delete('textfile_rs');
      w.FPBState.editorTabs = [];
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = null;
    });
  });

  describe('refreshPreviewTab Function', () => {
    it('is async function', () =>
      assertTrue(w.refreshPreviewTab.constructor.name === 'AsyncFunction'));

    it('returns early when not connected', async () => {
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = new MockTerminal();
      await w.refreshPreviewTab('preview_test');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Not connected'),
        ),
      );
      w.FPBState.toolTerminal = null;
    });

    it('returns early for non-preview tab', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      w.FPBState.editorTabs = [{ id: 'tab1', type: 'textfile' }];
      await w.refreshPreviewTab('tab1');
      w.FPBState.editorTabs = [];
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = null;
    });

    it('returns early for missing tab', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      w.FPBState.editorTabs = [];
      await w.refreshPreviewTab('nonexistent');
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = null;
    });

    it('handles download failure', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      w.FPBState.editorTabs = [
        {
          id: 'preview_img',
          type: 'preview',
          title: 'img.png',
          remotePath: '/img.png',
          blobUrl: 'blob:old',
        },
      ];
      setFetchResponse('/api/transfer/download', {
        _stream: [
          'data: {"type":"result","success":false,"error":"Read failed"}\n',
        ],
      });
      await w.refreshPreviewTab('preview_img');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Refresh failed'),
        ),
      );
      w.FPBState.editorTabs = [];
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = null;
    });

    it('updates image on success', async () => {
      w.FPBState.isConnected = true;
      w.FPBState.toolTerminal = new MockTerminal();
      w.FPBState.editorTabs = [
        {
          id: 'preview_rp',
          type: 'preview',
          title: 'rp.png',
          remotePath: '/rp.png',
          blobUrl: 'blob:old',
        },
      ];

      const b64 = btoa('fake png data');
      setFetchResponse('/api/transfer/download', {
        _stream: [
          `data: {"type":"result","success":true,"data":"${b64}","size":13}\n`,
        ],
      });
      await w.refreshPreviewTab('preview_rp');
      assertTrue(
        w.FPBState.toolTerminal._writes.some(
          (wr) => wr.msg && wr.msg.includes('Refreshed'),
        ),
      );
      w.FPBState.editorTabs = [];
      w.FPBState.isConnected = false;
      w.FPBState.toolTerminal = null;
    });
  });

  describe('LVGL Binary Image Functions', () => {
    it('_isLvglBinFile recognizes .bin files', () =>
      assertTrue(w._isLvglBinFile('image.bin')));
    it('_isLvglBinFile is case insensitive', () =>
      assertTrue(w._isLvglBinFile('IMAGE.BIN')));
    it('_isLvglBinFile rejects .png files', () =>
      assertFalse(w._isLvglBinFile('image.png')));
    it('_isLvglBinFile rejects .txt files', () =>
      assertFalse(w._isLvglBinFile('data.txt')));
    it('convertLvglToPng is async function', () =>
      assertTrue(w.convertLvglToPng.constructor.name === 'AsyncFunction'));

    it('convertLvglToPng handles API error', async () => {
      setFetchResponse('/api/convert/lvgl-to-png', {
        success: false,
        error: 'icu tool not installed',
      });
      const blob = new Blob([new Uint8Array([1, 2, 3])]);
      const result = await w.convertLvglToPng(blob);
      assertFalse(result.success);
      assertTrue(result.error.includes('icu'));
    });

    it('convertLvglToPng returns PNG blob on success', async () => {
      // Mock a successful conversion returning base64 PNG
      const fakePng = btoa('fake png');
      setFetchResponse('/api/convert/lvgl-to-png', {
        success: true,
        data: fakePng,
        size: 8,
      });
      const blob = new Blob([new Uint8Array([1, 2, 3])]);
      const result = await w.convertLvglToPng(blob);
      assertTrue(result.success);
      assertTrue(result.blob instanceof Blob);
    });
  });

  describe('closeTab dirty confirmation', () => {
    it('prompts confirm for dirty textfile tab', () => {
      const origConfirm = browserGlobals.confirm;
      let confirmCalled = false;
      browserGlobals.confirm = () => {
        confirmCalled = true;
        return false; // User cancels
      };
      global.confirm = browserGlobals.confirm;

      const mockEditor = { destroy: () => {} };
      w.FPBState.editorTabs = [
        {
          id: 'textfile_dirty',
          type: 'textfile',
          closable: true,
          dirty: true,
          title: 'dirty.txt',
        },
      ];
      w.FPBState.aceEditors.set('textfile_dirty', mockEditor);
      w.closeTab('textfile_dirty');
      assertTrue(confirmCalled);
      // Tab should NOT be closed since user cancelled
      assertEqual(w.FPBState.editorTabs.length, 1);

      browserGlobals.confirm = origConfirm;
      global.confirm = origConfirm;
      w.FPBState.aceEditors.delete('textfile_dirty');
      w.FPBState.editorTabs = [];
    });

    it('closes dirty tab when user confirms discard', () => {
      const origConfirm = browserGlobals.confirm;
      browserGlobals.confirm = () => true;
      global.confirm = browserGlobals.confirm;

      const mockEditor = { destroy: () => {} };
      w.FPBState.editorTabs = [
        {
          id: 'textfile_dirty2',
          type: 'textfile',
          closable: true,
          dirty: true,
          title: 'dirty2.txt',
        },
      ];
      w.FPBState.aceEditors.set('textfile_dirty2', mockEditor);
      w.closeTab('textfile_dirty2');
      assertEqual(w.FPBState.editorTabs.length, 0);

      browserGlobals.confirm = origConfirm;
      global.confirm = origConfirm;
    });

    it('does not prompt for non-dirty textfile tab', () => {
      const origConfirm = browserGlobals.confirm;
      let confirmCalled = false;
      browserGlobals.confirm = () => {
        confirmCalled = true;
        return true;
      };
      global.confirm = browserGlobals.confirm;

      const mockEditor = { destroy: () => {} };
      w.FPBState.editorTabs = [
        {
          id: 'textfile_clean',
          type: 'textfile',
          closable: true,
          dirty: false,
          title: 'clean.txt',
        },
      ];
      w.FPBState.aceEditors.set('textfile_clean', mockEditor);
      w.closeTab('textfile_clean');
      assertFalse(confirmCalled);
      assertEqual(w.FPBState.editorTabs.length, 0);

      browserGlobals.confirm = origConfirm;
      global.confirm = origConfirm;
    });
  });
};
