/*========================================
  FPBInject WebSerial - Python worker entry

  Module worker started by ws-static.js. Loads Pyodide (static/pyodide/),
  the wheels and the WebServer sources (static/py/, listed in
  manifest.json) and runs them with py-runtime.mjs. Files of the static
  build only: static_build.py puts Pyodide and the wheels there.
  ========================================*/

import { loadPyodide } from '../../pyodide/pyodide.mjs';
import { startRuntime } from './py-runtime.mjs';
// ELF and DWARF reader for fpb_browser/elf.py (they set self.FPBWS)
import './ws-elf.js';
import './ws-dwarf.js';
import './ws-elf-api.js';

const PY = new URL('../../py/', import.meta.url);

async function fetchBytes(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  return new Uint8Array(await res.arrayBuffer());
}

const manifest = await (await fetch(new URL('manifest.json', PY))).json();
await startRuntime({
  loadPyodide,
  indexURL: new URL('../../pyodide/', import.meta.url).href,
  manifest,
  fetchAsset: (name) => fetchBytes(new URL(name, PY)),
  port: self,
  FPBWS: self.FPBWS,
  persist: true,
});
