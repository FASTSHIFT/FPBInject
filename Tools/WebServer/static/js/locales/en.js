/*========================================
  FPBInject Workbench - English Translations
  ========================================*/

window.i18nResources = window.i18nResources || {};
window.i18nResources['en'] = {
  translation: {
    // Sidebar sections
    sidebar: {
      connection: 'CONNECTION',
      config: 'CONFIG',
      file_transfer: 'FILE TRANSFER',
      quick_commands: 'QUICK COMMANDS',
    },

    // Config groups
    config: {
      groups: {
        connection: 'Connection',
        project: 'Project Paths',
        inject: 'Injection',
        transfer: 'Transfer',
        logging: 'Logging',
        tools: 'Analysis Tools',
        ui: 'User Interface',
      },
      // Config item labels
      labels: {
        elf_path: 'ELF Path',
        compile_commands_path: 'Compile DB',
        toolchain_path: 'Toolchain',
        patch_mode: 'Inject Mode',
        auto_compile: 'Auto Inject on Save',
        watch_dirs: 'Watch Directories',
        upload_chunk_size: 'Upload Chunk Size',
        download_chunk_size: 'Download Chunk Size',
        serial_tx_fragment_size: 'TX Fragment',
        serial_tx_fragment_delay: 'TX Fragment Delay',
        transfer_max_retries: 'Max Retries',
        wakeup_shell_cnt: 'Wakeup Count',
        log_file_path: 'Log Path',
        log_file_enabled: 'Record Serial Logs',
        log_file_append: 'Append Mode',
        log_file_timestamp: 'Record Timestamp',
        serial_echo_enabled: 'Serial TX Echo',
        external_gdb_port: 'External GDB Port',
        ghidra_path: 'Ghidra Path',
        enable_decompile: 'Enable Decompilation',
        ui_theme: 'Theme',
        ui_language: 'Language',
      },
      copy_gdb_command: 'Copy GDB command',
      // Config option values
      options: {
        dark: 'Dark',
        light: 'Light',
      },
    },

    // Connection panel
    connection: {
      port: 'Port',
      baudrate: 'Baud Rate',
      baudrate_custom: 'Custom',
      connect: 'Connect',
      disconnect: 'Disconnect',
      connecting: 'Connecting...',
      advanced_settings: 'Advanced Settings',
      data_bits: 'Data Bits',
      parity: 'Parity',
      stop_bits: 'Stop Bits',
      flow_control: 'Flow Control',
      dtr_on_connect_hint: 'Assert on connect',
      rts_on_connect_hint: 'Assert on connect',
      parity_none: 'None',
      parity_even: 'Even',
      parity_odd: 'Odd',
      parity_mark: 'Mark',
      parity_space: 'Space',
      flow_none: 'None',
      status: {
        connected: 'Connected',
        disconnected: 'Disconnected',
      },
    },

    // Buttons
    buttons: {
      inject: 'Inject',
      browse: 'Browse',
      save: 'Save',
      cancel: 'Cancel',
      clear: 'Clear',
      refresh: 'Refresh',
      add: 'Add',
      remove: 'Remove',
    },

    // Tabs
    tabs: {
      symbols: 'SYMBOLS',
      output: 'OUTPUT',
      serial: 'SERIAL',
    },

    // Panels
    panels: {
      fpb_slots: 'FPB SLOTS',
      slot_empty: 'Empty',
      no_symbols: 'No symbols loaded',
      search_min_chars: 'Enter at least 2 characters',
      no_symbols_found: 'No symbols found',
      no_symbols_at_addr: 'No symbols found at this address',
      search_error: 'Error: {{message}}',
      memory_not_available: 'Memory info not available',
      click_refresh: "Click 'Refresh' to load files",
      search_placeholder: 'Search by name or address',
    },

    // Symbol viewer
    symbols: {
      searching: 'Searching...',
      reading: 'Reading...',
      writing: 'Writing...',
      bss_no_init: 'No initial value (.bss) — read from device to view',
      read_only: 'Read-Only',
      read_write: 'Read-Write',
      address: 'Address',
      size: 'Size',
      bytes: 'bytes',
      section: 'Section',
      raw_hex: 'Raw Hex',
      read_from_device: 'Read from Device',
      write_to_device: 'Write to Device',
      last_read: 'Last read',
      written_at: 'Written at',
      error: 'Error',
      needs_device_read: 'needs device read',
      auto_read: 'Auto',
      auto_read_hint: 'Toggle periodic auto-read',
      auto_read_interval_hint: 'Auto-read interval (ms)',
      pointer_value: 'Points to',
      pointer_raw: 'pointer',
      deref_pointer: 'Dereference',
      reading_symbol: 'Reading {{name}}...',
      reading_symbol_size: 'Reading {{name}} ({{size}} bytes)...',
      reading_progress: 'Reading {{name}} {{percent}}%',
      loading_symbol: 'Loading {{name}}...',
      save_to_file: 'Save',
      view_disassembly: 'View Disassembly',
      create_patch: 'Create Patch',
      view_value: 'View Value',
      copy_name: 'Copy Name',
      copy_address: 'Copy Address',
    },

    // Inline value editing
    inline_edit: {
      empty_value: 'Empty value',
      invalid_bool: 'Expected true/false',
      invalid_float: 'Invalid float',
      invalid_number: 'Invalid number',
      overflow: 'Overflow: {{min}} ~ {{max}}',
      encode_error: 'Encode error: {{msg}}',
      write_failed: 'Write failed',
    },

    // Watch expressions
    watch: {
      title: 'WATCH',
      add_placeholder: 'Add expression...',
      refresh_all: 'Refresh All',
      clear_all: 'Clear All',
      collapse_all: 'Collapse All',
      auto_off: 'Off',
      no_watches: 'No watch expressions',
      add_tooltip: 'Add',
      refresh_tooltip: 'Refresh',
      remove_tooltip: 'Remove',
      deref_tooltip: 'Dereference',
    },

    // Status bar
    // Status bar
    statusbar: {
      ready: 'Ready',
      starting: 'Starting...',
      compiling: 'Compiling...',
      injecting: 'Injecting...',
      detecting: 'Detecting changes...',
      generating: 'Generating patch...',
      auto_inject_complete: 'Auto-inject complete!',
      auto_inject_failed: 'Auto-inject failed!',
      connected: 'Connected',
      disconnected: 'Disconnected',
      watcher_off: 'Watcher: Off',
      watcher_on: 'Watcher: On',
      slot: 'Slot: {{slot}}',
      uploading: 'Uploading... {{uploaded}}/{{total}} bytes ({{percent}}%)',
      complete: 'Complete!',
      failed: 'Failed!',
      cancelled: 'Cancelled',
      decompiling_start: 'Starting decompilation...',
      analyzing_elf: 'Analyzing ELF (first time)...',
      decompiling_func: 'Decompiling function...',
      gdb_server: 'GDB :{{port}}',
      gdb_server_title: 'External GDB RSP Server',
    },

    // Messages
    messages: {
      // Device detection messages
      not_connected: 'Not connected to device',
      ping_success: 'Device Detected',
      device_responding: 'Device is responding',
      ping_failed: 'Device Detection Failed',
      device_not_responding: 'Device is not responding',
      error: 'Error',
      // Device info messages
      device_info_success: 'Device Info Retrieved',
      device_info_failed: 'Failed to Get Device Info',
      build_time: 'Build Time',
      memory_used: 'Memory Used',
      slots_used: 'Slots Used',
      firmware_version: 'Firmware',
      fpb_detail: 'FPB',
      file_transfer: 'File Transfer',
      exec_support: 'Exec',
      unknown_error: 'Unknown error',
      // Build time mismatch
      build_time_mismatch: 'Build Time Mismatch',
      build_time_mismatch_desc:
        'The device firmware and ELF file have different build times.',
      build_time_mismatch_warn:
        'This may cause injection to fail or behave unexpectedly.',
      device_firmware: 'Device firmware',
      elf_file: 'ELF file',
      build_time_mismatch_hint:
        'Please ensure the ELF file matches the firmware running on the device.',
      // Version mismatch
      version_mismatch: 'Version Mismatch',
      version_mismatch_desc:
        'The device firmware and host tool have different versions. There may be compatibility issues.',
      host_tool: 'Host tool',
      // Backend disconnection
      backend_disconnected: 'Backend server has disconnected.',
      backend_restart_hint: 'Please restart the server and refresh the page.',
      // CRC errors
      crc_verification_failed: 'CRC Verification Failed!',
      file_may_be_corrupted: 'The transferred file may be corrupted.',
      // Transfer errors
      upload_failed: 'Upload failed',
      download_failed: 'Download failed',
      folder_download_not_supported:
        'Folder download is not supported. Please select files only, or package the folder before downloading.',
      transfer_stats: 'Transfer Statistics',
      retries: 'Retries',
      crc_errors: 'CRC errors',
      timeout_errors: 'Timeout errors',
      packet_loss: 'Packet loss',
      // Delete confirmation
      confirm_delete: 'Are you sure you want to delete',
      directory: 'directory',
      // Injection failures
      injection_failed_count: '{{count}} injection(s) failed!',
      failed_functions: 'Failed functions',
      slots_full_hint: 'This may be due to FPB Slots being full.',
      clear_slots_hint:
        'Please clear some Slots in DEVICE INFO panel and try again.',
      auto_generated_patch_preview: 'Auto-generated patch (read-only preview)',
      // Serial test
      serial_test_complete: 'Test Complete',
      serial_test_failed: 'Throughput test failed',
      apply_recommended_size: 'Apply recommended parameters?',
      fragment_detected_hint:
        'Serial TX data loss detected (PC → Device). To maintain reliability, transmissions will be split into {{size}}B segments with {{delay}}ms intervals. Consider optimizing the UART driver for better throughput.',
      // ELF watcher
      elf_file_changed: 'ELF file "{{fileName}}" has changed.',
      reload_symbols_now: 'Reload symbols now?',
      // Slot warnings
      all_slots_occupied: 'All {{count}} FPB Slots are occupied!',
      current_slots: 'Current slots',
      clear_slots_before_inject: 'Please clear some slots before injecting.',
      use_clear_all_hint:
        'Use "Clear All" button or click ✕ on individual slots.',
      click_ok_to_open_device: 'Click OK to open Device Info panel.',
      slot_occupied_by: 'Slot {{slot}} is already occupied by "{{func}}".',
      overwrite_slot: 'Do you want to overwrite it?',
      // Clear all slots
      confirm_clear_all_slots: 'Are you sure you want to clear all FPB slots?',
      unpatch_all_warning: 'This will unpatch all injected functions.',
      // Reinject
      no_inject_cache: 'No injection cache available',
      confirm_reinject: 'Re-inject {{count}} file(s)?',
      reinject_partial: 'Re-injection: {{success}} succeeded, {{fail}} failed',
      // Connection diagnostics
      diag_permission_denied: 'Serial port permission denied',
      diag_permission_denied_hint:
        'Run: sudo usermod -aG dialout $USER\nThen log out and log back in.',
      diag_device_not_found: 'Device not found',
      diag_device_not_found_hint:
        'Check if the USB cable is connected, then click Refresh.',
      diag_device_busy: 'Serial port is busy',
      diag_device_busy_hint:
        'Close other serial tools (minicom, screen, PuTTY, etc.) and retry.',
      diag_device_no_response_hint:
        'Check if the correct device is connected and the baud rate matches the firmware.',
    },

    // Modals
    modals: {
      file_browser: 'File Browser',
      go: 'Go',
      select: 'Select',
    },

    // Editor
    editor: {
      slot: 'SLOT',
      no_file_open: 'No file open',
    },

    // Quick Commands
    quick_commands: {
      new_command: 'New Command',
      edit_command: 'Edit Command',
      single_command: 'Single Command',
      command_macro: 'Command Macro',
      name: 'Name',
      name_placeholder: 'e.g. ps -A',
      command: 'Command',
      command_placeholder: 'e.g. ps -A',
      append_newline: 'Append newline (\\n)',
      steps: 'Steps',
      add_step: 'Add Step',
      group: 'Group',
      no_group: 'No Group',
      new_group: '+ New Group...',
      group_name_placeholder: 'Group name',
      test_run: 'Test Run',
      execute: 'Execute',
      more: 'More',
      drag_to_reorder: 'Drag to reorder',
      remove: 'Remove',
      edit: 'Edit',
      duplicate: 'Duplicate',
      delete: 'Delete',
      move_to_group: 'Move to Group...',
      import: 'Import Commands...',
      export: 'Export All...',
      clear_all: 'Clear All',
      empty: 'No commands yet',
      unnamed: 'Command',
      unnamed_macro: 'Macro',
      macro_summary: 'Total: {{count}} commands, ~{{seconds}}s',
      confirm_delete: 'Delete "{{name}}"?',
      confirm_clear: 'Delete all {{count}} commands?',
      nothing_to_export: 'No commands to export',
      invalid_format: 'Invalid file format',
      import_error: 'Failed to import: ',
      imported_count: 'Imported {{count}} commands',
      move_prompt: 'Enter group name (empty to ungroup):',
      rename_group: 'Rename Group',
      delete_group: 'Delete Group',
      confirm_delete_group:
        'Delete group "{{name}}"? Commands will be ungrouped.',
      rename_prompt: 'Enter new group name:',
      new_group_prompt: 'Enter new group name:',
      drag_command: 'Drag to reorder',
      export_title: 'Export Commands',
      export_btn: 'Export',
      import_title: 'Import Commands',
      import_btn: 'Import',
      select_all: 'Select All',
      selected_count: 'Selected: {{selected}} / {{total}} commands',
      ungrouped: '(Ungrouped)',
      nothing_to_import: 'No commands to import',
      conflict_skip: 'Skip',
      conflict: 'Conflict',
      conflict_overwrite: 'Overwrite',
      conflict_strategy: 'Conflict strategy:',
      strategy_per_item: 'Ask per item',
      strategy_skip_all: 'Skip all duplicates',
      strategy_overwrite_all: 'Overwrite all duplicates',
      import_summary: 'New: {{new}}  Conflicts: {{conflicts}}  Skip: {{skip}}',
    },

    // Transfer
    transfer: {
      file: 'File',
      folder: 'Folder',
      download: 'Download',
      loading: 'Loading...',
      error_list: 'Error: {{message}}',
      failed_to_list: 'Failed to list',
      no_files: 'No files',
      eta: 'ETA: {{time}}',
      loss: 'Loss: {{rate}}%',
      retries_count: 'Retries: {{count}}',
      not_connected_hint: 'Not connected to device. Please connect first.',
      uploading: 'Uploading...',
      uploading_folder: 'Uploading folder: {{uploaded}}/{{total}} files',
      folder_progress: 'Folder: {{uploaded}}/{{total}} files ({{percent}}%)',
      downloading: 'Downloading {{name}}...',
      enter_dir_name: 'Enter directory name:',
      enter_new_name: 'Enter new name:',
      open_item: 'Open',
      upload_file: 'Upload File',
      upload_folder: 'Upload Folder',
      download_file: 'Download',
      preview_image: 'Preview Image',
      new_folder: 'New Folder',
      rename_item: 'Rename',
      delete_item: 'Delete',
      create_dir_failed: 'Create directory failed: {{error}}',
      delete_failed: 'Delete failed: {{error}}',
      confirm_delete_multi: 'Delete these {{count}} items?',
      rename_failed: 'Rename failed: {{error}}',
      // Text editor
      open_as_text: 'Open as Text',
      large_file_message:
        'File "{{name}}" ({{size}}) is too large for in-browser editing.\nDownload and edit locally instead?',
      force_open_confirm:
        'Open "{{name}}" ({{size}}) in browser anyway?\nThis may be slow.',
      unsaved_changes: 'File {{name}} has unsaved changes. Discard?',
      save_to_device: 'Save to device (Ctrl+S)',
      download_to_pc: 'Download to PC',
      icu_not_installed:
        'The "icu" tool is required to preview LVGL images but is not installed.\nOpen the installation page?',
    },

    // Device
    device: {
      ping: 'Ping Device',
      info: 'Get Info',
      test: 'Throughput Test',
      clear_all: 'Clear All',
      reinject: 'Re-inject',
      slot_n: 'Slot {{n}}',
      slot_auto: 'Auto',
      fpb_v2_only: 'FPB v2 only',
      fpb_v2_required: 'This slot requires FPB v2 hardware',
      bytes: 'Bytes',
      used: 'Used',
    },

    // Tooltips
    tooltips: {
      // Activity bar
      activity_connection: 'Connection',
      activity_device: 'Device Info',
      activity_transfer: 'File Transfer',
      activity_symbols: 'Symbols',
      activity_config: 'Configuration',
      activity_quick_commands: 'Quick Commands',
      activity_watch: 'Watch',
      more_actions: 'More Actions',
      // Device
      ping: 'Detect if device is connected and responsive',
      info: 'Get device FPB hardware information',
      test_serial: 'Test serial throughput to find max transfer size',
      reinject: 'Re-inject all cached files',
      clear_all: 'Clear all FPB slots',
      clear_slot: 'Clear slot',
      cancel_injection: 'Cancel injection',
      click_to_disable: 'Click to disable patch',
      click_to_enable: 'Click to enable patch',
      toggle_enable: 'Toggle patch enable/disable',
      reinject_all: 'Re-inject all ({{count}} files)',
      slot_original: 'Original',
      slot_target: 'Target',
      slot_code_size: 'Code size',
      slot_status: 'Status',
      slot_on: 'ON',
      slot_off: 'OFF',
      // Terminal
      pause: 'Pause',
      resume: 'Resume',
      // Symbols
      symbols_hint: 'Click: view; Double-click: patch/value; Right-click: menu',
      // Transfer
      upload_file: 'Upload files to device',
      upload_folder: 'Upload folder to device',
      download_file: 'Download selected file',
      rename_file: 'Rename selected file',
      cancel_transfer: 'Cancel transfer',
      // Terminal
      pause: 'Pause',
      // Theme
      toggle_theme: 'Toggle Theme',
      // Config items
      elf_path:
        'Path to the compiled ELF file for symbol lookup and disassembly',
      compile_commands_path:
        'Path to compile_commands.json for accurate compile flags',
      toolchain_path: 'Path to cross-compiler toolchain bin directory',
      patch_mode:
        'Trampoline: Use code trampoline (FPB v1 only)\nDebugMonitor: Use DebugMonitor exception (FPB v1/v2)\nDirect: Direct code replacement (FPB v1 only)\nNote: FPB v2 only supports DebugMonitor mode, will auto-switch',
      auto_compile:
        'Automatically compile and inject when source files are saved',
      watch_dirs: 'Directories to watch for file changes',
      upload_chunk_size:
        'Size of each uploaded data block. Use "Throughput Test" for auto-configuration instead of manual tuning.',
      download_chunk_size:
        'Size of each downloaded data block. Use "Throughput Test" for auto-configuration instead of manual tuning.',
      serial_tx_fragment_size:
        'TX fragment size for serial commands (bytes). 0 = disabled. Workaround for slow serial drivers.',
      serial_tx_fragment_delay:
        'Delay between TX fragments. Only used when TX Fragment > 0.',
      transfer_max_retries:
        'Maximum retry attempts for file transfer and exec when a request is damaged or lost (CRC mismatch, no response).',
      wakeup_shell_cnt:
        'Number of newlines to send before the first fl command on a connection to wake up shell.',
      log_file_path: 'Path to save serial logs',
      log_file_enabled: 'Record serial communication logs to file',
      log_file_append: 'Append to existing log file instead of truncating',
      log_file_timestamp: 'Add timestamp prefix to each log line',
      serial_echo_enabled: 'Echo TX commands to SERIAL panel (for debugging)',
      ghidra_path:
        'Path to Ghidra installation directory (containing support/analyzeHeadless)',
      enable_decompile:
        'Enable decompilation when creating patch templates (requires Ghidra)',
      ui_theme: 'UI color theme',
      ui_language: 'UI display language',
    },

    // Tutorial
    tutorial: {
      next: 'Next',
      prev: 'Previous',
      skip: 'Skip',
      skip_all: 'Skip All',
      finish: 'Get Started',
      step_of: '{{current}} / {{total}}',
      btn_title: 'Tutorial',
      btn_label: 'Tutorial',

      welcome_title: 'Welcome to FPBInject Workbench',
      welcome_desc:
        'An ARM Cortex-M runtime code injection tool based on FPB hardware.<br><br>This guide will show you where to find all the features.',

      appearance_title: 'Language & Theme',
      appearance_desc: 'First, choose your preferred language and theme.',
      appearance_language: 'Language',
      appearance_language_desc:
        'Switch the interface language from the dropdown.',
      appearance_theme: 'Theme',
      appearance_theme_desc: 'Choose between dark and light theme.',

      connection_title: 'Serial Connection',
      connection_desc:
        'The Connection section lets you connect to your device via serial port.',
      connection_port: 'Serial Port',
      connection_port_desc:
        'Select your device port from the dropdown. Click refresh to scan for new ports.',
      connection_baudrate: 'Baud Rate',
      connection_baudrate_desc: 'Set the communication speed.',
      connection_connect: 'Connect Button',
      connection_connect_desc:
        'Click to establish connection with your device.',

      device_title: 'Hot Patch',
      device_desc:
        'The Device section shows information about your connected device.',
      device_info: 'Device Info',
      device_info_desc:
        'View device status, FPB hardware capabilities, and active patches.',
      device_ping: 'Ping Device',
      device_ping_desc:
        'Test device responsiveness and check connection health.',
      device_slots: 'FPB Slots',
      device_slots_desc:
        'See available and used FPB comparator slots for patching.',

      quickcmd_title: 'Quick Commands',
      quickcmd_desc:
        'Quick commands let you send serial commands or execute macros.',
      quickcmd_feature_single: 'Single Command',
      quickcmd_feature_single_desc:
        'Send a serial command instantly to your device.',
      quickcmd_feature_macro: 'Macro',
      quickcmd_feature_macro_desc:
        'Execute a sequence of commands with configurable delays.',
      quickcmd_add: 'Add Commands',
      quickcmd_add_desc:
        'Create custom commands and organize them for quick access.',

      transfer_title: 'File Transfer',
      transfer_desc:
        'The Transfer section handles file operations with your device.',
      transfer_upload: 'Upload Files',
      transfer_upload_desc:
        'Send files from your computer to the device filesystem.',
      transfer_download: 'Download Files',
      transfer_download_desc:
        'Retrieve files from the device to your local system.',
      transfer_browse: 'Browse Filesystem',
      transfer_browse_desc:
        'Navigate device directories and manage files remotely.',

      symbols_title: 'Symbol Analysis',
      symbols_desc: 'The Symbols section helps you analyze firmware functions.',
      symbols_search: 'Search Functions',
      symbols_search_desc:
        'Find functions in your ELF firmware by name pattern.',
      symbols_disasm: 'Disassembly',
      symbols_disasm_desc: 'View assembly instructions for selected functions.',
      symbols_decompile: 'Decompile',
      symbols_decompile_desc:
        'Generate pseudo-C code using Ghidra for better understanding.',

      watch_title: 'Watch Expressions',
      watch_desc:
        'The Watch section lets you monitor C/C++ variables and expressions on the device in real time.',
      watch_add_expr: 'Add Expression',
      watch_add_expr_desc:
        'Type a C/C++ symbol name or cast expression (e.g. <code>g_counter</code>, <code>*(struct cfg *)0x20001000</code>).',
      watch_live_value: 'Live Value',
      watch_live_value_desc:
        'View decoded values, struct fields, and pointer targets read from device memory.',
      watch_refresh: 'Refresh',
      watch_refresh_desc:
        'Click Refresh All to re-read all watched values from the device.',

      config_title: 'Configuration',
      config_desc: 'The Configuration section contains all workbench settings.',
      config_ui: 'UI Settings',
      config_ui_desc: 'Language, theme, and interface preferences.',
      config_project: 'Project Paths',
      config_project_desc: 'ELF firmware file and compile database locations.',
      config_inject: 'Injection Settings',
      config_inject_desc: 'Patch mode, file watch, and auto-injection options.',
      config_more: 'More Options',
      config_more_desc: 'Serial, terminal, logging, and advanced settings.',
      config_autoinject_title: 'How Auto-Inject Works',
      config_autoinject_desc:
        'When enabled, the system monitors file changes in your specified watch directories. Any file containing the <code>/* FPB_INJECT */</code> marker will be automatically compiled and injected into the device at runtime via FPB hardware, replacing the original function without reflashing.',
      config_autoinject_example: 'Example patch file:',
      config_hint: 'Expand each section to configure settings.',

      complete_title: 'Tutorial Complete!',
      complete_desc: 'You now know where to find all the features.',
      complete_configured: 'Visited',
      complete_skipped: 'Skipped',
      complete_hint:
        'Click the 🎓 button in the title bar to restart this tutorial anytime.',

      // Gate messages
      gate_connection:
        '⏳ Please connect to your device using the sidebar, then click Next.',
      gate_connection_ok: '✅ Device connected successfully!',
      gate_device:
        '⏳ Please click "Throughput Test" to optimize serial transfer parameters.',
      gate_device_ok: '✅ Throughput test completed!',
      gate_transfer:
        '⏳ Please click "Refresh" in the Transfer section to load the file list.',
      gate_transfer_ok: '✅ File list loaded successfully!',
      gate_config:
        '⏳ Please fill in ELF path, compile database, toolchain, add watch directories, and enable auto-inject.',
      gate_config_ok: '✅ All configuration fields are set!',
      gate_config_elf: 'ELF Path',
      gate_config_compiledb: 'Compile Database',
      gate_config_toolchain: 'Toolchain',
      gate_config_watchdirs: 'Watch Directories',
      gate_config_autoinject: 'Auto-Inject',

      // Hello inject steps
      hello_search_title: 'Search Target Function',
      hello_search_desc: 'Experience a real injection workflow.',
      hello_search_input: 'Search Symbol',
      hello_search_input_desc: 'Search box: <code>fl_hello</code> → Enter',
      hello_search_result: 'View Results',
      hello_search_result_desc: 'List shows function address and name',
      hello_search_dblclick: 'Double-Click to Patch',
      hello_search_dblclick_desc:
        'Double-click symbol → auto-generate patch template',
      gate_hello_search:
        'Search <code>fl_hello</code> → double-click to create patch',
      gate_hello_search_ok: '✅ Patch tab created!',

      hello_inject_title: 'Edit & Inject Patch',
      hello_inject_desc: 'Modify the code and click inject.',
      hello_inject_edit: 'Edit Code',
      hello_inject_edit_desc: 'Change the <code>fl_println</code> string',
      hello_inject_run: 'Click Inject',
      hello_inject_run_desc: 'Toolbar → Inject button',
      gate_hello_inject: 'Click the flashing Inject button',
      gate_hello_inject_ok: '✅ Injection successful!',

      gate_hello_verify: 'Switch to Serial terminal tab',
      gate_hello_verify_ok: '✅ Serial terminal active!',

      hello_verify_title: 'Verify Injection',
      hello_verify_desc: 'Send command to verify injection effect.',
      hello_verify_send_cmd: 'Send Command',
      hello_verify_send_cmd_desc:
        'Serial terminal: <code>fl -c hello</code> → Enter',
      hello_verify_check_output: 'Check Output',
      hello_verify_check_output_desc: 'Output should show injected message',

      hello_unpatch_title: 'Unpatch',
      hello_unpatch_desc: 'Remove injection and restore original function.',
      hello_unpatch_click: 'Click ✕ to Unpatch',
      hello_unpatch_click_desc: 'Device panel → click slot ✕ button',
      hello_unpatch_verify: 'Verify Restore',
      hello_unpatch_verify_desc:
        'Send <code>fl -c hello</code> again to verify',
      gate_hello_unpatch: 'Click slot ✕ button to unpatch',
      gate_hello_unpatch_ok: '✅ Unpatch complete!',
      hello_unpatch_hint:
        'This is the complete FPB runtime code injection workflow — replace any function without reflashing!',
    },

    // WebSerial (browser-only) build
    webserial: {
      pick_port: 'Add a serial port',
      forget_port: 'Forget this port',
      no_ports: 'No serial ports detected. Click + to add one.',
      open_elf: 'Open ELF',
      close_elf: 'Close the ELF file',
      no_elf: 'No ELF loaded',
      elf_error: 'Cannot read the ELF file',
      no_inject:
        'Code injection needs the FPBInject server (compiler). The WebSerial build can view and edit memory only.',
      badge_title:
        'Browser-only build: the page talks to the serial port itself',
      unsupported:
        'This browser has no Web Serial API. Open the page in Chrome or Edge (version 137 or later) over HTTPS or localhost.',
      starting:
        'Starting the FPBInject backend in the browser (first visit downloads about 7 MB)...',
      start_failed: 'The backend could not start in this browser',
    },
  },
};
