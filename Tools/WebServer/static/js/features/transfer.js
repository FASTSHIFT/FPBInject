/*========================================
  FPBInject Workbench - File Transfer Module
  ========================================*/

/* ===========================
   FILE TRANSFER STATE
   =========================== */
let transferCurrentPath = '/';
let transferSelectedFiles = []; // Support multi-select
let transferLastSelectedItem = null; // Anchor for Shift multi-select
let transferAbortController = null;

/* ===========================
   CRC VERIFICATION ALERTS
   =========================== */

/**
 * Show CRC warning popup (non-blocking)
 * @param {string} message - Warning message
 */
function showCrcWarning(message) {
  log.warn(message);
  // Use non-blocking notification
  if (typeof showNotification === 'function') {
    showNotification(message, 'warning');
  } else {
    console.warn('CRC Warning:', message);
  }
}

/**
 * Show CRC error popup (blocking alert)
 * @param {string} message - Error message
 */
function showCrcError(message) {
  log.error(message);
  // Use blocking alert for critical CRC errors
  alert(
    `${t('messages.crc_verification_failed', 'CRC Verification Failed!')}\n\n${message}\n\n` +
      t(
        'messages.file_may_be_corrupted',
        'The transferred file may be corrupted.',
      ),
  );
}

/* ===========================
   DEVICE FILE OPERATIONS
   =========================== */

/**
 * List directory contents on device
 * @param {string} path - Directory path
 * @returns {Promise<{success: boolean, entries: Array}>}
 */
async function listDeviceDirectory(path = '/') {
  try {
    const res = await fetch(
      `/api/transfer/list?path=${encodeURIComponent(path)}`,
    );
    const data = await res.json();
    return data;
  } catch (e) {
    log.error(`List directory failed: ${e}`);
    return { success: false, entries: [], error: e.message };
  }
}

/**
 * Get file status on device
 * @param {string} path - File path
 * @returns {Promise<{success: boolean, stat: Object}>}
 */
async function statDeviceFile(path) {
  try {
    const res = await fetch(
      `/api/transfer/stat?path=${encodeURIComponent(path)}`,
    );
    const data = await res.json();
    return data;
  } catch (e) {
    log.error(`Stat file failed: ${e}`);
    return { success: false, error: e.message };
  }
}

/**
 * Create directory on device
 * @param {string} path - Directory path
 * @returns {Promise<{success: boolean, message: string}>}
 */
async function createDeviceDirectory(path) {
  try {
    const res = await fetch('/api/transfer/mkdir', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    });
    const data = await res.json();
    if (!data.success) {
      writeToOutput(
        `[ERROR] ${t('transfer.create_dir_failed', 'Create directory failed: {{error}}', { error: data.error || data.message })}`,
        'error',
      );
    }
    return data;
  } catch (e) {
    log.error(`Create directory failed: ${e}`);
    return { success: false, error: e.message };
  }
}

/**
 * Delete file on device
 * @param {string} path - File path
 * @returns {Promise<{success: boolean, message: string}>}
 */
async function deleteDeviceFile(path) {
  try {
    const res = await fetch('/api/transfer/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    });
    const data = await res.json();
    if (!data.success) {
      writeToOutput(
        `[ERROR] ${t('transfer.delete_failed', 'Delete failed: {{error}}', { error: data.error || data.message })}`,
        'error',
      );
    }
    return data;
  } catch (e) {
    log.error(`Delete failed: ${e}`);
    return { success: false, error: e.message };
  }
}

/**
 * Rename file or directory on device
 * @param {string} oldPath - Current path
 * @param {string} newPath - New path
 * @returns {Promise<{success: boolean, message: string}>}
 */
async function renameDeviceFile(oldPath, newPath) {
  try {
    const res = await fetch('/api/transfer/rename', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ old_path: oldPath, new_path: newPath }),
    });
    const data = await res.json();
    if (!data.success) {
      writeToOutput(
        `[ERROR] ${t('transfer.rename_failed', 'Rename failed: {{error}}', { error: data.error || data.message })}`,
        'error',
      );
    }
    return data;
  } catch (e) {
    log.error(`Rename failed: ${e}`);
    return { success: false, error: e.message };
  }
}

/**
 * Read a refusal: a transfer the server will not run (e.g. 409 while the
 * device is busy) is answered with plain JSON instead of an event stream.
 * @param {Response} response
 * @returns {Promise<{success: boolean, error: string, busy: boolean}>}
 */
async function readTransferRefusal(response) {
  try {
    const data = await response.json();
    return {
      success: false,
      error: data.error || `HTTP ${response.status}`,
      busy: !!data.busy,
    };
  } catch (e) {
    return { success: false, error: `HTTP ${response.status}`, busy: false };
  }
}

/**
 * True if the response is the SSE stream of a running transfer.
 * @param {Response} response
 */
function isTransferStream(response) {
  const type = response.headers ? response.headers.get('content-type') : '';
  return !!type && type.includes('text/event-stream');
}

/**
 * Forget the abort controller of a finished transfer. A newer transfer keeps its own.
 * @param {AbortController} controller - Controller the finished transfer used
 */
function releaseTransferController(controller) {
  if (transferAbortController === controller) {
    transferAbortController = null;
  }
}

/**
 * Upload file to device with progress and cancel support
 * @param {File} file - File object to upload
 * @param {string} remotePath - Destination path on device
 * @param {Function} onProgress - Progress callback(uploaded, total, percent, speed, eta)
 * @returns {Promise<{success: boolean, message: string}>}
 */
async function uploadFileToDevice(file, remotePath, onProgress) {
  // Create abort controller for cancellation
  const controller = new AbortController();
  transferAbortController = controller;

  return new Promise((resolve, reject) => {
    const formData = new FormData();
    formData.append('file', file);
    formData.append('remote_path', remotePath);

    fetch('/api/transfer/upload', {
      method: 'POST',
      body: formData,
      signal: controller.signal,
    })
      .then(async (response) => {
        if (!isTransferStream(response)) {
          releaseTransferController(controller);
          resolve(await readTransferRefusal(response));
          return;
        }
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        const splitter = createLineSplitter();

        // A failed read, including the one that follows an abort, ends the transfer
        function onStreamError(e) {
          releaseTransferController(controller);
          if (e && e.name === 'AbortError') {
            resolve({
              success: false,
              error: 'Transfer cancelled',
              cancelled: true,
            });
          } else {
            reject(e);
          }
        }

        function processStream() {
          // Check for abort
          if (controller.signal.aborted) {
            resolve({
              success: false,
              error: 'Transfer cancelled',
              cancelled: true,
            });
            return;
          }

          reader
            .read()
            .then(({ done, value }) => {
              if (done) {
                resolve({ success: false, error: 'Stream ended unexpectedly' });
                return;
              }

              const lines = splitter.push(
                decoder.decode(value, { stream: true }),
              );

              for (const line of lines) {
                if (line.startsWith('data: ')) {
                  try {
                    const data = JSON.parse(line.slice(6));
                    if (data.type === 'progress' && onProgress) {
                      onProgress(
                        data.uploaded,
                        data.total,
                        data.percent,
                        data.speed,
                        data.eta,
                        data.stats,
                      );
                    } else if (data.type === 'log') {
                      // Display transfer log in OUTPUT
                      writeToOutput(data.message, 'warning');
                    } else if (data.type === 'crc_warning') {
                      // Show CRC warning popup
                      showCrcWarning(data.message);
                    } else if (data.type === 'result') {
                      releaseTransferController(controller);
                      // Show CRC error popup if applicable
                      if (!data.success && data.crc_error) {
                        showCrcError(data.error);
                      }
                      resolve(data);
                      return;
                    }
                  } catch (e) {
                    // Ignore parse errors
                  }
                }
              }

              processStream();
            })
            .catch(onStreamError);
        }

        processStream();
      })
      .catch((e) => {
        releaseTransferController(controller);
        if (e.name === 'AbortError') {
          resolve({
            success: false,
            error: 'Transfer cancelled',
            cancelled: true,
          });
        } else {
          reject(e);
        }
      });
  });
}

/**
 * Download file from device with progress and cancel support
 * @param {string} remotePath - Source path on device
 * @param {Function} onProgress - Progress callback(downloaded, total, percent, speed, eta)
 * @returns {Promise<{success: boolean, data: Blob, message: string}>}
 */
