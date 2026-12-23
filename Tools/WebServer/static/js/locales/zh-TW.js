/*========================================
  FPBInject Workbench - 繁體中文翻譯
  ========================================*/

window.i18nResources = window.i18nResources || {};
window.i18nResources['zh-TW'] = {
  translation: {
    // 側邊欄
    sidebar: {
      connection: '連線',
      config: '設定',
      file_transfer: '檔案傳輸',
      quick_commands: '快捷指令',
    },

    // 設定組
    config: {
      groups: {
        connection: '連線',
        project: '專案路徑',
        inject: '注入',
        transfer: '傳輸',
        logging: '日誌',
        tools: '分析工具',
        ui: '使用者介面',
      },
      // 設定項標籤
      labels: {
        elf_path: 'ELF 路徑',
        compile_commands_path: '編譯資料庫',
        toolchain_path: '工具鏈',
        patch_mode: '注入模式',
        auto_compile: '儲存時自動注入',
        watch_dirs: '監視目錄',
        upload_chunk_size: '上傳區塊大小',
        download_chunk_size: '下載區塊大小',
        serial_tx_fragment_size: '傳送分片大小',
        serial_tx_fragment_delay: '傳送分片延遲',
        transfer_max_retries: '最大重試次數',
        wakeup_shell_cnt: '喚醒次數',
        log_file_path: '日誌路徑',
        log_file_enabled: '記錄串列埠日誌',
        log_file_append: '追加模式',
        log_file_timestamp: '記錄時間戳',
        serial_echo_enabled: '串列埠傳送回顯',
        external_gdb_port: '外部 GDB 連接埠',
        ghidra_path: 'Ghidra 路徑',
        enable_decompile: '啟用反編譯',
        ui_theme: '主題',
        ui_language: '語言',
      },
      copy_gdb_command: '複製 GDB 命令',
      // 配置選項值
      options: {
        dark: '深色',
        light: '淺色',
      },
    },

    // 連線面板
    connection: {
      port: '連接埠',
      baudrate: '鮑率',
      baudrate_custom: '自訂',
      connect: '連線',
      disconnect: '斷開',
      connecting: '連線中...',
      advanced_settings: '進階設定',
      data_bits: '資料位元',
      parity: '校驗位元',
      stop_bits: '停止位元',
      flow_control: '流量控制',
      dtr_on_connect_hint: '連線時置位',
      rts_on_connect_hint: '連線時置位',
      parity_none: '無',
      parity_even: 'Even',
      parity_odd: 'Odd',
      parity_mark: 'Mark',
      parity_space: 'Space',
      flow_none: '無',
      status: {
        connected: '已連線',
        disconnected: '未連線',
      },
    },

    // 按鈕
    buttons: {
      inject: '注入',
      browse: '瀏覽',
      save: '儲存',
      cancel: '取消',
      clear: '清除',
      refresh: '重新整理',
      add: '新增',
      remove: '移除',
    },

    // 標籤頁
    tabs: {
      symbols: '符號',
      output: '輸出',
      serial: '串列埠',
    },

    // 面板
    panels: {
      fpb_slots: '熱補丁',
      slot_empty: '空閒',
      no_symbols: '未載入符號',
      search_min_chars: '請輸入至少 2 個字元',
      no_symbols_found: '未找到符號',
      no_symbols_at_addr: '未找到該位址的符號',
      search_error: '錯誤：{{message}}',
      memory_not_available: '記憶體資訊不可用',
      click_refresh: '點擊「重新整理」載入檔案',
      search_placeholder: '按名稱或地址搜尋',
    },

    // 符號查看器
    symbols: {
      searching: '搜尋中...',
      reading: '讀取中...',
      writing: '寫入中...',
      bss_no_init: '無初始值 (.bss) — 從裝置讀取以查看',
      read_only: '唯讀',
      read_write: '讀寫',
      address: '位址',
      size: '大小',
      bytes: '位元組',
      section: '段',
      raw_hex: '原始十六進位',
      read_from_device: '從裝置讀取',
      write_to_device: '寫入裝置',
      last_read: '上次讀取',
      written_at: '寫入於',
      error: '錯誤',
      needs_device_read: '需要從裝置讀取',
      auto_read: '自動',
      auto_read_hint: '切換定時自動讀取',
      auto_read_interval_hint: '自動讀取間隔 (ms)',
      pointer_value: '指向',
      pointer_raw: '指標',
      deref_pointer: '解參考',
      reading_symbol: '正在讀取 {{name}}...',
      reading_symbol_size: '正在讀取 {{name}} ({{size}} 位元組)...',
      reading_progress: '正在讀取 {{name}} {{percent}}%',
      loading_symbol: '正在載入 {{name}}...',
      save_to_file: '儲存',
      view_disassembly: '查看反組譯',
      create_patch: '建立補丁',
      view_value: '查看值',
      copy_name: '複製名稱',
      copy_address: '複製位址',
    },

    // 內聯值編輯
    inline_edit: {
      empty_value: '值不能為空',
      invalid_bool: '請輸入 true/false',
      invalid_float: '無效的浮點數',
      invalid_number: '無效的數字',
      overflow: '溢出: {{min}} ~ {{max}}',
      encode_error: '編碼錯誤: {{msg}}',
      write_failed: '寫入失敗',
    },

    // Watch 表達式
    watch: {
      title: '監視',
      add_placeholder: '新增表達式...',
      refresh_all: '全部重新整理',
      clear_all: '全部清除',
      collapse_all: '全部摺疊',
      auto_off: '關閉',
      no_watches: '無監視表達式',
      add_tooltip: '新增',
      refresh_tooltip: '重新整理',
      remove_tooltip: '移除',
      deref_tooltip: '解參考',
    },

    // 狀態列
    statusbar: {
      ready: '就緒',
      starting: '啟動中...',
      compiling: '編譯中...',
      injecting: '注入中...',
      detecting: '偵測變更中...',
      generating: '產生補丁中...',
      auto_inject_complete: '自動注入完成！',
      auto_inject_failed: '自動注入失敗！',
      connected: '已連線',
      disconnected: '未連線',
      watcher_off: '監視器: 關閉',
      watcher_on: '監視器: 開啟',
      slot: '槽位: {{slot}}',
      uploading: '上傳中... {{uploaded}}/{{total}} 位元組 ({{percent}}%)',
      complete: '完成！',
      failed: '失敗！',
      cancelled: '已取消',
      decompiling_start: '開始反編譯...',
      analyzing_elf: '分析 ELF（首次）...',
      decompiling_func: '反編譯函式中...',
      gdb_server: 'GDB :{{port}}',
      gdb_server_title: '外部 GDB RSP 伺服器',
    },

    // 訊息
    messages: {
      // 裝置探測訊息
      not_connected: '未連線到裝置',
      ping_success: '裝置已探測到',
      device_responding: '裝置正在回應',
      ping_failed: '裝置探測失敗',
      device_not_responding: '裝置無回應',
      error: '錯誤',
      // 裝置資訊訊息
      device_info_success: '裝置資訊已取得',
      device_info_failed: '取得裝置資訊失敗',
      build_time: '建置時間',
      memory_used: '已用記憶體',
      slots_used: '已用槽位',
      firmware_version: '韌體',
      fpb_detail: 'FPB',
      file_transfer: '檔案傳輸',
      exec_support: '命令執行',
      unknown_error: '未知錯誤',
      // 建置時間不符
      build_time_mismatch: '建置時間不符',
      build_time_mismatch_desc: '裝置韌體和 ELF 檔案的建置時間不同。',
      build_time_mismatch_warn: '這可能導致注入失敗或行為異常。',
      device_firmware: '裝置韌體',
      elf_file: 'ELF 檔案',
      build_time_mismatch_hint: '請確保 ELF 檔案與裝置上執行的韌體相符。',
      // 版本不匹配
      version_mismatch: '版本不匹配',
      version_mismatch_desc: '裝置韌體和主機工具版本不同，可能存在相容性問題。',
      host_tool: '主機工具',
      // 後端斷開連線
      backend_disconnected: '後端伺服器已斷開連線。',
      backend_restart_hint: '請重新啟動伺服器並重新整理頁面。',
      // CRC 錯誤
      crc_verification_failed: 'CRC 校驗失敗！',
      file_may_be_corrupted: '傳輸的檔案可能已損壞。',
      // 傳輸錯誤
      upload_failed: '上傳失敗',
      download_failed: '下載失敗',
      folder_download_not_supported:
        '不支援資料夾下載，請只選擇檔案，或者將資料夾打包後下載。',
      transfer_stats: '傳輸統計',
      retries: '重試次數',
      crc_errors: 'CRC 錯誤',
      timeout_errors: '逾時錯誤',
      packet_loss: '封包遺失率',
      // 刪除確認
      confirm_delete: '確定要刪除',
      directory: '目錄',
      // 注入失敗
      injection_failed_count: '{{count}} 個注入失敗！',
      failed_functions: '失敗的函式',
      slots_full_hint: '這可能是因為 FPB 槽位已滿。',
      clear_slots_hint: '請在裝置資訊面板中清除一些槽位後重試。',
      auto_generated_patch_preview: '自動產生的補丁（唯讀預覽）',
      // 序列埠測試
      serial_test_complete: '測試完成',
      serial_test_failed: '吞吐測試失敗',
      apply_recommended_size: '是否套用建議參數？',
      fragment_detected_hint:
        '偵測到 PC → 裝置方向存在丟包現象。為確保通訊可靠性，資料將以 {{size}}B 為單位分片傳送，每片間隔 {{delay}}ms。建議優化 UART 驅動以獲得更佳的傳輸速度。',
      // ELF 監視器
      elf_file_changed: 'ELF 檔案 "{{fileName}}" 已變更。',
      reload_symbols_now: '立即重新載入符號？',
      // 槽位警告
      all_slots_occupied: '所有 {{count}} 個 FPB 槽位都已佔用！',
      current_slots: '目前槽位',
      clear_slots_before_inject: '請在注入前清除一些槽位。',
      use_clear_all_hint: '使用「清除所有」按鈕或點擊單個槽位上的 ✕。',
      click_ok_to_open_device: '點擊確定開啟裝置資訊面板。',
      slot_occupied_by: '槽位 {{slot}} 已被 "{{func}}" 佔用。',
      overwrite_slot: '是否覆蓋？',
      // 清除所有槽位
      confirm_clear_all_slots: '確定要清除所有 FPB 槽位嗎？',
      unpatch_all_warning: '這將取消所有已注入的函式。',
      // 重新注入
      no_inject_cache: '沒有可重新注入的快取',
      confirm_reinject: '確定重新注入 {{count}} 個檔案？',
      reinject_partial: '重新注入：{{success}} 個成功，{{fail}} 個失敗',
      // 連線診斷
      diag_permission_denied: '串列埠權限不足',
      diag_permission_denied_hint:
        '請執行: sudo usermod -aG dialout $USER\n然後登出並重新登入。',
      diag_device_not_found: '裝置未找到',
      diag_device_not_found_hint:
        '請檢查 USB 線纜是否連接，然後點擊重新整理按鈕。',
      diag_device_busy: '串列埠被佔用',
      diag_device_busy_hint:
        '請關閉其他串列埠工具（minicom、screen、PuTTY 等）後重試。',
      diag_device_no_response_hint:
        '請檢查是否連接了正確的裝置，以及鮑率是否與韌體相符。',
    },

    // 模態框
    modals: {
      file_browser: '檔案瀏覽器',
      go: '前往',
      select: '選擇',
    },

    // 編輯器
    editor: {
      slot: '槽位',
      no_file_open: '未開啟檔案',
    },

    // 快捷指令
    quick_commands: {
      new_command: '新增指令',
      edit_command: '編輯指令',
      single_command: '單條指令',
      command_macro: '指令組合',
      name: '名稱',
      name_placeholder: '例如 ps -A',
      command: '指令',
      command_placeholder: '例如 ps -A',
      append_newline: '附加換行符 (\\n)',
      steps: '步驟',
      add_step: '新增步驟',
      group: '分組',
      no_group: '無分組',
      new_group: '+ 新增分組...',
      group_name_placeholder: '分組名稱',
      test_run: '試執行',
      execute: '執行',
      more: '更多',
      drag_to_reorder: '拖曳排序',
      remove: '移除',
      edit: '編輯',
      duplicate: '複製',
      delete: '刪除',
      move_to_group: '移至分組...',
      import: '匯入指令...',
      export: '匯出全部...',
      clear_all: '清除全部',
      empty: '尚無指令',
      unnamed: '指令',
      unnamed_macro: '巨集',
      macro_summary: '共 {{count}} 條指令，約 {{seconds}} 秒',
      confirm_delete: '刪除「{{name}}」？',
      confirm_clear: '刪除全部 {{count}} 條指令？',
      nothing_to_export: '沒有可匯出的指令',
      invalid_format: '檔案格式無效',
      import_error: '匯入失敗：',
      imported_count: '已匯入 {{count}} 條指令',
      move_prompt: '輸入分組名稱（留空取消分組）：',
      rename_group: '重新命名分組',
      delete_group: '刪除分組',
      confirm_delete_group: '刪除分組「{{name}}」？指令將移至未分組。',
      rename_prompt: '輸入新的分組名稱：',
      new_group_prompt: '輸入新分組名稱：',
      drag_command: '拖曳排序',
      export_title: '匯出指令',
      export_btn: '匯出',
      import_title: '匯入指令',
      import_btn: '匯入',
      select_all: '全選',
      selected_count: '已選擇：{{selected}} / {{total}} 條指令',
      ungrouped: '（未分組）',
      nothing_to_import: '沒有可匯入的指令',
      conflict_skip: '跳過',
      conflict: '衝突',
      conflict_overwrite: '覆蓋',
      conflict_strategy: '衝突策略：',
      strategy_per_item: '逐項選擇',
      strategy_skip_all: '跳過所有重複',
      strategy_overwrite_all: '覆蓋所有重複',
      import_summary: '新增：{{new}}  衝突：{{conflicts}}  跳過：{{skip}}',
    },

    // 傳輸
    transfer: {
      file: '檔案',
      folder: '資料夾',
      download: '下載',
      loading: '載入中...',
      error_list: '錯誤：{{message}}',
      failed_to_list: '取得列表失敗',
      no_files: '無檔案',
      eta: '剩餘：{{time}}',
      loss: '遺失：{{rate}}%',
      retries_count: '重試：{{count}}',
      not_connected_hint: '未連線到裝置，請先連線。',
      uploading: '上傳中...',
      uploading_folder: '上傳資料夾：{{uploaded}}/{{total}} 個檔案',
      folder_progress: '資料夾：{{uploaded}}/{{total}} 個檔案 ({{percent}}%)',
      downloading: '正在下載 {{name}}...',
      enter_dir_name: '請輸入目錄名稱：',
      enter_new_name: '請輸入新名稱：',
      open_item: '開啟',
      upload_file: '上傳檔案',
      upload_folder: '上傳資料夾',
      download_file: '下載',
      preview_image: '預覽圖片',
      new_folder: '新建資料夾',
      rename_item: '重新命名',
      delete_item: '刪除',
      create_dir_failed: '建立目錄失敗：{{error}}',
      delete_failed: '刪除失敗：{{error}}',
      confirm_delete_multi: '確定刪除這 {{count}} 項嗎？',
      rename_failed: '重新命名失敗：{{error}}',
      // 文字編輯器
      open_as_text: '以文字方式開啟',
      large_file_message:
        '檔案 "{{name}}" ({{size}}) 過大，不適合在瀏覽器中編輯。\n是否下載到本機編輯？',
      force_open_confirm:
        '仍要在瀏覽器中開啟 "{{name}}" ({{size}})？\n可能較慢。',
      unsaved_changes: '檔案 {{name}} 有未儲存的修改，確定捨棄？',
      save_to_device: '儲存到裝置 (Ctrl+S)',
      download_to_pc: '下載到本機',
      icu_not_installed:
        '預覽 LVGL 圖片需要安裝 "icu" 工具，目前未安裝。\n是否開啟安裝頁面？',
    },

    // 裝置
    device: {
      ping: '探測裝置',
      info: '取得資訊',
      test: '吞吐測試',
      clear_all: '清除所有',
      reinject: '重新注入',
      slot_n: '槽位 {{n}}',
      slot_auto: '自動',
      fpb_v2_only: '僅 FPB v2',
      fpb_v2_required: '此補丁需要 FPB v2 硬體',
      bytes: '位元組',
      used: '已用',
    },

    // 提示
    tooltips: {
      // 活動列
      activity_connection: '連線',
      activity_device: '熱補丁',
      activity_transfer: '檔案傳輸',
      activity_symbols: '符號',
      activity_config: '設定',
      activity_quick_commands: '快捷指令',
      activity_watch: '監視',
      more_actions: '更多操作',
      // 裝置
      ping: '檢測裝置是否已連線並回應',
      info: '取得裝置 FPB 硬體資訊',
      test_serial: '測試串列埠吞吐量以找到最大傳輸大小',
      reinject: '重新注入所有快取的檔案',
      clear_all: '清除所有 FPB 槽位',
      clear_slot: '清除槽位',
      cancel_injection: '取消注入',
      click_to_disable: '點擊停用補丁',
      click_to_enable: '點擊啟用補丁',
      toggle_enable: '切換補丁啟用/停用',
      reinject_all: '重新注入全部 ({{count}} 個檔案)',
      slot_original: '劫持地址',
      slot_target: '跳轉地址',
      slot_code_size: '程式碼大小',
      slot_status: '狀態',
      slot_on: '開啟',
      slot_off: '關閉',
      // 終端
      pause: '暫停',
      resume: '繼續',
      // 符號
      symbols_hint: '單擊：查看；雙擊：補丁/值；右鍵：選單',
      // 傳輸
      upload_file: '上傳檔案到裝置',
      upload_folder: '上傳資料夾到裝置',
      download_file: '下載選中的檔案',
      rename_file: '重新命名選中的檔案',
      cancel_transfer: '取消傳輸',
      // 終端
      pause: '暫停',
      // 主題
      toggle_theme: '切換主題',
      // 設定項
      elf_path: '編譯後的 ELF 檔案路徑，用於符號查詢和反組譯',
      compile_commands_path:
        'compile_commands.json 路徑，用於取得準確的編譯參數',
      toolchain_path: '交叉編譯工具鏈 bin 目錄路徑',
      patch_mode:
        'Trampoline: 使用程式碼跳板（僅 FPB v1）\nDebugMonitor: 使用除錯監視器例外（FPB v1/v2）\nDirect: 直接程式碼替換（僅 FPB v1）\n注意: FPB v2 僅支援 DebugMonitor 模式，會自動切換',
      auto_compile: '原始檔儲存時自動編譯並注入',
      watch_dirs: '監視檔案變化的目錄',
      upload_chunk_size:
        '每個上傳資料區塊的大小。建議使用「吞吐測試」自動配置，避免手動調整。',
      download_chunk_size:
        '每個下載資料區塊的大小。建議使用「吞吐測試」自動配置，避免手動調整。',
      serial_tx_fragment_size:
        '串列埠命令的傳送分片大小（位元組）。0 = 停用。用於解決慢速串列埠驅動問題。',
      serial_tx_fragment_delay:
        '傳送分片之間的延遲。僅在傳送分片大小 > 0 時使用。',
      transfer_max_retries:
        '檔案傳輸和 exec 在請求損壞或遺失（CRC 驗證失敗、無回應）時的最大重試次數。',
      wakeup_shell_cnt:
        '連線後傳送第一條 fl 命令前傳送換行符的次數，用於喚醒 shell。',
      log_file_path: '串列埠日誌儲存路徑',
      log_file_enabled: '將串列埠通訊日誌記錄到檔案',
      log_file_append: '追加到已有日誌檔案，關閉則截斷檔案重新寫入',
      log_file_timestamp: '在每行日誌前新增時間戳',
      serial_echo_enabled: '在串列埠面板回顯傳送的命令（用於除錯）',
      ghidra_path: 'Ghidra 安裝目錄路徑（包含 support/analyzeHeadless）',
      enable_decompile: '建立補丁範本時啟用反編譯（需要 Ghidra）',
      ui_theme: '介面顏色主題',
      ui_language: '介面顯示語言',
    },

    // 教學引導
    tutorial: {
      next: '下一步',
      prev: '上一步',
      skip: '跳過',
      skip_all: '跳過全部',
      finish: '開始使用',
      step_of: '{{current}} / {{total}}',
      btn_title: '教學引導',
      btn_label: '教學',

      welcome_title: '歡迎使用 FPBInject Workbench',
      welcome_desc:
        '基於 ARM Cortex-M FPB 硬體單元的執行時程式碼注入工具。<br><br>本教學將帶您了解所有功能的位置。',

      appearance_title: '語言和主題',
      appearance_desc: '首先，選擇您偏好的語言和主題。',
      appearance_language: '語言',
      appearance_language_desc: '從下拉選單切換介面語言。',
      appearance_theme: '主題',
      appearance_theme_desc: '在深色和淺色主題之間切換。',

      connection_title: '串列埠連線',
      connection_desc: '連線區域用於透過串列埠連線您的裝置。',
      connection_port: '串列埠連接埠',
      connection_port_desc:
        '從下拉選單選擇裝置連接埠。點擊重新整理按鈕掃描新連接埠。',
      connection_baudrate: '鮑率',
      connection_baudrate_desc: '設定通訊速度。',
      connection_connect: '連線按鈕',
      connection_connect_desc: '點擊以建立與裝置的連線。',

      device_title: '熱補丁',
      device_desc: '裝置區域顯示已連線裝置的資訊。',
      device_info: '裝置資訊',
      device_info_desc: '檢視裝置狀態、FPB 硬體能力和活動補丁。',
      device_ping: 'Ping 裝置',
      device_ping_desc: '測試裝置回應性並檢查連線健康狀態。',
      device_slots: 'FPB 槽位',
      device_slots_desc: '檢視可用和已使用的 FPB 比較器槽位。',

      quickcmd_title: '快捷指令',
      quickcmd_desc: '快捷指令可以傳送串列埠命令或執行巨集命令。',
      quickcmd_feature_single: '單條命令',
      quickcmd_feature_single_desc: '即時向裝置傳送一條串列埠命令。',
      quickcmd_feature_macro: '組合命令',
      quickcmd_feature_macro_desc: '按順序執行多條命令，支援設定延遲。',
      quickcmd_add: '新增命令',
      quickcmd_add_desc: '建立自訂命令並組織它們以便快速存取。',

      transfer_title: '檔案傳輸',
      transfer_desc: '傳輸區域處理與裝置的檔案操作。',
      transfer_upload: '上傳檔案',
      transfer_upload_desc: '從電腦傳送檔案到裝置檔案系統。',
      transfer_download: '下載檔案',
      transfer_download_desc: '從裝置擷取檔案到本機系統。',
      transfer_browse: '瀏覽檔案系統',
      transfer_browse_desc: '導覽裝置目錄並遠端管理檔案。',

      symbols_title: '符號分析',
      symbols_desc: '符號區域幫助您分析韌體函式。',
      symbols_search: '搜尋函式',
      symbols_search_desc: '透過名稱模式在 ELF 韌體中查詢函式。',
      symbols_disasm: '反組譯',
      symbols_disasm_desc: '檢視選定函式的組合語言指令。',
      symbols_decompile: '反編譯',
      symbols_decompile_desc: '使用 Ghidra 產生偽 C 程式碼以便更好理解。',

      watch_title: '監視表達式',
      watch_desc: '監視區域可以即時監控裝置上的 C/C++ 變數和表達式。',
      watch_add_expr: '新增表達式',
      watch_add_expr_desc:
        '輸入 C/C++ 符號名或型別轉換表達式（如 <code>g_counter</code>、<code>*(struct cfg *)0x20001000</code>）。',
      watch_live_value: '即時值',
      watch_live_value_desc:
        '檢視從裝置記憶體讀取的解碼值、結構體欄位和指標目標。',
      watch_refresh: '重新整理',
      watch_refresh_desc: '點擊「全部重新整理」重新從裝置讀取所有監視值。',

      config_title: '設定',
      config_desc: '設定區域包含所有工作台設定。',
      config_ui: 'UI 設定',
      config_ui_desc: '語言、主題和介面偏好設定。',
      config_project: '專案路徑',
      config_project_desc: 'ELF 韌體檔案和編譯資料庫位置。',
      config_inject: '注入設定',
      config_inject_desc: '補丁模式、檔案監視和自動注入選項。',
      config_more: '更多選項',
      config_more_desc: '串列埠、終端、日誌和進階設定。',
      config_autoinject_title: '自動注入原理',
      config_autoinject_desc:
        '啟用後，系統會監控您指定目錄中的檔案修改動作。任何包含 <code>/* FPB_INJECT */</code> 標記的檔案都會被自動編譯，並透過 FPB 硬體在執行時注入裝置，替換原始函式，無需重新燒錄韌體。',
      config_autoinject_example: '補丁檔案範例：',
      config_hint: '展開每個部分以設定選項。',

      complete_title: '教學完成！',
      complete_desc: '您現在知道在哪裡找到所有功能了。',
      complete_configured: '已造訪',
      complete_skipped: '已跳過',
      complete_hint: '點擊標題列的 🎓 按鈕可隨時重新進入教學。',

      // 門控提示
      gate_connection: '⏳ 請在左側邊欄連線裝置後，再點擊下一步。',
      gate_connection_ok: '✅ 裝置連線成功！',
      gate_device: '請點擊「吞吐測試」按鈕',
      gate_device_ok: '✅ 吞吐測試完成！',
      gate_transfer: '請點擊「重新整理」載入檔案列表',
      gate_transfer_ok: '✅ 檔案列表載入成功！',
      gate_config:
        '請填寫 ELF 路徑、編譯資料庫、工具鏈，新增監控目錄，並啟用自動注入',
      gate_config_ok: '✅ 所有設定項已完成！',
      gate_config_elf: 'ELF 路徑',
      gate_config_compiledb: '編譯資料庫',
      gate_config_toolchain: '工具鏈',
      gate_config_watchdirs: '監控目錄',
      gate_config_autoinject: '自動注入',

      // 注入體驗步驟
      hello_search_title: '搜尋目標函式',
      hello_search_desc: '實際體驗一次注入流程。',
      hello_search_input: '搜尋符號',
      hello_search_input_desc: '搜尋框輸入 <code>fl_hello</code> → Enter',
      hello_search_result: '檢視結果',
      hello_search_result_desc: '列表顯示函式位址和名稱',
      hello_search_dblclick: '雙擊建立補丁',
      hello_search_dblclick_desc: '雙擊符號 → 自動產生補丁範本',
      gate_hello_search: '搜尋 <code>fl_hello</code> → 雙擊建立補丁',
      gate_hello_search_ok: '✅ 補丁標籤頁已建立！',

      hello_inject_title: '編輯並注入補丁',
      hello_inject_desc: '修改程式碼後點擊注入。',
      hello_inject_edit: '修改程式碼',
      hello_inject_edit_desc: '修改 <code>fl_println</code> 中的字串',
      hello_inject_run: '點擊「注入」',
      hello_inject_run_desc: '工具列 → 注入按鈕',
      gate_hello_inject: '點擊閃爍的「注入」按鈕',
      gate_hello_inject_ok: '✅ 注入成功！',

      gate_hello_verify: '切換到「串口」終端標籤頁',
      gate_hello_verify_ok: '✅ 已切換到串口終端！',

      hello_verify_title: '驗證注入效果',
      hello_verify_desc: '傳送命令驗證注入是否生效。',
      hello_verify_send_cmd: '傳送命令',
      hello_verify_send_cmd_desc:
        '串口終端輸入 <code>fl -c hello</code> → Enter',
      hello_verify_check_output: '檢查輸出',
      hello_verify_check_output_desc: '輸出應顯示注入後的訊息',

      hello_unpatch_title: '取消注入',
      hello_unpatch_desc: '移除注入，恢復原始函式。',
      hello_unpatch_click: '點擊 ✕ 取消',
      hello_unpatch_click_desc: '熱補丁面板 → 點擊槽位的 ✕ 按鈕',
      hello_unpatch_verify: '驗證恢復',
      hello_unpatch_verify_desc: '再次傳送 <code>fl -c hello</code> 驗證',
      gate_hello_unpatch: '點擊槽位的 ✕ 按鈕取消注入',
      gate_hello_unpatch_ok: '✅ 已取消注入！',
      hello_unpatch_hint:
        '這就是 FPB 執行時程式碼注入的完整流程 — 無需重新燒錄即可替換任意函式！',
    },

    // WebSerial 純前端版
    webserial: {
      pick_port: '新增序列埠',
      forget_port: '移除此序列埠',
      no_ports: '未偵測到可用序列埠，請點擊 + 新增',
      open_elf: '開啟 ELF',
      close_elf: '關閉 ELF 檔案',
      no_elf: '未載入 ELF',
      elf_error: '無法讀取 ELF 檔案',
      no_inject:
        '程式碼注入需要 FPBInject 伺服端（編譯器）。WebSerial 版只能檢視和修改記憶體。',
      badge_title: '純前端版：頁面直接存取序列埠',
      unsupported:
        '此瀏覽器不支援 Web Serial。請用 Chrome 或 Edge（137 以上）透過 HTTPS 或 localhost 開啟。',
      starting: '正在瀏覽器中啟動 FPBInject 後端（首次造訪約下載 7 MB）...',
      start_failed: '後端無法在此瀏覽器中啟動',
    },
  },
};
