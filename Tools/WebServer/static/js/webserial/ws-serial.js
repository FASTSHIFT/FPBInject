/*========================================
  FPBInject WebSerial - Serial link

  The page side of the serial port: open a port with the Web Serial API,
  keep reading it in the background and write bytes. Received bytes go to
  `onData(bytes)` unchanged; the Python side (pyserial stand-in in the
  worker) does everything else with them.
  ========================================*/

(function (root) {
  'use strict';

  // serial_open() uses write_timeout = timeout (2 s)
  const WRITE_TIMEOUT_MS = 2000;

  const PARITY = { none: 'none', even: 'even', odd: 'odd' };
  const FLOW = { none: 'none', rtscts: 'hardware' };

  /**
   * Map the workbench's connection settings to SerialOptions. Throws for a
   * setting the Web Serial API has no equivalent for.
   */
  function toSerialOptions(opts) {
    const baudRate = parseInt(opts.baudrate, 10) || 115200;
    const dataBits = parseInt(opts.data_bits || 8, 10);
    const stopBits = parseFloat(opts.stop_bits || 1);
    const parity = PARITY[opts.parity || 'none'];
    const flowControl = FLOW[opts.flow_control || 'none'];
    if (dataBits !== 7 && dataBits !== 8) {
      throw new Error(
        `Data bits ${dataBits} not supported by Web Serial (7 or 8)`,
      );
    }
    if (stopBits !== 1 && stopBits !== 2) {
      throw new Error(
        `Stop bits ${stopBits} not supported by Web Serial (1 or 2)`,
      );
    }
    if (!parity) {
      throw new Error(`Parity "${opts.parity}" not supported by Web Serial`);
    }
    if (!flowControl) {
      throw new Error(
        `Flow control "${opts.flow_control}" not supported by Web Serial`,
      );
    }
    // Chrome's default buffer is 255 bytes, too small for a file download
    return {
      baudRate,
      dataBits,
      stopBits,
      parity,
      flowControl,
      bufferSize: 65536,
    };
  }

  /** One open SerialPort. */
  class WebSerialLink {
    constructor(port) {
      this.port = port;
      this.onData = null; // (Uint8Array) -> void
      this.isOpen = false;
      this.onClose = null; // called once when the port goes away unexpectedly
      this._reader = null;
      this._writer = null;
      this._readLoop = null;
      this._closing = false;
      this.baudRate = 0;
      this.writeTimeoutMs = WRITE_TIMEOUT_MS;
    }

    async open(opts) {
      opts = opts || {};
      const serialOptions = toSerialOptions(opts);
      this.baudRate = serialOptions.baudRate;
      await this.port.open(serialOptions);
      this.isOpen = true;
      // pyserial sets DTR/RTS before opening; Web Serial can only set them
      // after open(), which already raised both. A board that resets on
      // DTR/RTS may see a pulse here (Docs/WebServer.md). With hardware
      // flow control the browser drives RTS itself.
      if (serialOptions.flowControl !== 'hardware') {
        try {
          await this.port.setSignals({
            dataTerminalReady: !!opts.dtr_on_connect,
            requestToSend: !!opts.rts_on_connect,
          });
        } catch (e) {
          // Some adapters do not support the control lines; not fatal
        }
      }
      this._writer = this.port.writable.getWriter();
      this._readLoop = this._runReadLoop();
    }

    async _runReadLoop() {
      while (this.isOpen && this.port.readable) {
        this._reader = this.port.readable.getReader();
        try {
          while (true) {
            const { value, done } = await this._reader.read();
            if (done) break;
            if (value && value.length && this.onData) this.onData(value);
          }
        } catch (e) {
          // A framing/parity/buffer error keeps the port usable: read on.
          // A lost device ends readable, which ends the outer loop.
          if (e && e.name === 'NetworkError') break;
        } finally {
          try {
            this._reader.releaseLock();
          } catch (e) {
            /* already released */
          }
          this._reader = null;
        }
      }
      if (!this._closing) {
        this.isOpen = false;
        if (this.onClose) this.onClose();
      }
    }

    /**
     * Write bytes. Like pyserial's write_timeout in serial_open(), a write
     * that does not complete in time (CTS held low, a stalled adapter)
     * fails, and the link is given up: a stuck write cannot be cancelled
     * any other way and would block every later operation.
     */
    async write(data) {
      if (!this.isOpen || !this._writer)
        throw new Error('Serial port not connected');
      const wireMs =
        this.baudRate > 0 ? ((data.length * 10) / this.baudRate) * 1000 : 0;
      const limit = this.writeTimeoutMs + 2 * wireMs;
      let timer = null;
      const timeout = new Promise((_, reject) => {
        timer = setTimeout(
          () => reject(new Error('Serial write timeout')),
          limit,
        );
      });
      try {
        await Promise.race([this._writer.write(data), timeout]);
      } catch (e) {
        if (e && e.message === 'Serial write timeout') this._giveUp();
        throw e;
      } finally {
        clearTimeout(timer);
      }
    }

    /** The port stopped working: report it as lost (onClose) once. */
    _giveUp() {
      if (!this.isOpen || this._closing) return;
      this.isOpen = false;
      try {
        if (this._writer) this._writer.abort().catch(() => {});
      } catch (e) {
        /* ignore */
      }
      if (this.onClose) this.onClose();
    }

    async close() {
      this._closing = true;
      this.isOpen = false;
      try {
        if (this._reader) await this._reader.cancel();
      } catch (e) {
        /* ignore */
      }
      try {
        if (this._readLoop) await this._readLoop;
      } catch (e) {
        /* ignore */
      }
      try {
        if (this._writer) {
          this._writer.releaseLock();
          this._writer = null;
        }
      } catch (e) {
        /* ignore */
      }
      try {
        await this.port.close();
      } catch (e) {
        /* ignore */
      }
    }
  }

  /* USB-serial chips and probes seen on MCU boards: vendor id -> name, with
     product ids where one vendor makes several kinds. The browser only
     tells the ids, not the device path or product string. */
  const USB_NAMES = {
    0x1a86: {
      _: 'WCH',
      0x7523: 'CH340',
      0x5523: 'CH341',
      0x55d4: 'CH9102',
      0x55d3: 'CH343',
    },
    0x10c4: { _: 'Silicon Labs', 0xea60: 'CP210x', 0xea70: 'CP2105' },
    0x0403: {
      _: 'FTDI',
      0x6001: 'FT232R',
      0x6010: 'FT2232',
      0x6014: 'FT232H',
      0x6015: 'FT-X',
    },
    0x067b: { _: 'Prolific PL2303' },
    0x0483: {
      _: 'STMicro',
      0x374b: 'ST-Link',
      0x374e: 'ST-Link',
      0x374f: 'ST-Link',
      0x3752: 'ST-Link',
      0x3753: 'ST-Link',
      0x5740: 'STM32 VCP',
    },
    0x0d28: { _: 'DAPLink' },
    0x1366: { _: 'J-Link' },
    0x1d50: { _: 'USB serial', 0x6018: 'Black Magic Probe' },
    0x303a: { _: 'Espressif' },
    0x2e8a: { _: 'Raspberry Pi' },
    0x2341: { _: 'Arduino' },
    0x239a: { _: 'Adafruit' },
    0x1915: { _: 'Nordic' },
    0x1fc9: { _: 'NXP' },
  };

  /** "1A86:7523" of a port, or "" when it is not a USB device. */
  function portIds(port) {
    let info = {};
    try {
      info = port.getInfo() || {};
    } catch (e) {
      /* ignore */
    }
    const h = (v) => v.toString(16).toUpperCase().padStart(4, '0');
    if (info.usbVendorId === undefined || info.usbProductId === undefined)
      return '';
    return `${h(info.usbVendorId)}:${h(info.usbProductId)}`;
  }

  /** Readable name of a SerialPort ("CH340 (1A86:7523)"). */
  function describePort(port) {
    let info = {};
    try {
      info = port.getInfo() || {};
    } catch (e) {
      /* ignore */
    }
    const ids = portIds(port);
    if (ids) {
      const vendor = USB_NAMES[info.usbVendorId];
      const name = vendor
        ? vendor[info.usbProductId] || vendor._
        : 'USB serial';
      return `${name} (${ids})`;
    }
    if (info.bluetoothServiceClassId !== undefined) return 'Bluetooth serial';
    return 'Serial port';
  }

  const api = {
    WebSerialLink,
    toSerialOptions,
    describePort,
    portIds,
  };
  root.FPBWS = root.FPBWS || {};
  root.FPBWS.serial = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