async function downloadFileFromDevice(remotePath, onProgress) {
  // Create abort controller for cancellation
  const controller = new AbortController();
  transferAbortController = controller;

  return new Promise((resolve, reject) => {
    fetch('/api/transfer/download', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ remote_path: remotePath }),
      signal: controller.signal,
    })
      .then(async (response) => {
        if (!isTransferStream(response)) {
          releaseTransferController(controller);
          resolve(await readTransferRefusal(response));
          return;
        }
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        const splitter = createLineSplitter();

        // A failed read, including the one that follows an abort, ends the transfer
        function onStreamError(e) {
          releaseTransferController(controller);
          if (e && e.name === 'AbortError') {
            resolve({
              success: false,
              error: 'Transfer cancelled',
              cancelled: true,
            });
          } else {
            reject(e);
          }
        }

        function processStream() {
          // Check for abort
          if (controller.signal.aborted) {
            resolve({
              success: false,
              error: 'Transfer cancelled',
              cancelled: true,
            });
            return;
          }

          reader
            .read()
            .then(({ done, value }) => {
              if (done) {
                resolve({ success: false, error: 'Stream ended unexpectedly' });
                return;
              }

              const lines = splitter.push(
                decoder.decode(value, { stream: true }),
              );

              for (const line of lines) {
                if (line.startsWith('data: ')) {
                  try {
                    const data = JSON.parse(line.slice(6));
                    if (data.type === 'progress' && onProgress) {
                      onProgress(
                        data.downloaded,
                        data.total,
                        data.percent,
                        data.speed,
                        data.eta,
                        data.stats,
                      );
                    } else if (data.type === 'log') {
                      // Display transfer log in OUTPUT
                      writeToOutput(data.message, 'warning');
                    } else if (data.type === 'crc_warning') {
                      // Show CRC warning popup
                      showCrcWarning(data.message);
                    } else if (data.type === 'result') {
                      if (data.success && data.data) {
                        // Decode base64 to blob
                        const binary = atob(data.data);
                        const bytes = new Uint8Array(binary.length);
                        for (let i = 0; i < binary.length; i++) {
                          bytes[i] = binary.charCodeAt(i);
                        }
                        data.blob = new Blob([bytes]);
                      }
                      // Show CRC error popup if applicable
                      if (!data.success && data.crc_error) {
                        showCrcError(data.error);
                      }
                      releaseTransferController(controller);
                      resolve(data);
                      return;
                    }
                  } catch (e) {
                    // Ignore parse errors
                  }
                }
              }

              processStream();
            })
            .catch(onStreamError);
        }

        processStream();
      })
      .catch((e) => {
        releaseTransferController(controller);
        if (e.name === 'AbortError') {
          resolve({
            success: false,
            error: 'Transfer cancelled',
            cancelled: true,
          });
        } else {
          reject(e);
        }
      });
  });
}

/* ===========================
   UI FUNCTIONS
   =========================== */

/**
 * Refresh device file list
 */
async function refreshDeviceFiles() {
  const pathInput = document.getElementById('devicePath');
  const path = pathInput ? pathInput.value || '/' : '/';
  transferCurrentPath = path;

  const fileList = document.getElementById('deviceFileList');
  if (!fileList) return;

  // Only show loading if list is empty or has error/empty message
  const hasContent = fileList.querySelector('.device-file-item');
  let loadingIndicator = null;
  let loadingTimeout = null;

  if (!hasContent) {
    fileList.innerHTML = `<div class="loading">${t('transfer.loading', 'Loading...')}</div>`;
  } else {
    // Delay showing loading overlay by 500ms
    loadingTimeout = setTimeout(() => {
      loadingIndicator = document.createElement('div');
      loadingIndicator.className = 'loading-overlay';
      loadingIndicator.innerHTML = '<div class="loading-spinner"></div>';
      fileList.style.position = 'relative';
      fileList.appendChild(loadingIndicator);
    }, 500);
  }

  const result = await listDeviceDirectory(path);

  // Clear timeout and remove loading overlay if it exists
  if (loadingTimeout) {
    clearTimeout(loadingTimeout);
  }
  const loadingOverlay = fileList.querySelector('.loading-overlay');
  if (loadingOverlay) {
    loadingOverlay.remove();
  }

  if (!result.success) {
    fileList.innerHTML = `<div class="error">${t('transfer.error_list', 'Error: {{message}}', { message: result.error || t('transfer.failed_to_list', 'Failed to list') })}</div>`;
    return;
  }

  // Determine navigation direction: forward (into subdir) or back (to parent)
  const prevPath = fileList.dataset.currentPath || '/';
  const isForward = path.startsWith(prevPath) && path !== prevPath;
  fileList.classList.remove('nav-forward', 'nav-back');
  fileList.classList.add(isForward ? 'nav-forward' : 'nav-back');
  fileList.dataset.currentPath = path;

  fileList.innerHTML = '';
  transferSelectedFiles = [];
  transferLastSelectedItem = null;

  // Right-click on empty space shows context menu
  fileList.oncontextmenu = (e) => {
    if (e.target === fileList || e.target.classList.contains('empty')) {
      // Clear selection when right-clicking empty space
      transferSelectedFiles = [];
      fileList
        .querySelectorAll('.device-file-item.selected')
        .forEach((el) => el.classList.remove('selected'));
      showTransferContextMenu(e);
    }
  };

  // Add parent directory entry if not at root
  if (path !== '/') {
    const parentItem = document.createElement('div');
    parentItem.className = 'device-file-item';
    parentItem.dataset.path = path.split('/').slice(0, -1).join('/') || '/';
    parentItem.dataset.type = 'dir';
    parentItem.innerHTML = `
      <i class="codicon codicon-folder"></i>
      <span class="file-name">..</span>
    `;
    parentItem.onclick = (e) => selectDeviceFile(parentItem, e);
    parentItem.ondblclick = () => {
      pathInput.value = parentItem.dataset.path;
      refreshDeviceFiles();
    };
    fileList.appendChild(parentItem);
  }

  // Sort: directories first, then files
  const entries = result.entries || [];
  entries.sort((a, b) => {
    if (a.type === 'dir' && b.type !== 'dir') return -1;
    if (a.type !== 'dir' && b.type === 'dir') return 1;
    return a.name.localeCompare(b.name);
  });

  for (const entry of entries) {
    const item = document.createElement('div');
    item.className = 'device-file-item';
    item.dataset.path =
      path === '/' ? `/${entry.name}` : `${path}/${entry.name}`;
    item.dataset.type = entry.type;

    const icon = entry.type === 'dir' ? 'codicon-folder' : 'codicon-file';
    const sizeStr =
      entry.type === 'file'
        ? `<span class="file-size">${formatFileSize(entry.size)}</span>`
        : '';

    item.innerHTML = `
      <i class="codicon ${icon}"></i>
      <span class="file-name">${entry.name}</span>
      ${sizeStr}
    `;

    item.onclick = (e) => selectDeviceFile(item, e);
    item.ondblclick = () => {
      openDeviceEntry(item.dataset.path, entry.name, entry.type);
    };
    item.oncontextmenu = (e) => {
      // Select item on right-click if not already selected
      if (!transferSelectedFiles.some((f) => f.path === item.dataset.path)) {
        selectDeviceFile(item, e);
      }
      showTransferContextMenu(e);
    };

    fileList.appendChild(item);
  }

  if (entries.length === 0 && path === '/') {
    fileList.innerHTML = `<div class="empty">${t('transfer.no_files', 'No files')}</div>`;
  }
}

/**
 * Select a device file item (supports Ctrl and Shift multi-select)
 * @param {HTMLElement} item - The file item element
 * @param {MouseEvent} event - The click event
 */
function selectDeviceFile(item, event) {
  const path = item.dataset.path;
  const type = item.dataset.type;
  const isCtrlPressed = event && (event.ctrlKey || event.metaKey);
  const isShiftPressed = event && event.shiftKey;

  if (isShiftPressed && transferLastSelectedItem) {
    // Shift+click: range selection
    const fileList = document.getElementById('deviceFileList');
    const allItems = Array.from(fileList.querySelectorAll('.device-file-item'));
    const anchorIndex = allItems.indexOf(transferLastSelectedItem);
    const currentIndex = allItems.indexOf(item);

    if (anchorIndex >= 0 && currentIndex >= 0) {
      const startIndex = Math.min(anchorIndex, currentIndex);
      const endIndex = Math.max(anchorIndex, currentIndex);

      // Clear previous selection if not holding Ctrl
      if (!isCtrlPressed) {
        allItems.forEach((el) => el.classList.remove('selected'));
        transferSelectedFiles = [];
      }

      // Select range
      for (let i = startIndex; i <= endIndex; i++) {
        const rangeItem = allItems[i];
        const rangePath = rangeItem.dataset.path;
        const rangeType = rangeItem.dataset.type;

        // Add if not already selected
        if (!transferSelectedFiles.some((f) => f.path === rangePath)) {
          transferSelectedFiles.push({ path: rangePath, type: rangeType });
          rangeItem.classList.add('selected');
        }
      }
    }
    // Don't update anchor on Shift+click
  } else if (isCtrlPressed) {
    // Ctrl+click: toggle selection
    const existingIndex = transferSelectedFiles.findIndex(
      (f) => f.path === path,
    );
    if (existingIndex >= 0) {
      // Deselect
      transferSelectedFiles.splice(existingIndex, 1);
      item.classList.remove('selected');
    } else {
      // Add to selection
      transferSelectedFiles.push({ path, type });
      item.classList.add('selected');
    }
    // Update anchor
    transferLastSelectedItem = item;
  } else {
    // Normal click: single select
    const prevItems = document.querySelectorAll('.device-file-item.selected');
    prevItems.forEach((el) => el.classList.remove('selected'));
    transferSelectedFiles = [{ path, type }];
    item.classList.add('selected');
    // Update anchor
    transferLastSelectedItem = item;
  }
}

/**
 * Handle keyboard shortcuts on device file list
 * @param {KeyboardEvent} event
 */
function handleDeviceFileKeydown(event) {
  if (event.key === 'F2') {
    event.preventDefault();
    window.renameOnDevice();
  }
}

// Bind F2 shortcut to device file list
(function initDeviceFileKeyboard() {
  const fileList = document.getElementById('deviceFileList');
  if (fileList) {
    // Make focusable so it can receive keyboard events
    if (!fileList.getAttribute('tabindex')) {
      fileList.setAttribute('tabindex', '0');
    }
    fileList.addEventListener('keydown', handleDeviceFileKeydown);
  } else {
    // Retry after DOM ready
    document.addEventListener('DOMContentLoaded', () => {
      const fl = document.getElementById('deviceFileList');
      if (fl) {
        if (!fl.getAttribute('tabindex')) {
          fl.setAttribute('tabindex', '0');
        }
        fl.addEventListener('keydown', handleDeviceFileKeydown);
      }
    });
  }
})();

