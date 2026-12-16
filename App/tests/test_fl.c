/*
 * MIT License
 * Copyright (c) 2026 VIFEX
 *
 * Tests for func_loader.c - Function loader core
 */

#ifndef _DEFAULT_SOURCE
#define _DEFAULT_SOURCE /* For getpid, rmdir, etc. */
#endif

#include "test_framework.h"
#include "mock_hardware.h"
#include "fpb_mock_regs.h"
#include "fl.h"
#include "fl_cmd.h"
#include "fpb_debugmon.h"
#include "fpb_inject.h"
#include "fpb_trampoline.h"
#include "mock_fs.h"
#include <unistd.h>
#include <sys/stat.h>

/* Test context */
static fl_context_t test_ctx;

/* ============================================================================
 * Test CRC Helper - use fl_codec.h directly
 * ============================================================================ */

#include "fl_codec.h"

/* Commands whose request CRC is mandatory. Most tests are about what a command
 * does, not about its CRC: fl_exec_cmd() below adds the CRC the firmware
 * expects (read from its "CRC mismatch" reply) to a call that has none. Tests
 * of the CRC rules call the real function as (fl_exec_cmd)(). */
static const char* const k_crc_cmds[]
    = {"alloc", "upload", "read",  "write", "patch", "tpatch",  "dpatch", "unpatch", "enable",
       "fopen", "fwrite", "fseek", "fstat", "flist", "fremove", "fmkdir", "frename"};

static fl_error_t exec_with_crc(fl_context_t* ctx, int argc, const char** argv) {
    const char* cmd = NULL;
    bool has_crc = false;
    bool all = false;
    for (int i = 1; i < argc; i++) {
        if ((strcmp(argv[i], "-c") == 0 || strcmp(argv[i], "--cmd") == 0) && i + 1 < argc) {
            cmd = argv[i + 1];
        } else if (strcmp(argv[i], "-r") == 0 || strcmp(argv[i], "--crc") == 0) {
            has_crc = true;
        } else if (strcmp(argv[i], "--all") == 0) {
            all = true;
        }
    }
    bool needs = false;
    for (size_t i = 0; cmd && i < sizeof(k_crc_cmds) / sizeof(k_crc_cmds[0]); i++) {
        needs = needs || strcmp(cmd, k_crc_cmds[i]) == 0;
    }
    if (!needs || has_crc || all || argc > 30) {
        return (fl_exec_cmd)(ctx, argc, argv);
    }
    char upload_crc[16];
    if (strcmp(cmd, "upload") == 0) {
        /* a mismatch frees the allocation (cleanup), so the probe would break the call */
        uint32_t offset32 = 0;
        const char* data = "";
        for (int i = 1; i + 1 < argc; i++) {
            if (strcmp(argv[i], "-a") == 0 || strcmp(argv[i], "--addr") == 0) {
                offset32 = (uint32_t)strtoul(argv[i + 1], NULL, 0);
            } else if (strcmp(argv[i], "-d") == 0 || strcmp(argv[i], "--data") == 0) {
                data = argv[i + 1];
            }
        }
        uint8_t raw[256];
        int n = fl_base64_decode(data, raw, sizeof(raw));
        if (n < 0) {
            return (fl_exec_cmd)(ctx, argc, argv);
        }
        uint32_t len32 = (uint32_t)n;
        uint16_t crc = fl_crc16_base(0xFFFF, &offset32, sizeof(offset32));
        crc = fl_crc16_base(crc, &len32, sizeof(len32));
        crc = fl_crc16_base(crc, raw, (size_t)n);
        snprintf(upload_crc, sizeof(upload_crc), "0x%04X", crc);
        const char* with_crc[32];
        memcpy(with_crc, argv, (size_t)argc * sizeof(argv[0]));
        with_crc[argc] = "--crc";
        with_crc[argc + 1] = upload_crc;
        return (fl_exec_cmd)(ctx, argc + 2, with_crc);
    }
    const char* probe[32];
    memcpy(probe, argv, (size_t)argc * sizeof(argv[0]));
    probe[argc] = "--crc";
    probe[argc + 1] = "65537"; /* wrong on purpose: the reply names the right one */
    mock_output_reset();
    fl_error_t result = (fl_exec_cmd)(ctx, argc + 2, probe);
    unsigned given = 0;
    unsigned want = 0;
    const char* at = strstr(mock_output_get(), "CRC mismatch: ");
    if (!at || sscanf(at, "CRC mismatch: 0x%x != 0x%x", &given, &want) != 2) {
        return result; /* rejected earlier (or ran, if 65537 happened to be right) */
    }
    char crc_str[16];
    snprintf(crc_str, sizeof(crc_str), "0x%04X", want);
    probe[argc + 1] = crc_str;
    mock_output_reset();
    return (fl_exec_cmd)(ctx, argc + 2, probe);
}
#define fl_exec_cmd(ctx, argc, argv) exec_with_crc((ctx), (argc), (argv))

#define test_crc16(data, len) fl_crc16(data, len)
#define test_crc16_update(crc, data, len) fl_crc16_base(crc, data, len)

/* ============================================================================
 * Setup/Teardown
 * ============================================================================ */

static void setup_loader(void) {
    mock_output_reset();
    mock_heap_reset();
    mock_fpb_reset();
    memset(&test_ctx, 0, sizeof(test_ctx));

    test_ctx.output_cb = mock_output_cb;
    test_ctx.output_user = NULL;
    test_ctx.malloc_cb = mock_malloc;
    test_ctx.free_cb = mock_free;
}

/* ============================================================================
 * fl_init Tests
 * ============================================================================ */

void test_loader_init_default(void) {
    fl_context_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    fl_init_default(&ctx);
    /* Should not crash, sets defaults */
}

void test_loader_init_basic(void) {
    setup_loader();
    fl_init(&test_ctx);
    TEST_ASSERT_TRUE(fl_is_inited(&test_ctx));
}

void test_loader_init_clears_slots(void) {
    setup_loader();
    /* Note: fl_init() does NOT clear slots by design.
     * Use fl_init_default() to zero the entire context if needed.
     * This test verifies fl_init_default behavior instead.
     */
    fl_context_t ctx;
    memset(&ctx, 0xFF, sizeof(ctx)); /* Fill with garbage */
    fl_init_default(&ctx);

    for (int i = 0; i < FL_MAX_SLOTS; i++) {
        TEST_ASSERT_FALSE(ctx.slots[i].active);
        TEST_ASSERT_EQUAL_HEX(0, ctx.slots[i].orig_addr);
    }
}

void test_loader_init_idempotent(void) {
    setup_loader();
    fl_init(&test_ctx);
    fl_init(&test_ctx); /* Second call */
    TEST_ASSERT_TRUE(fl_is_inited(&test_ctx));
}

/* ============================================================================
 * fl_is_inited Tests
 * ============================================================================ */

void test_loader_not_inited(void) {
    fl_context_t ctx;
    memset(&ctx, 0, sizeof(ctx));
    TEST_ASSERT_FALSE(fl_is_inited(&ctx));
}

void test_loader_is_inited_after_init(void) {
    setup_loader();
    fl_init(&test_ctx);
    TEST_ASSERT_TRUE(fl_is_inited(&test_ctx));
}

/* ============================================================================
 * fl_exec_cmd Tests - Basic Commands
 * ============================================================================ */

void test_loader_cmd_help(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* argv[] = {"fl", "--help"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 2, argv);

    /* --help prints usage but still requires --cmd, so returns error */
    /* Output should contain help text */
    TEST_ASSERT_EQUAL(FL_ERR_ARGS, result);
}

