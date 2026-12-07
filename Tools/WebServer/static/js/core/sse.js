/*========================================
  FPBInject Workbench - SSE Stream Utilities
  ========================================*/

/**
 * Split streamed text into lines, looking for newlines only in the text that
 * just arrived.
 *
 * `buffer += text; buffer.split('\n')` rescans everything already buffered on
 * every read. A file download ends in one result line holding the whole file
 * as base64 (about 107 MB for an 80 MB file, read in 64 KB pieces), so that
 * pattern is quadratic and froze the page for tens of seconds. Here the
 * unfinished line is kept as a list of pieces and joined once, when its
 * newline arrives.
 *
 * @returns {{push: function(string): string[]}} `push(text)` returns the lines
 *   completed by `text`, without their newline. A trailing unfinished line is
 *   held back until a later `push` completes it.
 */
function createLineSplitter() {
  let pending = [];
  return {
    push(text) {
      const lines = [];
      let start = 0;
      let nl;
      while ((nl = text.indexOf('\n', start)) !== -1) {
        pending.push(text.slice(start, nl));
        lines.push(pending.length === 1 ? pending[0] : pending.join(''));
        pending = [];
        start = nl + 1;
      }
      if (start < text.length) pending.push(text.slice(start));
      return lines;
    },
  };
}

/**
 * Consume an SSE (Server-Sent Events) stream from a fetch response.
 *
 * Uses fetch + ReadableStream (not EventSource) so that POST requests
 * and AbortController cancellation are supported.
 *
 * @param {string} url        - API endpoint
 * @param {Object} options    - fetch options (method, headers, body, ...)
 * @param {Object} handlers   - Event handlers keyed by SSE event type:
 *   {
 *     onProgress(data),   // {type:"progress", ...}
 *     onStatus(data),     // {type:"status", ...}
 *     onResult(data),     // {type:"result", ...}
 *     onLog(data),        // {type:"log", ...}
 *     onOther(data),      // any other type
 *   }
 * @param {AbortController} [abortCtrl] - Optional controller to cancel the stream
 * @returns {Promise<Object|null>} The final "result" event data, or null
 */
async function consumeSSEStream(url, options, handlers, abortCtrl) {
  const response = await fetch(url, {
    ...options,
    signal: abortCtrl?.signal,
  });

  if (!response.ok) {
    const text = await response.text();
    throw new Error(`HTTP ${response.status}: ${text}`);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const splitter = createLineSplitter();
  let finalResult = null;

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    const lines = splitter.push(decoder.decode(value, { stream: true }));

    for (const line of lines) {
      if (!line.startsWith('data: ')) continue;
      try {
        const data = JSON.parse(line.slice(6));
        switch (data.type) {
          case 'progress':
            handlers.onProgress?.(data);
            break;
          case 'status':
            handlers.onStatus?.(data);
            break;
          case 'result':
            finalResult = data;
            handlers.onResult?.(data);
            break;
          case 'log':
            handlers.onLog?.(data);
            break;
          case 'heartbeat':
            break;
          default:
            handlers.onOther?.(data);
        }
      } catch (e) {
        console.warn('Failed to parse SSE data:', line, e);
      }
    }
  }

  return finalResult;
}

// Export for global access
window.createLineSplitter = createLineSplitter;
window.consumeSSEStream = consumeSSEStream;