/* ===========================
   RIGHT-CLICK CONTEXT MENU
   =========================== */

/**
 * Show the device file context menu at the cursor position.
 * @param {MouseEvent} event
 */
/**
 * Open a device entry, mirroring the double-click behavior: navigate into a
 * directory, or open a file according to its type (image / LVGL bin / text).
 * Files with no matching viewer fall back to opening as text.
 * @param {string} entryPath - Absolute device path.
 * @param {string} name - Entry basename.
 * @param {string} type - 'dir' or 'file'.
 */
function openDeviceEntry(entryPath, name, type) {
  if (type === 'dir') {
    const pathInput = document.getElementById('devicePath');
    if (pathInput) pathInput.value = entryPath;
    refreshDeviceFiles();
  } else if (_isImageFile(name)) {
    previewDeviceImage(entryPath, name);
  } else if (_isLvglBinFile(name)) {
    previewDeviceImage(entryPath, name, true);
  } else {
    // Text files and any other type: open in the text editor. force=false
    // preserves the large-file guard (prompts to download huge files) and
    // matches the previous double-click behavior for text files.
    openDeviceTextFile(entryPath, name, false);
  }
}

function showTransferContextMenu(event) {
  event.preventDefault();
  event.stopPropagation();

  const menu = document.getElementById('transferContextMenu');
  if (!menu) return;

  // Enable/disable items based on selection
  const hasSelection = transferSelectedFiles.length > 0;
  const hasFileSelected = transferSelectedFiles.some((f) => f.type !== 'dir');
  const hasSingleSelection = transferSelectedFiles.length === 1;

  menu.querySelectorAll('.qc-context-item').forEach((item) => {
    item.classList.remove('disabled');
  });

  // Open: only a single selection (dir -> navigate, file -> view)
  const openItem = menu.querySelector('[onclick*="\'open\'"]');
  if (openItem && !hasSingleSelection) {
    openItem.classList.add('disabled');
  }

  // Download: only when files selected (not dirs)
  const downloadItem = menu.querySelector('[onclick*="download"]');
  if (downloadItem && !hasFileSelected) {
    downloadItem.classList.add('disabled');
  }

  // Preview: only when a single image file is selected
  const previewItem = menu.querySelector('[onclick*="preview"]');
  if (previewItem) {
    const hasImageSelected =
      hasSingleSelection &&
      transferSelectedFiles.some(
        (f) => f.type !== 'dir' && _isImageFile(f.path.split('/').pop()),
      );
    if (!hasImageSelected) {
      previewItem.classList.add('disabled');
    }
  }

  // Rename: only single selection
  const renameItem = menu.querySelector('[onclick*="rename"]');
  if (renameItem && !hasSingleSelection) {
    renameItem.classList.add('disabled');
  }

  // Open as Text: only single file (not dir)
  const openAsTextItem = menu.querySelector('[onclick*="openAsText"]');
  if (openAsTextItem) {
    const hasSingleFile =
      hasSingleSelection && transferSelectedFiles.some((f) => f.type !== 'dir');
    if (!hasSingleFile) {
      openAsTextItem.classList.add('disabled');
    }
  }

  // Delete: only when something selected
  const deleteItem = menu.querySelector('[onclick*="delete"]');
  if (deleteItem && !hasSelection) {
    deleteItem.classList.add('disabled');
  }

  menu.style.display = 'block';
  menu.style.left = event.clientX + 'px';
  menu.style.top = event.clientY + 'px';

  // Keep within viewport
  requestAnimationFrame(() => {
    const rect = menu.getBoundingClientRect();
    if (rect.right > window.innerWidth) {
      menu.style.left = window.innerWidth - rect.width - 4 + 'px';
    }
    if (rect.bottom > window.innerHeight) {
      menu.style.top = window.innerHeight - rect.height - 4 + 'px';
    }
  });

  setTimeout(() => {
    document.addEventListener('click', hideTransferContextMenu, { once: true });
  }, 0);
}

/**
 * Hide the device file context menu.
 */
function hideTransferContextMenu() {
  const menu = document.getElementById('transferContextMenu');
  if (menu) menu.style.display = 'none';
}

/**
 * Handle context menu action.
 * @param {string} action
 */
function transferContextAction(action) {
  hideTransferContextMenu();

  switch (action) {
    case 'open':
      if (transferSelectedFiles.length === 1) {
        const of = transferSelectedFiles[0];
        openDeviceEntry(of.path, of.path.split('/').pop(), of.type);
      }
      break;
    case 'upload':
      uploadToDevice();
      break;
    case 'uploadFolder':
      uploadFolderToDevice();
      break;
    case 'download':
      downloadFromDevice();
      break;
    case 'preview':
      if (transferSelectedFiles.length === 1) {
        const f = transferSelectedFiles[0];
        previewDeviceImage(f.path, f.path.split('/').pop());
      }
      break;
    case 'openAsText':
      if (transferSelectedFiles.length === 1) {
        const tf = transferSelectedFiles[0];
        openDeviceTextFile(tf.path, tf.path.split('/').pop(), true);
      }
      break;
    case 'newFolder':
      createDeviceDir();
      break;
    case 'rename':
      renameOnDevice();
      break;
    case 'delete':
      deleteFromDevice();
      break;
  }
}

/* ===========================
   IMAGE PREVIEW
   =========================== */

const _IMAGE_EXTENSIONS = [
  '.png',
  '.jpg',
  '.jpeg',
  '.gif',
  '.bmp',
  '.svg',
  '.webp',
  '.ico',
];

/**
 * Check if a filename is an image file.
 */
function _isImageFile(name) {
  const lower = name.toLowerCase();
  return _IMAGE_EXTENSIONS.some((ext) => lower.endsWith(ext));
}

/** LVGL binary image extensions */
const _LVGL_BIN_EXTENSIONS = ['.bin'];

/**
 * Check if a filename is an LVGL binary image file.
 */
function _isLvglBinFile(name) {
  const lower = name.toLowerCase();
  return _LVGL_BIN_EXTENSIONS.some((ext) => lower.endsWith(ext));
}

/**
 * Convert LVGL binary data to PNG via backend icu tool.
 * @param {Blob} blob - LVGL binary data
 * @returns {Promise<{success: boolean, blob?: Blob, error?: string}>}
 */
async function convertLvglToPng(blob) {
  try {
    const arrayBuffer = await blob.arrayBuffer();
    const bytes = new Uint8Array(arrayBuffer);
    let binary = '';
    for (let i = 0; i < bytes.length; i++) {
      binary += String.fromCharCode(bytes[i]);
    }
    const b64 = btoa(binary);

    const res = await fetch('/api/convert/lvgl-to-png', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ data: b64 }),
    });
    const data = await res.json();

    if (!data.success) {
      return { success: false, error: data.error || 'Conversion failed' };
    }

    const pngBinary = atob(data.data);
    const pngBytes = new Uint8Array(pngBinary.length);
    for (let i = 0; i < pngBinary.length; i++) {
      pngBytes[i] = pngBinary.charCodeAt(i);
    }
    const pngBlob = new Blob([pngBytes], { type: 'image/png' });
    return { success: true, blob: pngBlob };
  } catch (e) {
    return { success: false, error: e.message || String(e) };
  }
}

/* ===========================
   TEXT FILE SUPPORT
   =========================== */

const _TEXT_EXTENSIONS = [
  '.txt',
  '.log',
  '.md',
  '.csv',
  '.tsv',
  '.json',
  '.xml',
  '.yaml',
  '.yml',
  '.toml',
  '.ini',
  '.cfg',
  '.conf',
  '.properties',
  '.env',
  '.c',
  '.h',
  '.cpp',
  '.hpp',
  '.cc',
  '.cxx',
  '.py',
  '.js',
  '.ts',
  '.sh',
  '.bash',
  '.bat',
  '.cmd',
  '.lua',
  '.rb',
  '.pl',
  '.go',
  '.rs',
  '.java',
  '.kt',
  '.html',
  '.htm',
  '.css',
  '.scss',
  '.less',
  '.svg',
  '.cmake',
  '.mk',
  '.ld',
  '.s',
  '.asm',
];

/**
 * Check if a filename is a text file by extension.
 */
function _isTextFile(name) {
  const lower = name.toLowerCase();
  return _TEXT_EXTENSIONS.some((ext) => lower.endsWith(ext));
}

/**
 * Get Ace Editor mode for a filename.
 */
function _getAceMode(fileName) {
  const ext = fileName.split('.').pop().toLowerCase();
  const modeMap = {
    c: 'c_cpp',
    h: 'c_cpp',
    cpp: 'c_cpp',
    hpp: 'c_cpp',
    cc: 'c_cpp',
    cxx: 'c_cpp',
    py: 'python',
    js: 'javascript',
    ts: 'typescript',
    json: 'json',
    xml: 'xml',
    html: 'html',
    htm: 'html',
    css: 'css',
    scss: 'scss',
    less: 'less',
    yaml: 'yaml',
    yml: 'yaml',
    toml: 'toml',
    sh: 'sh',
    bash: 'sh',
    md: 'markdown',
    sql: 'sql',
    lua: 'lua',
    rb: 'ruby',
    go: 'golang',
    rs: 'rust',
    java: 'java',
    ini: 'ini',
    cfg: 'ini',
    conf: 'ini',
    cmake: 'cmake',
    mk: 'makefile',
    s: 'assembly_x86',
    asm: 'assembly_x86',
    svg: 'svg',
  };
  return modeMap[ext] || 'text';
}