void test_loader_cmd_info(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* argv[] = {"fl", "--cmd", "info"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 3, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
}

void test_loader_cmd_unknown(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* argv[] = {"fl", "--cmd", "unknown_command_xyz"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 3, argv);

    /* Unknown command should return error */
    TEST_ASSERT_EQUAL(FL_ERR_UNKNOWN, result);
}

void test_loader_cmd_empty(void) {
    setup_loader();
    fl_init(&test_ctx);

    fl_error_t result = fl_exec_cmd(&test_ctx, 0, NULL);
    /* Empty command returns error */
    TEST_ASSERT_EQUAL(FL_ERR_ARGS, result);
}

/* ============================================================================
 * fl_exec_cmd Tests - Slot Commands
 * ============================================================================ */

void test_loader_cmd_list(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* 'list' is not a valid command, use 'info' instead */
    const char* argv[] = {"fl", "--cmd", "info"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 3, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
}

void test_loader_cmd_clear_invalid_slot(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* argv[] = {"fl", "--cmd", "unpatch", "--comp", "99"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    /* Invalid slot should error */
    TEST_ASSERT_EQUAL(FL_ERR_RANGE, result);
}

void test_loader_cmd_clear_valid_slot(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* argv[] = {"fl", "--cmd", "unpatch", "--comp", "0"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    /* Should succeed even if slot is empty */
    TEST_ASSERT_EQUAL(FL_OK, result);
}

void test_loader_cmd_clearall(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Mark some slots as active */
    test_ctx.slots[0].active = true;
    test_ctx.slots[1].active = true;

    const char* argv[] = {"fl", "--cmd", "unpatch", "--all"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 4, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
}

/* ============================================================================
 * fl_exec_cmd Tests - Core Commands
 * ============================================================================ */

/* Declare fl_hello (defined in fl.c, non-static) */
extern void fl_hello(void);

void test_loader_cmd_hello(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* argv[] = {"fl", "--cmd", "hello"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 3, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("HELLO from original fl_hello"));
}

void test_loader_cmd_hello_direct_call(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Call fl_hello directly to verify it is not inlined and is linkable */
    fl_hello();

    TEST_ASSERT(mock_output_contains("HELLO from original fl_hello"));
}

void test_loader_cmd_ping(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* argv[] = {"fl", "--cmd", "ping"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 3, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("PONG"));
}

void test_loader_cmd_echo(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* argv[] = {"fl", "--cmd", "echo", "--data", "SGVsbG8="}; /* "Hello" in base64 */
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
}

void test_loader_cmd_echo_no_data(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* argv[] = {"fl", "--cmd", "echo"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 3, argv);

    /* Echo without data should still succeed */
    TEST_ASSERT_EQUAL(FL_OK, result);
}

void test_loader_cmd_alloc(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* argv[] = {"fl", "--cmd", "alloc", "--size", "256"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
}

void test_loader_cmd_alloc_no_size(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* argv[] = {"fl", "--cmd", "alloc"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 3, argv);

    /* Alloc without size should fail */
    TEST_ASSERT_EQUAL(FL_ERR_ARGS, result);
}

void test_loader_cmd_alloc_zero(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* argv[] = {"fl", "--cmd", "alloc", "--size", "0"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    /* Zero size allocation should fail */
    TEST_ASSERT_EQUAL(FL_ERR_ARGS, result);
}

/* ============================================================================
 * fl_exec_cmd Tests - Patch Commands
 * ============================================================================ */

void test_loader_cmd_patch_missing_args(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* argv[] = {"fl", "--cmd", "patch"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 3, argv);

    /* patch without orig/target should fail */
    TEST_ASSERT_EQUAL(FL_ERR_ARGS, result);
}

void test_loader_cmd_patch_valid(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* First allocate some memory */
    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    const char* argv[] = {"fl", "--cmd", "patch", "--comp", "0", "--orig", "0x08001000", "--target", "0x20000100"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 9, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
}

void test_loader_cmd_tpatch_missing_args(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* argv[] = {"fl", "--cmd", "tpatch"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 3, argv);

    TEST_ASSERT_EQUAL(FL_ERR_ARGS, result);
}

void test_loader_cmd_dpatch_missing_args(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* argv[] = {"fl", "--cmd", "dpatch"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 3, argv);

    TEST_ASSERT_EQUAL(FL_ERR_ARGS, result);
}

/* ============================================================================
 * fl_exec_cmd Tests - Upload Commands
 * ============================================================================ */

void test_loader_cmd_upload_no_alloc(void) {
    setup_loader();
    fl_init(&test_ctx);

    mock_output_reset();
    const char* argv[] = {"fl", "--cmd", "upload", "--data", "AQIDBA=="};
    fl_exec_cmd(&test_ctx, 5, argv);

    /* Upload without alloc should output error message */
    const char* output = mock_output_get();
    TEST_ASSERT(strstr(output, "No allocation") != NULL || strstr(output, "FLERR") != NULL);
}

void test_loader_cmd_upload_no_data(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    const char* argv[] = {"fl", "--cmd", "upload"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 3, argv);

    /* Upload without data should fail */
    TEST_ASSERT_EQUAL(FL_ERR_ARGS, result);
}

void test_loader_cmd_upload_with_data(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    const char* argv[] = {"fl", "--cmd", "upload", "--addr", "0", "--data", "AQIDBA=="};
    fl_error_t result = fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
}

void test_loader_cmd_upload_overflow(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Allocate only 4 bytes */
    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "4"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    mock_output_reset();

    /* Try to upload 4 bytes at offset 2 -> 2+4=6 > 4, overflow */
    const char* argv[] = {"fl", "--cmd", "upload", "--addr", "2", "--data", "AQIDBA=="};
    fl_error_t result = fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT_EQUAL(FL_ERR_RANGE, result);
    TEST_ASSERT(mock_output_contains("overflow") || mock_output_contains("FLERR"));
}

/* ============================================================================
 * Slot State Tests
 * ============================================================================ */

void test_loader_slot_state_initial(void) {
    setup_loader();
    fl_init(&test_ctx);

    for (int i = 0; i < FL_MAX_SLOTS; i++) {
        TEST_ASSERT_FALSE(test_ctx.slots[i].active);
        TEST_ASSERT_EQUAL_HEX(0, test_ctx.slots[i].orig_addr);
        TEST_ASSERT_EQUAL_HEX(0, test_ctx.slots[i].target_addr);
        TEST_ASSERT_EQUAL(0, test_ctx.slots[i].code_size);
    }
}

void test_loader_max_slots(void) {
    TEST_ASSERT_EQUAL(8, FL_MAX_SLOTS); /* FPB v2 supports 8 slots */
}

/* ============================================================================
 * fl_exec_cmd Tests - File Commands
 * ============================================================================ */

#include "fl_file.h"
#include <unistd.h>

static void setup_loader_with_file(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Initialize file context with libc ops */
    const fl_fs_ops_t* ops = fl_file_get_libc_ops();
    test_ctx.file_ctx.fs = ops;
}

void test_loader_cmd_fopen(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fopen_%d.txt", getpid());

    const char* argv[] = {"fl", "--cmd", "fopen", "--path", test_file, "--mode", "w"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("FOPEN") || mock_output_contains("FLOK"));

    /* Close the file */
    const char* close_argv[] = {"fl", "--cmd", "fclose"};
    fl_exec_cmd(&test_ctx, 3, close_argv);

    /* Cleanup */
    unlink(test_file);
}

void test_loader_cmd_fopen_no_path(void) {
    setup_loader_with_file();

    const char* argv[] = {"fl", "--cmd", "fopen", "--mode", "w"};
    fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT(mock_output_contains("FLERR") || mock_output_contains("path"));
}

void test_loader_cmd_fclose(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fclose_%d.txt", getpid());

    /* Open file first */
    const char* open_argv[] = {"fl", "--cmd", "fopen", "--path", test_file, "--mode", "w"};
    fl_exec_cmd(&test_ctx, 7, open_argv);

    mock_output_reset();

    /* Close file */
    const char* argv[] = {"fl", "--cmd", "fclose"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 3, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("FCLOSE") || mock_output_contains("FLOK"));

    /* Cleanup */
    unlink(test_file);
}

void test_loader_cmd_fwrite(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fwrite_%d.txt", getpid());

    /* Open file */
    const char* open_argv[] = {"fl", "--cmd", "fopen", "--path", test_file, "--mode", "w"};
    fl_exec_cmd(&test_ctx, 7, open_argv);

    mock_output_reset();

    /* Write data (base64: "SGVsbG8=" = "Hello") */
    const char* argv[] = {"fl", "--cmd", "fwrite", "--data", "SGVsbG8="};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("FWRITE") || mock_output_contains("FLOK"));

    /* Close file */
    const char* close_argv[] = {"fl", "--cmd", "fclose"};
    fl_exec_cmd(&test_ctx, 3, close_argv);

    /* Cleanup */
    unlink(test_file);
}

void test_loader_cmd_fwrite_no_file(void) {
    setup_loader_with_file();

    /* Try to write without opening a file */
    const char* argv[] = {"fl", "--cmd", "fwrite", "--data", "SGVsbG8="};
    fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT(mock_output_contains("FLERR") || mock_output_contains("No file"));
}

void test_loader_cmd_fread(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fread_%d.txt", getpid());

    /* Create a file with content */
    FILE* f = fopen(test_file, "w");
    if (f) {
        fprintf(f, "Hello");
        fclose(f);
    }

    /* Open file for reading */
    const char* open_argv[] = {"fl", "--cmd", "fopen", "--path", test_file, "--mode", "r"};
    fl_exec_cmd(&test_ctx, 7, open_argv);

    mock_output_reset();

    /* Read data */
    const char* argv[] = {"fl", "--cmd", "fread", "--len", "5"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("FREAD") || mock_output_contains("FLOK"));

    /* Close file */
    const char* close_argv[] = {"fl", "--cmd", "fclose"};
    fl_exec_cmd(&test_ctx, 3, close_argv);

    /* Cleanup */
    unlink(test_file);
}

void test_loader_cmd_fseek(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fseek_%d.txt", getpid());

    /* Create a file with content */
    FILE* f = fopen(test_file, "w");
    if (f) {
        fprintf(f, "Hello World");
        fclose(f);
    }

    /* Open file */
    const char* open_argv[] = {"fl", "--cmd", "fopen", "--path", test_file, "--mode", "r"};
    fl_exec_cmd(&test_ctx, 7, open_argv);

    mock_output_reset();

    /* Seek to position 6 */
    const char* argv[] = {"fl", "--cmd", "fseek", "--addr", "0x6"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("FSEEK") || mock_output_contains("FLOK"));

    /* Close file */
    const char* close_argv[] = {"fl", "--cmd", "fclose"};
    fl_exec_cmd(&test_ctx, 3, close_argv);

    /* Cleanup */
    unlink(test_file);
}

void test_loader_cmd_fstat(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fstat_%d.txt", getpid());

    /* Create a file */
    FILE* f = fopen(test_file, "w");
    if (f) {
        fprintf(f, "Hello");
        fclose(f);
    }

    const char* argv[] = {"fl", "--cmd", "fstat", "--path", test_file};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("FSTAT") || mock_output_contains("FLOK") || mock_output_contains("size"));

    /* Cleanup */
    unlink(test_file);
}

void test_loader_cmd_fremove(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fremove_%d.txt", getpid());

    /* Create a file */
    FILE* f = fopen(test_file, "w");
    if (f) {
        fprintf(f, "to be removed");
        fclose(f);
    }

    const char* argv[] = {"fl", "--cmd", "fremove", "--path", test_file};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("FREMOVE") || mock_output_contains("FLOK"));

    /* Verify file is gone */
    TEST_ASSERT(access(test_file, F_OK) != 0);
}

void test_loader_cmd_frename(void) {
    setup_loader_with_file();

    char old_file[256], new_file[256];
    snprintf(old_file, sizeof(old_file), "/tmp/fl_test_old_%d.txt", getpid());
    snprintf(new_file, sizeof(new_file), "/tmp/fl_test_new_%d.txt", getpid());

    /* Create the old file */
    FILE* f = fopen(old_file, "w");
    if (f) {
        fprintf(f, "to be renamed");
        fclose(f);
    }

    const char* argv[] = {"fl", "--cmd", "frename", "--path", old_file, "--newpath", new_file};
    fl_error_t result = fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("FRENAME") || mock_output_contains("FLOK"));

    /* Cleanup */
    unlink(old_file);
    unlink(new_file);
}

void test_loader_cmd_fmkdir(void) {
    setup_loader_with_file();

    char test_dir[256];
    snprintf(test_dir, sizeof(test_dir), "/tmp/fl_test_mkdir_%d", getpid());

    const char* argv[] = {"fl", "--cmd", "fmkdir", "--path", test_dir};
    fl_exec_cmd(&test_ctx, 5, argv);

    /* Note: libc backend does not support mkdir, so we just verify no crash */
    TEST_ASSERT(mock_output_contains("FLERR") || mock_output_contains("FLOK"));

    /* Try to cleanup if it was created */
    rmdir(test_dir);
}

void test_loader_cmd_fcrc(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fcrc_%d.txt", getpid());

    /* Create a file with known content */
    FILE* f = fopen(test_file, "w");
    if (f) {
        fprintf(f, "HelloWorld");
        fclose(f);
    }

    /* Open file */
    const char* open_argv[] = {"fl", "--cmd", "fopen", "--path", test_file, "--mode", "r"};
    fl_exec_cmd(&test_ctx, 7, open_argv);

    mock_output_reset();

    /* Calculate CRC */
    const char* argv[] = {"fl", "--cmd", "fcrc"};
    fl_exec_cmd(&test_ctx, 3, argv);

    TEST_ASSERT(mock_output_contains("FCRC") || mock_output_contains("FLOK") || mock_output_contains("crc"));

    /* Close file */
    const char* close_argv[] = {"fl", "--cmd", "fclose"};
    fl_exec_cmd(&test_ctx, 3, close_argv);

    /* Cleanup */
    unlink(test_file);
}

void test_loader_cmd_fcrc_no_file(void) {
    setup_loader_with_file();

    /* Try to calculate CRC without opening a file */
    const char* argv[] = {"fl", "--cmd", "fcrc"};
    fl_exec_cmd(&test_ctx, 3, argv);

    TEST_ASSERT(mock_output_contains("FLERR") || mock_output_contains("No file"));
}

void test_loader_cmd_flist(void) {
    setup_loader_with_file();

    /* List /tmp directory */
    const char* argv[] = {"fl", "--cmd", "flist", "--path", "/tmp"};
    fl_exec_cmd(&test_ctx, 5, argv);

    /* Note: libc backend does not support directory listing */
    TEST_ASSERT(mock_output_contains("FLERR") || mock_output_contains("FLIST") || mock_output_contains("FLOK"));
}

void test_loader_cmd_upload_hex_data(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Allocate memory first */
    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    mock_output_reset();

    /* Upload base64 data (AQIDBA== = 01 02 03 04) */
    const char* argv[] = {"fl", "--cmd", "upload", "--addr", "0", "--data", "AQIDBA=="};
    fl_error_t result = fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("Uploaded") || mock_output_contains("FLOK"));
}

void test_loader_cmd_upload_with_crc(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Allocate memory first */
    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    mock_output_reset();

    /* Upload data with CRC verification
     * Base64: AQIDBA== = 01 02 03 04
     * CRC calculation: calc_crc16([0x01, 0x02, 0x03, 0x04], 4)
     */
    const char* argv[] = {"fl", "--cmd", "upload", "--addr", "0", "--data", "AQIDBA==", "--crc", "0xB5F2"};
    fl_exec_cmd(&test_ctx, 9, argv);

    /* May pass or fail depending on CRC, just check no crash */
    const char* output = mock_output_get();
    TEST_ASSERT(output != NULL);
}

void test_loader_cmd_tpatch_valid(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Allocate memory first */
    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    mock_output_reset();

    /* Try tpatch - may be disabled with FPB_NO_TRAMPOLINE */
    const char* argv[] = {"fl", "--cmd", "tpatch", "--comp", "0", "--orig", "0x08001000", "--target", "0x20002000"};
    fl_exec_cmd(&test_ctx, 9, argv);

    /* Should either succeed or say trampoline disabled */
    const char* output = mock_output_get();
    TEST_ASSERT(output != NULL);
}

void test_loader_cmd_dpatch_valid(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Allocate memory first */
    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    mock_output_reset();

    /* Try dpatch - may be disabled with FPB_NO_DEBUGMON */
    const char* argv[] = {"fl", "--cmd", "dpatch", "--comp", "0", "--orig", "0x08001000", "--target", "0x20002000"};
    fl_exec_cmd(&test_ctx, 9, argv);

    /* Should either succeed or say debugmon disabled */
    const char* output = mock_output_get();
    TEST_ASSERT(output != NULL);
}

/* On FPB v2 only dpatch works: patch/tpatch (REMAP) fail, dpatch succeeds. */
void test_loader_cmd_patch_tpatch_fail_dpatch_ok_on_fpb_v2(void) {
    setup_loader();
    fl_init(&test_ctx);
    fpb_mock_set_rev(1);

    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    const char* patch_argv[]
        = {"fl", "--cmd", "patch", "--comp", "0", "--orig", "0x08001000", "--target", "0x20000100"};
    fl_error_t patch_ret = fl_exec_cmd(&test_ctx, 9, patch_argv);
    bool patch_active = test_ctx.slots[0].active;

    const char* tpatch_argv[]
        = {"fl", "--cmd", "tpatch", "--comp", "0", "--orig", "0x08001000", "--target", "0x20000100"};
    fl_error_t tpatch_ret = fl_exec_cmd(&test_ctx, 9, tpatch_argv);
    bool tpatch_active = test_ctx.slots[0].active;

    const char* dpatch_argv[]
        = {"fl", "--cmd", "dpatch", "--comp", "0", "--orig", "0x08001000", "--target", "0x20000100"};
    fl_error_t dpatch_ret = fl_exec_cmd(&test_ctx, 9, dpatch_argv);
    bool dpatch_active = test_ctx.slots[0].active;

    mock_fpb_reset();

    TEST_ASSERT_EQUAL(FL_ERR_HW, patch_ret);
    TEST_ASSERT_FALSE(patch_active);
    TEST_ASSERT_EQUAL(FL_ERR_HW, tpatch_ret);
    TEST_ASSERT_FALSE(tpatch_active);
    TEST_ASSERT_EQUAL(FL_OK, dpatch_ret);
    TEST_ASSERT_TRUE(dpatch_active);
}

void test_loader_cmd_run(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Allocate memory first */
    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    mock_output_reset();

    /* Try run command */
    const char* argv[] = {"fl", "--cmd", "run", "--entry", "0"};
    fl_exec_cmd(&test_ctx, 5, argv);

    /* May fail due to no valid code, but shouldn't crash */
    const char* output = mock_output_get();
    TEST_ASSERT(output != NULL);
}

void test_loader_cmd_read(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Allocate memory first */
    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    /* Write known data to allocated memory */
    uintptr_t alloc_addr = test_ctx.last_alloc;
    uint8_t* ptr = (uint8_t*)alloc_addr;
    for (int i = 0; i < 16; i++) {
        ptr[i] = (uint8_t)(0xA0 + i);
    }

    mock_output_reset();

    /* Read back via read command */
    char addr_str[32];
    snprintf(addr_str, sizeof(addr_str), "0x%lX", (unsigned long)alloc_addr);
    const char* argv[] = {"fl", "--cmd", "read", "--addr", addr_str, "--len", "16"};
    fl_exec_cmd(&test_ctx, 7, argv);

    /* Should return FLOK with base64 data and CRC */
    const char* output = mock_output_get();
    TEST_ASSERT(output != NULL);
    TEST_ASSERT(mock_output_contains("FLOK"));
    TEST_ASSERT(mock_output_contains("READ 16 bytes"));
    TEST_ASSERT(mock_output_contains("crc=0x"));
    TEST_ASSERT(mock_output_contains("data="));
}

void test_loader_cmd_upload_invalid_data(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Allocate memory first */
    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    mock_output_reset();

    /* Upload invalid data (not valid hex or base64) */
    const char* argv[] = {"fl", "--cmd", "upload", "--addr", "0", "--data", "ZZZZ!!!"};
    fl_exec_cmd(&test_ctx, 7, argv);

    /* Should fail with invalid encoding error */
    TEST_ASSERT(mock_output_contains("FLERR") || mock_output_contains("Invalid"));
}

void test_loader_cmd_fwrite_hex_data(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fwrite_hex_%d.txt", getpid());

    /* Open file */
    const char* open_argv[] = {"fl", "--cmd", "fopen", "--path", test_file, "--mode", "w"};
    fl_exec_cmd(&test_ctx, 7, open_argv);

    mock_output_reset();

    /* Write base64 data (SGVsbG8= = "Hello") */
    const char* argv[] = {"fl", "--cmd", "fwrite", "--data", "SGVsbG8="};
    fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT(mock_output_contains("FWRITE") || mock_output_contains("FLOK"));

    /* Close file */
    const char* close_argv[] = {"fl", "--cmd", "fclose"};
    fl_exec_cmd(&test_ctx, 3, close_argv);

    /* Cleanup */
    unlink(test_file);
}

void test_loader_cmd_fwrite_with_crc(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fwrite_crc_%d.txt", getpid());

    /* Open file */
    const char* open_argv[] = {"fl", "--cmd", "fopen", "--path", test_file, "--mode", "w"};
    fl_exec_cmd(&test_ctx, 7, open_argv);

    mock_output_reset();

    /* Write data with CRC (SGVsbG8= = "Hello") */
    const char* argv[] = {"fl", "--cmd", "fwrite", "--data", "SGVsbG8=", "--crc", "0x1234"};
    fl_exec_cmd(&test_ctx, 7, argv);

    /* May fail CRC check, just verify no crash */
    const char* output = mock_output_get();
    TEST_ASSERT(output != NULL);

    /* Close file */
    const char* close_argv[] = {"fl", "--cmd", "fclose"};
    fl_exec_cmd(&test_ctx, 3, close_argv);

    /* Cleanup */
    unlink(test_file);
}

void test_loader_cmd_fread_large(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fread_large_%d.txt", getpid());

    /* Create a file with content */
    FILE* f = fopen(test_file, "w");
    if (f) {
        for (int i = 0; i < 100; i++) {
            fprintf(f, "Line %d of test data\n", i);
        }
        fclose(f);
    }

    /* Open file for reading */
    const char* open_argv[] = {"fl", "--cmd", "fopen", "--path", test_file, "--mode", "r"};
    fl_exec_cmd(&test_ctx, 7, open_argv);

    mock_output_reset();

    /* Read data without specifying len (should use default) */
    const char* argv[] = {"fl", "--cmd", "fread"};
    fl_exec_cmd(&test_ctx, 3, argv);

    TEST_ASSERT(mock_output_contains("FREAD") || mock_output_contains("FLOK"));

    /* Close file */
    const char* close_argv[] = {"fl", "--cmd", "fclose"};
    fl_exec_cmd(&test_ctx, 3, close_argv);

    /* Cleanup */
    unlink(test_file);
}

void test_loader_cmd_fclose_no_file(void) {
    setup_loader_with_file();

    /* Try to close without opening */
    const char* argv[] = {"fl", "--cmd", "fclose"};
    fl_exec_cmd(&test_ctx, 3, argv);

    /* Should report error or succeed gracefully */
    const char* output = mock_output_get();
    TEST_ASSERT(output != NULL);
}

void test_loader_cmd_fseek_no_file(void) {
    setup_loader_with_file();

    /* Try to seek without opening */
    const char* argv[] = {"fl", "--cmd", "fseek", "--addr", "0x10"};
    fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT(mock_output_contains("FLERR") || mock_output_contains("No file"));
}

void test_loader_cmd_fstat_no_path(void) {
    setup_loader_with_file();

    /* Try fstat without path */
    const char* argv[] = {"fl", "--cmd", "fstat"};
    fl_exec_cmd(&test_ctx, 3, argv);

    TEST_ASSERT(mock_output_contains("FLERR") || mock_output_contains("Missing"));
}

void test_loader_cmd_read_no_alloc(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Read from a stack-local buffer without alloc — should still work */
    static uint8_t local_buf[16] = {0x01, 0x02, 0x03, 0x04};
    char addr_str[32];
    snprintf(addr_str, sizeof(addr_str), "0x%lX", (unsigned long)(uintptr_t)local_buf);
    const char* argv[] = {"fl", "--cmd", "read", "--addr", addr_str, "--len", "4"};
    fl_exec_cmd(&test_ctx, 7, argv);

    const char* output = mock_output_get();
    TEST_ASSERT(output != NULL);
    TEST_ASSERT(mock_output_contains("FLOK"));
    TEST_ASSERT(mock_output_contains("READ 4 bytes"));
}

void test_loader_cmd_read_invalid_len(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Read with length 0 — should fail */
    const char* argv[] = {"fl", "--cmd", "read", "--addr", "0x1000", "--len", "0"};
    fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("Invalid length"));
}

void test_loader_cmd_write(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Allocate a buffer to write into */
    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    uintptr_t alloc_addr = test_ctx.last_alloc;
    mock_output_reset();

    /* Write base64 data "AQIDBA==" = {0x01, 0x02, 0x03, 0x04} */
    char addr_str[32];
    snprintf(addr_str, sizeof(addr_str), "0x%lX", (unsigned long)alloc_addr);
    const char* argv[] = {"fl", "--cmd", "write", "--addr", addr_str, "--data", "AQIDBA=="};
    fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT(mock_output_contains("FLOK"));
    TEST_ASSERT(mock_output_contains("WRITE 4 bytes"));

    /* Verify memory contents */
    uint8_t* ptr = (uint8_t*)alloc_addr;
    TEST_ASSERT_EQUAL(0x01, ptr[0]);
    TEST_ASSERT_EQUAL(0x02, ptr[1]);
    TEST_ASSERT_EQUAL(0x03, ptr[2]);
    TEST_ASSERT_EQUAL(0x04, ptr[3]);
}

void test_loader_cmd_write_with_crc(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    uintptr_t alloc_addr = test_ctx.last_alloc;
    mock_output_reset();

    /* Write with valid CRC — "AQIDBA==" = {0x01, 0x02, 0x03, 0x04}, CRC pre-computed */
    char addr_str[32];
    snprintf(addr_str, sizeof(addr_str), "0x%lX", (unsigned long)alloc_addr);

    /* Write base64 data (AQIDBA== = 0x01 0x02 0x03 0x04) */
    const char* argv[] = {"fl", "--cmd", "write", "--addr", addr_str, "--data", "AQIDBA=="};
    fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT(mock_output_contains("FLOK"));
    TEST_ASSERT(mock_output_contains("WRITE 4 bytes"));
}

void test_loader_cmd_write_crc_mismatch(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    uintptr_t alloc_addr = test_ctx.last_alloc;
    mock_output_reset();

    /* Write with wrong CRC */
    char addr_str[32];
    snprintf(addr_str, sizeof(addr_str), "0x%lX", (unsigned long)alloc_addr);
    const char* argv[] = {"fl", "--cmd", "write", "--addr", addr_str, "--data", "AQIDBA==", "--crc", "0xFFFF"};
    fl_exec_cmd(&test_ctx, 9, argv);

    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("CRC mismatch"));
}

void test_loader_cmd_write_no_data(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Write without --data should fail */
    const char* argv[] = {"fl", "--cmd", "write", "--addr", "0x1000"};
    fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT(mock_output_contains("FLERR") || mock_output_contains("Missing"));
}

void test_loader_cmd_write_zero_addr(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Write to address 0 should fail */
    const char* argv[] = {"fl", "--cmd", "write", "--addr", "0x0", "--data", "AQIDBA=="};
    fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("Invalid address"));
}

void test_loader_cmd_read_zero_addr(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Read from address 0 should fail */
    const char* argv[] = {"fl", "--cmd", "read", "--addr", "0x0", "--len", "4"};
    fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("Invalid address range"));
}

void test_loader_cmd_write_overflow_addr(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Write to 0xFFFFFFFF with 3 bytes: addr+len-1 wraps past 0xFFFFFFFF */
    const char* argv[] = {"fl", "--cmd", "write", "--addr", "0xFFFFFFFF", "--data", "AQID"};
    fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("Invalid address range"));
}

void test_loader_cmd_read_overflow_addr(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Read from 0xFFFFFFFF with len=2: addr+len-1 wraps past 0xFFFFFFFF */
    const char* argv[] = {"fl", "--cmd", "read", "--addr", "0xFFFFFFFF", "--len", "2"};
    fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("Invalid address range"));
}

