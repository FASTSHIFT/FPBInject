/**
 * Tests for how the upload and download streams end when the connection is
 * cut or the transfer is cancelled (features/transfer.js).
 */
const {
  describe,
  it,
  assertEqual,
  assertTrue,
  assertFalse,
} = require('./framework');
const { resetMocks } = require('./mocks');

module.exports = function (w) {
  const sse = (obj) => 'data: ' + JSON.stringify(obj) + '\n\n';
  const flush = async () => {
    for (let i = 0; i < 100; i++) await Promise.resolve();
  };

  function abortError() {
    const e = new Error('aborted');
    e.name = 'AbortError';
    return e;
  }

  // A stream the test feeds by hand: every read() waits for push() or fail()
  function controlledStream() {
    const waiters = [];
    return {
      reader: {
        read: () => new Promise((res, rej) => waiters.push({ res, rej })),
      },
      push(text) {
        waiters.shift().res({
          done: false,
          value: new TextEncoder().encode(text),
        });
      },
      fail(err) {
        waiters.shift().rej(err);
      },
      pending: () => waiters.length,
    };
  }

  function streamResponse(stream) {
    return {
      ok: true,
      status: 200,
      headers: { get: () => 'text/event-stream' },
      body: { getReader: () => stream.reader },
    };
  }

  // fetch for the transfer endpoints returns the given streams in order; the
  // cancel request is answered by cancelReply (a promise) when given
  function installFetch(streams, cancelReply) {
    const orig = global.fetch;
    const queue = streams.slice();
    global.fetch = (url) => {
      if (url === '/api/transfer/cancel') {
        return (
          cancelReply || Promise.resolve({ ok: true, json: async () => ({}) })
        );
      }
      return Promise.resolve(streamResponse(queue.shift()));
    };
    return () => {
      global.fetch = orig;
    };
  }

  // Record how a promise settles; the record is filled in as it happens
  function track(promise) {
    const out = { done: false };
    promise.then(
      (v) => {
        out.value = v;
        out.done = true;
      },
      (e) => {
        out.error = e;
        out.done = true;
      },
    );
    return out;
  }

  const KINDS = [
    {
      name: 'uploadFileToDevice',
      start: () => w.uploadFileToDevice(new Blob(['x']), '/a', null),
    },
    {
      name: 'downloadFileFromDevice',
      start: () => w.downloadFileFromDevice('/a', null),
    },
  ];

  KINDS.forEach((kind) => {
    describe(`${kind.name}: a failing stream read ends the transfer`, () => {
      it('resolves as cancelled when the read is aborted', async () => {
        resetMocks();
        const stream = controlledStream();
        const restore = installFetch([stream]);
        try {
          const result = track(kind.start());
          await flush();
          assertTrue(w.isTransferInProgress());
          assertEqual(stream.pending(), 1);
          stream.fail(abortError());
          await flush();
          const out = result;
          assertTrue(out.done);
          assertFalse(out.value.success);
          assertTrue(out.value.cancelled);
          assertEqual(out.value.error, 'Transfer cancelled');
          assertFalse(w.isTransferInProgress());
        } finally {
          restore();
        }
      });

      it('rejects when the read fails for another reason', async () => {
        resetMocks();
        const stream = controlledStream();
        const restore = installFetch([stream]);
        try {
          const result = track(kind.start());
          await flush();
          stream.fail(new Error('connection reset'));
          await flush();
          const out = result;
          assertTrue(out.done);
          assertEqual(out.error.message, 'connection reset');
          assertFalse(w.isTransferInProgress());
        } finally {
          restore();
        }
      });

      it('cancelTransfer while a read is pending settles the transfer', async () => {
        resetMocks();
        const stream = controlledStream();
        const restore = installFetch([stream]);
        try {
          const result = track(kind.start());
          await flush();
          const cancelling = w.cancelTransfer();
          await flush();
          // the browser fails the pending read when the request is aborted
          stream.fail(abortError());
          await cancelling;
          await flush();
          const out = result;
          assertTrue(out.done);
          assertTrue(out.value.cancelled);
          assertFalse(w.isTransferInProgress());
        } finally {
          restore();
        }
      });

      it('a transfer that ends while the cancel request is open does not break cancelTransfer', async () => {
        resetMocks();
        const stream = controlledStream();
        let answerCancel;
        const cancelReply = new Promise((res) => {
          answerCancel = res;
        });
        const restore = installFetch([stream], cancelReply);
        try {
          const result = track(kind.start());
          await flush();
          const cancelling = track(w.cancelTransfer());
          await flush();
          // the result arrives before the backend answers the cancel request
          stream.push(sse({ type: 'result', success: true }));
          await flush();
          const finished = result;
          assertTrue(finished.done);
          assertTrue(finished.value.success);
          assertFalse(w.isTransferInProgress());
          answerCancel({ ok: true, json: async () => ({}) });
          await flush();
          const out = cancelling;
          assertTrue(out.done);
          assertEqual(out.error, undefined);
        } finally {
          restore();
        }
      });

      it('a finished transfer does not clear the controller of a newer one', async () => {
        resetMocks();
        const first = controlledStream();
        const second = controlledStream();
        const restore = installFetch([first, second]);
        try {
          const firstResult = track(kind.start());
          await flush();
          const secondResult = track(kind.start());
          await flush();
          first.push(sse({ type: 'result', success: true }));
          await flush();
          const out = firstResult;
          assertTrue(out.done);
          // the second transfer is still running and can be cancelled
          assertTrue(w.isTransferInProgress());
          const cancelling = w.cancelTransfer();
          await flush();
          second.fail(abortError());
          await cancelling;
          await flush();
          assertTrue(secondResult.value.cancelled);
          assertFalse(w.isTransferInProgress());
        } finally {
          restore();
        }
      });
    });
  });
};
