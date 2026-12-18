/*========================================
  FPBInject WebSerial - Shared helpers

  Small helpers of the page side of the browser build (LVGL preview, log
  file). The fl protocol itself runs in Python (py-runtime.mjs).
  ========================================*/

(function (root) {
  'use strict';

  function toBytes(data) {
    if (data instanceof Uint8Array) return data;
    if (data instanceof ArrayBuffer) return new Uint8Array(data);
    if (typeof data === 'string') return new TextEncoder().encode(data);
    return Uint8Array.from(data);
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

  /** Message of a caught value (Error, DOMException, string, ...). */
  function errText(e) {
    if (e && typeof e === 'object' && e.message) return String(e.message);
    return String(
      e === undefined || e === null || e === '' ? 'Unknown error' : e,
    );
  }

  const api = { toBytes, b64Encode, b64Decode, errText };

  root.FPBWS = root.FPBWS || {};
  root.FPBWS.util = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
