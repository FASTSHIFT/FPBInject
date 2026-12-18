/*========================================
  FPBInject Workbench - Editor/Tab Management Module
  ========================================*/

/* ===========================
   ACE EDITOR MANAGEMENT
   =========================== */
function initAceEditor(tabId, content, mode, readOnly = false) {
  const editorElement = document.getElementById(`editor_${tabId}`);
  if (!editorElement) {
    return null;
  }

  // Height is driven by CSS (.ace-editor-container fills .editor-main). We
  // intentionally do NOT set a fixed pixel height here: doing so froze the
  // editor at its initial size so it no longer tracked the editor-pane sash.
  // A resize() after mount (below) and on layout changes keeps Ace in sync.

  if (typeof ace === 'undefined') {
    return null;
  }

  const editor = ace.edit(editorElement);
  const currentTheme = document.documentElement.getAttribute('data-theme');
  const isDarkTheme = currentTheme !== 'light';
  editor.setTheme(
    isDarkTheme ? 'ace/theme/tomorrow_night' : 'ace/theme/tomorrow',
  );

  editor.session.setMode(`ace/mode/${mode}`);

  editor.setOptions({
    fontSize: '13px',
    fontFamily: '"Consolas", "Courier New", monospace',
    showLineNumbers: true,
    showGutter: true,
    highlightActiveLine: true,
    readOnly: readOnly,
    wrap: false,
    tabSize: 4,
    useSoftTabs: true,
    showPrintMargin: false,
  });

  editor.setValue(content, -1);

  const { aceEditors } = window.FPBState;
  aceEditors.set(tabId, editor);

  setTimeout(() => editor.resize(), 0);

  return editor;
}

function getAceEditorContent(tabId) {
  const { aceEditors } = window.FPBState;
  const editor = aceEditors.get(tabId);
  if (editor) {
    return editor.getValue();
  }
  const textarea = document.getElementById(`editor_${tabId}`);
  return textarea ? textarea.value : '';
}

/**
 * Re-layout every open Ace editor. Call after any change to the editor pane
 * size (sash drag, window resize) so the editor tracks its container instead
 * of keeping a stale size.
 */
function resizeAllAceEditors() {
  const state = window.FPBState;
  if (!state || !state.aceEditors) return;
  for (const editor of state.aceEditors.values()) {
    try {
      editor.resize();
    } catch (e) {
      // A disposed/again editor should never abort resizing the rest.
    }
  }
}

/* ===========================
   TAB MANAGEMENT
   =========================== */

/**
 * Build a tab header element. Tab ids and titles carry ELF symbol names and
 * device file names, so they are never parsed as HTML or put into an inline
 * handler: the title is set with textContent and the handlers are attached
 * with addEventListener.
 *
 * @param {string} tabId - Tab id (matches data-tab and tabContent_<id>)
 * @param {object} opts
 * @param {string} opts.icon - codicon class of the icon
 * @param {string} opts.color - icon colour
 * @param {string} opts.title - tab title (plain text)
 * @param {string} [opts.labelClass] - class for the title span
 * @param {boolean} [opts.dirtyIndicator] - add the (hidden) dirty marker
 * @param {string} [opts.badge] - small badge text after the title
 * @param {boolean} [opts.middleClose=true] - close on middle click
 * @returns {HTMLElement}
 */
function createEditorTabHeader(tabId, opts) {
  const tabDiv = document.createElement('div');
  tabDiv.className = 'tab';
  tabDiv.setAttribute('data-tab', tabId);

  const icon = document.createElement('i');
  icon.className = `codicon ${opts.icon} tab-icon`;
  icon.style.color = opts.color;
  tabDiv.appendChild(icon);

  if (opts.dirtyIndicator) {
    const dot = document.createElement('span');
    dot.className = 'tab-dirty-indicator';
    dot.style.display = 'none';
    dot.textContent = '\u25CF';
    tabDiv.appendChild(dot);
  }

  const label = document.createElement('span');
  if (opts.labelClass) label.className = opts.labelClass;
  label.textContent = opts.title;
  tabDiv.appendChild(label);

  if (opts.badge) {
    const badge = document.createElement('span');
    badge.className = 'tab-badge';
    badge.style.cssText =
      'background: #4caf50; color: white; font-size: 9px; padding: 1px 4px; border-radius: 3px; margin-left: 4px;';
    badge.textContent = opts.badge;
    tabDiv.appendChild(badge);
  }

  const close = document.createElement('div');
  close.className = 'tab-close';
  const closeIcon = document.createElement('i');
  closeIcon.className = 'codicon codicon-close';
  close.appendChild(closeIcon);
  close.addEventListener('click', (e) => closeTab(tabId, e));
  tabDiv.appendChild(close);

  tabDiv.onclick = () => switchEditorTab(tabId);
  if (opts.middleClose !== false) {
    tabDiv.onmousedown = (e) => {
      if (e.button === 1) {
        e.preventDefault();
        closeTab(tabId, e);
      }
    };
  }
  return tabDiv;
}

