/*========================================
  FPBInject WebSerial - LVGL image preview

  /api/convert/lvgl-to-png in the browser. The server runs the `icu` tool
  (`icu convert - -f lvgl-v9 -F png`); here the same icu_lib conversion
  runs as WebAssembly (static/js/lib/icu, built from Tools/icu_wasm). The
  module (about 150 KB) is loaded the first time an image is previewed.
  ========================================*/

(function (root) {
  'use strict';

  const U = root.FPBWS ? root.FPBWS.util : require('./ws-util.js');

  /** Folder of the vendored icu module, next to this script's folder. */
  function icuBase() {
    const doc = root.document;
    const own = doc && doc.querySelector('script[src*="webserial/ws-icu.js"]');
    const src = own ? own.src : 'static/js/webserial/ws-icu.js';
    return src.replace(/webserial\/ws-icu\.js.*$/, 'lib/icu/');
  }

  let scriptLoad = null;

  /**
   * The glue script, added once: it declares `let wasm_bindgen`, a global
   * binding (not a window property) that a second copy would redeclare.
   * A tag that failed to load is removed so the next try adds a fresh one.
   */
  function loadGlue(base) {
    if (!scriptLoad) {
      scriptLoad = new Promise((resolve, reject) => {
        const script = root.document.createElement('script');
        script.src = base + 'fpb_icu_wasm.js';
        script.onload = () => {
          /* global wasm_bindgen */
          const wb =
            typeof wasm_bindgen !== 'undefined'
              ? wasm_bindgen
              : root.wasm_bindgen;
          if (wb) resolve(wb);
          else reject(new Error('icu module did not load'));
        };
        script.onerror = () => {
          script.remove();
          scriptLoad = null;
          reject(new Error('Cannot load the icu module'));
        };
        root.document.head.appendChild(script);
      });
    }
    return scriptLoad;
  }

  /** Load the module in a page; only the wasm init is repeated on a retry. */
  async function browserLoader() {
    const base = icuBase();
    const wb = await loadGlue(base);
    await wb({ module_or_path: base + 'fpb_icu_wasm_bg.wasm' });
    return wb;
  }

  class LvglConverter {
    /** @param {function(): Promise<{lvgl_to_png: function}>} loader */
    constructor(loader) {
      this.loader = loader || browserLoader;
      this._module = null;
    }

    _load() {
      if (!this._module) {
        this._module = this.loader().catch((e) => {
          this._module = null; // try again next time
          throw e;
        });
      }
      return this._module;
    }

    /** {success, data (PNG base64), size} like the server route. */
    async convert(b64) {
      if (!b64) return { success: false, error: 'No data provided' };
      let bin;
      try {
        bin = U.b64Decode(b64);
      } catch (e) {
        return { success: false, error: `Invalid base64 data: ${e.message}` };
      }
      let icu;
      try {
        icu = await this._load();
      } catch (e) {
        return {
          success: false,
          error: `icu module not available: ${e.message || e}`,
        };
      }
      try {
        const png = icu.lvgl_to_png(bin);
        return { success: true, data: U.b64Encode(png), size: png.length };
      } catch (e) {
        // A trap can leave the module unusable: load a fresh one next time
        if (e instanceof Error && /unreachable|RuntimeError/.test(String(e)))
          this._module = null;
        return {
          success: false,
          error: String((e && e.message) || e || 'Conversion failed'),
        };
      }
    }
  }

  const api = { LvglConverter, icuBase };
  root.FPBWS = root.FPBWS || {};
  root.FPBWS.icu = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