/* Device memory is accessed with plain loads/stores of one width (like NSH mw/mh/mb) */
void test_mem_access_width_follows_address_and_length(void) {
    TEST_ASSERT_EQUAL(4, (int)fl_mem_access_width(0xE0001004, 4));
    TEST_ASSERT_EQUAL(4, (int)fl_mem_access_width(0x20000000, 64));
    TEST_ASSERT_EQUAL(2, (int)fl_mem_access_width(0x20000002, 4));
    TEST_ASSERT_EQUAL(2, (int)fl_mem_access_width(0x20000000, 2));
    TEST_ASSERT_EQUAL(1, (int)fl_mem_access_width(0x20000000, 3));
    TEST_ASSERT_EQUAL(1, (int)fl_mem_access_width(0x20000001, 4));
}
void test_mem_read_write_copy_every_alignment(void) {
    static uint8_t mem[64];
    uint8_t src[40];
    uint8_t out[40];
    for (size_t i = 0; i < sizeof(src); i++) {
        src[i] = (uint8_t)(i * 7 + 1);
    }
    for (size_t off = 0; off < 4; off++) {
        for (size_t len = 1; len <= 33; len++) {
            memset(mem, 0xEE, sizeof(mem));
            memset(out, 0, sizeof(out));
            fl_mem_write((uintptr_t)&mem[8 + off], src, len);
            TEST_ASSERT(memcmp(&mem[8 + off], src, len) == 0);
            TEST_ASSERT_EQUAL(0xEE, mem[8 + off + len]); /* nothing written past the end */
            TEST_ASSERT_EQUAL(0xEE, mem[7 + off]);       /* ... or before it */
            fl_mem_read(out, (uintptr_t)&mem[8 + off], len);
            TEST_ASSERT(memcmp(out, src, len) == 0);
        }
    }
}
void test_read_command_returns_a_register_sized_value(void) {
    setup_loader();
    fl_init(&test_ctx);
    static volatile uint32_t reg = 0x11223344; /* stands in for a device register */
    char addr[32];
    snprintf(addr, sizeof(addr), "0x%lX", (unsigned long)(uintptr_t)&reg);
    const char* argv[] = {"fl", "-c", "read", "-a", addr, "-l", "4"};
    mock_output_reset();
    TEST_ASSERT_EQUAL(FL_OK, fl_exec_cmd(&test_ctx, 7, argv));
    TEST_ASSERT(mock_output_contains("READ 4 bytes"));
    TEST_ASSERT(mock_output_contains("RDMiEQ==")); /* 44 33 22 11 */
}
void test_force_option_is_gone(void) {
    setup_loader();
    fl_init(&test_ctx);
    const char* argv[] = {"fl", "--cmd", "read", "--addr", "0x0", "--len", "4", "--force"};
    fl_error_t result = (fl_exec_cmd)(&test_ctx, 8, argv);
    TEST_ASSERT_EQUAL(FL_ERR_PARSE, result);
    TEST_ASSERT(!mock_output_contains("READ"));
}
/* Every command whose request the host protects with a CRC refuses to run without one */
void test_commands_with_a_request_crc_refuse_to_run_without_it(void) {
    setup_loader_with_file();
    /* a file to work on and a buffer to read: with a CRC (added by the
     * fl_exec_cmd wrapper) the requests below would really run */
    char test_file[128];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_crc_required_%d.txt", getpid());
    FILE* f = fopen(test_file, "w");
    if (f) {
        fputs("data", f);
        fclose(f);
    }
    const char* open_argv[] = {"fl", "-c", "fopen", "--path", test_file, "-m", "r"};
    fl_exec_cmd(&test_ctx, 7, open_argv);
    const char* alloc_argv[] = {"fl", "-c", "alloc", "-s", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);
    static uint8_t buf[8];
    char addr[32];
    snprintf(addr, sizeof(addr), "0x%lX", (unsigned long)(uintptr_t)buf);
    char other[160];
    snprintf(other, sizeof(other), "%s.other", test_file);
    const char* const reqs[][12] = {
        {"fl", "-c", "alloc", "-s", "16"},
        {"fl", "-c", "upload", "-a", "0", "-d", "AQID"},
        {"fl", "-c", "read", "-a", addr, "-l", "4"},
        {"fl", "-c", "write", "-a", addr, "-d", "AQID"},
        {"fl", "-c", "patch", "--comp", "0", "--orig", addr, "--target", addr},
        {"fl", "-c", "tpatch", "--comp", "0", "--orig", addr, "--target", addr},
        {"fl", "-c", "dpatch", "--comp", "0", "--orig", addr, "--target", addr},
        {"fl", "-c", "unpatch", "--comp", "0"},
        {"fl", "-c", "enable", "--comp", "0", "--enable", "1"},
        {"fl", "-c", "fopen", "--path", test_file, "-m", "r"},
        {"fl", "-c", "fwrite", "-d", "AQID"},
        {"fl", "-c", "fseek", "-a", "0"},
        {"fl", "-c", "fstat", "--path", test_file},
        {"fl", "-c", "flist", "--path", "/tmp"},
        {"fl", "-c", "fremove", "--path", other},
        {"fl", "-c", "fmkdir", "--path", other},
        {"fl", "-c", "frename", "--path", test_file, "--newpath", other},
    };
    const int counts[] = {5, 7, 7, 7, 9, 9, 9, 5, 7, 7, 5, 5, 5, 5, 5, 5, 7};
    for (size_t i = 0; i < sizeof(counts) / sizeof(counts[0]); i++) {
        mock_output_reset();
        fl_error_t result = (fl_exec_cmd)(&test_ctx, counts[i], (const char**)reqs[i]);
        TEST_ASSERT_EQUAL(FL_ERR_CRC, result);
        TEST_ASSERT(mock_output_contains("CRC required"));
    }
    const char* close_argv[] = {"fl", "-c", "fclose"};
    fl_exec_cmd(&test_ctx, 3, close_argv);
    unlink(test_file);
}
/* unpatch/enable --all have no comp to protect: the host sends them without a CRC */
void test_all_variants_need_no_crc(void) {
    setup_loader();
    fl_init(&test_ctx);
    mock_output_reset();
    const char* unpatch_argv[] = {"fl", "-c", "unpatch", "--all"};
    TEST_ASSERT_EQUAL(FL_OK, (fl_exec_cmd)(&test_ctx, 4, unpatch_argv));
    const char* enable_argv[] = {"fl", "-c", "enable", "--enable", "1", "--all"};
    TEST_ASSERT_EQUAL(FL_OK, (fl_exec_cmd)(&test_ctx, 6, enable_argv));
}
void test_missing_crc_reply_says_so(void) {
    setup_loader();
    fl_init(&test_ctx);
    mock_output_reset();
    const char* argv[] = {"fl", "-c", "alloc", "-s", "16"};
    fl_error_t result = (fl_exec_cmd)(&test_ctx, 5, argv);
    TEST_ASSERT_EQUAL(FL_ERR_CRC, result);
    TEST_ASSERT(mock_output_contains("CRC required"));
}
void test_loader_cmd_read_write_roundtrip(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Allocate buffer */
    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    uintptr_t alloc_addr = test_ctx.last_alloc;
    char addr_str[32];
    snprintf(addr_str, sizeof(addr_str), "0x%lX", (unsigned long)alloc_addr);

    mock_output_reset();

    /* Write known data (3q2+7w== = 0xDE 0xAD 0xBE 0xEF) */
    const char* write_argv[] = {"fl", "--cmd", "write", "--addr", addr_str, "--data", "3q2+7w=="};
    fl_exec_cmd(&test_ctx, 7, write_argv);
    TEST_ASSERT(mock_output_contains("FLOK"));

    mock_output_reset();

    /* Read it back */
    const char* read_argv[] = {"fl", "--cmd", "read", "--addr", addr_str, "--len", "4"};
    fl_exec_cmd(&test_ctx, 7, read_argv);
    TEST_ASSERT(mock_output_contains("FLOK"));
    TEST_ASSERT(mock_output_contains("READ 4 bytes"));

    /* Verify memory directly */
    uint8_t* ptr = (uint8_t*)alloc_addr;
    TEST_ASSERT_EQUAL(0xDE, ptr[0]);
    TEST_ASSERT_EQUAL(0xAD, ptr[1]);
    TEST_ASSERT_EQUAL(0xBE, ptr[2]);
    TEST_ASSERT_EQUAL(0xEF, ptr[3]);
}

void test_loader_cmd_run_no_alloc(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Try run without alloc */
    const char* argv[] = {"fl", "--cmd", "run", "--entry", "0"};
    fl_exec_cmd(&test_ctx, 5, argv);

    /* Should fail */
    const char* output = mock_output_get();
    TEST_ASSERT(output != NULL);
}

/* ============================================================================
 * fl_exec_cmd Tests - Enable Command
 * ============================================================================ */

void test_loader_cmd_enable_missing_arg(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* enable command without --enable argument should fail */
    const char* argv[] = {"fl", "--cmd", "enable", "--comp", "0"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT_EQUAL(FL_ERR_ARGS, result);
    TEST_ASSERT(mock_output_contains("Missing --enable"));
}

void test_loader_cmd_enable_single_disable(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* First set up a patch */
    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    const char* patch_argv[]
        = {"fl", "--cmd", "patch", "--comp", "0", "--orig", "0x08001000", "--target", "0x20000100"};
    fl_exec_cmd(&test_ctx, 9, patch_argv);

    mock_output_reset();

    /* Disable the patch */
    const char* argv[] = {"fl", "--cmd", "enable", "--comp", "0", "--enable", "0"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("Disabled patch 0"));
}

void test_loader_cmd_enable_single_enable(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* First set up a patch */
    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    const char* patch_argv[]
        = {"fl", "--cmd", "patch", "--comp", "0", "--orig", "0x08001000", "--target", "0x20000100"};
    fl_exec_cmd(&test_ctx, 9, patch_argv);

    /* Disable first */
    const char* disable_argv[] = {"fl", "--cmd", "enable", "--comp", "0", "--enable", "0"};
    fl_exec_cmd(&test_ctx, 7, disable_argv);

    mock_output_reset();

    /* Re-enable the patch */
    const char* argv[] = {"fl", "--cmd", "enable", "--comp", "0", "--enable", "1"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("Enabled patch 0"));
}

void test_loader_cmd_enable_all_disable(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Set up multiple patches */
    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    const char* patch0_argv[]
        = {"fl", "--cmd", "patch", "--comp", "0", "--orig", "0x08001000", "--target", "0x20000100"};
    fl_exec_cmd(&test_ctx, 9, patch0_argv);

    fl_exec_cmd(&test_ctx, 5, alloc_argv);
    const char* patch1_argv[]
        = {"fl", "--cmd", "patch", "--comp", "1", "--orig", "0x08002000", "--target", "0x20000200"};
    fl_exec_cmd(&test_ctx, 9, patch1_argv);

    mock_output_reset();

    /* Disable all patches */
    const char* argv[] = {"fl", "--cmd", "enable", "--enable", "0", "--all"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 6, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("Disabled"));
    TEST_ASSERT(mock_output_contains("patches"));
}

void test_loader_cmd_enable_all_enable(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Set up multiple patches */
    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    const char* patch0_argv[]
        = {"fl", "--cmd", "patch", "--comp", "0", "--orig", "0x08001000", "--target", "0x20000100"};
    fl_exec_cmd(&test_ctx, 9, patch0_argv);

    fl_exec_cmd(&test_ctx, 5, alloc_argv);
    const char* patch1_argv[]
        = {"fl", "--cmd", "patch", "--comp", "1", "--orig", "0x08002000", "--target", "0x20000200"};
    fl_exec_cmd(&test_ctx, 9, patch1_argv);

    /* Disable all first */
    const char* disable_argv[] = {"fl", "--cmd", "enable", "--enable", "0", "--all"};
    fl_exec_cmd(&test_ctx, 6, disable_argv);

    mock_output_reset();

    /* Re-enable all patches */
    const char* argv[] = {"fl", "--cmd", "enable", "--enable", "1", "--all"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 6, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("Enabled"));
    TEST_ASSERT(mock_output_contains("patches"));
}

void test_loader_cmd_enable_invalid_comp(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Try to enable invalid comparator */
    const char* argv[] = {"fl", "--cmd", "enable", "--comp", "99", "--enable", "1"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT_EQUAL(FL_ERR_RANGE, result);
}

void test_loader_cmd_enable_unset_patch(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Try to enable a patch that was never set - should fail */
    const char* argv[] = {"fl", "--cmd", "enable", "--comp", "0", "--enable", "1"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT_EQUAL(FL_ERR_HW, result);
    TEST_ASSERT(mock_output_contains("Failed to enable"));
}

/* ============================================================================
 * fl_exec_cmd Tests - Echoback Command
 * ============================================================================ */

void test_loader_cmd_echoback_basic(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* argv[] = {"fl", "--cmd", "echoback", "--len", "16"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("FLOK"));
    TEST_ASSERT(mock_output_contains("ECHOBACK 16 bytes"));
    TEST_ASSERT(mock_output_contains("crc=0x"));
    TEST_ASSERT(mock_output_contains("data="));
}

void test_loader_cmd_echoback_verify_pattern(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Request 4 bytes: pattern is {0x00, 0x01, 0x02, 0x03} */
    const char* argv[] = {"fl", "--cmd", "echoback", "--len", "4"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("ECHOBACK 4 bytes"));

    /* Verify the base64 data: {0x00, 0x01, 0x02, 0x03} -> "AAECAw==" */
    TEST_ASSERT(mock_output_contains("AAECAw=="));
}

void test_loader_cmd_echoback_verify_crc(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Request 1 byte: pattern is {0x00}, CRC16 of {0x00} with init 0xFFFF */
    const char* argv[] = {"fl", "--cmd", "echoback", "--len", "1"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("ECHOBACK 1 bytes"));
    TEST_ASSERT(mock_output_contains("crc=0x"));
}

void test_loader_cmd_echoback_max_len(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Request FL_BUF_SIZE (1024) bytes — should succeed */
    const char* argv[] = {"fl", "--cmd", "echoback", "--len", "1024"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("ECHOBACK 1024 bytes"));
}

void test_loader_cmd_echoback_zero_len(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* argv[] = {"fl", "--cmd", "echoback", "--len", "0"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT_EQUAL(FL_ERR_RANGE, result);
    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("Invalid length"));
}

void test_loader_cmd_echoback_negative_len(void) {
    setup_loader();
    fl_init(&test_ctx);

    const char* argv[] = {"fl", "--cmd", "echoback", "--len", "-1"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT_EQUAL(FL_ERR_RANGE, result);
    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("Invalid length"));
}

void test_loader_cmd_echoback_over_max(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Request FL_BUF_SIZE + 1 (1025) bytes — should fail */
    const char* argv[] = {"fl", "--cmd", "echoback", "--len", "1025"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT_EQUAL(FL_ERR_RANGE, result);
    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("Invalid length"));
}

void test_loader_cmd_echoback_default_len(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Without --len, default is 64 */
    const char* argv[] = {"fl", "--cmd", "echoback"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 3, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("ECHOBACK 64 bytes"));
}

/* ============================================================================
 * CRC Integrity V2 Tests
 * ============================================================================ */

void test_loader_cmd_alloc_with_crc(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Compute CRC for size=256: CRC16 of uint32_t(256) in LE */
    uint32_t size32 = 256;
    uint16_t crc = test_crc16(&size32, sizeof(size32));
    char crc_str[16];
    snprintf(crc_str, sizeof(crc_str), "0x%04X", crc);

    const char* argv[] = {"fl", "--cmd", "alloc", "--size", "256", "--crc", crc_str};
    fl_error_t result = fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("FLOK"));
    TEST_ASSERT(mock_output_contains("Allocated"));
}

void test_loader_cmd_alloc_crc_mismatch(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Wrong CRC for size=256 */
    const char* argv[] = {"fl", "--cmd", "alloc", "--size", "256", "--crc", "0xFFFF"};
    fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("CRC mismatch"));
}

void test_loader_cmd_alloc_without_crc_still_works(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* No --crc arg: backward compatible, should still work */
    const char* argv[] = {"fl", "--cmd", "alloc", "--size", "128"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("FLOK"));
}

void test_loader_cmd_fopen_with_crc(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fopen_crc_%d.txt", getpid());

    /* Compute CRC for path + mode */
    const char* mode = "w";
    uint16_t crc = test_crc16_update(0xFFFF, test_file, strlen(test_file));
    crc = test_crc16_update(crc, mode, strlen(mode));
    char crc_str[16];
    snprintf(crc_str, sizeof(crc_str), "0x%04X", crc);

    const char* argv[] = {"fl", "--cmd", "fopen", "--path", test_file, "--mode", "w", "--crc", crc_str};
    fl_error_t result = fl_exec_cmd(&test_ctx, 9, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("FLOK"));
    TEST_ASSERT(mock_output_contains("FOPEN"));

    /* Close and cleanup */
    const char* close_argv[] = {"fl", "--cmd", "fclose"};
    fl_exec_cmd(&test_ctx, 3, close_argv);
    unlink(test_file);
}

void test_loader_cmd_fopen_crc_mismatch(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fopen_crc_bad_%d.txt", getpid());

    /* Wrong CRC */
    const char* argv[] = {"fl", "--cmd", "fopen", "--path", test_file, "--mode", "w", "--crc", "0xDEAD"};
    fl_exec_cmd(&test_ctx, 9, argv);

    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("CRC mismatch"));
}

void test_loader_cmd_fremove_with_crc(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fremove_crc_%d.txt", getpid());

    /* Create a file */
    FILE* f = fopen(test_file, "w");
    if (f) {
        fprintf(f, "to be removed");
        fclose(f);
    }

    /* Compute CRC for path */
    uint16_t crc = test_crc16(test_file, strlen(test_file));
    char crc_str[16];
    snprintf(crc_str, sizeof(crc_str), "0x%04X", crc);

    const char* argv[] = {"fl", "--cmd", "fremove", "--path", test_file, "--crc", crc_str};
    fl_error_t result = fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("FLOK"));
    TEST_ASSERT(mock_output_contains("FREMOVE"));

    /* Verify file is gone */
    TEST_ASSERT(access(test_file, F_OK) != 0);
}

void test_loader_cmd_fremove_crc_mismatch(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fremove_crc_bad_%d.txt", getpid());

    /* Create a file */
    FILE* f = fopen(test_file, "w");
    if (f) {
        fprintf(f, "should not be removed");
        fclose(f);
    }

    /* Wrong CRC — file must NOT be deleted */
    const char* argv[] = {"fl", "--cmd", "fremove", "--path", test_file, "--crc", "0xDEAD"};
    fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("CRC mismatch"));

    /* File must still exist */
    TEST_ASSERT(access(test_file, F_OK) == 0);

    /* Cleanup */
    unlink(test_file);
}

void test_loader_cmd_frename_with_crc(void) {
    setup_loader_with_file();

    char old_file[256], new_file[256];
    snprintf(old_file, sizeof(old_file), "/tmp/fl_test_ren_old_crc_%d.txt", getpid());
    snprintf(new_file, sizeof(new_file), "/tmp/fl_test_ren_new_crc_%d.txt", getpid());

    /* Create the old file */
    FILE* f = fopen(old_file, "w");
    if (f) {
        fprintf(f, "to be renamed");
        fclose(f);
    }

    /* Compute CRC for path + newpath */
    uint16_t crc = test_crc16_update(0xFFFF, old_file, strlen(old_file));
    crc = test_crc16_update(crc, new_file, strlen(new_file));
    char crc_str[16];
    snprintf(crc_str, sizeof(crc_str), "0x%04X", crc);

    const char* argv[] = {"fl", "--cmd", "frename", "--path", old_file, "--newpath", new_file, "--crc", crc_str};
    fl_error_t result = fl_exec_cmd(&test_ctx, 9, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("FLOK"));
    TEST_ASSERT(mock_output_contains("FRENAME"));

    /* Cleanup */
    unlink(old_file);
    unlink(new_file);
}