/** Size threshold for large file warning (100KB) */
const TEXT_FILE_SIZE_LIMIT = 102400;

/**
 * Large file confirmation using two-step native confirm().
 * @returns {'open' | 'download' | 'cancel'}
 */
function confirmLargeFile(fileName, fileSize) {
  const sizeStr = formatFileSize(fileSize);
  const msg = t(
    'transfer.large_file_message',
    'File "{{name}}" ({{size}}) is too large for in-browser editing.\nDownload and edit locally instead?',
    { name: fileName, size: sizeStr },
  );

  const wantDownload = confirm(msg);
  if (wantDownload) {
    return 'download';
  }

  const forceOpen = confirm(
    t(
      'transfer.force_open_confirm',
      'Open "{{name}}" ({{size}}) in browser anyway?\nThis may be slow.',
      { name: fileName, size: sizeStr },
    ),
  );
  return forceOpen ? 'open' : 'cancel';
}

/**
 * Update dirty indicator on a text file tab.
 */
function updateTabDirtyState(tabId, isDirty) {
  const state = window.FPBState;
  const tabInfo = state.editorTabs.find((t) => t.id === tabId);
  if (!tabInfo) return;

  tabInfo.dirty = isDirty;

  const tabEl = document.querySelector(`.tab[data-tab="${tabId}"]`);
  if (tabEl) {
    const dot = tabEl.querySelector('.tab-dirty-indicator');
    if (dot) dot.style.display = isDirty ? 'inline' : 'none';

    const closeBtn = tabEl.querySelector('.tab-close');
    if (closeBtn) {
      if (isDirty) {
        closeBtn.classList.add('dirty');
      } else {
        closeBtn.classList.remove('dirty');
      }
    }
  }
}

/**
 * Open a device text file in an editor tab.
 * @param {string} remotePath - File path on device
 * @param {string} fileName - File name for display
 * @param {boolean} forceText - Force open as text (from context menu)
 */
async function openDeviceTextFile(remotePath, fileName, forceText = false) {
  const state = window.FPBState;
  if (!state.isConnected) {
    log.error('Not connected to device');
    return;
  }

  const tabId = `textfile_${remotePath.replace(/[^a-zA-Z0-9]/g, '_')}`;

  // Reuse existing tab
  if (state.editorTabs.find((tab) => tab.id === tabId)) {
    switchEditorTab(tabId);
    return;
  }

  // Get file size via stat
  const statResult = await statDeviceFile(remotePath);
  if (!statResult.success) {
    log.error(`Failed to stat: ${statResult.error || 'unknown'}`);
    return;
  }

  const fileSize = statResult.stat ? statResult.stat.size : 0;

  // Large file check
  if (fileSize > TEXT_FILE_SIZE_LIMIT) {
    const choice = confirmLargeFile(fileName, fileSize);
    if (choice === 'download') {
      // Trigger browser download, do not open editor
      const prevSelected = transferSelectedFiles;
      transferSelectedFiles = [{ path: remotePath, type: 'file' }];
      await downloadFromDevice();
      transferSelectedFiles = prevSelected;
      return;
    }
    if (choice === 'cancel') {
      return;
    }
    // choice === 'open' → continue
  }

  log.info(`Loading ${fileName} (${formatFileSize(fileSize)})`);
  updateTransferControls(true);

  try {
    const result = await downloadFileFromDevice(
      remotePath,
      (downloaded, total, percent, speed, eta, stats) => {
        updateTransferProgress(
          percent,
          `${percent.toFixed(1)}% (${formatFileSize(downloaded)}/${formatFileSize(total)})`,
          speed,
          eta,
          stats,
        );
      },
    );

    hideTransferProgress();
    updateTransferControls(false);

    if (!result.success) {
      log.error(`Open failed: ${result.error || 'Download error'}`);
      return;
    }

    // Convert blob to text
    const blob = result.blob || new Blob([result.data]);
    const textContent = await blob.text();

    // Create editor tab
    state.editorTabs.push({
      id: tabId,
      title: fileName,
      type: 'textfile',
      closable: true,
      remotePath: remotePath,
      originalContent: textContent,
      dirty: false,
    });

    const tabsHeader = document.getElementById('editorTabsHeader');
    const tabDiv = document.createElement('div');
    tabDiv.className = 'tab';
    tabDiv.setAttribute('data-tab', tabId);
    tabDiv.innerHTML = `
      <i class="codicon codicon-file-code tab-icon" style="color: #e37933;"></i>
      <span class="tab-dirty-indicator" style="display: none;">\u25CF</span>
      <span class="tab-label">${escapeHtml(fileName)}</span>
      <div class="tab-close" onclick="closeTab('${tabId}', event)"><i class="codicon codicon-close"></i></div>
    `;
    tabDiv.onclick = () => switchEditorTab(tabId);
    tabDiv.onmousedown = (e) => {
      if (e.button === 1) {
        e.preventDefault();
        closeTab(tabId, e);
      }
    };
    tabsHeader.appendChild(tabDiv);

    const tabsContent = document.querySelector('.editor-tabs-content');
    const contentDiv = document.createElement('div');
    contentDiv.className = 'tab-content';
    contentDiv.id = `tabContent_${tabId}`;
    contentDiv.innerHTML = `
      <div class="editor-toolbar" style="display: flex;">
        <span class="textfile-path" title="${escapeHtml(remotePath)}">${escapeHtml(remotePath)}</span>
        <div class="spacer"></div>
        <button class="vscode-btn secondary" onclick="refreshTextFileTab('${tabId}')" title="${escapeHtml(t('buttons.refresh', 'Refresh'))}">
          <i class="codicon codicon-refresh" style="margin-right: 4px"></i> ${escapeHtml(t('buttons.refresh', 'Refresh'))}
        </button>
        <button class="vscode-btn secondary" onclick="downloadTextFileLocal('${tabId}')" title="${escapeHtml(t('transfer.download_to_pc', 'Download to PC'))}">
          <i class="codicon codicon-desktop-download" style="margin-right: 4px"></i> ${escapeHtml(t('transfer.download', 'Download'))}
        </button>
        <div style="width: 1px; height: 16px; background: var(--vscode-panel-border); margin: 0 4px"></div>
        <button class="vscode-btn" onclick="saveDeviceTextFile('${tabId}')" title="${escapeHtml(t('transfer.save_to_device', 'Save to device (Ctrl+S)'))}">
          <i class="codicon codicon-save" style="margin-right: 4px"></i> ${escapeHtml(t('buttons.save', 'Save'))}
        </button>
      </div>
      <div class="editor-main">
        <div id="editor_${tabId}" class="ace-editor-container"></div>
      </div>
    `;
    tabsContent.appendChild(contentDiv);

    switchEditorTab(tabId);

    const aceMode = _getAceMode(fileName);
    const editor = initAceEditor(tabId, textContent, aceMode, false);

    // Track dirty state via change event
    if (editor) {
      editor.on('change', () => {
        const tabEntry = state.editorTabs.find((t) => t.id === tabId);
        if (!tabEntry) return;
        const currentContent = editor.getValue();
        const isDirty = currentContent !== tabEntry.originalContent;
        if (isDirty !== tabEntry.dirty) {
          updateTabDirtyState(tabId, isDirty);
        }
      });

      // Bind Ctrl+S in Ace Editor
      editor.commands.addCommand({
        name: 'saveToDevice',
        bindKey: { win: 'Ctrl-S', mac: 'Command-S' },
        exec: () => saveDeviceTextFile(tabId),
      });
    }

    log.success(`${fileName} (${formatFileSize(fileSize)})`);
  } catch (e) {
    hideTransferProgress();
    updateTransferControls(false);
    log.error(`Open error: ${e}`);
  }
}

/**
 * Save text file content back to device (full overwrite).
 */
async function saveDeviceTextFile(tabId) {
  const state = window.FPBState;
  if (!state.isConnected) {
    log.error('Not connected to device');
    return;
  }

  const tabInfo = state.editorTabs.find((tab) => tab.id === tabId);
  if (!tabInfo || tabInfo.type !== 'textfile') {
    log.error('No text file tab');
    return;
  }

  const { aceEditors } = state;
  const editor = aceEditors.get(tabId);
  if (!editor) {
    log.error('Editor not found');
    return;
  }

  const content = editor.getValue();
  const encoder = new TextEncoder();
  const data = encoder.encode(content);
  const blob = new Blob([data], { type: 'application/octet-stream' });
  const file = new File([blob], tabInfo.title);

  log.info(`Saving ${tabInfo.title} to device...`);
  updateTransferControls(true);

  try {
    const result = await uploadFileToDevice(
      file,
      tabInfo.remotePath,
      (uploaded, total, percent, speed, eta, stats) => {
        updateTransferProgress(
          percent,
          `${percent.toFixed(1)}% (${formatFileSize(uploaded)}/${formatFileSize(total)})`,
          speed,
          eta,
          stats,
        );
      },
    );

    hideTransferProgress();
    updateTransferControls(false);

    if (result.success) {
      tabInfo.originalContent = content;
      updateTabDirtyState(tabId, false);
      log.success(`Saved: ${tabInfo.title}`);
    } else {
      log.error(`Save failed: ${result.error || 'unknown'}`);
    }
  } catch (e) {
    hideTransferProgress();
    updateTransferControls(false);
    log.error(`Save failed: ${e.message || String(e)}`);
  }
}

