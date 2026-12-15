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
 * @file   func_loader.c
 * @brief  Function loader core implementation
 */

#include "fl.h"
#include "fl_cmd.h"
#include "fl_error.h"
#include "fl_log.h"

#ifndef FL_NO_FPB
#include "fpb_inject.h"
#endif

/* External argparse support */
#ifdef FL_USE_EXTERNAL_ARGPARSE
#include FL_USE_EXTERNAL_ARGPARSE
#define fl_argparse_init argparse_init
#define fl_argparse_parse argparse_parse
#define fl_argparse_usage argparse_usage
#define fl_argparse_describe argparse_describe
#define fl_argparse_help_cb argparse_help_cb
#define fl_argparse_help_cb_no_exit argparse_help_cb_no_exit
#else
#include "argparse/argparse.h"
#endif
#include <string.h>

void fl_init_default(fl_context_t* ctx) {
    memset(ctx, 0, sizeof(fl_context_t));
}

void fl_init(fl_context_t* ctx) {
#ifndef FL_NO_FPB
    fpb_init();
#endif
    fl_log_init(ctx->output_cb, ctx->output_user);
    ctx->is_inited = true;
}

bool fl_is_inited(fl_context_t* ctx) {
    return ctx->is_inited;
}

void fl_flush_dcache(fl_context_t* ctx, const void* addr, size_t len) {
    if (ctx->flush_dcache_cb) {
        ctx->flush_dcache_cb((uintptr_t)addr, (uintptr_t)addr + len);
    }
}

void fl_invalidate_icache(fl_context_t* ctx, const void* addr, size_t len) {
    if (ctx->invalidate_icache_cb) {
        ctx->invalidate_icache_cb((uintptr_t)addr, (uintptr_t)addr + len);
    }
}

/**
 * @brief  Check if [addr, addr+len) is a safe memory range
 * @note   Rejects NULL pointer and address overflow (wrapping past 0xFFFFFFFF)
 * @return true if the range is safe to access
 */
bool fl_check_addr_range(uintptr_t addr, size_t len) {
    if (addr == 0 || len == 0) {
        return false;
    }

    /* Check if addr + len - 1 overflows past 0xFFFFFFFF */
    if ((uint32_t)(addr + len - 1) < (uint32_t)addr) {
        return false;
    }

    return true;
}

/**
 * @brief Parsed command arguments (shared by all handlers)
 */

/**
 * @brief Command handler function pointer
 * @return 0 on success, -1 on argument validation error
 */

/**
 * @brief  Verify args->crc against a pre-computed CRC value
 * @param  crc   args->crc (-1 = not given)
 * @param  calc  Expected CRC computed by caller
 * @return true if CRC matches; false if it is missing or wrong (error response sent)
 */
bool fl_verify_crc(int crc, uint16_t calc) {
    if (crc < 0) {
        fl_response(false, "CRC required");
        return false;
    }

    if (calc != (uint16_t)crc) {
        fl_response(false, "CRC mismatch: 0x%04X != 0x%04X", (unsigned)crc, (unsigned)calc);
        return false;
    }

    return true;
}

/* ===========================
   CONSOLE ECHO
   =========================== */

/**
 * @brief What a command wants of the console echo (a column of the command table)
 *
 * Bulk writes (DISABLE) carry a long payload in the request line and get a
 * short reply, so echoing the line costs a second trip of the whole line. A
 * write that fails is repeated, and the host then sends fseek (position) or
 * echo (resync barrier) in between. Those two (KEEP) must not enable the echo
 * again, or every repeat would echo one long line and disable it once more.
 * The transfer ends with the first command that is none of these (ENABLE;
 * fclose for a file).
 */
typedef enum {
    FL_ECHO_KEEP,    /* leave the echo as it is */
    FL_ECHO_DISABLE, /* a bulk write: no echo */
    FL_ECHO_ENABLE,  /* anything else: echo */
} fl_echo_want_t;

/**
 * @brief Enable or disable the console echo (enable, as in fl_echo_cb_t), only on a change
 *
 * The callback runs at most twice per run of write commands. A failure to
 * disable the echo is remembered and the echo is left alone from then on. A
 * failure to enable it again is not: the state stays "disabled" and the next
 * command tries again, so a failing port cannot leave the console silent.
 */
static void fl_echo_set(fl_context_t* ctx, bool enable) {
    if (!ctx->echo_cb || ctx->echo_disabled == !enable) {
        return;
    }
    if (!enable && ctx->echo_failed) {
        return;
    }
    if (ctx->echo_cb(ctx->echo_user, enable) < 0) {
        if (!enable) {
            ctx->echo_failed = true;
        }
        return;
    }
    ctx->echo_disabled = !enable;
}

void fl_echo_restore(fl_context_t* ctx) {
    fl_echo_set(ctx, true);
}

/* ===========================
   COMMAND DISPATCH TABLE
   =========================== */

/**
 * @brief Command dispatch table entry
 */
typedef struct {
    const char* name;
    cmd_handler_t handler;
    fl_echo_want_t echo; /* what the command wants of the console echo */
} cmd_entry_t;

