/**
 * Tests for core/sse.js - consumeSSEStream utility
 */
const {
  describe,
  it,
  assertEqual,
  assertTrue,
  assertFalse,
} = require('./framework');
const { resetMocks, setFetchResponse, getFetchCalls } = require('./mocks');

module.exports = function (w) {
  describe('SSE Stream Utilities (core/sse.js)', () => {
    it('consumeSSEStream is a function', () =>
      assertTrue(typeof w.consumeSSEStream === 'function'));

    it('consumeSSEStream is async', () =>
      assertEqual(w.consumeSSEStream.constructor.name, 'AsyncFunction'));

    it('parses progress events', async () => {
      setFetchResponse('/api/test/stream', {
        _stream: ['data: {"type":"progress","pct":50}\n\n'],
      });

      const events = [];
      await w.consumeSSEStream(
        '/api/test/stream',
        { method: 'POST' },
        { onProgress: (d) => events.push(d) },
      );

      assertEqual(events.length, 1);
      assertEqual(events[0].type, 'progress');
      assertEqual(events[0].pct, 50);
    });

    it('parses status events', async () => {
      setFetchResponse('/api/test/stream', {
        _stream: ['data: {"type":"status","stage":"compiling"}\n\n'],
      });

      const events = [];
      await w.consumeSSEStream(
        '/api/test/stream',
        {},
        { onStatus: (d) => events.push(d) },
      );

      assertEqual(events.length, 1);
      assertEqual(events[0].stage, 'compiling');
    });

    it('parses result events and returns final result', async () => {
      setFetchResponse('/api/test/stream', {
        _stream: ['data: {"type":"result","success":true,"slot":0}\n\n'],
      });

      let resultEvt = null;
      const final = await w.consumeSSEStream(
        '/api/test/stream',
        {},
        {
          onResult: (d) => {
            resultEvt = d;
          },
        },
      );

      assertTrue(final !== null);
      assertTrue(final.success);
      assertEqual(final.slot, 0);
      assertTrue(resultEvt !== null);
    });

    it('handles multiple events in sequence', async () => {
      setFetchResponse('/api/test/stream', {
        _stream: [
          'data: {"type":"status","stage":"reading"}\n\n',
          'data: {"type":"progress","pct":50}\n\ndata: {"type":"progress","pct":100}\n\n',
          'data: {"type":"result","success":true}\n\n',
        ],
      });

      const statuses = [];
      const progresses = [];
      let result = null;

      await w.consumeSSEStream(
        '/api/test/stream',
        {},
        {
          onStatus: (d) => statuses.push(d),
          onProgress: (d) => progresses.push(d),
          onResult: (d) => {
            result = d;
          },
        },
      );

      assertEqual(statuses.length, 1);
      assertEqual(progresses.length, 2);
      assertTrue(result !== null);
      assertTrue(result.success);
    });

    it('ignores heartbeat events', async () => {
      setFetchResponse('/api/test/stream', {
        _stream: [
          'data: {"type":"heartbeat"}\n\ndata: {"type":"result","success":true}\n\n',
        ],
      });

      const all = [];
      await w.consumeSSEStream(
        '/api/test/stream',
        {},
        {
          onProgress: (d) => all.push(d),
          onStatus: (d) => all.push(d),
          onResult: (d) => all.push(d),
        },
      );

      // Only result, heartbeat is silently ignored
      assertEqual(all.length, 1);
      assertEqual(all[0].type, 'result');
    });

    it('calls onOther for unknown event types', async () => {
      setFetchResponse('/api/test/stream', {
        _stream: ['data: {"type":"custom","value":42}\n\n'],
      });

      const others = [];
      await w.consumeSSEStream(
        '/api/test/stream',
        {},
        { onOther: (d) => others.push(d) },
      );

      assertEqual(others.length, 1);
      assertEqual(others[0].type, 'custom');
      assertEqual(others[0].value, 42);
    });

    it('handles log events', async () => {
      setFetchResponse('/api/test/stream', {
        _stream: ['data: {"type":"log","message":"hello"}\n\n'],
      });

      const logs = [];
      await w.consumeSSEStream(
        '/api/test/stream',
        {},
        { onLog: (d) => logs.push(d) },
      );

      assertEqual(logs.length, 1);
      assertEqual(logs[0].message, 'hello');
    });

    it('throws on non-ok response', async () => {
      setFetchResponse('/api/test/stream', {
        _ok: false,
        _status: 500,
      });

      let caught = false;
      try {
        await w.consumeSSEStream('/api/test/stream', {}, {});
      } catch (e) {
        caught = true;
        assertTrue(e.message.includes('500'));
      }
      assertTrue(caught);
    });

    it('returns null when no result event', async () => {
      setFetchResponse('/api/test/stream', {
        _stream: ['data: {"type":"progress","pct":100}\n\n'],
      });

      const final = await w.consumeSSEStream('/api/test/stream', {}, {});

      assertEqual(final, null);
    });

    it('passes AbortController signal to fetch', async () => {
      setFetchResponse('/api/test/stream', {
        _stream: ['data: {"type":"result","success":true}\n\n'],
      });

      const ctrl = { signal: 'mock-signal' };
      await w.consumeSSEStream('/api/test/stream', {}, {}, ctrl);

      const calls = getFetchCalls();
      const lastCall = calls[calls.length - 1];
      assertEqual(lastCall.options.signal, 'mock-signal');
    });
  });

  describe('createLineSplitter (core/sse.js)', () => {
    it('is exported', () =>
      assertTrue(typeof w.createLineSplitter === 'function'));
    it('returns the complete lines of one piece', () => {
      const sp = w.createLineSplitter();
      const lines = sp.push('a\nb\nc\n');
      assertEqual(JSON.stringify(lines), JSON.stringify(['a', 'b', 'c']));
    });
    it('holds back an unfinished tail until its newline arrives', () => {
      const sp = w.createLineSplitter();
      assertEqual(JSON.stringify(sp.push('one\ntw')), JSON.stringify(['one']));
      assertEqual(JSON.stringify(sp.push('o\nthr')), JSON.stringify(['two']));
      assertEqual(JSON.stringify(sp.push('ee\n')), JSON.stringify(['three']));
    });
    it('joins a line split over many pieces', () => {
      const sp = w.createLineSplitter();
      let out = [];
      for (const piece of ['da', 'ta', ': ', '{"x"', ':1}', '\n']) {
        out = out.concat(sp.push(piece));
      }
      assertEqual(JSON.stringify(out), JSON.stringify(['data: {"x":1}']));
    });
    it('returns nothing while no newline has arrived', () => {
      const sp = w.createLineSplitter();
      assertEqual(sp.push('abc').length, 0);
      assertEqual(sp.push('def').length, 0);
    });
    it('keeps empty lines (SSE separates events with a blank line)', () => {
      const sp = w.createLineSplitter();
      const lines = sp.push('data: 1\n\ndata: 2\n\n');
      assertEqual(
        JSON.stringify(lines),
        JSON.stringify(['data: 1', '', 'data: 2', '']),
      );
    });
    it('starts fresh after a piece that ends on a newline', () => {
      const sp = w.createLineSplitter();
      sp.push('x\n');
      assertEqual(JSON.stringify(sp.push('y\n')), JSON.stringify(['y']));
    });
    it('a piece that starts with a newline completes the pending line', () => {
      const sp = w.createLineSplitter();
      sp.push('abc');
      assertEqual(
        JSON.stringify(sp.push('\nnext\n')),
        JSON.stringify(['abc', 'next']),
      );
    });
    it('does not strip a carriage return (same as splitting on \\n)', () => {
      const sp = w.createLineSplitter();
      assertEqual(JSON.stringify(sp.push('a\r\n')), JSON.stringify(['a\r']));
    });
    it('two splitters do not share state', () => {
      const a = w.createLineSplitter();
      const b = w.createLineSplitter();
      a.push('left');
      assertEqual(b.push('right\n')[0], 'right');
      assertEqual(a.push('\n')[0], 'left');
    });
    it('gives the same lines as buffer.split for any piece boundaries', () => {
      const text = 'data: 1\n\ndata: {"a":"bc"}\n\n\nlast line\ntail';
      const expected = text.split('\n');
      expected.pop(); // the unfinished tail is held back
      for (let size = 1; size <= 9; size++) {
        const sp = w.createLineSplitter();
        let out = [];
        for (let i = 0; i < text.length; i += size) {
          out = out.concat(sp.push(text.slice(i, i + size)));
        }
        assertEqual(JSON.stringify(out), JSON.stringify(expected));
      }
    });
    it('a huge single line in many reads is not rescanned (was O(n^2))', () => {
      // A download ends in one line holding the whole file as base64:
      // ~107 MB for an 80 MB file, read in 64 KB pieces. 32 MB in 512
      // pieces took ~3 s with `buffer += text; buffer.split('\\n')`.
      const piece = 'A'.repeat(65536);
      const sp = w.createLineSplitter();
      const t0 = Date.now();
      sp.push('data: ' + piece);
      for (let i = 0; i < 510; i++) sp.push(piece);
      const lines = sp.push(piece + '\n');
      const ms = Date.now() - t0;
      assertEqual(lines.length, 1);
      assertEqual(lines[0].length, 6 + 65536 * 512);
      assertTrue(ms < 1000, 'took ' + ms + ' ms');
    });
  });

  describe('consumeSSEStream with a large result', () => {
    it('delivers a result split over many reads intact', async () => {
      const payload = 'QUJD'.repeat(20000); // 80 KB of base64
      const event = JSON.stringify({
        type: 'result',
        success: true,
        data: payload,
      });
      const wire = 'data: ' + event + '\n\n';
      const pieces = [];
      for (let i = 0; i < wire.length; i += 4096) {
        pieces.push(wire.slice(i, i + 4096));
      }
      assertTrue(pieces.length > 15);
      setFetchResponse('/api/test/stream', { _stream: pieces });
      const final = await w.consumeSSEStream('/api/test/stream', {}, {});
      assertTrue(final !== null);
      assertEqual(final.data.length, payload.length);
      assertEqual(final.data, payload);
    });
  });
};
