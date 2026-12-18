/**
 * XSS regression tests: ELF symbol names, device file names and device
 * memory must never reach the page as markup or as inline handler code.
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
  createMockAceEditor,
} = require('./mocks');

module.exports = function (w) {
  const HOSTILE = `x'><img src=x onerror=alert(1)>`;
  // The HTML parser decodes "&#39;" before an inline handler is parsed
  const ENTITY = `a&#39;);window.__x=1;//`;

  const doc = browserGlobals.document;
  const flush = async () => {
    for (let i = 0; i < 100; i++) await Promise.resolve();
  };

  function freshEditor() {
    resetMocks();
    w.FPBState.editorTabs = [];
    w.FPBState.aceEditors = new Map();
    w.FPBState.toolTerminal = new MockTerminal();
    w.FPBState.activeEditorTab = null;
    doc.getElementById('editorToolbarMock').classList.add('editor-toolbar');
    return {
      header: doc.getElementById('editorTabsHeader'),
      content: doc.querySelector('.editor-tabs-content'),
    };
  }

  function cleanup() {
    w.FPBState.editorTabs = [];
    w.FPBState.aceEditors = new Map();
    w.FPBState.toolTerminal = null;
  }

  // Decode what the HTML parser does to an attribute value
  function decodeAttr(v) {
    return v
      .replace(/&lt;/g, '<')
      .replace(/&gt;/g, '>')
      .replace(/&quot;/g, '"')
      .replace(/&#39;/g, "'")
      .replace(/&amp;/g, '&');
  }

  // Evaluate the single-quoted JS string argument of an inline handler
  // (after the HTML decode) the way the browser would.
  function handlerArg(html, fn) {
    const m = html.match(
      new RegExp(fn + "\\((?:[^'(]*, )?'((?:[^'\\\\]|\\\\.)*)'"),
    );
    assertTrue(m !== null, `no ${fn}() handler in html`);
    const code = decodeAttr(m[1]);
    return new Function(`return '${code}'`)();
  }

  function assertNoMarkup(html) {
    assertFalse(html.includes('<img'), 'raw <img> in html: ' + html);
    assertFalse(html.includes("'>"), 'unescaped quote and > in html: ' + html);
  }

  function clickClose(tabDiv) {
    const close = tabDiv.children[tabDiv.children.length - 1];
    close._eventListeners.click[0]({ stopPropagation() {} });
  }

  describe('XSS: editor tabs', () => {
    it('disassembly tab shows a hostile name as text and closes', async () => {
      const { header, content } = freshEditor();
      setFetchResponse('/api/symbols/disasm', { disasm: '; code' });
      await w.openDisassembly(HOSTILE, '0x1000');
      const tabDiv = header.children[0];
      assertEqual(tabDiv.getAttribute('data-tab'), 'disasm_' + HOSTILE);
      assertEqual(tabDiv.children[1].textContent, HOSTILE + '.asm');
      assertNoMarkup(tabDiv.innerHTML);
      assertNoMarkup(content.children[0].innerHTML);
      assertContains(content.children[0].innerHTML, 'id="editor_disasm_x&#39;');
      assertEqual(w.FPBState.editorTabs.length, 1);
      // the tab can be switched to and closed by its (hostile) id
      tabDiv.onclick();
      assertEqual(w.FPBState.activeEditorTab, 'disasm_' + HOSTILE);
      clickClose(tabDiv);
      assertEqual(w.FPBState.editorTabs.length, 0);
      cleanup();
    });

    it('middle click closes the tab', async () => {
      const { header } = freshEditor();
      setFetchResponse('/api/symbols/disasm', { disasm: '; code' });
      await w.openDisassembly(HOSTILE, '0x1000');
      const tabDiv = header.children[0];
      let prevented = false;
      tabDiv.onmousedown({
        button: 0,
        preventDefault: () => (prevented = true),
      });
      assertEqual(w.FPBState.editorTabs.length, 1);
      tabDiv.onmousedown({
        button: 1,
        preventDefault: () => (prevented = true),
        stopPropagation() {},
      });
      assertTrue(prevented);
      assertEqual(w.FPBState.editorTabs.length, 0);
      cleanup();
    });

    it('manual patch tab shows a hostile name as text and closes', async () => {
      const { header, content } = freshEditor();
      await w.openManualPatchTab(HOSTILE, '0x1000');
      await flush();
      const tabDiv = header.children[0];
      assertEqual(tabDiv.getAttribute('data-tab'), 'patch_' + HOSTILE);
      assertEqual(tabDiv.children[1].textContent, `patch_${HOSTILE}.c`);
      assertNoMarkup(tabDiv.innerHTML);
      assertNoMarkup(content.children[0].innerHTML);
      clickClose(tabDiv);
      assertEqual(w.FPBState.editorTabs.length, 0);
      cleanup();
    });

    it('finds a tab header whose id has quotes and brackets', () => {
      resetMocks();
      const id = 'a"] b[x';
      const el = doc.createElement('div');
      el.setAttribute('data-tab', id);
      const orig = doc.querySelectorAll;
      doc.querySelectorAll = (sel) =>
        sel === '.editor-tabs-header .tab' ? [el] : orig.call(doc, sel);
      try {
        assertEqual(w.findEditorTabHeader(id), el);
        assertEqual(w.findEditorTabHeader('other'), null);
      } finally {
        doc.querySelectorAll = orig;
      }
    });

    it('bindTabActions runs only known actions', () => {
      resetMocks();
      const el = doc.createElement('div');
      const calls = [];
      w.bindTabActions(el, { go: () => calls.push('go') });
      const click = el._eventListeners.click[0];
      const target = (action) => ({
        closest: () => ({ dataset: { action } }),
      });
      click({ target: target('go') });
      click({ target: target('toString') });
      click({ target: target('missing') });
      click({ target: { closest: () => null } });
      click({ target: null });
      assertEqual(calls.join(','), 'go');
    });

    it('escapeHtml escapes quotes for attribute values', () => {
      assertEqual(w.escapeHtml(`a"b'c<d>&`), 'a&quot;b&#39;c&lt;d&gt;&amp;');
    });
  });

  describe('XSS: symbols', () => {
    it('symbol value tab: hostile name in tab, loading text and handlers', async () => {
      const { header, content } = freshEditor();
      setFetchResponse('/api/symbols/value', {
        success: true,
        name: HOSTILE,
        addr: '0x20000000',
        size: 4,
        section: '.data',
        is_pointer: false,
        hex_data: '01020304',
      });
      await w.openSymbolValueTab(HOSTILE, 'variable');
      const tabDiv = header.children[0];
      assertEqual(tabDiv.getAttribute('data-tab'), 'symval_' + HOSTILE);
      assertEqual(tabDiv.children[1].textContent, `${HOSTILE} [var]`);
      assertNoMarkup(tabDiv.innerHTML);
      const html = content.children[0].innerHTML;
      assertNoMarkup(html);
      // the handler argument evaluates back to the exact name
      assertEqual(handlerArg(html, 'readSymbolFromDevice'), HOSTILE);
      assertEqual(handlerArg(html, 'toggleAutoRead'), HOSTILE);
      clickClose(tabDiv);
      assertEqual(w.FPBState.editorTabs.length, 0);
      cleanup();
    });

    it('symbol value tab: a name with an HTML entity stays one string', () => {
      resetMocks();
      const html = w._renderSymbolValueContent(
        {
          success: true,
          name: ENTITY,
          addr: '0x1',
          size: 4,
          section: '.data',
          is_pointer: false,
          hex_data: '01020304',
        },
        false,
      );
      assertEqual(handlerArg(html, 'writeSymbolToDevice'), ENTITY);
      assertFalse(html.includes("('a&#39;"), 'entity left undecoded');
    });

    it('symbol value tab: error text is escaped', async () => {
      const { content } = freshEditor();
      setFetchResponse('/api/symbols/value', {
        success: false,
        error: '<img src=x onerror=alert(1)>',
      });
      await w.openSymbolValueTab('sym', 'variable');
      assertFalse(content.children[0].innerHTML.includes('<img'));
      cleanup();
    });

    it('symbol list escapes names, addresses and errors', async () => {
      resetMocks();
      doc.getElementById('symbolSearch').value = 'evil';
      setFetchResponse('/api/symbols/search', {
        symbols: [
          { name: HOSTILE, addr: '0x1', type: 'variable' },
          { name: ENTITY, addr: '"><b>', type: 'variable' },
        ],
      });
      await w.searchSymbols();
      const list = doc.getElementById('symbolList');
      assertNoMarkup(list.innerHTML);
      assertFalse(list.innerHTML.includes('<b>'));
      assertEqual(handlerArg(list.innerHTML, 'onSymbolClick'), HOSTILE);
      setFetchResponse('/api/symbols/search', { error: '<img src=x>' });
      await w.searchSymbols();
      assertFalse(list.innerHTML.includes('<img'));
    });

    it('symbol list escapes a network error message', async () => {
      resetMocks();
      doc.getElementById('symbolSearch').value = 'evil';
      const orig = global.fetch;
      global.fetch = async () => {
        throw new Error('<img src=x onerror=alert(1)>');
      };
      try {
        await w.searchSymbols();
      } finally {
        global.fetch = orig;
      }
      assertFalse(doc.getElementById('symbolList').innerHTML.includes('<img'));
    });

    it('memory view tab: address text is escaped', async () => {
      const { header, content } = freshEditor();
      setFetchResponse('/api/memory/read', {
        success: true,
        addr: '<img src=x>',
        size: 4,
        hex_data: '01020304',
      });
      await w.readMemoryAddress('0x20000000', 4);
      assertEqual(header.children.length, 1);
      assertEqual(
        header.children[0].children[1].textContent,
        '<img src=x> [4B]',
      );
      assertFalse(header.children[0].innerHTML.includes('<img'));
      assertFalse(content.children[0].innerHTML.includes('<img'));
      cleanup();
    });

    it('auto-inject preview tab: source file name is text', async () => {
      const { header, content } = freshEditor();
      setFetchResponse('/api/patch/source', {
        success: true,
        content: 'int x;',
      });
      await w.createPatchPreviewTab('f', `/src/${HOSTILE}.c`);
      assertEqual(header.children.length, 1);
      const tabDiv = header.children[0];
      assertEqual(tabDiv.children[1].textContent, `patch_${HOSTILE}.c`);
      assertNoMarkup(tabDiv.innerHTML);
      assertNoMarkup(content.children[0].innerHTML);
      clickClose(tabDiv);
      assertEqual(w.FPBState.editorTabs.length, 0);
      cleanup();
    });

    it('hex dump escapes the ASCII column (device memory)', () => {
      // "<img src=x>" as hex
      const hex = Buffer.from('<img src=x onerror=1>&"').toString('hex');
      const out = w._formatHexDump(hex);
      assertFalse(out.includes('<img'));
      assertContains(out, '&lt;img');
      assertContains(out, '&amp;');
    });

    it('tree values escape the hex hint', () => {
      assertEqual(w._escapeHtml(`"'`), '&quot;&#39;');
    });
  });

  describe('XSS: watch panel', () => {
    it('escapes expression, error, type and device text', () => {
      resetMocks();
      const ascii = Buffer.from('<img src=x onerror=1>').toString('hex');
      const html = w._buildWatchTreeNode(
        1,
        HOSTILE,
        HOSTILE,
        {
          success: true,
          type_name: 'char[21]',
          size: 21,
          addr: '0x1"><img>',
          hex_data: ascii,
          is_aggregate: false,
        },
        0,
      );
      assertNoMarkup(html);
      assertFalse(html.includes('<img'));
      assertEqual(handlerArg(html, 'watchRefreshOne').length, HOSTILE.length);
      const errHtml = w._buildWatchTreeNode(
        2,
        'x',
        'x',
        { success: false, error: '<img src=x>' },
        0,
      );
      assertFalse(errHtml.includes('<img'));
      assertFalse(
        w._renderWatchValue({ read_error: '<img src=x>' }).includes('<img'),
      );
    });

    it('struct table escapes member names, types and values', () => {
      resetMocks();
      const html = w._renderWatchStructTable(
        Buffer.from('<img src=x>\0').toString('hex'),
        [
          {
            name: '<img src=1>',
            type_name: 'char[12]',
            offset: 0,
            size: 12,
          },
          {
            name: 'p',
            type_name: '<b>*',
            offset: 0,
            size: 4,
          },
        ],
      );
      assertFalse(html.includes('<img'));
      assertFalse(html.includes('<b>'));
    });

    it('child nodes escape member data and deref handler arguments', () => {
      resetMocks();
      const data = {
        success: true,
        type_name: 'struct s',
        addr: '0x20000000',
        size: 8,
        is_aggregate: true,
        hex_data: '0100000020000000',
        struct_layout: [
          { name: '<img src=1>', type_name: "t'>*", offset: 4, size: 4 },
        ],
      };
      const html = w._buildWatchTreeNode(3, 'v', 'v', data, 0);
      assertFalse(html.includes('<img'));
      assertEqual(handlerArg(html, 'watchDerefField'), '3.0');
      assertTrue(html.includes('watchDerefField'));
    });
  });

  describe('XSS: file lists and tabs', () => {
    function textFileSetup() {
      const made = [];
      const orig = global.ace;
      global.ace = {
        edit() {
          const ed = createMockAceEditor();
          made.push(ed);
          return ed;
        },
      };
      const origWin = w.ace;
      w.ace = global.ace;
      return () => {
        global.ace = orig;
        w.ace = origWin;
      };
    }

    it('device file list shows hostile names and errors as text', async () => {
      resetMocks();
      doc.getElementById('devicePath').value = '/';
      const list = doc.getElementById('deviceFileList');
      setFetchResponse('/api/transfer/list', {
        success: true,
        entries: [{ name: HOSTILE, type: 'file', size: 1 }],
      });
      await w.refreshDeviceFiles();
      assertNoMarkup(list.children[0].innerHTML);
      assertContains(list.children[0].innerHTML, '&lt;img');
      setFetchResponse('/api/transfer/list', {
        success: false,
        error: '<img src=x onerror=alert(1)>',
      });
      await w.refreshDeviceFiles();
      assertFalse(list.innerHTML.includes('<img'));
    });

    it('text file tab: hostile name in tab, toolbar and actions', async () => {
      resetMocks();
      doc.getElementById('editorToolbarMock').classList.add('editor-toolbar');
      const restore = textFileSetup();
      w.FPBState.isConnected = true;
      w.FPBState.editorTabs = [];
      w.FPBState.aceEditors = new Map();
      w.FPBState.toolTerminal = new MockTerminal();
      const b64 = (s) => Buffer.from(s).toString('base64');
      setFetchResponse('/api/transfer/stat', {
        success: true,
        stat: { size: 3 },
      });
      setFetchResponse('/api/transfer/download', {
        _stream: [
          'data: ' +
            JSON.stringify({
              type: 'result',
              success: true,
              data: b64('abc'),
              size: 3,
            }) +
            '\n\n',
        ],
      });
      try {
        await w.openDeviceTextFile('/data/' + HOSTILE, HOSTILE);
        const header = doc.getElementById('editorTabsHeader');
        const content = doc.querySelector('.editor-tabs-content');
        const tabDiv = header.children[0];
        const tab = w.FPBState.editorTabs[0];
        assertTrue(!!tab, 'tab was not created');
        assertEqual(tabDiv.getAttribute('data-tab'), tab.id);
        assertEqual(tab.title, HOSTILE);
        assertEqual(tabDiv.children[2].textContent, HOSTILE);
        assertNoMarkup(tabDiv.innerHTML);
        const html = content.children[0].innerHTML;
        assertNoMarkup(html);
        assertFalse(html.includes('onclick='), 'inline handler in toolbar');

        // toolbar buttons are wired by one delegated listener
        const calls = [];
        const keep = {
          r: global.refreshTextFileTab,
          d: global.downloadTextFileLocal,
          s: global.saveDeviceTextFile,
        };
        global.refreshTextFileTab = (id) => calls.push(['refresh', id]);
        global.downloadTextFileLocal = (id) => calls.push(['download', id]);
        global.saveDeviceTextFile = (id) => calls.push(['save', id]);
        try {
          const click = content.children[0]._eventListeners.click[0];
          for (const action of ['refresh', 'download', 'save']) {
            click({ target: { closest: () => ({ dataset: { action } }) } });
          }
        } finally {
          global.refreshTextFileTab = keep.r;
          global.downloadTextFileLocal = keep.d;
          global.saveDeviceTextFile = keep.s;
        }
        assertEqual(
          JSON.stringify(calls),
          JSON.stringify([
            ['refresh', tab.id],
            ['download', tab.id],
            ['save', tab.id],
          ]),
        );
        clickClose(tabDiv);
        assertEqual(w.FPBState.editorTabs.length, 0);
      } finally {
        restore();
        cleanup();
      }
    });

    it('image preview tab: hostile name in tab, alt text and toolbar', async () => {
      resetMocks();
      w.FPBState.isConnected = true;
      w.FPBState.editorTabs = [];
      w.FPBState.aceEditors = new Map();
      w.FPBState.toolTerminal = new MockTerminal();
      setFetchResponse('/api/transfer/stat', {
        success: true,
        stat: { size: 3 },
      });
      setFetchResponse('/api/transfer/download', {
        _stream: [
          'data: ' +
            JSON.stringify({
              type: 'result',
              success: true,
              data: Buffer.from('abc').toString('base64'),
              size: 3,
            }) +
            '\n\n',
        ],
      });
      const name = `a"'><img src=x onerror=1>.png`;
      doc.getElementById('editorToolbarMock').classList.add('editor-toolbar');
      await w.previewDeviceImage('/data/' + name, name, false);
      const header = doc.getElementById('editorTabsHeader');
      const content = doc.querySelector('.editor-tabs-content');
      assertEqual(header.children.length, 1);
      {
        const tabDiv = header.children[0];
        assertEqual(tabDiv.children[1].textContent, name);
        const html = content.children[0].innerHTML;
        assertFalse(html.includes('<img src=x'), html);
        assertFalse(html.includes('onclick='));
        assertContains(html, 'alt="a&quot;&#39;&gt;&lt;img');
        let refreshed = null;
        const keep = global.refreshPreviewTab;
        global.refreshPreviewTab = (id) => (refreshed = id);
        try {
          content.children[0]._eventListeners.click[0]({
            target: { closest: () => ({ dataset: { action: 'refresh' } }) },
          });
        } finally {
          global.refreshPreviewTab = keep;
        }
        assertEqual(refreshed, w.FPBState.editorTabs[0].id);
      }
      cleanup();
    });

    it('server file browser shows hostile names as text', async () => {
      resetMocks();
      w.FPBState.fileBrowserFilter = '';
      w.FPBState.fileBrowserMode = 'dir';
      setFetchResponse('/api/browse', {
        current_path: '/',
        items: [{ name: HOSTILE, type: 'file' }],
      });
      await w.openFileBrowser('/');
      const list = doc.getElementById('fileList');
      assertTrue(list.children.length > 0);
      assertNoMarkup(list.children[0].innerHTML);
      assertContains(list.children[0].innerHTML, '&lt;img');
    });

    it('path list item escapes a hostile path in the value attribute', () => {
      resetMocks();
      const id = w.keyToElementId('watch_dirs') + 'List';
      const list = doc.getElementById(id);
      w.addPathListItemElement('watch_dirs', '"><img src=x onerror=1>');
      const html = list.children[0].innerHTML;
      assertFalse(html.includes('<img'));
      assertContains(html, 'value="&quot;&gt;&lt;img');
    });

    it('memory info escapes its values', () => {
      resetMocks();
      w.updateMemoryInfo({ used: '<img src=x>' });
      assertFalse(doc.getElementById('memoryInfo').innerHTML.includes('<img'));
    });
  });
};