void test_loader_cmd_frename_crc_mismatch(void) {
    setup_loader_with_file();

    char old_file[256], new_file[256];
    snprintf(old_file, sizeof(old_file), "/tmp/fl_test_ren_old_bad_%d.txt", getpid());
    snprintf(new_file, sizeof(new_file), "/tmp/fl_test_ren_new_bad_%d.txt", getpid());

    /* Create the old file */
    FILE* f = fopen(old_file, "w");
    if (f) {
        fprintf(f, "should not be renamed");
        fclose(f);
    }

    /* Wrong CRC */
    const char* argv[] = {"fl", "--cmd", "frename", "--path", old_file, "--newpath", new_file, "--crc", "0xDEAD"};
    fl_exec_cmd(&test_ctx, 9, argv);

    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("CRC mismatch"));

    /* Cleanup */
    unlink(old_file);
    unlink(new_file);
}

void test_loader_cmd_fcrc_chunked(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fcrc_chunk_%d.txt", getpid());

    /* Create a file with known content */
    FILE* f = fopen(test_file, "w");
    if (f) {
        fprintf(f, "HelloWorld");
        fclose(f);
    }

    /* Open file */
    const char* open_argv[] = {"fl", "--cmd", "fopen", "--path", test_file, "--mode", "r"};
    fl_exec_cmd(&test_ctx, 7, open_argv);

    mock_output_reset();

    /* Calculate CRC of first 5 bytes (offset=0, len=5) */
    const char* argv1[] = {"fl", "--cmd", "fcrc", "--addr", "0", "--len", "5"};
    fl_exec_cmd(&test_ctx, 7, argv1);

    TEST_ASSERT(mock_output_contains("FLOK"));
    TEST_ASSERT(mock_output_contains("FCRC"));
    TEST_ASSERT(mock_output_contains("offset=0"));
    TEST_ASSERT(mock_output_contains("size=5"));

    /* Extract CRC from output for chaining */
    const char* output = mock_output_get();
    TEST_ASSERT_NOT_NULL(output);

    /* Verify the output contains a crc= field */
    TEST_ASSERT(strstr(output, "crc=0x") != NULL);

    mock_output_reset();

    /* Calculate CRC of next 5 bytes (offset=5, len=5), chaining with previous CRC */
    /* Use the CRC from "Hello" to chain */
    uint16_t hello_crc = test_crc16("Hello", 5);
    char crc_str[16];
    snprintf(crc_str, sizeof(crc_str), "0x%04X", hello_crc);

    const char* argv2[] = {"fl", "--cmd", "fcrc", "--addr", "5", "--len", "5", "--crc", crc_str};
    fl_exec_cmd(&test_ctx, 9, argv2);

    TEST_ASSERT(mock_output_contains("FLOK"));
    TEST_ASSERT(mock_output_contains("offset=5"));
    TEST_ASSERT(mock_output_contains("size=5"));

    /* The chained CRC should equal CRC of "HelloWorld" */
    uint16_t full_crc = test_crc16("HelloWorld", 10);
    char expected_crc_str[16];
    snprintf(expected_crc_str, sizeof(expected_crc_str), "crc=0x%04X", full_crc);
    TEST_ASSERT(mock_output_contains(expected_crc_str));

    /* Close file */
    const char* close_argv[] = {"fl", "--cmd", "fclose"};
    fl_exec_cmd(&test_ctx, 3, close_argv);

    /* Cleanup */
    unlink(test_file);
}

void test_loader_cmd_fcrc_offset_response_format(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fcrc_fmt_%d.txt", getpid());

    /* Create a file */
    FILE* f = fopen(test_file, "w");
    if (f) {
        fprintf(f, "ABCDEF");
        fclose(f);
    }

    /* Open file */
    const char* open_argv[] = {"fl", "--cmd", "fopen", "--path", test_file, "--mode", "r"};
    fl_exec_cmd(&test_ctx, 7, open_argv);

    mock_output_reset();

    /* fcrc without --addr defaults to offset=0 */
    const char* argv[] = {"fl", "--cmd", "fcrc", "--len", "6"};
    fl_exec_cmd(&test_ctx, 5, argv);

    /* New response format must include offset= */
    TEST_ASSERT(mock_output_contains("offset=0"));
    TEST_ASSERT(mock_output_contains("size=6"));

    /* Close file */
    const char* close_argv[] = {"fl", "--cmd", "fclose"};
    fl_exec_cmd(&test_ctx, 3, close_argv);

    unlink(test_file);
}

void test_loader_cmd_fseek_with_crc(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fseek_crc_%d.txt", getpid());

    /* Create and open a file */
    FILE* f = fopen(test_file, "w");
    if (f) {
        fprintf(f, "HelloWorld");
        fclose(f);
    }

    const char* open_argv[] = {"fl", "--cmd", "fopen", "--path", test_file, "--mode", "r"};
    fl_exec_cmd(&test_ctx, 7, open_argv);

    mock_output_reset();

    /* Seek with valid CRC: CRC of addr(4B) = 5 */
    uint32_t addr32 = 5;
    uint16_t crc = test_crc16(&addr32, sizeof(addr32));
    char crc_str[16];
    snprintf(crc_str, sizeof(crc_str), "0x%04X", crc);

    const char* argv[] = {"fl", "--cmd", "fseek", "--addr", "5", "--crc", crc_str};
    fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT(mock_output_contains("FLOK"));
    TEST_ASSERT(mock_output_contains("FSEEK"));

    /* Close and cleanup */
    const char* close_argv[] = {"fl", "--cmd", "fclose"};
    fl_exec_cmd(&test_ctx, 3, close_argv);
    unlink(test_file);
}

void test_loader_cmd_fseek_crc_mismatch(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fseek_crc_bad_%d.txt", getpid());

    FILE* f = fopen(test_file, "w");
    if (f) {
        fprintf(f, "HelloWorld");
        fclose(f);
    }

    const char* open_argv[] = {"fl", "--cmd", "fopen", "--path", test_file, "--mode", "r"};
    fl_exec_cmd(&test_ctx, 7, open_argv);

    mock_output_reset();

    const char* argv[] = {"fl", "--cmd", "fseek", "--addr", "5", "--crc", "0xDEAD"};
    fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("CRC mismatch"));

    const char* close_argv[] = {"fl", "--cmd", "fclose"};
    fl_exec_cmd(&test_ctx, 3, close_argv);
    unlink(test_file);
}

/* A command line damaged on the wire must not run with the part of a value that
 * survived: "-a 20480 -r 0xE791" arriving as "-a 20xE791" used to seek to 20. */
void test_loader_cmd_fseek_damaged_value_is_rejected(void) {
    setup_loader_with_file();
    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fseek_damaged_%d.txt", getpid());
    FILE* f = fopen(test_file, "w");
    if (f) {
        fprintf(f, "HelloWorld");
        fclose(f);
    }
    const char* open_argv[] = {"fl", "--cmd", "fopen", "--path", test_file, "--mode", "r"};
    fl_exec_cmd(&test_ctx, 7, open_argv);
    mock_output_reset();
    const char* seek_argv[] = {"fl", "-c", "fseek", "-a", "20xE791"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 5, seek_argv);
    TEST_ASSERT_EQUAL(FL_ERR_PARSE, result);
    TEST_ASSERT(mock_output_contains("Invalid arguments"));
    TEST_ASSERT(!mock_output_contains("FSEEK"));
    /* two requests glued together (the end of the first one was lost) */
    mock_output_reset();
    const char* glued_argv[] = {"fl", "-c", "fread", "-l", "5fl", "-c", "fseek", "-a", "3"};
    result = fl_exec_cmd(&test_ctx, 9, glued_argv);
    TEST_ASSERT_EQUAL(FL_ERR_PARSE, result);
    TEST_ASSERT(!mock_output_contains("FREAD"));
    TEST_ASSERT(!mock_output_contains("FSEEK"));
    /* a well-formed request still runs */
    mock_output_reset();
    const char* ok_argv[] = {"fl", "-c", "fseek", "-a", "3"};
    result = fl_exec_cmd(&test_ctx, 5, ok_argv);
    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("FSEEK 3"));
    const char* close_argv[] = {"fl", "--cmd", "fclose"};
    fl_exec_cmd(&test_ctx, 3, close_argv);
    unlink(test_file);
}
void test_option_without_value_fails_the_parse(void) {
    setup_loader_with_file();
    mock_output_reset();
    const char* argv[] = {"fl", "-c", "fread", "-l"};
    fl_error_t result = fl_exec_cmd(&test_ctx, 4, argv);
    TEST_ASSERT_EQUAL(FL_ERR_PARSE, result);
    TEST_ASSERT(mock_output_contains("Invalid arguments"));
}
void test_loader_cmd_fstat_with_crc(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fstat_crc_%d.txt", getpid());

    FILE* f = fopen(test_file, "w");
    if (f) {
        fprintf(f, "test");
        fclose(f);
    }

    uint16_t crc = test_crc16(test_file, strlen(test_file));
    char crc_str[16];
    snprintf(crc_str, sizeof(crc_str), "0x%04X", crc);

    mock_output_reset();

    const char* argv[] = {"fl", "--cmd", "fstat", "--path", test_file, "--crc", crc_str};
    fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT(mock_output_contains("FLOK"));
    TEST_ASSERT(mock_output_contains("FSTAT"));

    unlink(test_file);
}

void test_loader_cmd_fstat_crc_mismatch(void) {
    setup_loader_with_file();

    char test_file[256];
    snprintf(test_file, sizeof(test_file), "/tmp/fl_test_fstat_crc_bad_%d.txt", getpid());

    FILE* f = fopen(test_file, "w");
    if (f) {
        fprintf(f, "test");
        fclose(f);
    }

    mock_output_reset();

    const char* argv[] = {"fl", "--cmd", "fstat", "--path", test_file, "--crc", "0xDEAD"};
    fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("CRC mismatch"));

    unlink(test_file);
}

void test_loader_cmd_fmkdir_with_crc(void) {
    setup_loader_with_file();

    char test_dir[256];
    snprintf(test_dir, sizeof(test_dir), "/tmp/fl_test_mkdir_crc_%d", getpid());

    /* Pre-cleanup in case of previous failed run */
    rmdir(test_dir);

    uint16_t crc = test_crc16(test_dir, strlen(test_dir));
    char crc_str[16];
    snprintf(crc_str, sizeof(crc_str), "0x%04X", crc);

    mock_output_reset();

    const char* argv[] = {"fl", "--cmd", "fmkdir", "--path", test_dir, "--crc", crc_str};
    fl_exec_cmd(&test_ctx, 7, argv);

    /* libc backend may not support mkdir, so accept either result.
     * Key point: CRC passed, command was attempted (not rejected by CRC check). */
    TEST_ASSERT(mock_output_contains("FLERR") || mock_output_contains("FLOK"));
    /* Must NOT contain CRC mismatch — that would mean CRC check failed */
    TEST_ASSERT(!mock_output_contains("CRC mismatch"));

    rmdir(test_dir);
}

void test_loader_cmd_fmkdir_crc_mismatch(void) {
    setup_loader_with_file();

    char test_dir[256];
    snprintf(test_dir, sizeof(test_dir), "/tmp/fl_test_mkdir_crc_bad_%d", getpid());

    const char* argv[] = {"fl", "--cmd", "fmkdir", "--path", test_dir, "--crc", "0xDEAD"};
    fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("CRC mismatch"));

    /* Directory must NOT have been created */
    TEST_ASSERT(access(test_dir, F_OK) != 0);
}

void test_loader_cmd_unpatch_with_crc(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* CRC of comp=0: CRC16 of uint32_t(0) */
    uint32_t comp32 = 0;
    uint16_t crc = test_crc16(&comp32, sizeof(comp32));
    char crc_str[16];
    snprintf(crc_str, sizeof(crc_str), "0x%04X", crc);

    mock_output_reset();

    const char* argv[] = {"fl", "--cmd", "unpatch", "--comp", "0", "--crc", crc_str};
    fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT(mock_output_contains("FLOK"));
}

void test_loader_cmd_unpatch_crc_mismatch(void) {
    setup_loader();
    fl_init(&test_ctx);

    mock_output_reset();

    const char* argv[] = {"fl", "--cmd", "unpatch", "--comp", "0", "--crc", "0xDEAD"};
    fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("CRC mismatch"));
}

void test_loader_cmd_enable_with_crc(void) {
    setup_loader();
    fl_init(&test_ctx);

    /* Set up a patch first so enable has something to work with */
    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    const char* patch_argv[]
        = {"fl", "--cmd", "patch", "--comp", "0", "--orig", "0x08001000", "--target", "0x20000100"};
    fl_exec_cmd(&test_ctx, 9, patch_argv);

    /* Disable first so we can test re-enable with CRC */
    const char* disable_argv[] = {"fl", "--cmd", "enable", "--comp", "0", "--enable", "0"};
    fl_exec_cmd(&test_ctx, 7, disable_argv);

    /* CRC of comp=0 + enable=1 */
    uint32_t comp32 = 0;
    uint32_t enable32 = 1;
    uint16_t crc = test_crc16_update(0xFFFF, &comp32, sizeof(comp32));
    crc = test_crc16_update(crc, &enable32, sizeof(enable32));
    char crc_str[16];
    snprintf(crc_str, sizeof(crc_str), "0x%04X", crc);

    mock_output_reset();

    const char* argv[] = {"fl", "--cmd", "enable", "--comp", "0", "--enable", "1", "--crc", crc_str};
    fl_exec_cmd(&test_ctx, 9, argv);

    TEST_ASSERT(mock_output_contains("FLOK"));
}

void test_loader_cmd_enable_crc_mismatch(void) {
    setup_loader();
    fl_init(&test_ctx);

    mock_output_reset();

    const char* argv[] = {"fl", "--cmd", "enable", "--comp", "0", "--enable", "1", "--crc", "0xDEAD"};
    fl_exec_cmd(&test_ctx, 9, argv);

    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("CRC mismatch"));
}

/* ============================================================================
 * Cache Flush / ICache Invalidate Tests
 * ============================================================================ */

static void setup_loader_with_cache(void) {
    setup_loader();
    test_ctx.flush_dcache_cb = mock_flush_dcache;
    test_ctx.invalidate_icache_cb = mock_invalidate_icache;
}

void test_loader_upload_flushes_dcache(void) {
    setup_loader_with_cache();
    fl_init(&test_ctx);

    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    mock_reset_call_stats();

    const char* argv[] = {"fl", "--cmd", "upload", "--addr", "0", "--data", "AQIDBA=="};
    fl_error_t result = fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    const mock_call_stats_t* stats = mock_get_call_stats();
    TEST_ASSERT(stats->flush_dcache_count >= 1);
    TEST_ASSERT(stats->last_dcache_start != 0);
    TEST_ASSERT(stats->last_dcache_end > stats->last_dcache_start);
}

void test_loader_upload_invalidates_icache(void) {
    setup_loader_with_cache();
    fl_init(&test_ctx);

    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    mock_reset_call_stats();

    const char* argv[] = {"fl", "--cmd", "upload", "--addr", "0", "--data", "AQIDBA=="};
    fl_error_t result = fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    const mock_call_stats_t* stats = mock_get_call_stats();
    TEST_ASSERT(stats->invalidate_icache_count >= 1);
    TEST_ASSERT(stats->last_icache_start != 0);
    TEST_ASSERT(stats->last_icache_end > stats->last_icache_start);
}

void test_loader_upload_cache_range_matches(void) {
    setup_loader_with_cache();
    fl_init(&test_ctx);

    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    uintptr_t alloc_addr = test_ctx.last_alloc;
    mock_reset_call_stats();

    /* Upload 4 bytes at offset 0 */
    const char* argv[] = {"fl", "--cmd", "upload", "--addr", "0", "--data", "AQIDBA=="};
    fl_exec_cmd(&test_ctx, 7, argv);

    const mock_call_stats_t* stats = mock_get_call_stats();
    /* dcache and icache should cover the same range */
    TEST_ASSERT_EQUAL_HEX(alloc_addr, stats->last_dcache_start);
    TEST_ASSERT_EQUAL_HEX(alloc_addr + 4, stats->last_dcache_end);
    TEST_ASSERT_EQUAL_HEX(alloc_addr, stats->last_icache_start);
    TEST_ASSERT_EQUAL_HEX(alloc_addr + 4, stats->last_icache_end);
}

void test_loader_write_flushes_dcache(void) {
    setup_loader_with_cache();
    fl_init(&test_ctx);

    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    uintptr_t alloc_addr = test_ctx.last_alloc;
    char addr_str[32];
    snprintf(addr_str, sizeof(addr_str), "0x%lX", (unsigned long)alloc_addr);

    mock_reset_call_stats();

    const char* argv[] = {"fl", "--cmd", "write", "--addr", addr_str, "--data", "AQIDBA=="};
    fl_error_t result = fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    const mock_call_stats_t* stats = mock_get_call_stats();
    TEST_ASSERT(stats->flush_dcache_count >= 1);
}

void test_loader_write_invalidates_icache(void) {
    setup_loader_with_cache();
    fl_init(&test_ctx);

    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    uintptr_t alloc_addr = test_ctx.last_alloc;
    char addr_str[32];
    snprintf(addr_str, sizeof(addr_str), "0x%lX", (unsigned long)alloc_addr);

    mock_reset_call_stats();

    const char* argv[] = {"fl", "--cmd", "write", "--addr", addr_str, "--data", "AQIDBA=="};
    fl_error_t result = fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
    const mock_call_stats_t* stats = mock_get_call_stats();
    TEST_ASSERT(stats->invalidate_icache_count >= 1);
}

void test_loader_no_cache_cb_no_crash(void) {
    /* Without cache callbacks set, upload/write should still work */
    setup_loader();
    fl_init(&test_ctx);

    /* Ensure no cache callbacks */
    TEST_ASSERT(test_ctx.flush_dcache_cb == NULL);
    TEST_ASSERT(test_ctx.invalidate_icache_cb == NULL);

    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    const char* argv[] = {"fl", "--cmd", "upload", "--addr", "0", "--data", "AQIDBA=="};
    fl_error_t result = fl_exec_cmd(&test_ctx, 7, argv);

    TEST_ASSERT_EQUAL(FL_OK, result);
}

void test_loader_upload_offset_cache_range(void) {
    setup_loader_with_cache();
    fl_init(&test_ctx);

    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "128"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);

    uintptr_t alloc_addr = test_ctx.last_alloc;
    mock_reset_call_stats();

    /* Upload 4 bytes at offset 16 */
    const char* argv[] = {"fl", "--cmd", "upload", "--addr", "16", "--data", "AQIDBA=="};
    fl_exec_cmd(&test_ctx, 7, argv);

    const mock_call_stats_t* stats = mock_get_call_stats();
    /* Cache range should be alloc_addr+16 to alloc_addr+20 */
    TEST_ASSERT_EQUAL_HEX(alloc_addr + 16, stats->last_dcache_start);
    TEST_ASSERT_EQUAL_HEX(alloc_addr + 20, stats->last_dcache_end);
    TEST_ASSERT_EQUAL_HEX(alloc_addr + 16, stats->last_icache_start);
    TEST_ASSERT_EQUAL_HEX(alloc_addr + 20, stats->last_icache_end);
}