/**
 * Find the header element of a tab by id. Walks the headers instead of
 * building a selector, because the id may hold quotes or brackets.
 */
function findEditorTabHeader(tabId) {
  const tabs = document.querySelectorAll('.editor-tabs-header .tab');
  for (const tab of tabs) {
    if (tab.getAttribute('data-tab') === tabId) return tab;
  }
  return null;
}

/**
 * Handle clicks on [data-action] buttons inside a tab's content with one
 * delegated listener, so buttons need no inline handler that embeds a name.
 *
 * @param {HTMLElement} contentDiv - The tab content element
 * @param {Object<string, Function>} actions - action name -> handler
 */
function bindTabActions(contentDiv, actions) {
  contentDiv.addEventListener('click', (e) => {
    const target =
      e.target && e.target.closest && e.target.closest('[data-action]');
    const action = target && target.dataset && target.dataset.action;
    if (action && Object.prototype.hasOwnProperty.call(actions, action)) {
      actions[action]();
    }
  });
}
function switchEditorTab(tabId) {
  const state = window.FPBState;
  state.activeEditorTab = tabId;

  document.querySelectorAll('.editor-tabs-header .tab').forEach((tab) => {
    tab.classList.toggle('active', tab.getAttribute('data-tab') === tabId);
  });

  document.querySelectorAll('.tab-content').forEach((content) => {
    if (content.id === 'tabContent_empty') {
      content.classList.toggle('active', state.editorTabs.length === 0);
    } else {
      content.classList.toggle('active', content.id === `tabContent_${tabId}`);
    }
  });

  const { aceEditors } = state;
  const editor = aceEditors.get(tabId);
  if (editor) {
    setTimeout(() => editor.resize(), 0);
  }

  const editorToolbar = document.querySelector('.editor-toolbar');
  if (editorToolbar) {
    const tabInfo = state.editorTabs.find((t) => t.id === tabId);
    const isManualPatchTab = tabInfo && tabInfo.type === 'c';
    editorToolbar.style.display = isManualPatchTab ? 'flex' : 'none';

    if (isManualPatchTab && tabInfo.funcName) {
      state.currentPatchTab = { id: tabId, funcName: tabInfo.funcName };
    }
  }
}

function closeTab(tabId, event) {
  if (event) event.stopPropagation();

  const state = window.FPBState;
  const tabInfo = state.editorTabs.find((t) => t.id === tabId);
  if (!tabInfo || !tabInfo.closable) return;

  // Confirm before closing dirty text file tabs
  if (tabInfo.type === 'textfile' && tabInfo.dirty) {
    const discard = confirm(
      t(
        'transfer.unsaved_changes',
        'File {{name}} has unsaved changes. Discard?',
        {
          name: tabInfo.title,
        },
      ),
    );
    if (!discard) return;
  }

  const { aceEditors } = state;
  if (aceEditors.has(tabId)) {
    const editor = aceEditors.get(tabId);
    editor.destroy();
    aceEditors.delete(tabId);
  }

  state.editorTabs = state.editorTabs.filter((t) => t.id !== tabId);

  findEditorTabHeader(tabId)?.remove();
  document.getElementById(`tabContent_${tabId}`)?.remove();

  if (state.currentPatchTab && state.currentPatchTab.id === tabId) {
    state.currentPatchTab = null;
  }

  if (state.activeEditorTab === tabId) {
    if (state.editorTabs.length > 0) {
      switchEditorTab(state.editorTabs[0].id);
    } else {
      state.activeEditorTab = null;
      document.getElementById('tabContent_empty')?.classList.add('active');
      document.querySelector('.editor-toolbar').style.display = 'none';
    }
  }
}

/* ===========================
   DISASSEMBLY & PATCH TABS
   =========================== */
