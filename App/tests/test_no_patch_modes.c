/*
 * MIT License
 * Copyright (c) 2026 VIFEX
 *
 * Unit tests for the patch modes compiled out with FPB_NO_TRAMPOLINE and FPB_NO_DEBUGMON
 *
 * A command whose mode is compiled out must report the failure to the caller: the
 * [FLERR] reply and the FL_ERR_DISABLED return code. The remap patch command is still built.
 *
 * This test file is compiled WITH -DFPB_NO_TRAMPOLINE -DFPB_NO_DEBUGMON.
 */
#include "test_framework.h"
#include "mock_hardware.h"
#include "fl.h"
#include "fl_cmd.h"
#include "fl_error.h"
#include <string.h>

#ifndef FPB_NO_TRAMPOLINE
#error "this test must be built with FPB_NO_TRAMPOLINE"
#endif
#ifndef FPB_NO_DEBUGMON
#error "this test must be built with FPB_NO_DEBUGMON"
#endif

static fl_context_t test_ctx;

static void setup_ctx(void) {
    mock_output_reset();
    mock_heap_reset();
    memset(&test_ctx, 0, sizeof(test_ctx));
    test_ctx.output_cb = mock_output_cb;
    test_ctx.output_user = NULL;
    test_ctx.malloc_cb = mock_malloc;
    test_ctx.free_cb = mock_free;
    fl_log_init(test_ctx.output_cb, test_ctx.output_user);
    test_ctx.is_inited = true;
}

static fl_error_t exec_patch_cmd(const char* cmd) {
    const char* argv[] = {"fl", "--cmd", cmd, "--comp", "0", "--orig", "0x08001000", "--target", "0x20001000"};
    return fl_exec_cmd(&test_ctx, 9, argv);
}

static void test_tpatch_compiled_out_returns_disabled(void) {
    setup_ctx();
    TEST_ASSERT_EQUAL(FL_ERR_DISABLED, exec_patch_cmd("tpatch"));
    TEST_ASSERT_TRUE(mock_output_contains("[FLERR]"));
    TEST_ASSERT_TRUE(mock_output_contains("Trampoline disabled"));
    TEST_ASSERT_FALSE(mock_output_contains("[FLOK]"));
    TEST_ASSERT_FALSE(test_ctx.slots[0].active);
}

static void test_dpatch_compiled_out_returns_disabled(void) {
    setup_ctx();
    TEST_ASSERT_EQUAL(FL_ERR_DISABLED, exec_patch_cmd("dpatch"));
    TEST_ASSERT_TRUE(mock_output_contains("[FLERR]"));
    TEST_ASSERT_TRUE(mock_output_contains("DebugMonitor disabled"));
    TEST_ASSERT_FALSE(mock_output_contains("[FLOK]"));
    TEST_ASSERT_FALSE(test_ctx.slots[0].active);
}

/* The argument check comes first: a missing address is an argument error, not "disabled" */
static void test_compiled_out_modes_check_arguments_first(void) {
    setup_ctx();
    const char* argv[] = {"fl", "--cmd", "dpatch", "--comp", "0"};
    TEST_ASSERT_EQUAL(FL_ERR_ARGS, fl_exec_cmd(&test_ctx, 5, argv));
    TEST_ASSERT_TRUE(mock_output_contains("Missing --orig/--target"));
}

void run_no_patch_modes_tests(void) {
    TEST_SUITE_BEGIN("FPB_NO_TRAMPOLINE / FPB_NO_DEBUGMON - compiled out modes return disabled");
    RUN_TEST(test_tpatch_compiled_out_returns_disabled);
    RUN_TEST(test_dpatch_compiled_out_returns_disabled);
    RUN_TEST(test_compiled_out_modes_check_arguments_first);
    TEST_SUITE_END();
}

int main(int argc, char* argv[]) {
    (void)argc;
    (void)argv;
    printf("\n");
    printf("============================================================\n");
    printf("  FPBInject compiled-out patch mode Unit Tests              \n");
    printf("============================================================\n");
    printf("\n");
    test_framework_init();
    run_no_patch_modes_tests();
    return test_framework_report();
}