/**
 * Download text file content to local PC.
 */
function downloadTextFileLocal(tabId) {
  const state = window.FPBState;
  const tabInfo = state.editorTabs.find((tab) => tab.id === tabId);
  if (!tabInfo) return;

  const { aceEditors } = state;
  const editor = aceEditors.get(tabId);
  const content = editor ? editor.getValue() : '';

  const blob = new Blob([content], { type: 'text/plain' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = tabInfo.title;
  a.click();
  URL.revokeObjectURL(url);
  log.success(`Downloaded: ${tabInfo.title}`);
}

/**
 * Refresh a text file tab by re-downloading from device.
 */
async function refreshTextFileTab(tabId) {
  const state = window.FPBState;
  if (!state.isConnected) {
    log.error('Not connected to device');
    return;
  }

  const tabInfo = state.editorTabs.find((tab) => tab.id === tabId);
  if (!tabInfo || tabInfo.type !== 'textfile') return;

  if (tabInfo.dirty) {
    const discard = confirm(
      t(
        'transfer.unsaved_changes',
        'File {{name}} has unsaved changes. Discard?',
        { name: tabInfo.title },
      ),
    );
    if (!discard) return;
  }

  log.info(`Refreshing ${tabInfo.title}...`);
  updateTransferControls(true);

  try {
    const result = await downloadFileFromDevice(
      tabInfo.remotePath,
      (downloaded, total, percent, speed, eta, stats) => {
        updateTransferProgress(
          percent,
          `${percent.toFixed(1)}% (${formatFileSize(downloaded)}/${formatFileSize(total)})`,
          speed,
          eta,
          stats,
        );
      },
    );

    hideTransferProgress();
    updateTransferControls(false);

    if (!result.success) {
      log.error(`Refresh failed: ${result.error || 'Download error'}`);
      return;
    }

    const blob = result.blob || new Blob([result.data]);
    const textContent = await blob.text();

    const { aceEditors } = state;
    const editor = aceEditors.get(tabId);
    if (editor) {
      editor.setValue(textContent, -1);
    }
    tabInfo.originalContent = textContent;
    updateTabDirtyState(tabId, false);
    log.success(`Refreshed: ${tabInfo.title}`);
  } catch (e) {
    hideTransferProgress();
    updateTransferControls(false);
    log.error(`Refresh error: ${e}`);
  }
}

/**
 * Refresh an image preview tab by re-downloading from device.
 */
async function refreshPreviewTab(tabId) {
  const state = window.FPBState;
  if (!state.isConnected) {
    log.error('Not connected');
    return;
  }

  const tabInfo = state.editorTabs.find((tab) => tab.id === tabId);
  if (!tabInfo || tabInfo.type !== 'preview') return;

  log.info(`Refreshing ${tabInfo.title}...`);
  updateTransferControls(true);

  try {
    const result = await downloadFileFromDevice(
      tabInfo.remotePath,
      (downloaded, total, percent, speed, eta, stats) => {
        updateTransferProgress(
          percent,
          `${percent.toFixed(1)}% (${formatFileSize(downloaded)}/${formatFileSize(total)})`,
          speed,
          eta,
          stats,
        );
      },
    );

    hideTransferProgress();
    updateTransferControls(false);

    if (!result.success) {
      log.error(`Refresh failed: ${result.error || 'Download error'}`);
      return;
    }

    // Revoke old blob URL
    if (tabInfo.blobUrl) {
      URL.revokeObjectURL(tabInfo.blobUrl);
    }

    const ext = tabInfo.title.split('.').pop().toLowerCase();
    const mimeMap = {
      png: 'image/png',
      jpg: 'image/jpeg',
      jpeg: 'image/jpeg',
      gif: 'image/gif',
      bmp: 'image/bmp',
      svg: 'image/svg+xml',
      webp: 'image/webp',
      ico: 'image/x-icon',
    };
    const mime = mimeMap[ext] || 'image/png';
    const blob = result.blob || new Blob([result.data], { type: mime });
    const blobUrl = URL.createObjectURL(blob);
    tabInfo.blobUrl = blobUrl;

    // Update the img element
    const contentDiv = document.getElementById(`tabContent_${tabId}`);
    if (contentDiv) {
      const img = contentDiv.querySelector('img');
      if (img) {
        img.src = blobUrl;
      }
    }

    log.success(`Refreshed: ${tabInfo.title}`);
  } catch (e) {
    hideTransferProgress();
    updateTransferControls(false);
    log.error(`Refresh error: ${e}`);
  }
}

/**
 * Preview an image file from the device in an editor tab.
 * Downloads the file, creates a blob URL, and displays it in a new tab.
 * @param {string} remotePath - File path on device
 * @param {string} fileName - File name for display
 * @param {boolean} isLvgl - If true, convert LVGL binary to PNG before display
 */
async function previewDeviceImage(remotePath, fileName, isLvgl = false) {
  const state = window.FPBState;
  if (!state.isConnected) {
    log.error('Not connected');
    return;
  }

  const tabId = `preview_${remotePath.replace(/[^a-zA-Z0-9]/g, '_')}`;

  // Reuse existing tab if already open
  if (state.editorTabs.find((t) => t.id === tabId)) {
    switchEditorTab(tabId);
    return;
  }

  log.info(`Loading preview: ${fileName}...`);
  updateTransferControls(true);

  try {
    const result = await downloadFileFromDevice(
      remotePath,
      (downloaded, total, percent, speed, eta, stats) => {
        updateTransferProgress(
          percent,
          `${percent.toFixed(1)}% (${formatFileSize(downloaded)}/${formatFileSize(total)})`,
          speed,
          eta,
          stats,
        );
      },
    );

    hideTransferProgress();
    updateTransferControls(false);

    if (!result.success) {
      log.error(`Preview failed: ${result.error || 'Download error'}`);
      return;
    }

    let blob;
    if (isLvgl) {
      // Convert LVGL binary to PNG via backend
      const rawBlob = result.blob || new Blob([result.data]);
      log.info('Converting LVGL image...');
      const convResult = await convertLvglToPng(rawBlob);
      if (!convResult.success) {
        if (
          convResult.error &&
          convResult.error.includes('icu tool not installed')
        ) {
          const install = confirm(
            t(
              'transfer.icu_not_installed',
              'The "icu" tool is required to preview LVGL images but is not installed.\nOpen the installation page?',
            ),
          );
          if (install) {
            window.open('https://i.to01.icu', '_blank');
          }
        } else {
          log.error(`LVGL convert failed: ${convResult.error}`);
        }
        return;
      }
      blob = convResult.blob;
    } else {
      // Standard image
      const ext = fileName.split('.').pop().toLowerCase();
      const mimeMap = {
        png: 'image/png',
        jpg: 'image/jpeg',
        jpeg: 'image/jpeg',
        gif: 'image/gif',
        bmp: 'image/bmp',
        svg: 'image/svg+xml',
        webp: 'image/webp',
        ico: 'image/x-icon',
      };
      const mime = mimeMap[ext] || 'image/png';
      blob = result.blob || new Blob([result.data], { type: mime });
    }
    const blobUrl = URL.createObjectURL(blob);

    // Create editor tab
    state.editorTabs.push({
      id: tabId,
      title: fileName,
      type: 'preview',
      closable: true,
      blobUrl: blobUrl,
      remotePath: remotePath,
    });

    const tabsHeader = document.getElementById('editorTabsHeader');
    const tabDiv = document.createElement('div');
    tabDiv.className = 'tab';
    tabDiv.setAttribute('data-tab', tabId);
    tabDiv.innerHTML = `
      <i class="codicon codicon-file-media tab-icon" style="color: #c586c0;"></i>
      <span>${escapeHtml(fileName)}</span>
      <div class="tab-close" onclick="closeTab('${tabId}', event)"><i class="codicon codicon-close"></i></div>
    `;
    tabDiv.onclick = () => switchEditorTab(tabId);
    tabDiv.onmousedown = (e) => {
      if (e.button === 1) {
        e.preventDefault();
        closeTab(tabId, e);
      }
    };
    tabsHeader.appendChild(tabDiv);

    const tabsContent = document.querySelector('.editor-tabs-content');
    const contentDiv = document.createElement('div');
    contentDiv.className = 'tab-content';
    contentDiv.id = `tabContent_${tabId}`;
    contentDiv.innerHTML = `
      <div class="editor-toolbar" style="display: flex;">
        <span class="textfile-path" title="${escapeHtml(remotePath)}">${escapeHtml(remotePath)}</span>
        <div class="spacer"></div>
        <button class="vscode-btn secondary" onclick="refreshPreviewTab('${tabId}')" title="${escapeHtml(t('buttons.refresh', 'Refresh'))}">
          <i class="codicon codicon-refresh" style="margin-right: 4px"></i> ${escapeHtml(t('buttons.refresh', 'Refresh'))}
        </button>
      </div>
      <div style="display: flex; align-items: center; justify-content: center; flex: 1; background: var(--vscode-editor-bg); overflow: auto; padding: 16px;">
        <img src="${blobUrl}" alt="${escapeHtml(fileName)}" style="max-width: 100%; max-height: 100%; object-fit: contain;" />
      </div>
    `;
    tabsContent.appendChild(contentDiv);

    switchEditorTab(tabId);
    log.success(`Preview: ${fileName}`);
  } catch (e) {
    hideTransferProgress();
    updateTransferControls(false);
    log.error(`Preview error: ${e}`);
  }
}

/**
 * Format file size for display
 */
function formatFileSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/**
 * Format speed for display (bytes per second)
 */
function formatSpeed(bytesPerSec) {
  if (bytesPerSec < 1024) return `${bytesPerSec.toFixed(0)} B/s`;
  if (bytesPerSec < 1024 * 1024)
    return `${(bytesPerSec / 1024).toFixed(1)} KB/s`;
  return `${(bytesPerSec / (1024 * 1024)).toFixed(1)} MB/s`;
}

/**
 * Format ETA for display (seconds)
 */
function formatETA(seconds) {
  if (seconds < 1) return '<1s';
  if (seconds < 60) return `${Math.round(seconds)}s`;
  if (seconds < 3600) {
    const mins = Math.floor(seconds / 60);
    const secs = Math.round(seconds % 60);
    return `${mins}m ${secs}s`;
  }
  const hours = Math.floor(seconds / 3600);
  const mins = Math.round((seconds % 3600) / 60);
  return `${hours}h ${mins}m`;
}

/**
 * Update transfer progress bar
 */
window._lastSpeedUpdateTime = 0;

function updateTransferProgress(percent, text, speed, eta, stats) {
  const progressBar = document.getElementById('transferProgress');
  const progressFill = progressBar?.querySelector('.progress-fill');
  const progressText = progressBar?.querySelector('.progress-text');
  const progressSpeed = progressBar?.querySelector('.progress-speed');
  const progressEta = progressBar?.querySelector('.progress-eta');
  const progressStats = progressBar?.querySelector('.progress-stats');
  const progressLoss = progressBar?.querySelector('.progress-loss');

  if (progressBar) {
    progressBar.style.display = 'block';
  }
  if (progressFill) {
    progressFill.style.width = `${percent}%`;
  }
  if (progressText) {
    // Always show 1 decimal place for percentage
    const percentStr =
      typeof percent === 'number' ? percent.toFixed(1) : percent;
    progressText.textContent = text || `${percentStr}%`;
  }
  // Throttle speed/ETA updates to every 500ms
  const now = Date.now();
  if (now - window._lastSpeedUpdateTime >= 500) {
    window._lastSpeedUpdateTime = now;
    if (progressSpeed && speed !== undefined) {
      progressSpeed.textContent = formatSpeed(speed);
    }
    if (progressEta && eta !== undefined) {
      progressEta.textContent = t('transfer.eta', 'ETA: {{time}}', {
        time: formatETA(eta),
      });
    }
  }
  // Update packet loss stats - always show
  if (progressStats && progressLoss && stats) {
    const lossRate = stats.packet_loss_rate || 0;
    const retries = stats.retry_count || 0;
    progressStats.style.display = 'block';
    let lossText = [
      t('transfer.loss', 'Loss: {{rate}}%', { rate: lossRate.toFixed(1) }),
    ];
    if (retries > 0)
      lossText.push(
        t('transfer.retries_count', 'Retries: {{count}}', { count: retries }),
      );
    progressLoss.textContent = lossText.join(' | ');
  }
}

/**
 * Hide transfer progress bar
 */
function hideTransferProgress() {
  const progressBar = document.getElementById('transferProgress');
  if (progressBar) {
    progressBar.style.display = 'none';
    // Also hide stats
    const progressStats = progressBar.querySelector('.progress-stats');
    if (progressStats) {
      progressStats.style.display = 'none';
    }
  }
  // Reset control buttons
  updateTransferControls(false);
}

/**
 * Cancel current transfer
 */
async function cancelTransfer() {
  // The transfer can finish while the backend is told to cancel it, and that
  // clears transferAbortController: keep the controller in a local variable.
  const controller = transferAbortController;
  if (controller) {
    // Notify backend to cancel
    try {
      await fetch('/api/transfer/cancel', { method: 'POST' });
    } catch (e) {
      // Ignore errors
    }

    controller.abort();
    releaseTransferController(controller);
    log.warn('Transfer cancelled');
    hideTransferProgress();
  }
}

/**
 * Check if transfer is in progress
 */
function isTransferInProgress() {
  return transferAbortController !== null;
}

/**
 * Update transfer control buttons visibility
 */
function updateTransferControls(show) {
  const cancelBtn = document.getElementById('transferCancelBtn');
  if (cancelBtn) cancelBtn.style.display = show ? 'flex' : 'none';
}

/* ===========================
   DRAG AND DROP
   =========================== */

// Track drag enter/leave count to handle nested elements
let dragEnterCount = 0;

/**
 * Reset drag state (for testing)
 */
function resetDragState() {
  dragEnterCount = 0;
}

/**
 * Initialize drag and drop for file upload
 */
function initTransferDragDrop() {
  const dropZone = document.getElementById('deviceFileList');
  if (!dropZone) return;

  // Prevent default drag behaviors on body to allow drop
  ['dragenter', 'dragover', 'dragleave', 'drop'].forEach((eventName) => {
    document.body.addEventListener(eventName, preventDefaults, false);
  });

  // Prevent default on drop zone
  ['dragenter', 'dragover', 'dragleave', 'drop'].forEach((eventName) => {
    dropZone.addEventListener(eventName, preventDefaults, false);
  });

  // Track drag enter/leave to handle nested elements properly
  dropZone.addEventListener('dragenter', handleDragEnter, false);
  dropZone.addEventListener('dragleave', handleDragLeave, false);
  dropZone.addEventListener('dragover', handleDragOver, false);
  dropZone.addEventListener('drop', handleDrop, false);
}

/**
 * Handle drag enter event
 */
function handleDragEnter(e) {
  dragEnterCount++;
  highlightDropZone(true);
}

/**
 * Handle drag leave event
 */
function handleDragLeave(e) {
  dragEnterCount--;
  if (dragEnterCount <= 0) {
    dragEnterCount = 0;
    highlightDropZone(false);
  }
}

/**
 * Handle drag over event (needed to allow drop)
 */
function handleDragOver(e) {
  // Keep highlighting while dragging over
  highlightDropZone(true);
}

function preventDefaults(e) {
  e.preventDefault();
  e.stopPropagation();
}

function highlightDropZone(highlight) {
  const dropZone = document.getElementById('deviceFileList');
  if (dropZone) {
    dropZone.classList.toggle('drag-over', highlight);
  }
}

/**
 * Handle dropped files or folders
 */
async function handleDrop(e) {
  // Reset drag state
  dragEnterCount = 0;
  highlightDropZone(false);

  const state = window.FPBState;
  if (!state.isConnected) {
    writeToOutput(
      `[ERROR] ${t('transfer.not_connected_hint', 'Not connected to device. Please connect first.')}`,
      'error',
    );
    return;
  }

  const dt = e.dataTransfer;

  // Check if we have items (for folder support)
  if (dt.items && dt.items.length > 0) {
    const entries = [];
    for (let i = 0; i < dt.items.length; i++) {
      const item = dt.items[i];
      if (item.webkitGetAsEntry) {
        const entry = item.webkitGetAsEntry();
        if (entry) entries.push(entry);
      }
    }

    if (entries.length > 0) {
      for (const entry of entries) {
        if (entry.isDirectory) {
          await uploadFolderEntry(entry, transferCurrentPath);
        } else if (entry.isFile) {
          const file = await getFileFromEntry(entry);
          if (file) await uploadDroppedFile(file);
        }
      }
      return;
    }
  }

  // Fallback to files (no folder support)
  const files = dt.files;
  if (files.length === 0) return;

  for (const file of files) {
    await uploadDroppedFile(file);
  }
}

/**
 * Get File object from FileEntry
 */
function getFileFromEntry(fileEntry) {
  return new Promise((resolve) => {
    fileEntry.file(resolve, () => resolve(null));
  });
}

/**
 * Read all entries from a directory entry
 */
function readDirectoryEntries(dirReader) {
  return new Promise((resolve) => {
    const entries = [];
    function readBatch() {
      dirReader.readEntries(
        (batch) => {
          if (batch.length === 0) {
            resolve(entries);
          } else {
            entries.push(...batch);
            readBatch(); // Continue reading (readEntries returns max 100 at a time)
          }
        },
        () => resolve(entries),
      );
    }
    readBatch();
  });
}

/**
 * Collect all files from a directory entry recursively
 * @returns {Promise<Array<{file: File, relativePath: string}>>}
 */
async function collectFilesFromEntry(entry, basePath = '') {
  const files = [];

  if (entry.isFile) {
    const file = await getFileFromEntry(entry);
    if (file) {
      files.push({ file, relativePath: basePath + entry.name });
    }
  } else if (entry.isDirectory) {
    const dirPath = basePath + entry.name + '/';
    const dirReader = entry.createReader();
    const entries = await readDirectoryEntries(dirReader);

    for (const childEntry of entries) {
      const childFiles = await collectFilesFromEntry(childEntry, dirPath);
      files.push(...childFiles);
    }
  }

  return files;
}

/**
 * Upload a folder entry to device
 */
async function uploadFolderEntry(dirEntry, remotePath) {
  const folderName = dirEntry.name;
  const targetPath =
    remotePath === '/' ? `/${folderName}` : `${remotePath}/${folderName}`;

  log.info(`Scanning folder: ${folderName}...`);

  // Collect all files first (only collect contents, not the root folder itself)
  const dirReader = dirEntry.createReader();
  const entries = await readDirectoryEntries(dirReader);

  const files = [];
  for (const childEntry of entries) {
    const childFiles = await collectFilesFromEntry(childEntry, '');
    files.push(...childFiles);
  }

  if (files.length === 0) {
    log.warn(`Folder is empty: ${folderName}`);
    // Still create the empty directory
    await createDeviceDirectory(targetPath);
    refreshDeviceFiles();
    return;
  }

  log.info(`Found ${files.length} files in ${folderName}`);

  // Upload folder
  await uploadFolderFiles(files, targetPath, folderName);
}

/**
 * Upload collected files to device with folder structure
 * @param {Array<{file: File, relativePath: string}>} files - Files to upload
 * @param {string} targetPath - Base target path on device
 * @param {string} folderName - Folder name for display
 */
async function uploadFolderFiles(files, targetPath, folderName) {
  const totalFiles = files.length;
  let uploadedFiles = 0;
  let totalBytes = files.reduce((sum, f) => sum + f.file.size, 0);
  let uploadedBytes = 0;
  const startTime = Date.now();

  // Track created directories to avoid duplicates
  const createdDirs = new Set();

  updateTransferProgress(
    0,
    t(
      'transfer.uploading_folder',
      'Uploading folder: {{uploaded}}/{{total}} files',
      { uploaded: 0, total: totalFiles },
    ),
  );
  updateTransferControls(true);

  for (const { file, relativePath } of files) {
    // Check if cancelled
    if (transferAbortController && transferAbortController.signal.aborted) {
      log.warn('Folder upload cancelled');
      hideTransferProgress();
      return;
    }

    const remoteFilePath = `${targetPath}/${relativePath}`;

    // Create parent directories if needed
    const parentDir = remoteFilePath.substring(
      0,
      remoteFilePath.lastIndexOf('/'),
    );
    if (parentDir && !createdDirs.has(parentDir)) {
      // Create all parent directories
      const parts = parentDir.split('/').filter((p) => p);
      let currentPath = '';
      for (const part of parts) {
        currentPath += '/' + part;
        if (!createdDirs.has(currentPath)) {
          await createDeviceDirectory(currentPath);
          createdDirs.add(currentPath);
        }
      }
    }

    // Upload file
    const fileStartBytes = uploadedBytes;
    try {
      const result = await uploadFileToDevice(
        file,
        remoteFilePath,
        (uploaded, total, percent, speed, eta, stats) => {
          const currentBytes = fileStartBytes + uploaded;
          const overallPercent = (currentBytes / totalBytes) * 100;
          const elapsed = (Date.now() - startTime) / 1000;
          const overallSpeed = elapsed > 0 ? currentBytes / elapsed : 0;
          const remainingBytes = totalBytes - currentBytes;
          const overallEta =
            overallSpeed > 0 ? remainingBytes / overallSpeed : 0;

          updateTransferProgress(
            overallPercent,
            t(
              'transfer.folder_progress',
              'Folder: {{uploaded}}/{{total}} files ({{percent}}%)',
              {
                uploaded: uploadedFiles,
                total: totalFiles,
                percent: overallPercent.toFixed(1),
              },
            ),
            overallSpeed,
            overallEta,
            stats,
          );
        },
      );

      if (result.success) {
        uploadedBytes += file.size;
        uploadedFiles++;
      } else if (result.cancelled) {
        log.warn('Folder upload cancelled');
        hideTransferProgress();
        return;
      } else {
        log.error(`Failed to upload ${relativePath}: ${result.error}`);
      }
    } catch (e) {
      log.error(`Upload error for ${relativePath}: ${e}`);
    }
  }

  hideTransferProgress();

  const elapsed = (Date.now() - startTime) / 1000;
  const avgSpeed = elapsed > 0 ? uploadedBytes / elapsed : 0;

  log.success(
    `Folder upload complete: ${folderName} (${uploadedFiles}/${totalFiles} files, ${formatSpeed(avgSpeed)})`,
  );

  refreshDeviceFiles();
}

/**
 * Format transfer stats for display
 */
function formatTransferStats(stats) {
  if (!stats) return '';
  // Fixed English labels: this is appended to English-only completion log
  // lines ("Upload/Download complete: ..."), so keep it locale-independent.
  const parts = [];
  if (stats.packet_loss_rate !== undefined && stats.packet_loss_rate > 0) {
    parts.push(`loss: ${stats.packet_loss_rate}%`);
  }
  if (stats.retry_count > 0) {
    parts.push(`retries: ${stats.retry_count}`);
  }
  if (stats.crc_errors > 0) {
    parts.push(`CRC errors: ${stats.crc_errors}`);
  }
  return parts.length > 0 ? ` [${parts.join(', ')}]` : '';
}

/**
 * Show transfer error alert dialog
 * @param {string} operation - 'Upload' or 'Download'
 * @param {string} fileName - File name
 * @param {string} error - Error message
 * @param {object} stats - Transfer statistics (optional)
 */
function showTransferErrorAlert(operation, fileName, error, stats) {
  const opText =
    operation === 'Upload'
      ? t('messages.upload_failed', 'Upload failed')
      : t('messages.download_failed', 'Download failed');
  let message = `${opText} "${fileName}":\n\n${error}`;
  if (stats) {
    const statParts = [];
    if (stats.retry_count > 0)
      statParts.push(
        `${t('messages.retries', 'Retries')}: ${stats.retry_count}`,
      );
    if (stats.crc_errors > 0)
      statParts.push(
        `${t('messages.crc_errors', 'CRC errors')}: ${stats.crc_errors}`,
      );
    if (stats.timeout_errors > 0)
      statParts.push(
        `${t('messages.timeout_errors', 'Timeout errors')}: ${stats.timeout_errors}`,
      );
    if (stats.packet_loss_rate > 0)
      statParts.push(
        `${t('messages.packet_loss', 'Packet loss')}: ${stats.packet_loss_rate}%`,
      );
    if (statParts.length > 0) {
      message += `\n\n${t('messages.transfer_stats', 'Transfer Statistics')}:\n${statParts.join('\n')}`;
    }
  }
  alert(message);
}

/**
 * Upload a dropped file
 */
async function uploadDroppedFile(file) {
  // Determine remote path
  let remotePath = transferCurrentPath;
  if (remotePath === '/') {
    remotePath = `/${file.name}`;
  } else {
    remotePath = `${remotePath}/${file.name}`;
  }

  log.info(`Starting upload: ${file.name} -> ${remotePath}`);
  updateTransferProgress(0, t('transfer.uploading', 'Uploading...'));
  updateTransferControls(true);

  try {
    const result = await uploadFileToDevice(
      file,
      remotePath,
      (uploaded, total, percent, speed, eta, stats) => {
        updateTransferProgress(
          percent,
          `${percent.toFixed(1)}% (${formatFileSize(uploaded)}/${formatFileSize(total)})`,
          speed,
          eta,
          stats,
        );
      },
    );

    hideTransferProgress();

    if (result.cancelled) {
      log.warn(`Upload cancelled: ${file.name}`);
    } else if (result.success) {
      const speedStr = result.avg_speed
        ? ` (${formatSpeed(result.avg_speed)})`
        : '';
      const statsStr = formatTransferStats(result.stats);
      log.success(`Upload complete: ${remotePath}${speedStr}${statsStr}`);
      // Wait for the list: it holds the device, the next upload would get a 409
      await refreshDeviceFiles();
    } else {
      log.error(`Upload failed: ${result.error}`);
      showTransferErrorAlert('Upload', file.name, result.error, result.stats);
    }
  } catch (e) {
    hideTransferProgress();
    log.error(`Upload error: ${e}`);
    showTransferErrorAlert('Upload', file.name, e.message || String(e));
  }
}

/**
 * Upload file to device (UI handler)
 */
async function uploadToDevice() {
  const state = window.FPBState;
  if (!state.isConnected) {
    log.error('Not connected');
    return;
  }

  // Create file input
  const input = document.createElement('input');
  input.type = 'file';
  input.multiple = true; // Allow multiple file selection
  input.onchange = async () => {
    const files = input.files;
    if (!files || files.length === 0) return;

    for (const file of files) {
      await uploadDroppedFile(file);
    }
  };
  input.click();
}

/**
 * Upload folder to device (UI handler)
 */
async function uploadFolderToDevice() {
  const state = window.FPBState;
  if (!state.isConnected) {
    log.error('Not connected');
    return;
  }

  // Create folder input
  const input = document.createElement('input');
  input.type = 'file';
  input.webkitdirectory = true;
  input.onchange = async () => {
    const files = input.files;
    if (!files || files.length === 0) return;

    // Group files by folder structure
    // webkitRelativePath gives us "folderName/subdir/file.txt"
    const fileMap = new Map(); // folderName -> [{file, relativePath}]

    for (const file of files) {
      const relativePath = file.webkitRelativePath;
      if (!relativePath) continue;

      const parts = relativePath.split('/');
      const folderName = parts[0];
      const fileRelativePath = parts.slice(1).join('/');

      if (!fileMap.has(folderName)) {
        fileMap.set(folderName, []);
      }
      fileMap.get(folderName).push({ file, relativePath: fileRelativePath });
    }

    // Upload each folder
    for (const [folderName, folderFiles] of fileMap) {
      const targetPath =
        transferCurrentPath === '/'
          ? `/${folderName}`
          : `${transferCurrentPath}/${folderName}`;
      await uploadFolderFiles(folderFiles, targetPath, folderName);
    }
  };
  input.click();
}

/**
 * Download file(s) from device (UI handler)
 * Supports multi-select with Ctrl+click
 */
async function downloadFromDevice() {
  const state = window.FPBState;
  if (!state.isConnected) {
    log.error('Not connected');
    return;
  }

  // Check if any directories are selected
  const selectedDirs = transferSelectedFiles.filter((f) => f.type === 'dir');
  if (selectedDirs.length > 0) {
    alert(
      t(
        'messages.folder_download_not_supported',
        'Folder download is not supported. Please select files only.',
      ),
    );
    return;
  }

  // Filter out directories, only download files
  const filesToDownload = transferSelectedFiles.filter((f) => f.type !== 'dir');

  if (filesToDownload.length === 0) {
    log.error('Please select file(s) to download');
    return;
  }

  // Download files one by one
  for (let i = 0; i < filesToDownload.length; i++) {
    const file = filesToDownload[i];
    const remotePath = file.path;
    const fileName = remotePath.split('/').pop();
    const progressPrefix =
      filesToDownload.length > 1 ? `[${i + 1}/${filesToDownload.length}] ` : '';

    log.info(`${progressPrefix}Starting download: ${remotePath}`);
    updateTransferProgress(
      0,
      `${progressPrefix}${t('transfer.downloading', 'Downloading {{name}}...', { name: fileName })}`,
    );
    updateTransferControls(true);

    try {
      const result = await downloadFileFromDevice(
        remotePath,
        (downloaded, total, percent, speed, eta, stats) => {
          updateTransferProgress(
            percent,
            `${progressPrefix}${percent.toFixed(1)}% (${formatFileSize(downloaded)}/${formatFileSize(total)})`,
            speed,
            eta,
            stats,
          );
        },
      );

      if (result.cancelled) {
        log.warn(`${progressPrefix}Download cancelled: ${fileName}`);
        break; // Stop downloading remaining files
      } else if (result.success && result.blob) {
        // Trigger browser download
        const url = URL.createObjectURL(result.blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = fileName;
        a.click();
        URL.revokeObjectURL(url);

        const speedStr = result.avg_speed
          ? ` (${formatSpeed(result.avg_speed)})`
          : '';
        const statsStr = formatTransferStats(result.stats);
        log.success(
          `${progressPrefix}Download complete: ${fileName}${speedStr}${statsStr}`,
        );
      } else {
        log.error(`${progressPrefix}Download failed: ${result.error}`);
        showTransferErrorAlert(
          'Download',
          fileName,
          result.error,
          result.stats,
        );
      }
    } catch (e) {
      log.error(`${progressPrefix}Download error: ${e}`);
      showTransferErrorAlert('Download', fileName, e.message || String(e));
    }
  }

  hideTransferProgress();
  updateTransferControls(false);
}

/**
 * Delete file from device (UI handler)
 */
async function deleteFromDevice() {
  const state = window.FPBState;
  if (!state.isConnected) {
    log.error('Not connected');
    return;
  }

  if (transferSelectedFiles.length === 0) {
    log.error('Please select a file to delete');
    return;
  }

  // Snapshot the selection: refreshDeviceFiles() at the end clears it, and
  // the loop awaits network calls during which the selection could change.
  const targets = transferSelectedFiles.slice();

  // Single confirmation for the whole batch, listing what will be removed.
  let confirmMsg;
  if (targets.length === 1) {
    const only = targets[0];
    const typeStr =
      only.type === 'dir'
        ? t('messages.directory', 'directory')
        : t('transfer.file', 'file');
    confirmMsg = `${t('messages.confirm_delete', 'Are you sure you want to delete')} ${typeStr}: ${only.path}?`;
  } else {
    const list = targets.map((f) => `  • ${f.path}`).join('\n');
    confirmMsg = `${t(
      'transfer.confirm_delete_multi',
      'Delete these {{count}} items?',
      { count: targets.length },
    )}\n\n${list}`;
  }
  if (!confirm(confirmMsg)) {
    return;
  }

  let succeeded = 0;
  let failed = 0;
  for (let i = 0; i < targets.length; i++) {
    const path = targets[i].path;
    const prefix = targets.length > 1 ? `[${i + 1}/${targets.length}] ` : '';
    log.info(`${prefix}Deleting: ${path}`);
    const result = await deleteDeviceFile(path);
    if (result.success) {
      succeeded++;
    } else {
      failed++;
      log.error(`${prefix}Delete failed: ${path}`);
    }
  }

  if (targets.length > 1) {
    log.info(`Delete finished: ${succeeded} succeeded, ${failed} failed`);
  }

  // Refresh once after the batch so the listing reflects all removals.
  if (succeeded > 0) {
    refreshDeviceFiles();
  }
}

/**
 * Create new directory on device (UI handler)
 */
async function createDeviceDir() {
  const state = window.FPBState;
  if (!state.isConnected) {
    log.error('Not connected');
    return;
  }

  const name = prompt(t('transfer.enter_dir_name', 'Enter directory name:'));
  if (!name) return;

  let path = transferCurrentPath;
  if (path === '/') {
    path = `/${name}`;
  } else {
    path = `${path}/${name}`;
  }

  const result = await createDeviceDirectory(path);
  if (result.success) {
    refreshDeviceFiles();
  }
}

/**
 * Rename file or directory on device (UI handler)
 */
async function renameOnDevice() {
  const state = window.FPBState;
  if (!state.isConnected) {
    log.error('Not connected');
    return;
  }

  if (transferSelectedFiles.length === 0) {
    log.error('Please select a file or directory to rename');
    return;
  }

  // Use first selected item for rename
  const selectedFile = transferSelectedFiles[0];
  const oldPath = selectedFile.path;
  const oldName = oldPath.split('/').pop();
  const parentPath = oldPath.substring(0, oldPath.lastIndexOf('/')) || '/';

  const newName = prompt(
    t('transfer.enter_new_name', 'Enter new name:'),
    oldName,
  );
  if (!newName || newName === oldName) return;

  const newPath =
    parentPath === '/' ? `/${newName}` : `${parentPath}/${newName}`;

  const result = await renameDeviceFile(oldPath, newPath);
  if (result.success) {
    refreshDeviceFiles();
  }
}

/* ===========================
   EXPORTS
   =========================== */
window.listDeviceDirectory = listDeviceDirectory;
window.statDeviceFile = statDeviceFile;
window.createDeviceDirectory = createDeviceDirectory;
window.deleteDeviceFile = deleteDeviceFile;
window.renameDeviceFile = renameDeviceFile;
window.uploadFileToDevice = uploadFileToDevice;
window.downloadFileFromDevice = downloadFileFromDevice;
window.refreshDeviceFiles = refreshDeviceFiles;
window.readTransferRefusal = readTransferRefusal;
window.isTransferStream = isTransferStream;
window.selectDeviceFile = selectDeviceFile;
window.uploadToDevice = uploadToDevice;
window.uploadFolderToDevice = uploadFolderToDevice;
window.downloadFromDevice = downloadFromDevice;
window.deleteFromDevice = deleteFromDevice;
window.renameOnDevice = renameOnDevice;
window.showTransferContextMenu = showTransferContextMenu;
window.hideTransferContextMenu = hideTransferContextMenu;
window.transferContextAction = transferContextAction;
window.openDeviceEntry = openDeviceEntry;
window.previewDeviceImage = previewDeviceImage;
window._isImageFile = _isImageFile;
window._isLvglBinFile = _isLvglBinFile;
window.convertLvglToPng = convertLvglToPng;
window._isTextFile = _isTextFile;
window._getAceMode = _getAceMode;
window.openDeviceTextFile = openDeviceTextFile;
window.saveDeviceTextFile = saveDeviceTextFile;
window.downloadTextFileLocal = downloadTextFileLocal;
window.confirmLargeFile = confirmLargeFile;
window.updateTabDirtyState = updateTabDirtyState;
window.TEXT_FILE_SIZE_LIMIT = TEXT_FILE_SIZE_LIMIT;
window.refreshTextFileTab = refreshTextFileTab;
window.refreshPreviewTab = refreshPreviewTab;
window.handleDeviceFileKeydown = handleDeviceFileKeydown;
window.createDeviceDir = createDeviceDir;
window.updateTransferProgress = updateTransferProgress;
window.hideTransferProgress = hideTransferProgress;
window.formatSpeed = formatSpeed;
window.formatETA = formatETA;
window.formatFileSize = formatFileSize;
window.formatTransferStats = formatTransferStats;
// CRC verification
window.showCrcWarning = showCrcWarning;
window.showCrcError = showCrcError;
// Cancel
window.cancelTransfer = cancelTransfer;
window.isTransferInProgress = isTransferInProgress;
window.updateTransferControls = updateTransferControls;
// Drag and drop
window.initTransferDragDrop = initTransferDragDrop;
window.preventDefaults = preventDefaults;
window.highlightDropZone = highlightDropZone;
window.handleDragEnter = handleDragEnter;
window.handleDragLeave = handleDragLeave;
window.handleDragOver = handleDragOver;
window.handleDrop = handleDrop;
window.uploadDroppedFile = uploadDroppedFile;
window.resetDragState = resetDragState;
window.showTransferErrorAlert = showTransferErrorAlert;
// Folder upload helpers
window.getFileFromEntry = getFileFromEntry;
window.readDirectoryEntries = readDirectoryEntries;
window.collectFilesFromEntry = collectFilesFromEntry;
window.uploadFolderEntry = uploadFolderEntry;
window.uploadFolderFiles = uploadFolderFiles;
// Shift multi-select anchor
window.transferLastSelectedItem = null;
Object.defineProperty(window, 'transferLastSelectedItem', {
  get: () => transferLastSelectedItem,
  set: (v) => {
    transferLastSelectedItem = v;
  },
});
Object.defineProperty(window, 'transferSelectedFiles', {
  get: () => transferSelectedFiles,
  set: (v) => {
    transferSelectedFiles = v;
  },
});