async function openDisassembly(funcName, addr) {
  const state = window.FPBState;
  const tabId = `disasm_${funcName}`;

  if (state.editorTabs.find((t) => t.id === tabId)) {
    switchEditorTab(tabId);
    return;
  }

  log.debug(`Loading disassembly for ${funcName}...`);

  try {
    const res = await fetch(
      `/api/symbols/disasm?func=${encodeURIComponent(funcName)}`,
    );
    if (!res.ok) {
      log.error(`Failed to load disassembly: HTTP ${res.status}`);
      return;
    }
    const data = await res.json();

    state.editorTabs.push({
      id: tabId,
      title: `${funcName}.asm`,
      type: 'asm',
      closable: true,
    });

    const tabsHeader = document.getElementById('editorTabsHeader');
    const tabDiv = createEditorTabHeader(tabId, {
      icon: 'codicon-file-binary',
      color: '#75beff',
      title: `${funcName}.asm`,
    });
    tabsHeader.appendChild(tabDiv);

    const tabsContent = document.querySelector('.editor-tabs-content');
    const contentDiv = document.createElement('div');
    contentDiv.className = 'tab-content';
    contentDiv.id = `tabContent_${tabId}`;

    const disasmCode =
      data.disasm ||
      `; Disassembly for ${funcName} @ ${addr}\n; (Disassembly data not available)`;

    contentDiv.innerHTML = `
      <div class="editor-main">
        <div id="editor_${escapeHtml(tabId)}" class="ace-editor-container"></div>
      </div>
    `;
    tabsContent.appendChild(contentDiv);

    switchEditorTab(tabId);
    initAceEditor(tabId, disasmCode, 'assembly_x86', true);
    log.success(`Disassembly loaded for ${funcName}`);
  } catch (e) {
    log.error(`Failed to load disassembly: ${e}`);
  }
}