/* clang-format off */
static const cmd_entry_t s_cmd_table[] = {
    /* Core commands */
    { "ping",     fl_cmd_ping,     FL_ECHO_ENABLE  },
    { "echo",     fl_cmd_echo,     FL_ECHO_KEEP    },
    { "echoback", fl_cmd_echoback, FL_ECHO_ENABLE  },
    { "info",     fl_cmd_info,     FL_ECHO_ENABLE  },
    { "alloc",    fl_cmd_alloc,    FL_ECHO_ENABLE  },
    { "upload",   fl_cmd_upload,   FL_ECHO_DISABLE },
    { "read",     fl_cmd_read,     FL_ECHO_ENABLE  },
    { "write",    fl_cmd_write,    FL_ECHO_DISABLE },
    { "patch",    fl_cmd_patch,    FL_ECHO_ENABLE  },
    { "tpatch",   fl_cmd_tpatch,   FL_ECHO_ENABLE  },
    { "dpatch",   fl_cmd_dpatch,   FL_ECHO_ENABLE  },
    { "unpatch",  fl_cmd_unpatch,  FL_ECHO_ENABLE  },
    { "enable",   fl_cmd_enable,   FL_ECHO_ENABLE  },
    { "hello",    fl_cmd_hello,    FL_ECHO_ENABLE  },
    { "exec",     fl_cmd_exec,     FL_ECHO_ENABLE  },
#if FL_USE_FILE
    /* File transfer commands */
    { "fopen",    fl_cmd_fopen,    FL_ECHO_ENABLE  },
    { "fwrite",   fl_cmd_fwrite,   FL_ECHO_DISABLE },
    { "fread",    fl_cmd_fread,    FL_ECHO_ENABLE  },
    { "fclose",   fl_cmd_fclose,   FL_ECHO_ENABLE  },
    { "fcrc",     fl_cmd_fcrc,     FL_ECHO_ENABLE  },
    { "fseek",    fl_cmd_fseek,    FL_ECHO_KEEP    },
    { "fstat",    fl_cmd_fstat,    FL_ECHO_ENABLE  },
    { "flist",    fl_cmd_flist,    FL_ECHO_ENABLE  },
    { "fremove",  fl_cmd_fremove,  FL_ECHO_ENABLE  },
    { "fmkdir",   fl_cmd_fmkdir,   FL_ECHO_ENABLE  },
    { "frename",  fl_cmd_frename,  FL_ECHO_ENABLE  },
#endif
};
/* clang-format on */

#define CMD_TABLE_SIZE (sizeof(s_cmd_table) / sizeof(s_cmd_table[0]))

fl_error_t fl_exec_cmd(fl_context_t* ctx, int argc, const char** argv) {
    if (argc == 0) {
        return FL_ERR_ARGS;
    }

    cmd_args_t args = {0};
    args.crc = -1;
    args.len = 64;
    args.enable = -1;
    args.seq = -1;

    struct argparse_option opts[] = {
        OPT_HELP(),
        OPT_STRING('c', "cmd", &args.cmd, "Command", NULL, 0, 0),
        OPT_INTEGER('s', "size", &args.size, "Alloc size", NULL, 0, 0),
        OPT_POINTER('a', "addr", &args.addr, "Address/offset (hex)", NULL, 0, 0),
        OPT_STRING('d', "data", &args.data, "Hex data", NULL, 0, 0),
        OPT_INTEGER('r', "crc", &args.crc, "CRC-16 (hex)", NULL, 0, 0),
        OPT_INTEGER('l', "len", &args.len, "Read length", NULL, 0, 0),
        OPT_INTEGER(0, "comp", &args.comp, "Comparator ID", NULL, 0, 0),
        OPT_POINTER(0, "orig", &args.orig, "Original addr", NULL, 0, 0),
        OPT_POINTER(0, "target", &args.target, "Target addr", NULL, 0, 0),
        OPT_BOOLEAN(0, "all", &args.all, "Clear all", NULL, 0, 0),
        OPT_INTEGER(0, "enable", &args.enable, "Enable(1) or disable(0) patch", NULL, 0, 0),
        OPT_STRING(0, "path", &args.path, "File path", NULL, 0, 0),
        OPT_STRING(0, "newpath", &args.newpath, "New file path", NULL, 0, 0),
        OPT_STRING('m', "mode", &args.mode, "File mode (r/w/a)", NULL, 0, 0),
        OPT_INTEGER(0, "seq", &args.seq, "Exec request id", NULL, 0, 0),
        OPT_INTEGER(0, "timeout", &args.timeout, "Exec timeout (ms)", NULL, 0, 0),
        OPT_END(),
    };

    struct argparse ap;
    /* A request damaged on the wire must not run with a partly read value */
    fl_argparse_init(&ap, opts, NULL, ARGPARSE_STRICT_VALUES);
    if (fl_argparse_parse(&ap, argc, argv) > 0) {
        fl_response(false, "Invalid arguments");
        return FL_ERR_PARSE;
    }

    if (!args.cmd) {
        fl_println("Available commands:");
        for (size_t i = 0; i < CMD_TABLE_SIZE; i++) {
            fl_println("  %s", s_cmd_table[i].name);
        }
        fl_response(false, "Missing --cmd");
        return FL_ERR_ARGS;
    }

    /* Lookup command in dispatch table */
    for (size_t i = 0; i < CMD_TABLE_SIZE; i++) {
        if (strcmp(args.cmd, s_cmd_table[i].name) == 0) {
            /* The console echoes a line when this task reads it, so what is set
             * here applies from the next line on; the line that got us here was
             * echoed (or not) by the state of the command before. */
            if (s_cmd_table[i].echo != FL_ECHO_KEEP) {
                fl_echo_set(ctx, s_cmd_table[i].echo == FL_ECHO_ENABLE);
            }
            return s_cmd_table[i].handler(ctx, &args);
        }
    }

    fl_response(false, "Unknown: %s", args.cmd);
    return FL_ERR_UNKNOWN;
}