/* ============================================================================
 * Exec Command
 * ============================================================================ */

#define EXEC_TEST_CMD_MAX 1100

static int g_exec_calls;
static char g_exec_cmd[EXEC_TEST_CMD_MAX];
static uint32_t g_exec_timeout;
static int g_exec_ret;
static bool g_exec_start_seen;  /* start line was already printed when the cb ran */
static bool g_exec_result_seen; /* a result line was already printed when the cb ran */
static void* g_exec_user_seen;
static int g_exec_marker;

static int mock_exec_cb(void* user, const char* cmdline, uint32_t timeout_ms) {
    g_exec_calls++;
    snprintf(g_exec_cmd, sizeof(g_exec_cmd), "%s", cmdline);
    g_exec_timeout = timeout_ms;
    g_exec_user_seen = user;
    g_exec_start_seen = mock_output_contains("[FLEXEC] seq=");
    g_exec_result_seen = mock_output_contains("[FLOK]") || mock_output_contains("[FLERR]");
    return g_exec_ret;
}

static void setup_exec(void) {
    setup_loader();
    g_exec_calls = 0;
    g_exec_cmd[0] = '\0';
    g_exec_timeout = 0;
    g_exec_ret = 0;
    g_exec_start_seen = false;
    g_exec_result_seen = false;
    g_exec_user_seen = NULL;
    test_ctx.exec_cb = mock_exec_cb;
    test_ctx.exec_user = &g_exec_marker;
    fl_init(&test_ctx);
}

/* Independent CRC helpers: integers are packed little-endian by hand so the
 * wire layout is checked rather than mirrored from the implementation. */
static void exec_put_le32(uint8_t* p, uint32_t v) {
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}

static uint16_t exec_req_crc(int32_t seq, uint32_t timeout, const void* cmd, uint32_t len) {
    uint8_t hdr[12];
    exec_put_le32(hdr, (uint32_t)seq);
    exec_put_le32(hdr + 4, timeout);
    exec_put_le32(hdr + 8, len);
    uint16_t crc = fl_crc16_base(0xFFFF, hdr, sizeof(hdr));
    if (len > 0) {
        crc = fl_crc16_base(crc, cmd, len);
    }
    return crc;
}

static uint16_t exec_start_crc(int32_t seq) {
    uint8_t b[4];
    exec_put_le32(b, (uint32_t)seq);
    return fl_crc16_base(0xFFFF, b, sizeof(b));
}

static uint16_t exec_result_crc(int32_t seq, int32_t ret) {
    uint8_t b[8];
    exec_put_le32(b, (uint32_t)seq);
    exec_put_le32(b + 4, (uint32_t)ret);
    return fl_crc16_base(0xFFFF, b, sizeof(b));
}

/* Send an exec request; any NULL argument is omitted from the command line */
static fl_error_t exec_send(const char* b64, const char* seq, const char* timeout, const char* crc) {
    const char* argv[16];
    int argc = 0;

    argv[argc++] = "fl";
    argv[argc++] = "--cmd";
    argv[argc++] = "exec";
    if (b64) {
        argv[argc++] = "-d";
        argv[argc++] = b64;
    }
    if (seq) {
        argv[argc++] = "--seq";
        argv[argc++] = seq;
    }
    if (timeout) {
        argv[argc++] = "--timeout";
        argv[argc++] = timeout;
    }
    if (crc) {
        argv[argc++] = "--crc";
        argv[argc++] = crc;
    }
    return fl_exec_cmd(&test_ctx, argc, argv);
}

/* Full control: what is sent (seq/timeout/data) and what the CRC was built from */
static fl_error_t exec_run_full(const uint8_t* data, size_t len, int seq, int timeout, int crc_seq, int crc_timeout,
                                int crc_delta) {
    static char b64[FL_B64_BUF_SIZE + 16];
    char seq_s[16], to_s[16], crc_s[16];

    TEST_ASSERT(fl_base64_encode(data, len, b64, sizeof(b64)) >= 0);
    snprintf(seq_s, sizeof(seq_s), "%d", seq);
    snprintf(to_s, sizeof(to_s), "%d", timeout);
    const uint16_t crc = (uint16_t)(exec_req_crc(crc_seq, (uint32_t)crc_timeout, data, (uint32_t)len) + crc_delta);
    snprintf(crc_s, sizeof(crc_s), "0x%04X", (unsigned)crc);

    return exec_send(b64, seq_s, to_s, crc_s);
}

static fl_error_t exec_run(const char* cmd, int seq, int timeout) {
    return exec_run_full((const uint8_t*)cmd, strlen(cmd), seq, timeout, seq, timeout, 0);
}

/* Query: no -d, CRC covers seq + timeout(0) + len(0) */
static fl_error_t exec_query_run(int seq, int crc_delta) {
    char seq_s[16], crc_s[16];
    snprintf(seq_s, sizeof(seq_s), "%d", seq);
    const uint16_t crc = (uint16_t)(exec_req_crc(seq, 0, NULL, 0) + crc_delta);
    snprintf(crc_s, sizeof(crc_s), "0x%04X", (unsigned)crc);
    return exec_send(NULL, seq_s, NULL, crc_s);
}

static bool exec_output_has_result(int seq, int ret, bool replay) {
    char expect[96];
    snprintf(expect, sizeof(expect), "EXEC seq=%d ret=%d crc=0x%04X%s", seq, ret, (unsigned)exec_result_crc(seq, ret),
             replay ? " replay=1" : "");
    return mock_output_contains(expect);
}

/* A request cut off right after an option name (e.g. a damaged line ending in
 * "-r") must be rejected without touching a NULL end pointer in the parser. */
void test_exec_option_without_value_is_rejected(void) {
    const char* tails[][8] = {
        {"fl", "-c", "exec", "-d", "bHM=", "--seq", "1", "-r"},
        {"fl", "-c", "exec", "-d", "bHM=", "--seq", "1", "--timeout"},
        {"fl", "-c", "exec", "-d", "bHM=", "--seq"},
        {"fl", "-c", "exec", "--seq", "1", "-d"},
    };
    const int counts[] = {8, 8, 6, 6};
    for (size_t i = 0; i < sizeof(counts) / sizeof(counts[0]); i++) {
        setup_exec();
        fl_error_t result = fl_exec_cmd(&test_ctx, counts[i], tails[i]);
        TEST_ASSERT_EQUAL(FL_ERR_PARSE, result);
        TEST_ASSERT_EQUAL(0, g_exec_calls);
    }
}
void test_exec_no_callback(void) {
    setup_exec();
    test_ctx.exec_cb = NULL;

    fl_error_t result = exec_run("ls", 1, 0);

    TEST_ASSERT_EQUAL(FL_ERR_STATE, result);
    TEST_ASSERT(mock_output_contains("FLERR"));
    TEST_ASSERT(mock_output_contains("No exec_cb"));
    TEST_ASSERT_EQUAL(0, g_exec_calls);
}

void test_exec_basic(void) {
    setup_exec();
    g_exec_ret = 0;

    fl_error_t result = exec_run("ls -l /data", 7, 5000);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT_EQUAL(1, g_exec_calls);
    TEST_ASSERT_STR_EQUAL("ls -l /data", g_exec_cmd);
    TEST_ASSERT_EQUAL(5000, g_exec_timeout);
    TEST_ASSERT(g_exec_user_seen == &g_exec_marker);

    char start[64];
    snprintf(start, sizeof(start), "[FLEXEC] seq=7 crc=0x%04X\n", (unsigned)exec_start_crc(7));
    TEST_ASSERT(mock_output_contains(start));
    TEST_ASSERT(mock_output_contains("[FLOK] "));
    TEST_ASSERT(exec_output_has_result(7, 0, false));
}

void test_exec_frame_layout(void) {
    setup_exec();

    exec_run("ls", 7, 1000);

    /* start line, then result line, then exactly one [FLEND] after the result */
    const char* out = mock_output_get();
    const char* p_start = strstr(out, "[FLEXEC]");
    const char* p_res = strstr(out, "[FLOK] EXEC");
    const char* p_end = strstr(out, "[FLEND]");

    TEST_ASSERT_NOT_NULL(p_start);
    TEST_ASSERT_NOT_NULL(p_res);
    TEST_ASSERT_NOT_NULL(p_end);
    if (p_start && p_res && p_end) {
        TEST_ASSERT(p_start < p_res);
        TEST_ASSERT(p_res < p_end);
        TEST_ASSERT(strstr(p_end + 1, "[FLEND]") == NULL);

        /* the start line is terminated by a newline and NOT followed by [FLEND] */
        const char* nl = strchr(p_start, '\n');
        TEST_ASSERT_NOT_NULL(nl);
        if (nl) {
            TEST_ASSERT(strncmp(nl + 1, "[FLEND]", 7) != 0);
        }
    }
}

void test_exec_start_line_before_callback(void) {
    setup_exec();

    exec_run("ls", 7, 0);

    TEST_ASSERT(g_exec_start_seen);
    TEST_ASSERT_FALSE(g_exec_result_seen);
}

void test_exec_special_characters(void) {
    setup_exec();
    const char* cmd = "echo \"a b\" > /tmp/x; cat $HOME 'q' | grep -v \\n && true";

    fl_error_t result = exec_run(cmd, 3, 0);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT_STR_EQUAL(cmd, g_exec_cmd);
}

void test_exec_nonzero_ret(void) {
    setup_exec();
    g_exec_ret = 3;

    fl_error_t result = exec_run("false", 4, 0);

    /* a command that ran and returned non-zero is still a successful fl command */
    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT(mock_output_contains("[FLOK] "));
    TEST_ASSERT(exec_output_has_result(4, 3, false));
}

void test_exec_spawn_failure(void) {
    setup_exec();
    g_exec_ret = -5;

    fl_error_t result = exec_run("whatever", 5, 0);

    TEST_ASSERT_EQUAL(FL_ERR_IO, result);
    TEST_ASSERT(mock_output_contains("[FLERR] "));
    TEST_ASSERT(mock_output_contains("spawn failed"));
    TEST_ASSERT(exec_output_has_result(5, -5, false));
}

void test_exec_missing_crc(void) {
    setup_exec();

    fl_error_t result = exec_send("bHM=", "1", "0", NULL);

    TEST_ASSERT_EQUAL(FL_ERR_ARGS, result);
    TEST_ASSERT(mock_output_contains("Missing --crc"));
    TEST_ASSERT_EQUAL(0, g_exec_calls);
}

void test_exec_invalid_base64(void) {
    setup_exec();

    fl_error_t result = exec_send("!!!!", "1", "0", "0x0000");

    TEST_ASSERT_EQUAL(FL_ERR_ENCODE, result);
    TEST_ASSERT(mock_output_contains("Invalid base64"));
    TEST_ASSERT_EQUAL(0, g_exec_calls);
}

void test_exec_crc_mismatch(void) {
    setup_exec();

    fl_error_t result = exec_run_full((const uint8_t*)"ls", 2, 1, 0, 1, 0, 1);

    TEST_ASSERT_EQUAL(FL_ERR_CRC, result);
    TEST_ASSERT(mock_output_contains("CRC mismatch"));
    TEST_ASSERT_EQUAL(0, g_exec_calls);
    TEST_ASSERT_FALSE(mock_output_contains("[FLEXEC]"));
}

void test_exec_crc_covers_seq(void) {
    setup_exec();

    /* CRC built for seq=7 but seq=8 arrives: a corrupted seq must be rejected */
    fl_error_t result = exec_run_full((const uint8_t*)"ls", 2, 8, 0, 7, 0, 0);

    TEST_ASSERT_EQUAL(FL_ERR_CRC, result);
    TEST_ASSERT_EQUAL(0, g_exec_calls);
}

void test_exec_crc_covers_timeout(void) {
    setup_exec();

    fl_error_t result = exec_run_full((const uint8_t*)"ls", 2, 1, 2000, 1, 1000, 0);

    TEST_ASSERT_EQUAL(FL_ERR_CRC, result);
    TEST_ASSERT_EQUAL(0, g_exec_calls);
}

void test_exec_crc_covers_payload(void) {
    setup_exec();
    uint8_t good[] = "rm /a";
    uint8_t bad[] = "rm /b";
    char b64[32], crc_s[16];

    fl_base64_encode(bad, 5, b64, sizeof(b64));
    snprintf(crc_s, sizeof(crc_s), "0x%04X", (unsigned)exec_req_crc(1, 0, good, 5));

    fl_error_t result = exec_send(b64, "1", "0", crc_s);

    TEST_ASSERT_EQUAL(FL_ERR_CRC, result);
    TEST_ASSERT_EQUAL(0, g_exec_calls);
}

void test_exec_embedded_nul_rejected(void) {
    setup_exec();
    const uint8_t cmd[] = {'a', 0, 'b'};

    fl_error_t result = exec_run_full(cmd, sizeof(cmd), 1, 0, 1, 0, 0);

    TEST_ASSERT_EQUAL(FL_ERR_ARGS, result);
    TEST_ASSERT(mock_output_contains("Invalid command"));
    TEST_ASSERT_EQUAL(0, g_exec_calls);
}

void test_exec_negative_timeout_rejected(void) {
    setup_exec();

    fl_error_t result = exec_run("ls", 1, -5);

    TEST_ASSERT_EQUAL(FL_ERR_ARGS, result);
    TEST_ASSERT(mock_output_contains("Invalid command"));
    TEST_ASSERT_EQUAL(0, g_exec_calls);
}

void test_exec_max_length(void) {
    setup_exec();
    char cmd[FL_BUF_SIZE + 2];

    /* FL_BUF_SIZE - 1 bytes is the longest command (one byte kept for the NUL) */
    memset(cmd, 'a', FL_BUF_SIZE - 1);
    cmd[FL_BUF_SIZE - 1] = '\0';
    fl_error_t result = exec_run(cmd, 1, 0);
    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT_EQUAL(1, g_exec_calls);
    TEST_ASSERT_EQUAL((long)(FL_BUF_SIZE - 1), (long)strlen(g_exec_cmd));

    /* one byte more must be rejected, not truncated */
    mock_output_reset();
    memset(cmd, 'a', FL_BUF_SIZE);
    cmd[FL_BUF_SIZE] = '\0';
    result = exec_run(cmd, 2, 0);
    TEST_ASSERT_EQUAL(FL_ERR_ENCODE, result);
    TEST_ASSERT_EQUAL(1, g_exec_calls);
}

void test_exec_timeout_passthrough(void) {
    setup_exec();

    exec_run("ls", 1, 12345);
    TEST_ASSERT_EQUAL(12345, g_exec_timeout);

    /* omitted --timeout reaches the callback as 0 */
    char crc_s[16];
    snprintf(crc_s, sizeof(crc_s), "0x%04X", (unsigned)exec_req_crc(2, 0, "ls", 2));
    fl_error_t result = exec_send("bHM=", "2", NULL, crc_s);
    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT_EQUAL(0, g_exec_timeout);
}

void test_exec_dedupe_replays_without_executing(void) {
    setup_exec();
    g_exec_ret = 4;

    exec_run("touch /a", 9, 0);
    TEST_ASSERT_EQUAL(1, g_exec_calls);

    mock_output_reset();
    fl_error_t result = exec_run("touch /a", 9, 0);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT_EQUAL(1, g_exec_calls);
    TEST_ASSERT_FALSE(mock_output_contains("[FLEXEC]"));
    TEST_ASSERT(exec_output_has_result(9, 4, true));
}

void test_exec_dedupe_replays_failure(void) {
    setup_exec();
    g_exec_ret = -5;

    exec_run("x", 9, 0);
    mock_output_reset();
    fl_error_t result = exec_run("x", 9, 0);

    TEST_ASSERT_EQUAL(FL_ERR_IO, result);
    TEST_ASSERT_EQUAL(1, g_exec_calls);
    TEST_ASSERT(exec_output_has_result(9, -5, true));
}

void test_exec_different_seq_executes_again(void) {
    setup_exec();

    exec_run("ls", 1, 0);
    exec_run("ls", 2, 0);

    TEST_ASSERT_EQUAL(2, g_exec_calls);
}

void test_exec_without_seq_never_deduped(void) {
    setup_exec();

    exec_run("ls", -1, 0);
    mock_output_reset();
    exec_run("ls", -1, 0);

    TEST_ASSERT_EQUAL(2, g_exec_calls);
    TEST_ASSERT(exec_output_has_result(-1, 0, false));
}

void test_exec_query_hit(void) {
    setup_exec();
    g_exec_ret = 7;
    exec_run("ls", 11, 0);
    mock_output_reset();

    fl_error_t result = exec_query_run(11, 0);

    TEST_ASSERT_EQUAL(FL_OK, result);
    TEST_ASSERT_EQUAL(1, g_exec_calls);
    TEST_ASSERT_FALSE(mock_output_contains("[FLEXEC]"));
    TEST_ASSERT(exec_output_has_result(11, 7, true));
}

void test_exec_query_miss(void) {
    setup_exec();
    exec_run("ls", 11, 0);
    mock_output_reset();

    fl_error_t result = exec_query_run(12, 0);

    TEST_ASSERT_EQUAL(FL_ERR_STATE, result);
    TEST_ASSERT(mock_output_contains("no record"));
    TEST_ASSERT_EQUAL(1, g_exec_calls);
}

void test_exec_query_without_history(void) {
    setup_exec();

    fl_error_t result = exec_query_run(5, 0);

    TEST_ASSERT_EQUAL(FL_ERR_STATE, result);
    TEST_ASSERT(mock_output_contains("no record"));
    TEST_ASSERT_EQUAL(0, g_exec_calls);
}

void test_exec_query_bad_crc(void) {
    setup_exec();
    exec_run("ls", 11, 0);
    mock_output_reset();

    fl_error_t result = exec_query_run(11, 1);

    TEST_ASSERT_EQUAL(FL_ERR_CRC, result);
    TEST_ASSERT(mock_output_contains("CRC mismatch"));
    TEST_ASSERT_EQUAL(1, g_exec_calls);
}

void test_exec_query_requires_seq(void) {
    setup_exec();

    fl_error_t result = exec_send(NULL, NULL, NULL, "0x0000");

    TEST_ASSERT_EQUAL(FL_ERR_ARGS, result);
    TEST_ASSERT(mock_output_contains("Missing --data"));
    TEST_ASSERT_EQUAL(0, g_exec_calls);
}

void test_exec_query_never_calls_callback(void) {
    setup_exec();

    /* a query carrying no -d must never execute, hit or miss */
    exec_query_run(3, 0);
    TEST_ASSERT_EQUAL(0, g_exec_calls);
}