async function openManualPatchTab(funcName, origAddr = null) {
  const state = window.FPBState;
  const tabId = `patch_${funcName}`;
  const tabTitle = `patch_${funcName}.c`;

  if (state.editorTabs.find((t) => t.id === tabId)) {
    switchEditorTab(tabId);
    return;
  }

  const enableDecompile = document.getElementById('enableDecompile')?.checked;

  log.debug(`Creating manual patch tab for ${funcName}...`);

  state.editorTabs.push({
    id: tabId,
    title: tabTitle,
    type: 'c',
    closable: true,
    funcName: funcName,
    content: '',
  });

  const tabsHeader = document.getElementById('editorTabsHeader');
  const tabDiv = createEditorTabHeader(tabId, {
    icon: 'codicon-file-code',
    color: '#e37933',
    title: tabTitle,
  });
  tabsHeader.appendChild(tabDiv);

  const tabsContent = document.querySelector('.editor-tabs-content');
  const contentDiv = document.createElement('div');
  contentDiv.className = 'tab-content';
  contentDiv.id = `tabContent_${tabId}`;

  // Show an in-tab loading spinner while the patch template is prepared,
  // matching the symbol value tab. The Ace editor is created only once the
  // template is ready (see finishPatchTab below).
  contentDiv.innerHTML = `<div class="sym-loading-container">
    <div class="sym-loading-spinner"></div>
    <div class="sym-loading-text">${t('symbols.loading_symbol', 'Loading {{name}}...', { name: escapeHtml(funcName) })}</div>
  </div>`;
  tabsContent.appendChild(contentDiv);

  switchEditorTab(tabId);
  state.currentPatchTab = { id: tabId, funcName: funcName };

  // Swap the spinner for the real editor and load the template. Guard against
  // the tab being closed while the template was still loading.
  const finishPatchTab = (code) => {
    if (!state.editorTabs.find((t) => t.id === tabId)) return;
    const el = document.getElementById(`tabContent_${tabId}`);
    if (!el) return;
    el.innerHTML = `
      <div class="editor-main">
        <div id="editor_${escapeHtml(tabId)}" class="ace-editor-container"></div>
      </div>
    `;
    initAceEditor(tabId, code, 'c_cpp');
  };

  let template = '';
  let decompiled = null;
  let ghidraNotConfigured = false;

  const progressEl = document.getElementById('injectProgress');
  const progressText = document.getElementById('injectProgressText');
  const progressFill = document.getElementById('injectProgressFill');

  /* Helper to show/hide progress */
  const showProgress = (text, percent = 0) => {
    progressEl.style.display = 'flex';
    progressText.textContent = text;
    progressFill.style.width = `${percent}%`;
    progressFill.style.background = '';
  };

  const hideProgress = (delay = 0) => {
    setTimeout(() => {
      progressEl.style.display = 'none';
      progressFill.style.width = '0%';
    }, delay);
  };

  let decompilePromise = Promise.resolve(null);
  if (enableDecompile) {
    log.debug(`Requesting decompilation for ${funcName}...`);

    /* Use streaming API for progress feedback */
    decompilePromise = (async () => {
      try {
        showProgress(
          t('statusbar.decompiling_start', 'Starting decompilation...'),
          10,
        );

        const response = await fetch(
          `/api/symbols/decompile/stream?func=${encodeURIComponent(funcName)}`,
        );

        if (!response.ok) {
          hideProgress();
          return { decompiled: null, notInstalled: false };
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        const splitter = createLineSplitter();
        let result = { decompiled: null, notInstalled: false };

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;

          const lines = splitter.push(decoder.decode(value, { stream: true }));

          for (const line of lines) {
            if (line.startsWith('data: ')) {
              try {
                const data = JSON.parse(line.slice(6));

                if (data.type === 'status') {
                  if (data.stage === 'analyzing') {
                    showProgress(
                      t(
                        'statusbar.analyzing_elf',
                        'Analyzing ELF (first time)...',
                      ),
                      30,
                    );
                  } else if (data.stage === 'decompiling') {
                    showProgress(
                      t(
                        'statusbar.decompiling_func',
                        'Decompiling function...',
                      ),
                      60,
                    );
                  }
                } else if (data.type === 'result') {
                  if (data.success && data.decompiled) {
                    result = {
                      decompiled: data.decompiled,
                      notInstalled: false,
                    };
                  } else if (data.error === 'GHIDRA_NOT_CONFIGURED') {
                    result = { decompiled: null, notInstalled: true };
                  }
                }
              } catch (e) {
                console.warn('Failed to parse SSE data:', e);
              }
            }
          }
        }

        hideProgress();
        return result;
      } catch (e) {
        hideProgress();
        return { decompiled: null, notInstalled: false };
      }
    })();
  }

  try {
    const res = await fetch(
      `/api/symbols/signature?func=${encodeURIComponent(funcName)}`,
    );
    const data = await res.json();

    let signature = null;
    let sourceFile = null;

    if (data.success && data.signature) {
      signature = data.signature;
      sourceFile = data.source_file;
    }

    const decompileResult = await decompilePromise;
    decompiled = decompileResult?.decompiled || null;
    ghidraNotConfigured = decompileResult?.notInstalled || false;

    template = generatePatchTemplate(
      funcName,
      state.selectedSlot,
      signature,
      sourceFile,
      decompiled,
      ghidraNotConfigured,
      origAddr,
    );

    if (decompiled) {
      log.info('Decompiled code included as reference');
    } else if (ghidraNotConfigured) {
      log.info('Ghidra not configured - set Ghidra Path in Settings panel');
    }
  } catch (e) {
    const decompileResult = await decompilePromise;
    decompiled = decompileResult?.decompiled || null;
    ghidraNotConfigured = decompileResult?.notInstalled || false;
    template = generatePatchTemplate(
      funcName,
      state.selectedSlot,
      null,
      null,
      decompiled,
      ghidraNotConfigured,
      origAddr,
    );
  }

  finishPatchTab(template);

  const tabEntry = state.editorTabs.find((t) => t.id === tabId);
  if (tabEntry) {
    tabEntry.content = template;
  }

  log.success(`Created patch tab: ${tabTitle}`);
}

function savePatchFile() {
  const state = window.FPBState;
  if (!state.currentPatchTab || !state.currentPatchTab.funcName) {
    log.error('No patch tab selected');
    return;
  }

  const funcName = state.currentPatchTab.funcName;
  const tabId = state.currentPatchTab.id;

  const content = getAceEditorContent(tabId);
  if (!content) {
    log.error('Editor not found');
    return;
  }

  const fileName = `patch_${funcName}.c`;
  const blob = new Blob([content], { type: 'text/plain' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = fileName;
  a.click();
  URL.revokeObjectURL(url);
  log.success(`Downloaded: ${fileName}`);
}

/**
 * Escape text for HTML text and for quoted attribute values.
 */
function escapeHtml(text) {
  const div = document.createElement('div');
  div.textContent = text;
  return div.innerHTML.replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

// Export for global access
window.initAceEditor = initAceEditor;
window.getAceEditorContent = getAceEditorContent;
window.resizeAllAceEditors = resizeAllAceEditors;
window.switchEditorTab = switchEditorTab;
window.closeTab = closeTab;
window.createEditorTabHeader = createEditorTabHeader;
window.findEditorTabHeader = findEditorTabHeader;
window.bindTabActions = bindTabActions;
window.openDisassembly = openDisassembly;
window.openManualPatchTab = openManualPatchTab;
window.savePatchFile = savePatchFile;
window.escapeHtml = escapeHtml;
