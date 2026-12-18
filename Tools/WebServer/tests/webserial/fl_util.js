/*========================================
  Byte and CRC helpers of the mock fl firmware (tests only)

  Copied from the removed JS port of the fl protocol; they match the
  Python helpers, so the mock checks the same CRCs as the firmware:

    crc16 / crc16Update  <- utils/crc.py (binascii.crc_hqx)
    packLE               <- struct.pack('<I' / '<i')
    b64Encode/b64Decode  <- base64.b64encode / b64decode
  ========================================*/

(function (root) {
  'use strict';

  /* CRC-16-CCITT (poly 0x1021, MSB first), the algorithm of crc_hqx */
  const CRC16_TABLE = (() => {
    const table = new Uint16Array(256);
    for (let i = 0; i < 256; i++) {
      let crc = i << 8;
      for (let b = 0; b < 8; b++) {
        crc =
          crc & 0x8000 ? ((crc << 1) ^ 0x1021) & 0xffff : (crc << 1) & 0xffff;
      }
      table[i] = crc;
    }
    return table;
  })();

  const encoder = new TextEncoder();

  /** Bytes of a string (UTF-8) or a byte array as it is. */
  function toBytes(data) {
    if (typeof data === 'string') return encoder.encode(data);
    if (data instanceof Uint8Array) return data;
    if (data instanceof ArrayBuffer) return new Uint8Array(data);
    if (Array.isArray(data)) return Uint8Array.from(data);
    throw new TypeError('toBytes: unsupported data');
  }

  /** crc_hqx(data, crc): continue a CRC over more bytes. */
  function crc16Update(crc, data) {
    const bytes = toBytes(data);
    let c = crc & 0xffff;
    for (let i = 0; i < bytes.length; i++) {
      c = ((c << 8) & 0xffff) ^ CRC16_TABLE[((c >> 8) ^ bytes[i]) & 0xff];
    }
    return c;
  }

  /** CRC-16 with the initial value 0xFFFF. */
  function crc16(data) {
    return crc16Update(0xffff, data);
  }

  /**
   * Little-endian 32-bit words, like struct.pack('<I...') ('<i' for
   * negative values: the two's complement bytes are the same).
   */
  function packLE(...values) {
    const out = new Uint8Array(values.length * 4);
    const view = new DataView(out.buffer);
    values.forEach((v, i) => view.setUint32(i * 4, Number(v) >>> 0, true));
    return out;
  }

  /** Join byte arrays. */
  function concatBytes(...parts) {
    const total = parts.reduce((n, p) => n + p.length, 0);
    const out = new Uint8Array(total);
    let pos = 0;
    for (const p of parts) {
      out.set(p, pos);
      pos += p.length;
    }
    return out;
  }

  /** Base64 of bytes (chunked so large buffers do not overflow the stack). */
  function b64Encode(bytes) {
    const data = toBytes(bytes);
    let binary = '';
    const STEP = 0x8000;
    for (let i = 0; i < data.length; i += STEP) {
      binary += String.fromCharCode.apply(null, data.subarray(i, i + STEP));
    }
    return btoa(binary);
  }

  /** Bytes of a base64 string; throws on invalid input like b64decode. */
  function b64Decode(text) {
    const clean = String(text).replace(/\s+/g, '');
    if (!/^[A-Za-z0-9+/]*={0,2}$/.test(clean) || clean.length % 4 === 1) {
      throw new Error('Invalid base64 data');
    }
    const binary = atob(clean);
    const out = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) out[i] = binary.charCodeAt(i);
    return out;
  }

  function bytesToHex(bytes) {
    let s = '';
    for (const b of bytes) s += b.toString(16).padStart(2, '0');
    return s;
  }

  /** Bytes of a hex string; null if it is not hex (bytes.fromhex). */
  function hexToBytes(hex) {
    const clean = String(hex).replace(/\s+/g, '');
    if (clean.length % 2 !== 0 || /[^0-9a-fA-F]/.test(clean)) return null;
    const out = new Uint8Array(clean.length / 2);
    for (let i = 0; i < out.length; i++) {
      out[i] = parseInt(clean.substr(i * 2, 2), 16);
    }
    return out;
  }

  /** "0x%0*X" formatting used by the fl command lines. */
  function hex(value, width = 0) {
    return (
      '0x' +
      (Number(value) >>> 0).toString(16).toUpperCase().padStart(width, '0')
    );
  }

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  /** Monotonic milliseconds. */
  function now() {
    return typeof performance !== 'undefined' ? performance.now() : Date.now();
  }

  /** Random lowercase hex string of `nbytes` bytes (secrets.token_hex). */
  function randomHex(nbytes) {
    const buf = new Uint8Array(nbytes);
    crypto.getRandomValues(buf);
    return bytesToHex(buf);
  }

  /** Message of a caught value (Error, DOMException, string, ...). */
  function errText(e) {
    if (e && typeof e === 'object' && e.message) return String(e.message);
    return String(
      e === undefined || e === null || e === '' ? 'Unknown error' : e,
    );
  }

  /** Escape a string for use inside a RegExp. */
  function reEscape(text) {
    return String(text).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }

  const api = {
    crc16,
    crc16Update,
    packLE,
    concatBytes,
    toBytes,
    b64Encode,
    b64Decode,
    bytesToHex,
    hexToBytes,
    hex,
    sleep,
    now,
    randomHex,
    reEscape,
    errText,
  };

  root.FPBWS = root.FPBWS || {};
  root.FPBWS.flUtil = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