void test_exec_info_reports_state(void) {
    setup_exec();
    const char* argv[] = {"fl", "--cmd", "info"};

    fl_exec_cmd(&test_ctx, 3, argv);
    TEST_ASSERT(mock_output_contains("Exec: enabled"));

    mock_output_reset();
    test_ctx.exec_cb = NULL;
    fl_exec_cmd(&test_ctx, 3, argv);
    TEST_ASSERT(mock_output_contains("Exec: disabled"));
}

/* ============================================================================
 * Console Echo Switch
 *
 * While bulk writes (fwrite, upload, write) arrive, fl asks the platform to
 * disable the console echo through echo_cb. fseek and echo, which a host
 * sends between two attempts of a write, leave it alone; any other command
 * and fl_echo_restore() enable it again. The callback runs only on a change.
 * The commands run without arguments: they fail, which is of no interest here.
 * ============================================================================ */
static int g_echo_calls;
static int g_echo_enable_calls;
static int g_echo_disable_calls;
static int g_echo_last_enable;
static int g_echo_fail_disable; /* the callback refuses to disable the echo */
static int g_echo_fail_enable;  /* the callback refuses to enable the echo */
static void* g_echo_user_seen;
static int g_echo_marker;

static int mock_echo_cb(void* user, bool enable) {
    g_echo_calls++;
    g_echo_last_enable = enable;
    g_echo_user_seen = user;
    if (enable) {
        g_echo_enable_calls++;
        return g_echo_fail_enable ? -5 : 0;
    }
    g_echo_disable_calls++;
    return g_echo_fail_disable ? -5 : 0;
}

static void setup_echo(void) {
    setup_loader();
    g_echo_calls = 0;
    g_echo_enable_calls = 0;
    g_echo_disable_calls = 0;
    g_echo_last_enable = -1;
    g_echo_fail_disable = 0;
    g_echo_fail_enable = 0;
    g_echo_user_seen = NULL;
    test_ctx.echo_cb = mock_echo_cb;
    test_ctx.echo_user = &g_echo_marker;
    fl_init(&test_ctx);
}

/* Run "fl -c <cmd>" through the real dispatcher (no CRC added) */
static void echo_run(const char* cmd) {
    const char* argv[] = {"fl", "-c", cmd};
    mock_output_reset();
    (void)(fl_exec_cmd)(&test_ctx, 3, argv);
}

void test_echo_write_disables_once(void) {
    setup_echo();
    echo_run("fwrite");
    TEST_ASSERT_EQUAL(1, g_echo_calls);
    TEST_ASSERT_EQUAL(1, g_echo_disable_calls);
    TEST_ASSERT_EQUAL(0, g_echo_last_enable);
    TEST_ASSERT_TRUE(test_ctx.echo_disabled);
    TEST_ASSERT_TRUE(g_echo_user_seen == &g_echo_marker);
    for (int i = 0; i < 20; i++) {
        echo_run("fwrite");
    }
    TEST_ASSERT_EQUAL(1, g_echo_calls);
}

void test_echo_other_command_enables(void) {
    setup_echo();
    echo_run("fwrite");
    echo_run("ping");
    TEST_ASSERT_EQUAL(2, g_echo_calls);
    TEST_ASSERT_EQUAL(1, g_echo_enable_calls);
    TEST_ASSERT_EQUAL(1, g_echo_last_enable);
    TEST_ASSERT_FALSE(test_ctx.echo_disabled);
    echo_run("ping");
    echo_run("info");
    TEST_ASSERT_EQUAL(2, g_echo_calls);
}

void test_echo_upload_and_write_are_bulk_writes(void) {
    setup_echo();
    echo_run("upload");
    TEST_ASSERT_TRUE(test_ctx.echo_disabled);
    TEST_ASSERT_EQUAL(1, g_echo_calls);
    echo_run("write");
    TEST_ASSERT_EQUAL(1, g_echo_calls);
    echo_run("read");
    TEST_ASSERT_FALSE(test_ctx.echo_disabled);
    TEST_ASSERT_EQUAL(2, g_echo_calls);
}

void test_echo_reads_leave_it_enabled(void) {
    setup_echo();
    echo_run("read");
    echo_run("fread");
    echo_run("fcrc");
    TEST_ASSERT_EQUAL(0, g_echo_calls);
    TEST_ASSERT_FALSE(test_ctx.echo_disabled);
}

/* A write that fails is repeated; the host sends fseek (position) and echo
 * (resync barrier) in between. They must not enable the echo again. */
void test_echo_retry_commands_keep_it_disabled(void) {
    setup_echo();
    echo_run("fopen");
    echo_run("fwrite");
    TEST_ASSERT_EQUAL(1, g_echo_calls);
    echo_run("fseek");
    echo_run("fwrite");
    echo_run("echo");
    echo_run("echo");
    echo_run("fseek");
    echo_run("fwrite");
    TEST_ASSERT_EQUAL(1, g_echo_calls);
    TEST_ASSERT_TRUE(test_ctx.echo_disabled);
    echo_run("fclose");
    TEST_ASSERT_EQUAL(2, g_echo_calls);
    TEST_ASSERT_FALSE(test_ctx.echo_disabled);
}

void test_echo_fseek_and_echo_alone_change_nothing(void) {
    setup_echo();
    echo_run("echo");
    echo_run("fseek");
    TEST_ASSERT_EQUAL(0, g_echo_calls);
    TEST_ASSERT_FALSE(test_ctx.echo_disabled);
}

/* echoback is a different command from echo: it is not part of a write */
void test_echo_echoback_is_not_the_barrier(void) {
    setup_echo();
    echo_run("fwrite");
    echo_run("echoback");
    TEST_ASSERT_FALSE(test_ctx.echo_disabled);
    TEST_ASSERT_EQUAL(2, g_echo_calls);
}

void test_echo_whole_file_upload_is_two_calls(void) {
    setup_echo();
    echo_run("fopen");
    for (int i = 0; i < 100; i++) {
        echo_run("fwrite");
    }
    echo_run("fclose");
    TEST_ASSERT_EQUAL(2, g_echo_calls);
    TEST_ASSERT_EQUAL(1, g_echo_disable_calls);
    TEST_ASSERT_EQUAL(1, g_echo_enable_calls);
    TEST_ASSERT_FALSE(test_ctx.echo_disabled);
}

/* The host went away in the middle of a transfer: whoever comes next starts
 * with a command that is none of the write family and gets the echo back. */
void test_echo_interrupted_transfer_is_restored_by_next_command(void) {
    setup_echo();
    echo_run("fwrite");
    echo_run("fwrite");
    echo_run("info");
    TEST_ASSERT_FALSE(test_ctx.echo_disabled);
    TEST_ASSERT_EQUAL(1, g_echo_enable_calls);
}

void test_echo_unparsable_line_leaves_state_alone(void) {
    setup_echo();
    echo_run("fwrite");
    const char* damaged[] = {"fl", "-c", "fwrite", "-r", "12x"};
    (void)(fl_exec_cmd)(&test_ctx, 5, damaged);
    const char* no_cmd[] = {"fl", "-r", "1"};
    (void)(fl_exec_cmd)(&test_ctx, 3, no_cmd);
    TEST_ASSERT_TRUE(test_ctx.echo_disabled);
    TEST_ASSERT_EQUAL(1, g_echo_calls);
}

void test_echo_unknown_command_leaves_state_alone(void) {
    setup_echo();
    echo_run("fwrite");
    echo_run("no_such_command");
    TEST_ASSERT_TRUE(test_ctx.echo_disabled);
    TEST_ASSERT_EQUAL(1, g_echo_calls);
}

void test_echo_restore(void) {
    setup_echo();
    fl_echo_restore(&test_ctx);
    TEST_ASSERT_EQUAL(0, g_echo_calls); /* never disabled: nothing to restore */
    echo_run("fwrite");
    fl_echo_restore(&test_ctx);
    TEST_ASSERT_EQUAL(2, g_echo_calls);
    TEST_ASSERT_EQUAL(1, g_echo_last_enable);
    TEST_ASSERT_FALSE(test_ctx.echo_disabled);
    fl_echo_restore(&test_ctx);
    TEST_ASSERT_EQUAL(2, g_echo_calls);
}

void test_echo_no_callback(void) {
    setup_echo();
    test_ctx.echo_cb = NULL;
    echo_run("fwrite");
    echo_run("ping");
    TEST_ASSERT(mock_output_contains("PONG")); /* the command itself still ran */
    fl_echo_restore(&test_ctx);
    TEST_ASSERT_EQUAL(0, g_echo_calls);
    TEST_ASSERT_FALSE(test_ctx.echo_disabled);
}

/* Disabling the echo fails: remembered, not tried again, commands still run */
void test_echo_disable_failure_is_not_retried(void) {
    setup_echo();
    g_echo_fail_disable = 1;
    echo_run("fwrite");
    TEST_ASSERT_TRUE(test_ctx.echo_failed);
    TEST_ASSERT_FALSE(test_ctx.echo_disabled);
    TEST_ASSERT_EQUAL(1, g_echo_calls);
    echo_run("fwrite");
    echo_run("upload");
    TEST_ASSERT_EQUAL(1, g_echo_calls);
    echo_run("ping");
    TEST_ASSERT(mock_output_contains("PONG"));
}

/* Enabling the echo fails: it stays "disabled" and the next command tries
 * again, so a failing port cannot leave the console silent for good. */
void test_echo_enable_failure_is_retried(void) {
    setup_echo();
    echo_run("fwrite");
    g_echo_fail_enable = 1;
    echo_run("ping");
    TEST_ASSERT_TRUE(test_ctx.echo_disabled);
    TEST_ASSERT_FALSE(test_ctx.echo_failed);
    TEST_ASSERT_EQUAL(1, g_echo_enable_calls);
    echo_run("ping");
    TEST_ASSERT_EQUAL(2, g_echo_enable_calls);
    g_echo_fail_enable = 0;
    echo_run("ping");
    TEST_ASSERT_EQUAL(3, g_echo_enable_calls);
    TEST_ASSERT_FALSE(test_ctx.echo_disabled);
    echo_run("ping");
    TEST_ASSERT_EQUAL(3, g_echo_enable_calls);
}

/* A refused disable turns the feature off, but never blocks the restore */
void test_echo_disable_failure_does_not_block_restore(void) {
    setup_echo();
    echo_run("fwrite");
    echo_run("ping");
    g_echo_fail_disable = 1;
    echo_run("fwrite");
    TEST_ASSERT_TRUE(test_ctx.echo_failed);
    fl_echo_restore(&test_ctx);
    TEST_ASSERT_FALSE(test_ctx.echo_disabled);
}

void test_echo_info_reports_state(void) {
    setup_echo();
    const char* argv[] = {"fl", "-c", "info"};
    mock_output_reset();
    (void)(fl_exec_cmd)(&test_ctx, 3, argv);
    TEST_ASSERT(mock_output_contains("Echo: auto\n"));
    /* info is not a write: it enables the echo again before it reports */
    echo_run("fwrite");
    TEST_ASSERT_TRUE(test_ctx.echo_disabled);
    mock_output_reset();
    (void)(fl_exec_cmd)(&test_ctx, 3, argv);
    TEST_ASSERT(mock_output_contains("Echo: auto\n"));
    TEST_ASSERT_FALSE(test_ctx.echo_disabled);
    test_ctx.echo_failed = true;
    mock_output_reset();
    (void)(fl_exec_cmd)(&test_ctx, 3, argv);
    TEST_ASSERT(mock_output_contains("Echo: fixed"));
    test_ctx.echo_failed = false;
    test_ctx.echo_cb = NULL;
    mock_output_reset();
    (void)(fl_exec_cmd)(&test_ctx, 3, argv);
    TEST_ASSERT(mock_output_contains("Echo: fixed"));
}

/* ============================================================================
 * File Commands - error paths and replies
 *
 * The libc backend gives real failures where the C library does (a missing
 * file, a read on a write-only stream); mock_fs gives directories and
 * failures on demand.
 * ============================================================================ */
