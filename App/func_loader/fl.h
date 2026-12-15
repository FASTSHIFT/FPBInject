/*
 * MIT License
 * Copyright (c) 2026 VIFEX
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in
 * all copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
 * SOFTWARE.
 */

/**
 * @file   fl.h
 * @brief  Function loader core API (minimal)
 */

#ifndef FL_H
#define FL_H

#ifdef __cplusplus
extern "C" {
#endif

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "fl_error.h"
#include "fl_file.h"

/* Maximum slot count (FPB v1: 6, v2: 8) */
#define FL_MAX_SLOTS 8

/* Shared transfer buffer sizes */
#ifndef FL_BUF_SIZE
#define FL_BUF_SIZE 1024
#endif

/* Base64 output size: ceil(N/3)*4 + null terminator */
#define FL_B64_BUF_SIZE ((FL_BUF_SIZE + 2) / 3 * 4 + 1)

/* Callback types */
typedef void (*fl_output_cb_t)(void* user, const char* str);
typedef void* (*fl_malloc_cb_t)(size_t size);
typedef void (*fl_free_cb_t)(void* ptr);
typedef void (*fl_flush_dcache_cb_t)(uintptr_t start, uintptr_t end);
typedef void (*fl_invalidate_icache_cb_t)(uintptr_t start, uintptr_t end);

/**
 * @brief  Execute a command line on the target platform
 * @param  user        exec_user from the context
 * @param  cmdline     NUL-terminated command line (valid only during the call)
 * @param  timeout_ms  Requested run-time limit in milliseconds, 0 = none.
 *                     Passed through unchanged; a port MAY ignore it.
 * @return >= 0: status of the command (platform defined)
 *         <  0: the command could not be started (negative errno)
 * @note   Called synchronously from the fl task. Must not call fl_print*().
 *         A port that does not enforce timeout_ms can block indefinitely.
 */
typedef int (*fl_exec_cb_t)(void* user, const char* cmdline, uint32_t timeout_ms);

/**
 * @brief  Enable or disable the echo of the console the fl commands arrive on
 * @param  user    echo_user from the context
 * @param  enable  true = enable the echo (echo the characters received),
 *                 false = disable it
 * @return 0 on success, < 0 (negative errno) when the echo could not be
 *         changed; the state is then unchanged
 * @note   Called from the fl task between two commands, only when the state
 *         changes. Must not call fl_print*().
 */
typedef int (*fl_echo_cb_t)(void* user, bool enable);

/**
 * @brief Patch mode for slot tracking
 */
typedef enum {
    FL_PATCH_MODE_NONE = 0,   /* Not patched */
    FL_PATCH_MODE_REMAP,      /* FPB REMAP (patch command) */
    FL_PATCH_MODE_TRAMPOLINE, /* FPB REMAP + trampoline (tpatch command) */
    FL_PATCH_MODE_DEBUGMON,   /* FPB BKPT + DebugMonitor (dpatch command) */
} fl_patch_mode_t;

/**
 * @brief Slot state for tracking injection info
 */
typedef struct {
    bool active;          /* Slot is in use */
    fl_patch_mode_t mode; /* Patch mode used */
    uint32_t orig_addr;   /* Original function address */
    uint32_t target_addr; /* Injected code address */
    uint32_t code_size;   /* Injected code size */
    uintptr_t alloc_addr; /* Allocated memory address (for free on unpatch) */
} fl_slot_state_t;

/**
 * @brief Function loader context
 *
 * All fields set by porting layer before fl_init()
 */
typedef struct fl_context_s {
    /* Output callback (required) */
    fl_output_cb_t output_cb;
    void* output_user;

    /* Memory callbacks (optional, for dynamic alloc) */
    fl_malloc_cb_t malloc_cb;
    fl_free_cb_t free_cb;

    /* Cache flush callback (optional, for platforms with dcache) */
    fl_flush_dcache_cb_t flush_dcache_cb;

    /* ICache invalidate callback (optional, for platforms with icache) */
    fl_invalidate_icache_cb_t invalidate_icache_cb;

    /* Exec callback (optional, set by port layer; NULL = exec unavailable) */
    fl_exec_cb_t exec_cb;
    void* exec_user;

    /* Last executed exec request, used for de-duplication and result query */
    bool exec_seq_valid;
    int32_t exec_last_seq;
    int32_t exec_last_ret;

    /* Echo callback (optional, set by port layer; NULL = echo is never touched).
     * The console echoes every character it receives, which doubles the traffic
     * of a long request line. While bulk write commands (fwrite, upload, write)
     * keep arriving, fl disables the echo. fseek and echo, which a host sends
     * between two attempts of a write, leave it alone. Any other command
     * (fclose for a file), and the end of the fl loop (fl_echo_restore), enable
     * it again. */
    fl_echo_cb_t echo_cb;
    void* echo_user;
    bool echo_disabled; /* fl disabled the echo and has not enabled it again */
    bool echo_failed;   /* disabling it failed once: leave the echo alone */

    /* Optional port descriptor string reported by 'info' (e.g. "nuttx-board");
     * lets the host identify the target without probing. NULL = unset. */
    const char* platform_desc;

    /* Internal state (managed by fl_init) */
    bool is_inited;         /* true after first fl_init() call */
    bool interactive;       /* true while inside interactive_mode() loop */
    uintptr_t last_alloc;   /* Last dynamic allocation address */
    size_t last_alloc_size; /* Last dynamic allocation size */

    /* Slot tracking */
    fl_slot_state_t slots[FL_MAX_SLOTS];

    /* Shared transfer buffers (used by upload/read/write/file commands) */
    uint8_t buf[FL_BUF_SIZE];
    char b64_buf[FL_B64_BUF_SIZE];

#if FL_USE_FILE
    /* File transfer context (embedded, no dynamic allocation) */
    struct fl_file_ctx_s file_ctx;
#endif
} fl_context_t;

/**
 * @brief Initialize context with default settings
 */
void fl_init_default(fl_context_t* ctx);

/**
 * @brief Initialize context
 */
void fl_init(fl_context_t* ctx);

/**
 * @brief Check if context is initialized
 */
bool fl_is_inited(fl_context_t* ctx);

/**
 * @brief Execute command from argc/argv
 * @return FL_OK on success, negative fl_error_t on error
 */
fl_error_t fl_exec_cmd(fl_context_t* ctx, int argc, const char** argv);

/**
 * @brief Enable the echo again if fl disabled it
 * @note  A port calls this when it leaves the fl loop, so the shell that gets
 *        the console back shows what is typed. No effect without echo_cb.
 */
void fl_echo_restore(fl_context_t* ctx);

#ifdef __cplusplus
}
#endif

#endif /* FL_H */
