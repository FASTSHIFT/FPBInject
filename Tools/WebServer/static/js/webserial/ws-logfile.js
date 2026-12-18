/*========================================
  FPBInject WebSerial - Serial log recording

  Browser counterpart of services/log_recorder.py and the line buffer in
  DeviceWorker._add_raw_serial_log: the device's output (what the SERIAL
  PORT terminal shows, not the fl protocol traffic) is written line by line,
  without ANSI escapes, optionally with a "[YYYY-MM-DD HH:MM:SS.mmm]" stamp.

  Chrome/Edge write into a file the user picks (File System Access API,
  append supported); the file is brought up to date every 5 s, every
  256 KB and when the page is hidden. Elsewhere the newest 32 MB of the log
  are kept in memory and downloaded when recording stops.
  ========================================*/

(function (root) {
  'use strict';

  const U =
    root.FPBWS && root.FPBWS.util ? root.FPBWS.util : require('./ws-util.js');
  const COMMIT_MS = 5000; // the file holds the log at most this late
  const COMMIT_BYTES = 256 * 1024;
  const MEMORY_LIMIT = 32 * 1024 * 1024; // download fallback
  const ANSI_RE = /\x1b\[[0-9;]*[a-zA-Z]/g;

  function stamp(d = new Date()) {
    const p = (n, w = 2) => String(n).padStart(w, '0');
    return (
      `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ` +
      `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}.${p(d.getMilliseconds(), 3)}`
    );
  }

  /** File name part of a path the user typed ("~/logs/a.log" -> "a.log"). */
  function baseName(path) {
    const name = String(path || '')
      .split(/[\\/]/)
      .pop();
    return name || 'fpb_console.log';
  }

  class LogRecorder {
    /**
     * @param {object} env - hooks, replaceable in tests:
     *   pickFile(suggestedName) -> FileSystemFileHandle | null (null = no API)
     *   download(name, text)
     */
    constructor(env = {}) {
      this.env = env;
      this.enabled = false;
      this.path = '';
      this._timestamp = true;
      this._line = '';
      this._writer = null;
      this._handle = null;
      this._chunks = null;
      this._memBytes = 0;
      this._droppedOld = false;
      this._pending = 0; // characters written since the last commit
      this._writeFailed = false;
      this._timer = null;
      this._queue = Promise.resolve();
    }

    async start(path, append = true, timestamp = true) {
      if (this.enabled) return [false, 'Already recording'];
      const name = baseName(path);
      let handle = null;
      try {
        handle = this.env.pickFile ? await this.env.pickFile(name) : null;
      } catch (e) {
        if (e && e.name === 'AbortError') return [false, 'No file chosen'];
        return [false, `Failed to start recording: ${U.errText(e)}`];
      }
      if (handle) {
        try {
          const writer = await handle.createWritable({
            keepExistingData: !!append,
          });
          if (append) {
            const file = await handle.getFile();
            await writer.seek(file.size);
          }
          this._writer = writer;
          this._handle = handle;
        } catch (e) {
          return [false, `Failed to start recording: ${U.errText(e)}`];
        }
        this.path = handle.name || name;
        this._timer = setInterval(() => this.commit(), COMMIT_MS);
      } else {
        this._chunks = [];
        this._memBytes = 0;
        this._droppedOld = false;
        this.path = name;
      }
      this.enabled = true;
      this._timestamp = !!timestamp;
      this._line = '';
      this._pending = 0;
      this._writeFailed = false;
      return [true, ''];
    }

    async stop() {
      if (!this.enabled) return [false, 'Not recording'];
      this.enabled = false;
      if (this._timer !== null) clearInterval(this._timer);
      this._timer = null;
      try {
        await this._queue;
        if (this._writer) {
          await this._writer.close();
        } else if (this._chunks && this.env.download) {
          const head = this._droppedOld
            ? '[log too long for memory: older lines were dropped]\n'
            : '';
          this.env.download(this.path, head + this._chunks.join(''));
        }
      } catch (e) {
        return [false, `Failed to stop recording: ${U.errText(e)}`];
      } finally {
        this._writer = null;
        this._handle = null;
        this._chunks = null;
        this.path = '';
      }
      return [true, ''];
    }

    /** Device output; complete lines with content are written. */
    feed(data) {
      if (!this.enabled || !data) return;
      this._line += data;
      let nl;
      let out = '';
      while ((nl = this._line.indexOf('\n')) !== -1) {
        const line = this._line
          .slice(0, nl)
          .replace(ANSI_RE, '')
          .replace(/\r$/, '');
        this._line = this._line.slice(nl + 1);
        if (line && line.trim())
          out += this._timestamp ? `[${stamp()}] ${line}\n` : `${line}\n`;
      }
      if (!out) return;
      if (this._chunks) {
        this._chunks.push(out);
        this._memBytes += out.length;
        // Memory fallback: keep the newest MEMORY_LIMIT characters
        while (this._memBytes > MEMORY_LIMIT && this._chunks.length > 1) {
          this._memBytes -= this._chunks.shift().length;
          this._droppedOld = true;
        }
      } else if (this._writer) {
        this._pending += out.length;
        this._enqueue((w) => w.write(out));
        if (this._pending >= COMMIT_BYTES) this.commit();
      }
    }

    /** Run `fn(writer)` after the earlier writes; a failure is logged once. */
    _enqueue(fn) {
      this._queue = this._queue
        .then(() => (this._writer ? fn(this._writer) : null))
        .catch((e) => {
          if (!this._writeFailed && this.env.onError)
            this.env.onError(`Log file write failed: ${U.errText(e)}`);
          this._writeFailed = true;
        });
      return this._queue;
    }

    /**
     * Put what was written so far into the file. A File System Access
     * writable keeps its data in a temporary file until it is closed, so a
     * closed tab would lose an unclosed recording: close and reopen it
     * (appending) every few seconds and when the page is hidden.
     */
    commit() {
      if (!this._writer || !this._handle || !this._pending) return this._queue;
      this._pending = 0;
      return this._enqueue(async (w) => {
        await w.close();
        const next = await this._handle.createWritable({
          keepExistingData: true,
        });
        await next.seek((await this._handle.getFile()).size);
        this._writer = next;
      });
    }
  }

  /** Default hooks for a browser page. */
  function browserEnv(win) {
    return {
      pickFile: win.showSaveFilePicker
        ? (suggestedName) =>
            win.showSaveFilePicker({
              suggestedName,
              types: [
                {
                  description: 'Log file',
                  accept: { 'text/plain': ['.log', '.txt'] },
                },
              ],
            })
        : null,
      download(name, text) {
        const url = URL.createObjectURL(
          new Blob([text], { type: 'text/plain' }),
        );
        const a = win.document.createElement('a');
        a.href = url;
        a.download = name;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      },
    };
  }

  const api = { LogRecorder, browserEnv, baseName, stamp };
  root.FPBWS = root.FPBWS || {};
  root.FPBWS.logfile = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