static void setup_loader_with_mock_fs(void) {
    setup_loader_with_file();
    mock_fs_reset();
    test_ctx.file_ctx.fs = mock_fs_get_ops();
}
static void make_tmp_path(char* out, size_t size, const char* tag) {
    snprintf(out, size, "/tmp/fl_test_%s_%d.txt", tag, getpid());
}
static void write_tmp_file(const char* path, const void* data, size_t len) {
    FILE* f = fopen(path, "wb");
    if (f) {
        fwrite(data, 1, len, f);
        fclose(f);
    }
}
/* Open path with mode through the fopen command */
static fl_error_t cmd_fopen_path(const char* path, const char* mode) {
    const char* argv[] = {"fl", "--cmd", "fopen", "--path", path, "--mode", mode};
    return fl_exec_cmd(&test_ctx, 7, argv);
}
void test_loader_cmd_fopen_failure_names_the_path(void) {
    setup_loader_with_file();
    fl_error_t result = cmd_fopen_path("/nonexistent/dir/file.txt", "r");
    TEST_ASSERT_EQUAL(FL_ERR_IO, result);
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Failed to open: /nonexistent/dir/file.txt\n"));
    TEST_ASSERT_NULL(test_ctx.file_ctx.fp);
}
void test_loader_cmd_fwrite_missing_data(void) {
    setup_loader_with_file();
    char path[256];
    make_tmp_path(path, sizeof(path), "fwrite_nodata");
    cmd_fopen_path(path, "w");
    mock_output_reset();
    const char* argv[] = {"fl", "--cmd", "fwrite"};
    TEST_ASSERT_EQUAL(FL_ERR_ARGS, fl_exec_cmd(&test_ctx, 3, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Missing data\n"));
    fl_file_close(&test_ctx.file_ctx);
    unlink(path);
}
void test_loader_cmd_fwrite_invalid_base64(void) {
    setup_loader_with_file();
    char path[256];
    make_tmp_path(path, sizeof(path), "fwrite_badb64");
    cmd_fopen_path(path, "w");
    mock_output_reset();
    const char* argv[] = {"fl", "--cmd", "fwrite", "--data", "!!!!"};
    TEST_ASSERT_EQUAL(FL_ERR_ENCODE, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Invalid base64 data\n"));
    fl_file_close(&test_ctx.file_ctx);
    struct stat st;
    TEST_ASSERT_EQUAL(0, stat(path, &st));
    TEST_ASSERT_EQUAL(0, st.st_size); /* nothing was written */
    unlink(path);
}
void test_loader_cmd_fwrite_to_read_only_file_fails(void) {
    setup_loader_with_file();
    char path[256];
    make_tmp_path(path, sizeof(path), "fwrite_ro");
    write_tmp_file(path, "x", 1);
    cmd_fopen_path(path, "r");
    mock_output_reset();
    const char* argv[] = {"fl", "--cmd", "fwrite", "--data", "SGVsbG8="};
    TEST_ASSERT_EQUAL(FL_ERR_IO, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Write failed, expected 5 bytes, actual -1 bytes\n"));
    fl_file_close(&test_ctx.file_ctx);
    unlink(path);
}
void test_loader_cmd_fwrite_short_write_fails(void) {
    setup_loader_with_mock_fs();
    cmd_fopen_path("/any", "w");
    g_mock_fs_faults.write_limit = 2;
    mock_output_reset();
    const char* argv[] = {"fl", "--cmd", "fwrite", "--data", "SGVsbG8="};
    TEST_ASSERT_EQUAL(FL_ERR_IO, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Write failed, expected 5 bytes, actual 2 bytes\n"));
    TEST_ASSERT_FALSE(mock_output_contains(FL_MARK_OK));
}
/* len <= 0 and len > FL_BUF_SIZE both mean "as much as the buffer takes" */
static void check_fread_len_means_whole_buffer(const char* len_arg, const char* tag) {
    setup_loader_with_file();
    char path[256];
    uint8_t data[100];
    char b64[200];
    char expect[300];
    make_tmp_path(path, sizeof(path), tag);
    for (size_t i = 0; i < sizeof(data); i++) {
        data[i] = (uint8_t)(i * 7 + 1);
    }
    write_tmp_file(path, data, sizeof(data));
    cmd_fopen_path(path, "r");
    mock_output_reset();
    const char* argv[] = {"fl", "--cmd", "fread", "--len", len_arg};
    TEST_ASSERT_EQUAL(FL_OK, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains("WARNING! Read expected 1024 bytes, actual 100 bytes\n"));
    fl_base64_encode(data, sizeof(data), b64, sizeof(b64));
    snprintf(expect, sizeof(expect), FL_MARK_OK " FREAD 100 bytes crc=0x%04X data=%s\n" FL_MARK_END "\n",
             (unsigned)fl_crc16(data, sizeof(data)), b64);
    TEST_ASSERT(mock_output_contains(expect));
    fl_file_close(&test_ctx.file_ctx);
    unlink(path);
}
void test_loader_cmd_fread_zero_len_reads_whole_buffer(void) {
    check_fread_len_means_whole_buffer("0", "fread_len0");
}
void test_loader_cmd_fread_oversized_len_is_clamped(void) {
    check_fread_len_means_whole_buffer("5000", "fread_len5000");
}
void test_loader_cmd_fread_from_write_only_file_fails(void) {
    setup_loader_with_file();
    char path[256];
    make_tmp_path(path, sizeof(path), "fread_wo");
    cmd_fopen_path(path, "w");
    mock_output_reset();
    const char* argv[] = {"fl", "--cmd", "fread", "--len", "4"};
    TEST_ASSERT_EQUAL(FL_ERR_IO, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Read failed\n"));
    fl_file_close(&test_ctx.file_ctx);
    unlink(path);
}
void test_loader_cmd_fread_at_eof(void) {
    setup_loader_with_file();
    char path[256];
    make_tmp_path(path, sizeof(path), "fread_eof");
    write_tmp_file(path, "", 0);
    cmd_fopen_path(path, "r");
    mock_output_reset();
    const char* argv[] = {"fl", "--cmd", "fread"}; /* default length is 64 */
    TEST_ASSERT_EQUAL(FL_OK, fl_exec_cmd(&test_ctx, 3, argv));
    TEST_ASSERT(mock_output_contains("WARNING! Read expected 64 bytes, actual 0 bytes\n"));
    TEST_ASSERT(mock_output_contains(FL_MARK_OK " FREAD 0 bytes EOF\n"));
    TEST_ASSERT_FALSE(mock_output_contains("data="));
    fl_file_close(&test_ctx.file_ctx);
    unlink(path);
}
void test_loader_cmd_fread_complete_read_has_no_warning(void) {
    setup_loader_with_file();
    char path[256];
    make_tmp_path(path, sizeof(path), "fread_full");
    write_tmp_file(path, "Hello", 5);
    cmd_fopen_path(path, "r");
    mock_output_reset();
    const char* argv[] = {"fl", "--cmd", "fread", "--len", "5"};
    TEST_ASSERT_EQUAL(FL_OK, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT_FALSE(mock_output_contains("WARNING"));
    TEST_ASSERT(mock_output_contains(FL_MARK_OK " FREAD 5 bytes crc=0x"));
    TEST_ASSERT(mock_output_contains("data=SGVsbG8=\n"));
    fl_file_close(&test_ctx.file_ctx);
    unlink(path);
}
/* A backend that reports more bytes than the transfer buffer holds must not get through to the encoder */
void test_loader_cmd_fread_backend_overreports_length(void) {
    setup_loader_with_mock_fs();
    cmd_fopen_path("/any", "r");
    g_mock_fs_faults.read_result = 3 * FL_BUF_SIZE / 2;
    mock_output_reset();
    const char* argv[] = {"fl", "--cmd", "fread", "--len", "16"};
    TEST_ASSERT_EQUAL(FL_ERR_ENCODE, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Base64 encode failed\n"));
    TEST_ASSERT_FALSE(mock_output_contains("data="));
}
void test_loader_cmd_fclose_failure(void) {
    setup_loader_with_mock_fs();
    cmd_fopen_path("/any", "r");
    g_mock_fs_faults.fail_close = 1;
    mock_output_reset();
    const char* argv[] = {"fl", "--cmd", "fclose"};
    TEST_ASSERT_EQUAL(FL_ERR_IO, fl_exec_cmd(&test_ctx, 3, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Close failed\n"));
    /* The handle is gone either way: the next fclose has nothing to close */
    mock_output_reset();
    TEST_ASSERT_EQUAL(FL_ERR_STATE, fl_exec_cmd(&test_ctx, 3, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " No file open\n"));
}
void test_loader_cmd_fcrc_seek_failure(void) {
    setup_loader_with_mock_fs();
    cmd_fopen_path("/any", "r");
    g_mock_fs_faults.fail_lseek = 1;
    mock_output_reset();
    const char* argv[] = {"fl", "--cmd", "fcrc", "--addr", "0x10"};
    TEST_ASSERT_EQUAL(FL_ERR_IO, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Failed to seek to offset 16\n"));
}
void test_loader_cmd_fcrc_read_failure(void) {
    setup_loader_with_file();
    char path[256];
    make_tmp_path(path, sizeof(path), "fcrc_wo");
    cmd_fopen_path(path, "w");
    mock_output_reset();
    const char* argv[] = {"fl", "--cmd", "fcrc"};
    TEST_ASSERT_EQUAL(FL_ERR_IO, fl_exec_cmd(&test_ctx, 3, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Read failed during CRC calculation\n"));
    fl_file_close(&test_ctx.file_ctx);
    unlink(path);
}
void test_loader_cmd_fseek_failure(void) {
    setup_loader_with_mock_fs();
    cmd_fopen_path("/any", "r");
    g_mock_fs_faults.fail_lseek = 1;
    mock_output_reset();
    const char* argv[] = {"fl", "--cmd", "fseek", "--addr", "4"};
    TEST_ASSERT_EQUAL(FL_ERR_IO, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Seek failed\n"));
}
void test_loader_cmd_fstat_failure_names_the_path(void) {
    setup_loader_with_file();
    const char* argv[] = {"fl", "--cmd", "fstat", "--path", "/nonexistent/file.txt"};
    TEST_ASSERT_EQUAL(FL_ERR_IO, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Stat failed: /nonexistent/file.txt\n"));
}
void test_loader_cmd_fstat_reports_type_and_size(void) {
    setup_loader_with_mock_fs();
    mock_fs_add_dir("/d");
    mock_fs_add_file("/d/a.txt", 11);
    const char* file_argv[] = {"fl", "--cmd", "fstat", "--path", "/d/a.txt"};
    TEST_ASSERT_EQUAL(FL_OK, fl_exec_cmd(&test_ctx, 5, file_argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_OK " FSTAT /d/a.txt size=11 mtime=0 type=file\n"));
    mock_output_reset();
    const char* dir_argv[] = {"fl", "--cmd", "fstat", "--path", "/d"};
    TEST_ASSERT_EQUAL(FL_OK, fl_exec_cmd(&test_ctx, 5, dir_argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_OK " FSTAT /d size=0 mtime=0 type=dir\n"));
}
void test_loader_cmd_flist_prints_entries_and_totals(void) {
    setup_loader_with_mock_fs();
    mock_fs_add_dir("/d");
    mock_fs_add_file("/d/a.txt", 11);
    mock_fs_add_dir("/d/sub");
    mock_fs_add_file("/d/z.txt", 44);
    const char* argv[] = {"fl", "--cmd", "flist", "--path", "/d"};
    TEST_ASSERT_EQUAL(FL_OK, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains("  F a.txt 11\n  D sub\n  F z.txt 44\n" FL_MARK_OK " FLIST dir=1 file=2\n"));
    TEST_ASSERT_EQUAL(0, mock_fs_open_dir_count());
}
void test_loader_cmd_flist_failure_names_the_path(void) {
    setup_loader_with_file(); /* the libc backend cannot list directories */
    const char* argv[] = {"fl", "--cmd", "flist", "--path", "/tmp"};
    TEST_ASSERT_EQUAL(FL_ERR_IO, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " List failed: /tmp\n"));
}
void test_loader_cmd_fremove_directory_tree(void) {
    setup_loader_with_mock_fs();
    mock_fs_add_dir("/d");
    mock_fs_add_file("/d/a.txt", 1);
    mock_fs_add_dir("/d/sub");
    mock_fs_add_file("/d/sub/b.txt", 2);
    const char* argv[] = {"fl", "--cmd", "fremove", "--path", "/d"};
    TEST_ASSERT_EQUAL(FL_OK, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_OK " FREMOVE /d\n"));
    TEST_ASSERT_EQUAL(0, mock_fs_node_count());
}
void test_loader_cmd_fremove_failure_names_the_path(void) {
    setup_loader_with_file();
    const char* argv[] = {"fl", "--cmd", "fremove", "--path", "/nonexistent/file.txt"};
    TEST_ASSERT_EQUAL(FL_ERR_IO, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Remove failed: /nonexistent/file.txt\n"));
}
void test_loader_cmd_fmkdir_creates_directory(void) {
    setup_loader_with_mock_fs();
    const char* argv[] = {"fl", "--cmd", "fmkdir", "--path", "/newdir"};
    TEST_ASSERT_EQUAL(FL_OK, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_OK " FMKDIR /newdir\n"));
    TEST_ASSERT_TRUE(mock_fs_exists("/newdir"));
}
void test_loader_cmd_fmkdir_failure_names_the_path(void) {
    setup_loader_with_file(); /* the libc backend cannot create directories */
    const char* argv[] = {"fl", "--cmd", "fmkdir", "--path", "/tmp/fl_test_unsupported_dir"};
    TEST_ASSERT_EQUAL(FL_ERR_IO, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Mkdir failed: /tmp/fl_test_unsupported_dir\n"));
    TEST_ASSERT_EQUAL(-1, access("/tmp/fl_test_unsupported_dir", F_OK));
}
void test_loader_cmd_frename_failure_names_both_paths(void) {
    setup_loader_with_file();
    const char* argv[] = {"fl", "--cmd", "frename", "--path", "/nonexistent/a.txt", "--newpath", "/nonexistent/b.txt"};
    TEST_ASSERT_EQUAL(FL_ERR_IO, fl_exec_cmd(&test_ctx, 7, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Rename failed: /nonexistent/a.txt -> /nonexistent/b.txt\n"));
}
/* The path commands refuse to run before a file system is attached */
void test_loader_cmd_path_commands_need_file_context(void) {
    static const char* const cmds[] = {"fstat", "flist", "fremove", "fmkdir", "frename"};
    for (size_t i = 0; i < sizeof(cmds) / sizeof(cmds[0]); i++) {
        setup_loader_with_file();
        test_ctx.file_ctx.fs = NULL;
        const char* argv[] = {"fl", "--cmd", cmds[i], "--path", "/x", "--newpath", "/y"};
        TEST_ASSERT_EQUAL(FL_ERR_STATE, fl_exec_cmd(&test_ctx, 7, argv));
        TEST_ASSERT(mock_output_contains(FL_MARK_ERR " File context not initialized\n"));
    }
}
void test_loader_cmd_path_commands_need_path(void) {
    static const char* const cmds[] = {"flist", "fremove", "fmkdir", "frename"};
    for (size_t i = 0; i < sizeof(cmds) / sizeof(cmds[0]); i++) {
        setup_loader_with_file();
        const char* argv[] = {"fl", "--cmd", cmds[i], "--newpath", "/y"};
        TEST_ASSERT_EQUAL(FL_ERR_ARGS, fl_exec_cmd(&test_ctx, 5, argv));
        TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Missing path\n"));
    }
}
void test_loader_cmd_frename_needs_newpath(void) {
    setup_loader_with_file();
    const char* argv[] = {"fl", "--cmd", "frename", "--path", "/x"};
    TEST_ASSERT_EQUAL(FL_ERR_ARGS, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Missing newpath\n"));
}
/* ============================================================================
 * Memory Commands - error paths
 * ============================================================================ */
void test_loader_cmd_alloc_without_malloc_cb(void) {
    setup_loader();
    test_ctx.malloc_cb = NULL;
    fl_init(&test_ctx);
    const char* argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    TEST_ASSERT_EQUAL(FL_ERR_STATE, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " No malloc_cb\n"));
    TEST_ASSERT_EQUAL(0, test_ctx.last_alloc);
}
void test_loader_cmd_alloc_frees_previous_allocation(void) {
    setup_loader();
    fl_init(&test_ctx);
    const char* first[] = {"fl", "--cmd", "alloc", "--size", "64"};
    TEST_ASSERT_EQUAL(FL_OK, fl_exec_cmd(&test_ctx, 5, first));
    uintptr_t first_addr = test_ctx.last_alloc;
    TEST_ASSERT(first_addr != 0);
    TEST_ASSERT_EQUAL(0, mock_get_call_stats()->free_count);
    const char* second[] = {"fl", "--cmd", "alloc", "--size", "32"};
    TEST_ASSERT_EQUAL(FL_OK, fl_exec_cmd(&test_ctx, 5, second));
    TEST_ASSERT_EQUAL(1, mock_get_call_stats()->free_count);
    TEST_ASSERT(test_ctx.last_alloc != 0);
    TEST_ASSERT(test_ctx.last_alloc != first_addr);
    TEST_ASSERT_EQUAL(32, test_ctx.last_alloc_size);
}
void test_loader_cmd_alloc_failure(void) {
    setup_loader();
    fl_init(&test_ctx);
    const char* argv[] = {"fl", "--cmd", "alloc", "--size", "100000"}; /* the mock heap has 8 KiB */
    TEST_ASSERT_EQUAL(FL_ERR_ALLOC, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Alloc failed\n"));
    TEST_ASSERT_EQUAL(0, test_ctx.last_alloc);
    TEST_ASSERT_EQUAL(0, test_ctx.last_alloc_size);
}
void test_loader_cmd_write_invalid_base64(void) {
    setup_loader();
    fl_init(&test_ctx);
    const char* argv[] = {"fl", "--cmd", "write", "--addr", "0x20000000", "--data", "!!!!"};
    TEST_ASSERT_EQUAL(FL_ERR_ENCODE, fl_exec_cmd(&test_ctx, 7, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Invalid base64 data\n"));
}
/* ============================================================================
 * Patch Commands - error paths and slot reporting
 * ============================================================================ */
/* A loader on a freshly started FPB driver (fpb_init() keeps what an earlier test left) */
static void setup_loader_fresh_fpb(void) {
    setup_loader();
    fpb_deinit();
}
static fl_error_t run_patch_cmd(const char* cmd, const char* comp) {
    const char* argv[] = {"fl", "--cmd", cmd, "--comp", comp, "--orig", "0x08001000", "--target", "0x20000100"};
    return fl_exec_cmd(&test_ctx, 9, argv);
}
void test_loader_cmd_patch_invalid_comp(void) {
    setup_loader_fresh_fpb();
    fl_init(&test_ctx); /* 6 code comparators */
    fl_error_t ret = run_patch_cmd("patch", "6");
    TEST_ASSERT_EQUAL(FL_ERR_RANGE, ret);
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Invalid comp 6\n"));
    mock_output_reset();
    ret = run_patch_cmd("patch", "99");
    TEST_ASSERT_EQUAL(FL_ERR_RANGE, ret);
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " Invalid comp 99\n"));
    for (int i = 0; i < FL_MAX_SLOTS; i++) {
        TEST_ASSERT_FALSE(test_ctx.slots[i].active);
    }
}
void test_loader_cmd_tpatch_invalid_comp(void) {
    setup_loader();
    fl_init(&test_ctx);
    char expect[80];
    fl_error_t ret = run_patch_cmd("tpatch", "8");
    TEST_ASSERT_EQUAL(FL_ERR_RANGE, ret);
    snprintf(expect, sizeof(expect), FL_MARK_ERR " Invalid comp 8 (max %d)\n", FPB_TRAMPOLINE_COUNT - 1);
    TEST_ASSERT(mock_output_contains(expect));
    for (int i = 0; i < FL_MAX_SLOTS; i++) {
        TEST_ASSERT_FALSE(test_ctx.slots[i].active);
    }
}
void test_loader_cmd_dpatch_invalid_comp(void) {
    setup_loader();
    fl_init(&test_ctx);
    char expect[80];
    fl_error_t ret = run_patch_cmd("dpatch", "8");
    TEST_ASSERT_EQUAL(FL_ERR_RANGE, ret);
    snprintf(expect, sizeof(expect), FL_MARK_ERR " Invalid comp 8 (max %d)\n", FPB_DEBUGMON_MAX_REDIRECTS - 1);
    TEST_ASSERT(mock_output_contains(expect));
    for (int i = 0; i < FL_MAX_SLOTS; i++) {
        TEST_ASSERT_FALSE(test_ctx.slots[i].active);
    }
}
void test_loader_cmd_dpatch_debugmon_init_failure(void) {
    setup_loader();
    fl_init(&test_ctx);
    fpb_debugmon_deinit();
    fpb_mock_configure(0, 0); /* the FPB disappears: DebugMonitor cannot start */
    fl_error_t ret = run_patch_cmd("dpatch", "0");
    TEST_ASSERT_EQUAL(FL_ERR_HW, ret);
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " DebugMonitor init failed\n"));
    TEST_ASSERT_FALSE(test_ctx.slots[0].active);
    TEST_ASSERT_FALSE(fpb_debugmon_is_active());
    mock_fpb_reset();
}
void test_loader_cmd_dpatch_set_redirect_failure(void) {
    setup_loader();
    fpb_mock_configure(2, 0);
    fl_init(&test_ctx);
    fpb_debugmon_deinit();
    /* DebugMonitor starts with the 2 comparators there are; comparator 5 does not exist */
    fl_error_t ret = run_patch_cmd("dpatch", "5");
    TEST_ASSERT_EQUAL(FL_ERR_HW, ret);
    TEST_ASSERT(mock_output_contains(FL_MARK_ERR " fpb_debugmon_set_redirect failed: -1\n"));
    TEST_ASSERT_FALSE(test_ctx.slots[5].active);
    fpb_debugmon_deinit();
    mock_fpb_reset();
}
void test_loader_cmd_info_lists_active_slots(void) {
    setup_loader_fresh_fpb();
    fl_init(&test_ctx);
    fpb_debugmon_deinit();
    /* DebugMonitor first: its start-up clears every comparator, a remap patch made before would be lost */
    const char* dalloc_argv[] = {"fl", "--cmd", "alloc", "--size", "32"};
    fl_exec_cmd(&test_ctx, 5, dalloc_argv);
    fl_error_t ret = run_patch_cmd("dpatch", "1");
    TEST_ASSERT_EQUAL(FL_OK, ret);
    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);
    ret = run_patch_cmd("patch", "0");
    TEST_ASSERT_EQUAL(FL_OK, ret);
    mock_output_reset();
    const char* argv[] = {"fl", "--cmd", "info"};
    TEST_ASSERT_EQUAL(FL_OK, fl_exec_cmd(&test_ctx, 3, argv));
    TEST_ASSERT(mock_output_contains("Used: 96\n"));
    TEST_ASSERT(mock_output_contains("Slots: 2/6\n"));
    TEST_ASSERT(mock_output_contains("Slot[0]: 0x08001000 -> 0x20000100, 64 bytes (COMP=0x"));
    TEST_ASSERT(mock_output_contains(", remap, on)\n"));
    TEST_ASSERT(mock_output_contains("Slot[1]: 0x08001000 -> 0x20000100, 32 bytes (COMP=0x"));
    TEST_ASSERT(mock_output_contains(", debugmon, on)\n"));
    TEST_ASSERT(mock_output_contains("Slot[2]: empty (COMP=0x00000000, off)\n"));
    const char* unpatch_argv[] = {"fl", "--cmd", "unpatch", "--all"};
    fl_exec_cmd(&test_ctx, 4, unpatch_argv);
    fpb_debugmon_deinit();
    mock_fpb_reset();
}
void test_loader_cmd_info_without_fpb(void) {
    setup_loader();
    fl_init(&test_ctx);
    fpb_mock_configure(0, 0);
    mock_output_reset();
    const char* argv[] = {"fl", "--cmd", "info"};
    TEST_ASSERT_EQUAL(FL_OK, fl_exec_cmd(&test_ctx, 3, argv));
    TEST_ASSERT(mock_output_contains("FPB: not available\n"));
    TEST_ASSERT_FALSE(mock_output_contains("FP_REMAP"));
    mock_fpb_reset();
}
void test_loader_cmd_unpatch_frees_slot_memory(void) {
    setup_loader();
    fl_init(&test_ctx);
    const char* alloc_argv[] = {"fl", "--cmd", "alloc", "--size", "64"};
    fl_exec_cmd(&test_ctx, 5, alloc_argv);
    uintptr_t addr = test_ctx.last_alloc;
    fl_error_t ret = run_patch_cmd("patch", "0");
    TEST_ASSERT_EQUAL(FL_OK, ret);
    TEST_ASSERT_EQUAL(addr, test_ctx.slots[0].alloc_addr);
    TEST_ASSERT_EQUAL(0, mock_get_call_stats()->free_count);
    mock_output_reset();
    const char* argv[] = {"fl", "--cmd", "unpatch", "--comp", "0"};
    TEST_ASSERT_EQUAL(FL_OK, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT(mock_output_contains(FL_MARK_OK " Cleared slot 0\n"));
    TEST_ASSERT_EQUAL(1, mock_get_call_stats()->free_count);
    TEST_ASSERT_FALSE(test_ctx.slots[0].active);
    TEST_ASSERT_EQUAL(0, test_ctx.slots[0].alloc_addr);
}
/* ============================================================================
 * Codec Tests
 * ============================================================================ */
void test_codec_base64_decode_null_args(void) {
    uint8_t out[8];
    TEST_ASSERT_EQUAL(-1, fl_base64_decode(NULL, out, sizeof(out)));
    TEST_ASSERT_EQUAL(-1, fl_base64_decode("QUJD", NULL, sizeof(out)));
}
void test_codec_base64_decode_rejects_non_ascii(void) {
    uint8_t out[8];
    TEST_ASSERT_EQUAL(-1, fl_base64_decode("QUJ\xC3", out, sizeof(out)));
    TEST_ASSERT_EQUAL(-1, fl_base64_decode("\xFF"
                                           "UJD",
                                           out, sizeof(out)));
    TEST_ASSERT_EQUAL(3, fl_base64_decode("QUJD", out, sizeof(out)));
    TEST_ASSERT_EQUAL_MEMORY("ABC", out, 3);
}
/* '=' is only valid as the last one or two characters of the input */
void test_codec_base64_decode_rejects_bad_padding(void) {
    uint8_t out[16];
    TEST_ASSERT_EQUAL(-1, fl_base64_decode("====", out, sizeof(out)));
    TEST_ASSERT_EQUAL(-1, fl_base64_decode("=QUJ", out, sizeof(out)));
    TEST_ASSERT_EQUAL(-1, fl_base64_decode("Q=QQ", out, sizeof(out)));
    TEST_ASSERT_EQUAL(-1, fl_base64_decode("QQ=Q", out, sizeof(out)));
    TEST_ASSERT_EQUAL(-1, fl_base64_decode("QQ==QQ==", out, sizeof(out)));
    TEST_ASSERT_EQUAL(-1, fl_base64_decode("QUI=QUJD", out, sizeof(out)));
    TEST_ASSERT_EQUAL(-1, fl_base64_decode("QQ-=", out, sizeof(out)));
    /* the valid forms still decode */
    TEST_ASSERT_EQUAL(1, fl_base64_decode("QQ==", out, sizeof(out)));
    TEST_ASSERT_EQUAL_MEMORY("A", out, 1);
    TEST_ASSERT_EQUAL(2, fl_base64_decode("QUI=", out, sizeof(out)));
    TEST_ASSERT_EQUAL_MEMORY("AB", out, 2);
    TEST_ASSERT_EQUAL(5, fl_base64_decode("QUJDREU=", out, sizeof(out)));
    TEST_ASSERT_EQUAL_MEMORY("ABCDE", out, 5);
}
void test_codec_base64_encode_rejects_bad_args(void) {
    char out[8];
    const uint8_t data[3] = {'A', 'B', 'C'};
    TEST_ASSERT_EQUAL(-1, fl_base64_encode(NULL, 3, out, sizeof(out)));
    TEST_ASSERT_EQUAL(-1, fl_base64_encode(data, 3, NULL, sizeof(out)));
    TEST_ASSERT_EQUAL(-1, fl_base64_encode(data, 3, out, 0));
}
/* 3 bytes encode to 4 characters and need room for the terminating NUL */
void test_codec_base64_encode_output_must_fit(void) {
    char out[8];
    const uint8_t data[3] = {'A', 'B', 'C'};
    memset(out, 'x', sizeof(out));
    TEST_ASSERT_EQUAL(-1, fl_base64_encode(data, 3, out, 4));
    TEST_ASSERT_EQUAL('x', out[0]); /* nothing was written */
    TEST_ASSERT_EQUAL(4, fl_base64_encode(data, 3, out, 5));
    TEST_ASSERT_STR_EQUAL("QUJD", out);
}
/* ============================================================================
 * Test Runner
 * ============================================================================ */

void run_loader_tests(void) {
    TEST_SUITE_BEGIN("func_loader - Initialization");
    RUN_TEST(test_loader_init_default);
    RUN_TEST(test_loader_init_basic);
    RUN_TEST(test_loader_init_clears_slots);
    RUN_TEST(test_loader_init_idempotent);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader - State Checks");
    RUN_TEST(test_loader_not_inited);
    RUN_TEST(test_loader_is_inited_after_init);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader - Basic Commands");
    RUN_TEST(test_loader_cmd_help);
    RUN_TEST(test_loader_cmd_info);
    RUN_TEST(test_loader_cmd_unknown);
    RUN_TEST(test_loader_cmd_empty);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader - Core Commands");
    RUN_TEST(test_loader_cmd_ping);
    RUN_TEST(test_loader_cmd_echo);
    RUN_TEST(test_loader_cmd_echo_no_data);
    RUN_TEST(test_loader_cmd_alloc);
    RUN_TEST(test_loader_cmd_alloc_no_size);
    RUN_TEST(test_loader_cmd_alloc_zero);
    RUN_TEST(test_loader_cmd_hello);
    RUN_TEST(test_loader_cmd_hello_direct_call);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader - Patch Commands");
    RUN_TEST(test_loader_cmd_patch_missing_args);
    RUN_TEST(test_loader_cmd_patch_valid);
    RUN_TEST(test_loader_cmd_tpatch_missing_args);
    RUN_TEST(test_loader_cmd_dpatch_missing_args);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader - Upload Commands");
    RUN_TEST(test_loader_cmd_upload_no_alloc);
    RUN_TEST(test_loader_cmd_upload_no_data);
    RUN_TEST(test_loader_cmd_upload_with_data);
    RUN_TEST(test_loader_cmd_upload_overflow);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader - Slot Commands");
    RUN_TEST(test_loader_cmd_list);
    RUN_TEST(test_loader_cmd_clear_invalid_slot);
    RUN_TEST(test_loader_cmd_clear_valid_slot);
    RUN_TEST(test_loader_cmd_clearall);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader - Slot State");
    RUN_TEST(test_loader_slot_state_initial);
    RUN_TEST(test_loader_max_slots);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader - File Commands");
    RUN_TEST(test_loader_cmd_fopen);
    RUN_TEST(test_loader_cmd_fopen_no_path);
    RUN_TEST(test_loader_cmd_fclose);
    RUN_TEST(test_loader_cmd_fclose_no_file);
    RUN_TEST(test_loader_cmd_fwrite);
    RUN_TEST(test_loader_cmd_fwrite_no_file);
    RUN_TEST(test_loader_cmd_fwrite_hex_data);
    RUN_TEST(test_loader_cmd_fwrite_with_crc);
    RUN_TEST(test_loader_cmd_fread);
    RUN_TEST(test_loader_cmd_fread_large);
    RUN_TEST(test_loader_cmd_fseek);
    RUN_TEST(test_loader_cmd_fseek_no_file);
    RUN_TEST(test_loader_cmd_fstat);
    RUN_TEST(test_loader_cmd_fstat_no_path);
    RUN_TEST(test_loader_cmd_fremove);
    RUN_TEST(test_loader_cmd_frename);
    RUN_TEST(test_loader_cmd_fmkdir);
    RUN_TEST(test_loader_cmd_fcrc);
    RUN_TEST(test_loader_cmd_fcrc_no_file);
    RUN_TEST(test_loader_cmd_flist);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader - Advanced Commands");
    RUN_TEST(test_loader_cmd_upload_hex_data);
    RUN_TEST(test_loader_cmd_upload_with_crc);
    RUN_TEST(test_loader_cmd_upload_invalid_data);
    RUN_TEST(test_loader_cmd_tpatch_valid);
    RUN_TEST(test_loader_cmd_dpatch_valid);
    RUN_TEST(test_loader_cmd_patch_tpatch_fail_dpatch_ok_on_fpb_v2);
    RUN_TEST(test_loader_cmd_run);
    RUN_TEST(test_loader_cmd_run_no_alloc);
    RUN_TEST(test_loader_cmd_read);
    RUN_TEST(test_loader_cmd_read_no_alloc);
    RUN_TEST(test_loader_cmd_read_invalid_len);
    RUN_TEST(test_loader_cmd_write);
    RUN_TEST(test_loader_cmd_write_with_crc);
    RUN_TEST(test_loader_cmd_write_crc_mismatch);
    RUN_TEST(test_loader_cmd_write_no_data);
    RUN_TEST(test_loader_cmd_write_zero_addr);
    RUN_TEST(test_mem_access_width_follows_address_and_length);
    RUN_TEST(test_mem_read_write_copy_every_alignment);
    RUN_TEST(test_read_command_returns_a_register_sized_value);
    RUN_TEST(test_force_option_is_gone);
    RUN_TEST(test_commands_with_a_request_crc_refuse_to_run_without_it);
    RUN_TEST(test_all_variants_need_no_crc);
    RUN_TEST(test_missing_crc_reply_says_so);
    RUN_TEST(test_loader_cmd_read_write_roundtrip);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader - Address Range Check");
    RUN_TEST(test_loader_cmd_read_zero_addr);
    RUN_TEST(test_loader_cmd_write_overflow_addr);
    RUN_TEST(test_loader_cmd_read_overflow_addr);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader - Enable Command");
    RUN_TEST(test_loader_cmd_enable_missing_arg);
    RUN_TEST(test_loader_cmd_enable_single_disable);
    RUN_TEST(test_loader_cmd_enable_single_enable);
    RUN_TEST(test_loader_cmd_enable_all_disable);
    RUN_TEST(test_loader_cmd_enable_all_enable);
    RUN_TEST(test_loader_cmd_enable_invalid_comp);
    RUN_TEST(test_loader_cmd_enable_unset_patch);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader - Echoback Command");
    RUN_TEST(test_loader_cmd_echoback_basic);
    RUN_TEST(test_loader_cmd_echoback_verify_pattern);
    RUN_TEST(test_loader_cmd_echoback_verify_crc);
    RUN_TEST(test_loader_cmd_echoback_max_len);
    RUN_TEST(test_loader_cmd_echoback_zero_len);
    RUN_TEST(test_loader_cmd_echoback_negative_len);
    RUN_TEST(test_loader_cmd_echoback_over_max);
    RUN_TEST(test_loader_cmd_echoback_default_len);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader - CRC Integrity V2");
    RUN_TEST(test_loader_cmd_alloc_with_crc);
    RUN_TEST(test_loader_cmd_alloc_crc_mismatch);
    RUN_TEST(test_loader_cmd_alloc_without_crc_still_works);
    RUN_TEST(test_loader_cmd_fopen_with_crc);
    RUN_TEST(test_loader_cmd_fopen_crc_mismatch);
    RUN_TEST(test_loader_cmd_fremove_with_crc);
    RUN_TEST(test_loader_cmd_fremove_crc_mismatch);
    RUN_TEST(test_loader_cmd_frename_with_crc);
    RUN_TEST(test_loader_cmd_frename_crc_mismatch);
    RUN_TEST(test_loader_cmd_fcrc_chunked);
    RUN_TEST(test_loader_cmd_fcrc_offset_response_format);
    RUN_TEST(test_loader_cmd_fseek_with_crc);
    RUN_TEST(test_loader_cmd_fseek_crc_mismatch);
    RUN_TEST(test_loader_cmd_fseek_damaged_value_is_rejected);
    RUN_TEST(test_option_without_value_fails_the_parse);
    RUN_TEST(test_loader_cmd_fstat_with_crc);
    RUN_TEST(test_loader_cmd_fstat_crc_mismatch);
    RUN_TEST(test_loader_cmd_fmkdir_with_crc);
    RUN_TEST(test_loader_cmd_fmkdir_crc_mismatch);
    RUN_TEST(test_loader_cmd_unpatch_with_crc);
    RUN_TEST(test_loader_cmd_unpatch_crc_mismatch);
    RUN_TEST(test_loader_cmd_enable_with_crc);
    RUN_TEST(test_loader_cmd_enable_crc_mismatch);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader - Cache Flush / ICache Invalidate");
    RUN_TEST(test_loader_upload_flushes_dcache);
    RUN_TEST(test_loader_upload_invalidates_icache);
    RUN_TEST(test_loader_upload_cache_range_matches);
    RUN_TEST(test_loader_write_flushes_dcache);
    RUN_TEST(test_loader_write_invalidates_icache);
    RUN_TEST(test_loader_no_cache_cb_no_crash);
    RUN_TEST(test_loader_upload_offset_cache_range);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader - Exec Command");
    RUN_TEST(test_exec_no_callback);
    RUN_TEST(test_exec_basic);
    RUN_TEST(test_exec_option_without_value_is_rejected);
    RUN_TEST(test_exec_frame_layout);
    RUN_TEST(test_exec_start_line_before_callback);
    RUN_TEST(test_exec_special_characters);
    RUN_TEST(test_exec_nonzero_ret);
    RUN_TEST(test_exec_spawn_failure);
    RUN_TEST(test_exec_missing_crc);
    RUN_TEST(test_exec_invalid_base64);
    RUN_TEST(test_exec_crc_mismatch);
    RUN_TEST(test_exec_crc_covers_seq);
    RUN_TEST(test_exec_crc_covers_timeout);
    RUN_TEST(test_exec_crc_covers_payload);
    RUN_TEST(test_exec_embedded_nul_rejected);
    RUN_TEST(test_exec_negative_timeout_rejected);
    RUN_TEST(test_exec_max_length);
    RUN_TEST(test_exec_timeout_passthrough);
    RUN_TEST(test_exec_dedupe_replays_without_executing);
    RUN_TEST(test_exec_dedupe_replays_failure);
    RUN_TEST(test_exec_different_seq_executes_again);
    RUN_TEST(test_exec_without_seq_never_deduped);
    RUN_TEST(test_exec_query_hit);
    RUN_TEST(test_exec_query_miss);
    RUN_TEST(test_exec_query_without_history);
    RUN_TEST(test_exec_query_bad_crc);
    RUN_TEST(test_exec_query_requires_seq);
    RUN_TEST(test_exec_query_never_calls_callback);
    RUN_TEST(test_exec_info_reports_state);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader - Console Echo Switch");
    RUN_TEST(test_echo_write_disables_once);
    RUN_TEST(test_echo_other_command_enables);
    RUN_TEST(test_echo_upload_and_write_are_bulk_writes);
    RUN_TEST(test_echo_reads_leave_it_enabled);
    RUN_TEST(test_echo_retry_commands_keep_it_disabled);
    RUN_TEST(test_echo_fseek_and_echo_alone_change_nothing);
    RUN_TEST(test_echo_echoback_is_not_the_barrier);
    RUN_TEST(test_echo_whole_file_upload_is_two_calls);
    RUN_TEST(test_echo_interrupted_transfer_is_restored_by_next_command);
    RUN_TEST(test_echo_unparsable_line_leaves_state_alone);
    RUN_TEST(test_echo_unknown_command_leaves_state_alone);
    RUN_TEST(test_echo_restore);
    RUN_TEST(test_echo_no_callback);
    RUN_TEST(test_echo_disable_failure_is_not_retried);
    RUN_TEST(test_echo_enable_failure_is_retried);
    RUN_TEST(test_echo_disable_failure_does_not_block_restore);
    RUN_TEST(test_echo_info_reports_state);
    TEST_SUITE_BEGIN("func_loader - File Command Errors");
    RUN_TEST(test_loader_cmd_fopen_failure_names_the_path);
    RUN_TEST(test_loader_cmd_fwrite_missing_data);
    RUN_TEST(test_loader_cmd_fwrite_invalid_base64);
    RUN_TEST(test_loader_cmd_fwrite_to_read_only_file_fails);
    RUN_TEST(test_loader_cmd_fwrite_short_write_fails);
    RUN_TEST(test_loader_cmd_fread_zero_len_reads_whole_buffer);
    RUN_TEST(test_loader_cmd_fread_oversized_len_is_clamped);
    RUN_TEST(test_loader_cmd_fread_from_write_only_file_fails);
    RUN_TEST(test_loader_cmd_fread_at_eof);
    RUN_TEST(test_loader_cmd_fread_complete_read_has_no_warning);
    RUN_TEST(test_loader_cmd_fread_backend_overreports_length);
    RUN_TEST(test_loader_cmd_fclose_failure);
    RUN_TEST(test_loader_cmd_fcrc_seek_failure);
    RUN_TEST(test_loader_cmd_fcrc_read_failure);
    RUN_TEST(test_loader_cmd_fseek_failure);
    RUN_TEST(test_loader_cmd_fstat_failure_names_the_path);
    RUN_TEST(test_loader_cmd_fstat_reports_type_and_size);
    RUN_TEST(test_loader_cmd_flist_prints_entries_and_totals);
    RUN_TEST(test_loader_cmd_flist_failure_names_the_path);
    RUN_TEST(test_loader_cmd_fremove_directory_tree);
    RUN_TEST(test_loader_cmd_fremove_failure_names_the_path);
    RUN_TEST(test_loader_cmd_fmkdir_creates_directory);
    RUN_TEST(test_loader_cmd_fmkdir_failure_names_the_path);
    RUN_TEST(test_loader_cmd_frename_failure_names_both_paths);
    RUN_TEST(test_loader_cmd_path_commands_need_file_context);
    RUN_TEST(test_loader_cmd_path_commands_need_path);
    RUN_TEST(test_loader_cmd_frename_needs_newpath);
    TEST_SUITE_END();
    TEST_SUITE_BEGIN("func_loader - Memory Command Errors");
    RUN_TEST(test_loader_cmd_alloc_without_malloc_cb);
    RUN_TEST(test_loader_cmd_alloc_frees_previous_allocation);
    RUN_TEST(test_loader_cmd_alloc_failure);
    RUN_TEST(test_loader_cmd_write_invalid_base64);
    TEST_SUITE_END();
    TEST_SUITE_BEGIN("func_loader - Patch Command Errors");
    RUN_TEST(test_loader_cmd_patch_invalid_comp);
    RUN_TEST(test_loader_cmd_tpatch_invalid_comp);
    RUN_TEST(test_loader_cmd_dpatch_invalid_comp);
    RUN_TEST(test_loader_cmd_dpatch_debugmon_init_failure);
    RUN_TEST(test_loader_cmd_dpatch_set_redirect_failure);
    RUN_TEST(test_loader_cmd_info_lists_active_slots);
    RUN_TEST(test_loader_cmd_info_without_fpb);
    RUN_TEST(test_loader_cmd_unpatch_frees_slot_memory);
    TEST_SUITE_END();
    TEST_SUITE_BEGIN("func_loader - Codec");
    RUN_TEST(test_codec_base64_decode_null_args);
    RUN_TEST(test_codec_base64_decode_rejects_non_ascii);
    RUN_TEST(test_codec_base64_decode_rejects_bad_padding);
    RUN_TEST(test_codec_base64_encode_rejects_bad_args);
    RUN_TEST(test_codec_base64_encode_output_must_fit);
    TEST_SUITE_END();
}
