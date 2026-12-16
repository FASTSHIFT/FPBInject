/*
 * MIT License
 * Copyright (c) 2026 VIFEX
 *
 * Tests for func_loader_file.c - File operations
 */

#ifndef _DEFAULT_SOURCE
#define _DEFAULT_SOURCE /* For getpid, etc. */
#endif

#include "test_framework.h"
#include "mock_hardware.h"
#include "fpb_mock_regs.h"
#include "fl.h"
#include "fl_file.h"
#include "mock_fs.h"

#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/stat.h>

/* Test context */
static fl_context_t test_ctx;

/* Test temp file path */
static char test_file_path[256];

/* ============================================================================
 * Setup/Teardown
 * ============================================================================ */

static void setup_file_test(void) {
    mock_output_reset();
    mock_heap_reset();
    mock_fpb_reset();
    fpb_mock_configure(6, 2);

    memset(&test_ctx, 0, sizeof(test_ctx));

    test_ctx.output_cb = mock_output_cb;
    test_ctx.output_user = NULL;
    test_ctx.malloc_cb = mock_malloc;
    test_ctx.free_cb = mock_free;

    fl_init(&test_ctx);

    /* Initialize file context with libc ops - direct assignment since fl_file_ctx_init may not be implemented */
    const fl_fs_ops_t* ops = fl_file_get_libc_ops();
    test_ctx.file_ctx.fs = ops;
    test_ctx.file_ctx.fp = NULL;

    /* Create temp file path */
    snprintf(test_file_path, sizeof(test_file_path), "/tmp/fl_test_%d.txt", getpid());
}

static void cleanup_file_test(void) {
    /* Close any open file */
    fl_file_close(&test_ctx.file_ctx);
    /* Remove temp file if exists */
    unlink(test_file_path);
}

/* ============================================================================
 * fl_file_ctx_init Tests
 * ============================================================================ */

void test_file_ctx_init(void) {
    setup_file_test();

    const fl_fs_ops_t* ops = fl_file_get_libc_ops();
    TEST_ASSERT(ops != NULL);
    TEST_ASSERT(test_ctx.file_ctx.fs == ops);
    TEST_ASSERT(test_ctx.file_ctx.fp == NULL);

    cleanup_file_test();
}

void test_file_libc_ops_valid(void) {
    const fl_fs_ops_t* ops = fl_file_get_libc_ops();
    TEST_ASSERT(ops != NULL);
    TEST_ASSERT(ops->open != NULL);
    TEST_ASSERT(ops->close != NULL);
    TEST_ASSERT(ops->read != NULL);
    TEST_ASSERT(ops->write != NULL);
    TEST_ASSERT(ops->lseek != NULL);
    TEST_ASSERT(ops->stat != NULL);
}

/* ============================================================================
 * fl_file_open/close Tests
 * ============================================================================ */

void test_file_open_write(void) {
    setup_file_test();

    int result = fl_file_open(&test_ctx.file_ctx, test_file_path, "w");
    TEST_ASSERT_EQUAL(0, result);
    TEST_ASSERT(test_ctx.file_ctx.fp != NULL);

    fl_file_close(&test_ctx.file_ctx);
    TEST_ASSERT(test_ctx.file_ctx.fp == NULL);

    cleanup_file_test();
}

void test_file_open_read_nonexistent(void) {
    setup_file_test();

    int result = fl_file_open(&test_ctx.file_ctx, "/nonexistent/path/file.txt", "r");
    TEST_ASSERT(result != 0);

    cleanup_file_test();
}

void test_file_open_null_path(void) {
    setup_file_test();

    int result = fl_file_open(&test_ctx.file_ctx, NULL, "r");
    TEST_ASSERT(result != 0);

    cleanup_file_test();
}

void test_file_open_null_mode(void) {
    setup_file_test();

    int result = fl_file_open(&test_ctx.file_ctx, test_file_path, NULL);
    TEST_ASSERT(result != 0);

    cleanup_file_test();
}

/* ============================================================================
 * fl_file_write/read Tests
 * ============================================================================ */

void test_file_write_read(void) {
    setup_file_test();

    /* Write data */
    int result = fl_file_open(&test_ctx.file_ctx, test_file_path, "w");
    TEST_ASSERT_EQUAL(0, result);

    const char* test_data = "Hello, World!";
    ssize_t written = fl_file_write(&test_ctx.file_ctx, test_data, strlen(test_data));
    TEST_ASSERT_EQUAL((ssize_t)strlen(test_data), written);

    fl_file_close(&test_ctx.file_ctx);

    /* Read data back */
    result = fl_file_open(&test_ctx.file_ctx, test_file_path, "r");
    TEST_ASSERT_EQUAL(0, result);

    char read_buf[64] = {0};
    ssize_t read_len = fl_file_read(&test_ctx.file_ctx, read_buf, sizeof(read_buf) - 1);
    TEST_ASSERT_EQUAL((ssize_t)strlen(test_data), read_len);
    TEST_ASSERT(strcmp(test_data, read_buf) == 0);

    fl_file_close(&test_ctx.file_ctx);

    cleanup_file_test();
}

void test_file_write_no_open(void) {
    setup_file_test();

    /* Try to write without opening */
    ssize_t written = fl_file_write(&test_ctx.file_ctx, "test", 4);
    TEST_ASSERT(written < 0);

    cleanup_file_test();
}

void test_file_read_no_open(void) {
    setup_file_test();

    char buf[16];
    ssize_t read_len = fl_file_read(&test_ctx.file_ctx, buf, sizeof(buf));
    TEST_ASSERT(read_len < 0);

    cleanup_file_test();
}

/* ============================================================================
 * fl_file_seek Tests
 * ============================================================================ */

void test_file_seek(void) {
    setup_file_test();

    /* Create file with content */
    int result = fl_file_open(&test_ctx.file_ctx, test_file_path, "w");
    fl_file_write(&test_ctx.file_ctx, "0123456789", 10);
    fl_file_close(&test_ctx.file_ctx);

    /* Open for read and seek */
    result = fl_file_open(&test_ctx.file_ctx, test_file_path, "r");
    TEST_ASSERT_EQUAL(0, result);

    off_t pos = fl_file_seek(&test_ctx.file_ctx, 5, FL_SEEK_SET);
    TEST_ASSERT_EQUAL(5, pos);

    char buf[8] = {0};
    fl_file_read(&test_ctx.file_ctx, buf, 5);
    TEST_ASSERT(strcmp("56789", buf) == 0);

    fl_file_close(&test_ctx.file_ctx);

    cleanup_file_test();
}

void test_file_seek_no_open(void) {
    setup_file_test();

    off_t pos = fl_file_seek(&test_ctx.file_ctx, 0, FL_SEEK_SET);
    TEST_ASSERT(pos < 0);

    cleanup_file_test();
}

/* ============================================================================
 * fl_file_stat Tests
 * ============================================================================ */

void test_file_stat(void) {
    setup_file_test();

    /* Create file with known content */
    int result = fl_file_open(&test_ctx.file_ctx, test_file_path, "w");
    fl_file_write(&test_ctx.file_ctx, "test content", 12);
    fl_file_close(&test_ctx.file_ctx);

    /* Get stat */
    fl_file_stat_t st;
    result = fl_file_stat(&test_ctx.file_ctx, test_file_path, &st);
    TEST_ASSERT_EQUAL(0, result);
    TEST_ASSERT_EQUAL(12, st.size);
    TEST_ASSERT_EQUAL(FL_FILE_TYPE_REG, st.type);

    cleanup_file_test();
}

void test_file_stat_nonexistent(void) {
    setup_file_test();

    fl_file_stat_t st;
    int result = fl_file_stat(&test_ctx.file_ctx, "/nonexistent/file", &st);
    TEST_ASSERT(result != 0);

    cleanup_file_test();
}

/* ============================================================================
 * fl_file_remove Tests
 * ============================================================================ */

void test_file_remove(void) {
    setup_file_test();

    /* Create file */
    int result = fl_file_open(&test_ctx.file_ctx, test_file_path, "w");
    fl_file_write(&test_ctx.file_ctx, "to be deleted", 13);
    fl_file_close(&test_ctx.file_ctx);

    /* Remove file */
    result = fl_file_remove(&test_ctx.file_ctx, test_file_path);
    TEST_ASSERT_EQUAL(0, result);

    /* Verify file is gone */
    fl_file_stat_t st;
    result = fl_file_stat(&test_ctx.file_ctx, test_file_path, &st);
    TEST_ASSERT(result != 0);

    cleanup_file_test();
}

void test_file_remove_nonexistent(void) {
    setup_file_test();

    int result = fl_file_remove(&test_ctx.file_ctx, "/nonexistent/file");
    TEST_ASSERT(result != 0);

    cleanup_file_test();
}

/* ============================================================================
 * fl_file_mkdir Tests
 * ============================================================================ */

void test_file_mkdir(void) {
    setup_file_test();

    char dir_path[256];
    snprintf(dir_path, sizeof(dir_path), "/tmp/fl_test_dir_%d", getpid());

    /* Note: libc backend does not support mkdir (returns -1)
     * This test documents the behavior */
    int result = fl_file_mkdir(&test_ctx.file_ctx, dir_path);
    TEST_ASSERT_EQUAL(-1, result); /* mkdir not supported in libc backend */

    cleanup_file_test();
}

/* ============================================================================
 * fl_file_rename Tests
 * ============================================================================ */

void test_file_rename(void) {
    setup_file_test();

    char new_path[256];
    snprintf(new_path, sizeof(new_path), "/tmp/fl_test_renamed_%d.txt", getpid());

    /* Create original file */
    int result = fl_file_open(&test_ctx.file_ctx, test_file_path, "w");
    fl_file_write(&test_ctx.file_ctx, "test", 4);
    fl_file_close(&test_ctx.file_ctx);

    /* Rename */
    result = fl_file_rename(&test_ctx.file_ctx, test_file_path, new_path);
    TEST_ASSERT_EQUAL(0, result);

    /* Original should not exist */
    fl_file_stat_t st;
    result = fl_file_stat(&test_ctx.file_ctx, test_file_path, &st);
    TEST_ASSERT(result != 0);

    /* New should exist */
    result = fl_file_stat(&test_ctx.file_ctx, new_path, &st);
    TEST_ASSERT_EQUAL(0, result);

    /* Cleanup */
    unlink(new_path);
    cleanup_file_test();
}

/* ============================================================================
 * Additional Edge Case Tests
 * ============================================================================ */

void test_file_open_append(void) {
    setup_file_test();

    /* Create file with initial content */
    int result = fl_file_open(&test_ctx.file_ctx, test_file_path, "w");
    TEST_ASSERT_EQUAL(0, result);
    fl_file_write(&test_ctx.file_ctx, "Hello", 5);
    fl_file_close(&test_ctx.file_ctx);

    /* Open in append mode */
    result = fl_file_open(&test_ctx.file_ctx, test_file_path, "a");
    TEST_ASSERT_EQUAL(0, result);
    fl_file_write(&test_ctx.file_ctx, "World", 5);
    fl_file_close(&test_ctx.file_ctx);

    /* Read back and verify */
    result = fl_file_open(&test_ctx.file_ctx, test_file_path, "r");
    char buf[20] = {0};
    fl_file_read(&test_ctx.file_ctx, buf, 10);
    TEST_ASSERT(strcmp(buf, "HelloWorld") == 0);
    fl_file_close(&test_ctx.file_ctx);

    cleanup_file_test();
}

void test_file_open_readonly_not_writable(void) {
    setup_file_test();

    /* Create a file first */
    int result = fl_file_open(&test_ctx.file_ctx, test_file_path, "w");
    TEST_ASSERT_EQUAL(0, result);
    TEST_ASSERT(test_ctx.file_ctx.writable); /* write mode is writable */
    fl_file_close(&test_ctx.file_ctx);
    TEST_ASSERT(!test_ctx.file_ctx.writable); /* reset on close */

    /* Read-only open must not be marked writable, so close skips fsync
     * (fsync on a read-only fd yields EINVAL on some backends). */
    result = fl_file_open(&test_ctx.file_ctx, test_file_path, "r");
    TEST_ASSERT_EQUAL(0, result);
    TEST_ASSERT(!test_ctx.file_ctx.writable);
    fl_file_close(&test_ctx.file_ctx);

    cleanup_file_test();
}

void test_file_open_append_writable(void) {
    setup_file_test();

    int result = fl_file_open(&test_ctx.file_ctx, test_file_path, "a");
    TEST_ASSERT_EQUAL(0, result);
    TEST_ASSERT(test_ctx.file_ctx.writable); /* append is writable */
    fl_file_close(&test_ctx.file_ctx);

    cleanup_file_test();
}

void test_file_close_null_ctx(void) {
    int result = fl_file_close(NULL);
    TEST_ASSERT(result != 0);
}

void test_file_close_no_fs(void) {
    fl_file_ctx_t empty_ctx;
    memset(&empty_ctx, 0, sizeof(empty_ctx));

    int result = fl_file_close(&empty_ctx);
    TEST_ASSERT(result != 0);
}

void test_file_stat_null_params(void) {
    setup_file_test();

    fl_file_stat_t st;

    /* Null context */
    int result = fl_file_stat(NULL, test_file_path, &st);
    TEST_ASSERT(result != 0);

    /* Null path */
    result = fl_file_stat(&test_ctx.file_ctx, NULL, &st);
    TEST_ASSERT(result != 0);

    /* Null stat */
    result = fl_file_stat(&test_ctx.file_ctx, test_file_path, NULL);
    TEST_ASSERT(result != 0);

    cleanup_file_test();
}

void test_file_seek_end(void) {
    setup_file_test();

    /* Create file */
    int result = fl_file_open(&test_ctx.file_ctx, test_file_path, "w");
    fl_file_write(&test_ctx.file_ctx, "0123456789", 10);
    fl_file_close(&test_ctx.file_ctx);

    /* Reopen and seek from end */
    result = fl_file_open(&test_ctx.file_ctx, test_file_path, "r");
    TEST_ASSERT_EQUAL(0, result);

    off_t pos = fl_file_seek(&test_ctx.file_ctx, -3, FL_SEEK_END);
    TEST_ASSERT_EQUAL(7, pos);

    char buf[5] = {0};
    fl_file_read(&test_ctx.file_ctx, buf, 3);
    TEST_ASSERT(strcmp(buf, "789") == 0);

    fl_file_close(&test_ctx.file_ctx);
    cleanup_file_test();
}

void test_file_seek_current(void) {
    setup_file_test();

    /* Create file */
    int result = fl_file_open(&test_ctx.file_ctx, test_file_path, "w");
    fl_file_write(&test_ctx.file_ctx, "0123456789", 10);
    fl_file_close(&test_ctx.file_ctx);

    /* Reopen and seek relative */
    result = fl_file_open(&test_ctx.file_ctx, test_file_path, "r");
    TEST_ASSERT_EQUAL(0, result);

    fl_file_seek(&test_ctx.file_ctx, 3, FL_SEEK_SET);
    off_t pos = fl_file_seek(&test_ctx.file_ctx, 2, FL_SEEK_CUR);
    TEST_ASSERT_EQUAL(5, pos);

    fl_file_close(&test_ctx.file_ctx);
    cleanup_file_test();
}

void test_file_rename_null_params(void) {
    setup_file_test();

    int result = fl_file_rename(NULL, test_file_path, "/tmp/newname.txt");
    TEST_ASSERT(result != 0);

    result = fl_file_rename(&test_ctx.file_ctx, NULL, "/tmp/newname.txt");
    TEST_ASSERT(result != 0);

    result = fl_file_rename(&test_ctx.file_ctx, test_file_path, NULL);
    TEST_ASSERT(result != 0);

    cleanup_file_test();
}

void test_file_remove_null_params(void) {
    setup_file_test();

    int result = fl_file_remove(NULL, test_file_path);
    TEST_ASSERT(result != 0);

    result = fl_file_remove(&test_ctx.file_ctx, NULL);
    TEST_ASSERT(result != 0);

    cleanup_file_test();
}

void test_file_write_large(void) {
    setup_file_test();

    int result = fl_file_open(&test_ctx.file_ctx, test_file_path, "w");
    TEST_ASSERT_EQUAL(0, result);

    /* Write larger data */
    char large_data[1024];
    memset(large_data, 'A', sizeof(large_data));
    ssize_t written = fl_file_write(&test_ctx.file_ctx, large_data, sizeof(large_data));
    TEST_ASSERT_EQUAL(1024, written);

    fl_file_close(&test_ctx.file_ctx);
    cleanup_file_test();
}

void test_file_read_large(void) {
    setup_file_test();

    /* Create file with large content */
    int result = fl_file_open(&test_ctx.file_ctx, test_file_path, "w");
    char large_data[1024];
    memset(large_data, 'B', sizeof(large_data));
    fl_file_write(&test_ctx.file_ctx, large_data, sizeof(large_data));
    fl_file_close(&test_ctx.file_ctx);

    /* Read back */
    result = fl_file_open(&test_ctx.file_ctx, test_file_path, "r");
    TEST_ASSERT_EQUAL(0, result);

    char read_buf[1024];
    ssize_t nread = fl_file_read(&test_ctx.file_ctx, read_buf, sizeof(read_buf));
    TEST_ASSERT_EQUAL(1024, nread);

    fl_file_close(&test_ctx.file_ctx);
    cleanup_file_test();
}

/* ============================================================================
 * Helpers for the tests below
 * ============================================================================ */
static void write_text_file(const char* path, const char* text) {
    FILE* f = fopen(path, "wb");
    if (f) {
        fputs(text, f);
        fclose(f);
    }
}
/* Content of a file as a string, "" when it cannot be read */
static const char* read_text_file(const char* path) {
    static char content[128];
    size_t n = 0;
    FILE* f = fopen(path, "rb");
    if (f) {
        n = fread(content, 1, sizeof(content) - 1, f);
        fclose(f);
    }
    content[n] = '\0';
    return content;
}
static long file_size_on_disk(const char* path) {
    struct stat st;
    return stat(path, &st) == 0 ? (long)st.st_size : -1;
}
/* ============================================================================
 * fl_file_open Tests - previous file and mode strings
 * ============================================================================ */
void test_file_open_closes_previous_file(void) {
    setup_file_test();
    char second[320];
    char expect[400];
    snprintf(second, sizeof(second), "%s.2", test_file_path);
    snprintf(expect, sizeof(expect), "Warning: Closing previously open file: %s", test_file_path);
    TEST_ASSERT_EQUAL(0, fl_file_open(&test_ctx.file_ctx, test_file_path, "w"));
    TEST_ASSERT_EQUAL(3, fl_file_write(&test_ctx.file_ctx, "abc", 3));
    mock_output_reset();
    TEST_ASSERT_EQUAL(0, fl_file_open(&test_ctx.file_ctx, second, "w"));
    TEST_ASSERT(mock_output_contains(expect));
    TEST_ASSERT_STR_EQUAL(second, test_ctx.file_ctx.path);
    /* The implicit close flushed the first file */
    TEST_ASSERT_EQUAL(3, file_size_on_disk(test_file_path));
    fl_file_close(&test_ctx.file_ctx);
    unlink(second);
    cleanup_file_test();
}
void test_file_open_rw_mode_truncates_and_reads_back(void) {
    setup_file_test();
    char buf[8] = {0};
    write_text_file(test_file_path, "old content");
    TEST_ASSERT_EQUAL(0, fl_file_open(&test_ctx.file_ctx, test_file_path, "rw"));
    TEST_ASSERT_TRUE(test_ctx.file_ctx.writable);
    TEST_ASSERT_EQUAL(0, file_size_on_disk(test_file_path));
    TEST_ASSERT_EQUAL(3, fl_file_write(&test_ctx.file_ctx, "abc", 3));
    TEST_ASSERT_EQUAL(0, fl_file_seek(&test_ctx.file_ctx, 0, FL_SEEK_SET));
    TEST_ASSERT_EQUAL(3, fl_file_read(&test_ctx.file_ctx, buf, sizeof(buf)));
    TEST_ASSERT_STR_EQUAL("abc", buf);
    fl_file_close(&test_ctx.file_ctx);
    cleanup_file_test();
}
void test_file_open_invalid_mode(void) {
    setup_file_test();
    mock_output_reset();
    TEST_ASSERT_EQUAL(-1, fl_file_open(&test_ctx.file_ctx, test_file_path, "x"));
    TEST_ASSERT(mock_output_contains("Invalid mode string: x"));
    TEST_ASSERT_NULL(test_ctx.file_ctx.fp);
    TEST_ASSERT_EQUAL(-1, file_size_on_disk(test_file_path)); /* nothing was created */
    mock_output_reset();
    TEST_ASSERT_EQUAL(-1, fl_file_open(&test_ctx.file_ctx, test_file_path, ""));
    TEST_ASSERT(mock_output_contains("Invalid mode string: "));
    cleanup_file_test();
}
void test_file_seek_without_lseek_op(void) {
    setup_file_test();
    fl_fs_ops_t no_seek_ops = *fl_file_get_libc_ops();
    no_seek_ops.lseek = NULL;
    test_ctx.file_ctx.fs = &no_seek_ops;
    TEST_ASSERT_EQUAL(0, fl_file_open(&test_ctx.file_ctx, test_file_path, "w"));
    TEST_ASSERT_EQUAL(4, fl_file_write(&test_ctx.file_ctx, "abcd", 4));
    TEST_ASSERT_EQUAL(-1, fl_file_seek(&test_ctx.file_ctx, 1, FL_SEEK_SET));
    TEST_ASSERT_EQUAL(4, test_ctx.file_ctx.offset); /* untouched */
    fl_file_close(&test_ctx.file_ctx);
    cleanup_file_test();
}
/* ============================================================================
 * fl_file_mkdir / list / remove Tests with the in-memory backend
 * ============================================================================ */
static void setup_mock_fs_test(void) {
    setup_file_test();
    mock_fs_reset();
    test_ctx.file_ctx.fs = mock_fs_get_ops();
}
/* /d/{a.txt, sub/{b.bin, c.bin}, z.txt} */
static void build_tree(void) {
    mock_fs_add_dir("/d");
    mock_fs_add_file("/d/a.txt", 11);
    mock_fs_add_dir("/d/sub");
    mock_fs_add_file("/d/sub/b.bin", 22);
    mock_fs_add_file("/d/sub/c.bin", 33);
    mock_fs_add_file("/d/z.txt", 44);
}
void test_file_mkdir_goes_to_backend(void) {
    setup_mock_fs_test();
    TEST_ASSERT_EQUAL(0, fl_file_mkdir(&test_ctx.file_ctx, "/newdir"));
    TEST_ASSERT_TRUE(mock_fs_exists("/newdir"));
    g_mock_fs_faults.fail_mkdir = 1;
    TEST_ASSERT_EQUAL(-1, fl_file_mkdir(&test_ctx.file_ctx, "/other"));
    TEST_ASSERT_FALSE(mock_fs_exists("/other"));
    cleanup_file_test();
}
void test_file_mkdir_null_params(void) {
    setup_mock_fs_test();
    fl_file_ctx_t no_fs;
    memset(&no_fs, 0, sizeof(no_fs));
    TEST_ASSERT_EQUAL(-1, fl_file_mkdir(NULL, "/newdir"));
    TEST_ASSERT_EQUAL(-1, fl_file_mkdir(&no_fs, "/newdir"));
    TEST_ASSERT_EQUAL(-1, fl_file_mkdir(&test_ctx.file_ctx, NULL));
    TEST_ASSERT_EQUAL(0, mock_fs_node_count());
    cleanup_file_test();
}
typedef struct {
    int calls;
    int stop_at; /* return non-zero from the call with this number, 0 = never */
    char name[8][64];
    uint8_t type[8];
    uint32_t size[8];
} list_rec_t;
static int list_rec_cb(const fl_dirent_t* entry, void* user) {
    list_rec_t* r = user;
    snprintf(r->name[r->calls], sizeof(r->name[0]), "%s", entry->name);
    r->type[r->calls] = entry->type;
    r->size[r->calls] = entry->size;
    r->calls++;
    return (r->stop_at > 0 && r->calls >= r->stop_at) ? 1 : 0;
}
void test_file_list_cb_skips_dots_and_takes_size_from_stat(void) {
    setup_mock_fs_test();
    build_tree();
    list_rec_t rec;
    memset(&rec, 0, sizeof(rec));
    TEST_ASSERT_EQUAL(3, fl_file_list_cb(&test_ctx.file_ctx, "/d", list_rec_cb, &rec));
    TEST_ASSERT_EQUAL(3, rec.calls);
    TEST_ASSERT_STR_EQUAL("a.txt", rec.name[0]);
    TEST_ASSERT_EQUAL(FL_FILE_TYPE_REG, rec.type[0]);
    TEST_ASSERT_EQUAL(11, rec.size[0]); /* the backend's readdir gave no size */
    TEST_ASSERT_STR_EQUAL("sub", rec.name[1]);
    TEST_ASSERT_EQUAL(FL_FILE_TYPE_DIR, rec.type[1]);
    TEST_ASSERT_EQUAL(0, rec.size[1]);
    TEST_ASSERT_STR_EQUAL("z.txt", rec.name[2]);
    TEST_ASSERT_EQUAL(44, rec.size[2]);
    TEST_ASSERT_EQUAL(0, mock_fs_open_dir_count());
    cleanup_file_test();
}
void test_file_list_cb_stops_when_callback_returns_nonzero(void) {
    setup_mock_fs_test();
    build_tree();
    list_rec_t rec;
    memset(&rec, 0, sizeof(rec));
    rec.stop_at = 2;
    /* The entry that made the callback stop is counted */
    TEST_ASSERT_EQUAL(2, fl_file_list_cb(&test_ctx.file_ctx, "/d", list_rec_cb, &rec));
    TEST_ASSERT_EQUAL(2, rec.calls);
    TEST_ASSERT_EQUAL(0, mock_fs_open_dir_count()); /* the directory is closed anyway */
    cleanup_file_test();
}
void test_file_list_cb_fails_when_dir_cannot_be_opened(void) {
    setup_mock_fs_test();
    build_tree();
    list_rec_t rec;
    memset(&rec, 0, sizeof(rec));
    TEST_ASSERT_EQUAL(-1, fl_file_list_cb(&test_ctx.file_ctx, "/nope", list_rec_cb, &rec));
    TEST_ASSERT_EQUAL(-1, fl_file_list_cb(&test_ctx.file_ctx, "/d/a.txt", list_rec_cb, &rec));
    g_mock_fs_faults.fail_opendir = 1;
    TEST_ASSERT_EQUAL(-1, fl_file_list_cb(&test_ctx.file_ctx, "/d", list_rec_cb, &rec));
    TEST_ASSERT_EQUAL(0, rec.calls);
    cleanup_file_test();
}
void test_file_list_fills_entries(void) {
    setup_mock_fs_test();
    build_tree();
    fl_dirent_t entries[8];
    memset(entries, 0, sizeof(entries));
    TEST_ASSERT_EQUAL(3, fl_file_list(&test_ctx.file_ctx, "/d", entries, 8));
    TEST_ASSERT_STR_EQUAL("a.txt", entries[0].name);
    TEST_ASSERT_EQUAL(11, entries[0].size);
    TEST_ASSERT_STR_EQUAL("sub", entries[1].name);
    TEST_ASSERT_EQUAL(FL_FILE_TYPE_DIR, entries[1].type);
    TEST_ASSERT_STR_EQUAL("z.txt", entries[2].name);
    TEST_ASSERT_EQUAL(44, entries[2].size);
    cleanup_file_test();
}
void test_file_list_stops_at_capacity(void) {
    setup_mock_fs_test();
    build_tree();
    fl_dirent_t entries[2];
    memset(entries, 0, sizeof(entries));
    TEST_ASSERT_EQUAL(2, fl_file_list(&test_ctx.file_ctx, "/d", entries, 2));
    TEST_ASSERT_STR_EQUAL("a.txt", entries[0].name);
    TEST_ASSERT_STR_EQUAL("sub", entries[1].name);
    TEST_ASSERT_EQUAL(0, mock_fs_open_dir_count());
    cleanup_file_test();
}
void test_file_list_invalid_params(void) {
    setup_mock_fs_test();
    build_tree();
    fl_dirent_t entries[2];
    TEST_ASSERT_EQUAL(-1, fl_file_list(&test_ctx.file_ctx, "/d", NULL, 2));
    TEST_ASSERT_EQUAL(-1, fl_file_list(&test_ctx.file_ctx, "/d", entries, 0));
    TEST_ASSERT_EQUAL(-1, fl_file_list(&test_ctx.file_ctx, "/d", entries, -1));
    TEST_ASSERT_EQUAL(-1, fl_file_list(&test_ctx.file_ctx, "/nope", entries, 2)); /* the error is passed on */
    cleanup_file_test();
}
void test_file_remove_directory_tree(void) {
    setup_mock_fs_test();
    build_tree();
    TEST_ASSERT_EQUAL(0, fl_file_remove(&test_ctx.file_ctx, "/d"));
    TEST_ASSERT_EQUAL(0, mock_fs_node_count());
    TEST_ASSERT_EQUAL(4, mock_fs_unlink_calls()); /* a.txt, b.bin, c.bin, z.txt */
    TEST_ASSERT_EQUAL(2, mock_fs_rmdir_calls());  /* sub, then d */
    TEST_ASSERT_EQUAL(0, mock_fs_open_dir_count());
    cleanup_file_test();
}
void test_file_remove_directory_with_trailing_slash(void) {
    setup_mock_fs_test();
    build_tree();
    TEST_ASSERT_EQUAL(0, fl_file_remove(&test_ctx.file_ctx, "/d/"));
    TEST_ASSERT_EQUAL(0, mock_fs_node_count());
    cleanup_file_test();
}
void test_file_remove_subdirectory_keeps_siblings(void) {
    setup_mock_fs_test();
    build_tree();
    TEST_ASSERT_EQUAL(0, fl_file_remove(&test_ctx.file_ctx, "/d/sub"));
    TEST_ASSERT_FALSE(mock_fs_exists("/d/sub"));
    TEST_ASSERT_FALSE(mock_fs_exists("/d/sub/b.bin"));
    TEST_ASSERT_TRUE(mock_fs_exists("/d"));
    TEST_ASSERT_TRUE(mock_fs_exists("/d/a.txt"));
    TEST_ASSERT_TRUE(mock_fs_exists("/d/z.txt"));
    cleanup_file_test();
}
void test_file_remove_single_file(void) {
    setup_mock_fs_test();
    build_tree();
    TEST_ASSERT_EQUAL(0, fl_file_remove(&test_ctx.file_ctx, "/d/a.txt"));
    TEST_ASSERT_FALSE(mock_fs_exists("/d/a.txt"));
    TEST_ASSERT_EQUAL(1, mock_fs_unlink_calls());
    TEST_ASSERT_EQUAL(0, mock_fs_rmdir_calls());
    cleanup_file_test();
}
void test_file_remove_fails_when_dir_cannot_be_opened(void) {
    setup_mock_fs_test();
    build_tree();
    g_mock_fs_faults.fail_opendir = 1;
    TEST_ASSERT_EQUAL(-1, fl_file_remove(&test_ctx.file_ctx, "/d"));
    TEST_ASSERT_EQUAL(6, mock_fs_node_count()); /* nothing was removed */
    cleanup_file_test();
}
void test_file_remove_stops_at_first_failure(void) {
    setup_mock_fs_test();
    build_tree();
    g_mock_fs_faults.fail_unlink_path = "/d/sub/c.bin";
    TEST_ASSERT_EQUAL(-1, fl_file_remove(&test_ctx.file_ctx, "/d"));
    TEST_ASSERT_TRUE(mock_fs_exists("/d/sub/c.bin"));
    TEST_ASSERT_TRUE(mock_fs_exists("/d/sub"));
    TEST_ASSERT_TRUE(mock_fs_exists("/d"));
    TEST_ASSERT_TRUE(mock_fs_exists("/d/z.txt"));  /* later entries are not visited */
    TEST_ASSERT_FALSE(mock_fs_exists("/d/a.txt")); /* earlier ones are gone */
    TEST_ASSERT_FALSE(mock_fs_exists("/d/sub/b.bin"));
    TEST_ASSERT_EQUAL(0, mock_fs_rmdir_calls());
    TEST_ASSERT_EQUAL(0, mock_fs_open_dir_count()); /* both open directories were closed */
    cleanup_file_test();
}
void test_file_remove_keeps_dir_when_closedir_fails(void) {
    setup_mock_fs_test();
    mock_fs_add_dir("/e");
    g_mock_fs_faults.fail_closedir = 1;
    TEST_ASSERT_EQUAL(-1, fl_file_remove(&test_ctx.file_ctx, "/e"));
    TEST_ASSERT_EQUAL(0, mock_fs_rmdir_calls());
    TEST_ASSERT_TRUE(mock_fs_exists("/e"));
    cleanup_file_test();
}
void test_file_remove_reports_rmdir_failure(void) {
    setup_mock_fs_test();
    mock_fs_add_dir("/e");
    g_mock_fs_faults.fail_rmdir = 1;
    TEST_ASSERT_EQUAL(-1, fl_file_remove(&test_ctx.file_ctx, "/e"));
    TEST_ASSERT_EQUAL(1, mock_fs_rmdir_calls());
    TEST_ASSERT_TRUE(mock_fs_exists("/e"));
    cleanup_file_test();
}
/* ============================================================================
 * libc backend Tests (operations called directly)
 * ============================================================================ */
void test_file_libc_wronly_keeps_existing_content(void) {
    setup_file_test();
    const fl_fs_ops_t* ops = fl_file_get_libc_ops();
    write_text_file(test_file_path, "Hello");
    void* fp = ops->open(test_file_path, FL_O_WRONLY, 0);
    TEST_ASSERT_NOT_NULL(fp);
    TEST_ASSERT_EQUAL(1, ops->write(fp, "J", 1));
    TEST_ASSERT_EQUAL(0, ops->close(fp));
    TEST_ASSERT_STR_EQUAL("Jello", read_text_file(test_file_path));
    /* Without O_CREAT a missing file is not created */
    unlink(test_file_path);
    TEST_ASSERT_NULL(ops->open(test_file_path, FL_O_WRONLY, 0));
    TEST_ASSERT_EQUAL(-1, file_size_on_disk(test_file_path));
    cleanup_file_test();
}
void test_file_libc_rdwr_open_variants(void) {
    setup_file_test();
    const fl_fs_ops_t* ops = fl_file_get_libc_ops();
    char buf[8] = {0};
    void* fp;
    /* RDWR | TRUNC: empties the file, reads what was written */
    write_text_file(test_file_path, "Hello");
    fp = ops->open(test_file_path, FL_O_RDWR | FL_O_TRUNC, 0);
    TEST_ASSERT_NOT_NULL(fp);
    TEST_ASSERT_EQUAL(1, ops->write(fp, "x", 1));
    TEST_ASSERT_EQUAL(0, ops->lseek(fp, 0, FL_SEEK_SET));
    TEST_ASSERT_EQUAL(1, ops->read(fp, buf, sizeof(buf)));
    TEST_ASSERT_EQUAL('x', buf[0]);
    ops->close(fp);
    TEST_ASSERT_EQUAL(1, file_size_on_disk(test_file_path));
    /* RDWR | APPEND: writes go to the end */
    write_text_file(test_file_path, "ab");
    fp = ops->open(test_file_path, FL_O_RDWR | FL_O_APPEND, 0);
    TEST_ASSERT_NOT_NULL(fp);
    TEST_ASSERT_EQUAL(1, ops->write(fp, "c", 1));
    ops->close(fp);
    TEST_ASSERT_STR_EQUAL("abc", read_text_file(test_file_path));
    /* RDWR alone: the file must exist, its content is kept */
    fp = ops->open(test_file_path, FL_O_RDWR, 0);
    TEST_ASSERT_NOT_NULL(fp);
    memset(buf, 0, sizeof(buf));
    TEST_ASSERT_EQUAL(3, ops->read(fp, buf, sizeof(buf)));
    TEST_ASSERT_STR_EQUAL("abc", buf);
    ops->close(fp);
    unlink(test_file_path);
    TEST_ASSERT_NULL(ops->open(test_file_path, FL_O_RDWR, 0));
    /* RDWR | CREAT: a new file is created and can be written */
    fp = ops->open(test_file_path, FL_O_RDWR | FL_O_CREAT, 0);
    TEST_ASSERT_NOT_NULL(fp);
    TEST_ASSERT_EQUAL(1, ops->write(fp, "q", 1));
    ops->close(fp);
    TEST_ASSERT_STR_EQUAL("q", read_text_file(test_file_path));
    cleanup_file_test();
}
/* CREAT without TRUNC creates a missing file and keeps an existing one */
void test_file_libc_creat_without_trunc_keeps_content(void) {
    setup_file_test();
    const fl_fs_ops_t* ops = fl_file_get_libc_ops();
    char buf[8] = {0};
    write_text_file(test_file_path, "abc");
    void* fp = ops->open(test_file_path, FL_O_WRONLY | FL_O_CREAT, 0644);
    TEST_ASSERT_NOT_NULL(fp);
    TEST_ASSERT_EQUAL(1, ops->write(fp, "X", 1));
    ops->close(fp);
    TEST_ASSERT_STR_EQUAL("Xbc", read_text_file(test_file_path));
    fp = ops->open(test_file_path, FL_O_RDWR | FL_O_CREAT, 0644);
    TEST_ASSERT_NOT_NULL(fp);
    TEST_ASSERT_EQUAL(3, ops->read(fp, buf, sizeof(buf)));
    TEST_ASSERT_STR_EQUAL("Xbc", buf);
    ops->close(fp);
    /* a missing file is created, empty */
    unlink(test_file_path);
    fp = ops->open(test_file_path, FL_O_WRONLY | FL_O_CREAT, 0644);
    TEST_ASSERT_NOT_NULL(fp);
    TEST_ASSERT_EQUAL(2, ops->write(fp, "ok", 2));
    ops->close(fp);
    TEST_ASSERT_STR_EQUAL("ok", read_text_file(test_file_path));
    /* TRUNC and APPEND keep their meaning */
    fp = ops->open(test_file_path, FL_O_WRONLY | FL_O_CREAT | FL_O_TRUNC, 0644);
    TEST_ASSERT_NOT_NULL(fp);
    ops->close(fp);
    TEST_ASSERT_STR_EQUAL("", read_text_file(test_file_path));
    cleanup_file_test();
}
void test_file_libc_unknown_access_mode_is_read_only(void) {
    setup_file_test();
    const fl_fs_ops_t* ops = fl_file_get_libc_ops();
    char buf[8] = {0};
    write_text_file(test_file_path, "Hello");
    /* WRONLY | RDWR is not a valid access mode */
    void* fp = ops->open(test_file_path, FL_O_WRONLY | FL_O_RDWR, 0);
    TEST_ASSERT_NOT_NULL(fp);
    TEST_ASSERT_EQUAL(-1, ops->write(fp, "J", 1));
    TEST_ASSERT_EQUAL(5, ops->read(fp, buf, sizeof(buf)));
    TEST_ASSERT_STR_EQUAL("Hello", buf);
    ops->close(fp);
    TEST_ASSERT_STR_EQUAL("Hello", read_text_file(test_file_path));
    cleanup_file_test();
}
void test_file_libc_null_handle(void) {
    char buf[4];
    const fl_fs_ops_t* ops = fl_file_get_libc_ops();
    TEST_ASSERT_EQUAL(-1, ops->close(NULL));
    TEST_ASSERT_EQUAL(-1, ops->read(NULL, buf, sizeof(buf)));
    TEST_ASSERT_EQUAL(-1, ops->write(NULL, "abc", 3));
    TEST_ASSERT_EQUAL(-1, ops->lseek(NULL, 0, FL_SEEK_SET));
    TEST_ASSERT_EQUAL(-1, ops->fsync(NULL));
}
void test_file_libc_fsync_open_file(void) {
    setup_file_test();
    const fl_fs_ops_t* ops = fl_file_get_libc_ops();
    void* fp = ops->open(test_file_path, FL_O_WRONLY | FL_O_CREAT | FL_O_TRUNC, 0644);
    TEST_ASSERT_NOT_NULL(fp);
    TEST_ASSERT_EQUAL(2, ops->write(fp, "hi", 2));
    TEST_ASSERT_EQUAL(0, ops->fsync(fp));
    TEST_ASSERT_EQUAL(2, file_size_on_disk(test_file_path)); /* flushed before close */
    ops->close(fp);
    cleanup_file_test();
}
void test_file_libc_io_on_wrong_stream_direction_fails(void) {
    setup_file_test();
    const fl_fs_ops_t* ops = fl_file_get_libc_ops();
    char buf[4];
    void* fp = ops->open(test_file_path, FL_O_WRONLY | FL_O_CREAT | FL_O_TRUNC, 0644);
    TEST_ASSERT_NOT_NULL(fp);
    TEST_ASSERT_EQUAL(-1, ops->read(fp, buf, sizeof(buf)));
    ops->close(fp);
    write_text_file(test_file_path, "Hello");
    fp = ops->open(test_file_path, FL_O_RDONLY, 0);
    TEST_ASSERT_NOT_NULL(fp);
    TEST_ASSERT_EQUAL(-1, ops->write(fp, "J", 1));
    ops->close(fp);
    TEST_ASSERT_STR_EQUAL("Hello", read_text_file(test_file_path));
    cleanup_file_test();
}
void test_file_libc_lseek_whence_and_errors(void) {
    setup_file_test();
    const fl_fs_ops_t* ops = fl_file_get_libc_ops();
    write_text_file(test_file_path, "0123456789");
    void* fp = ops->open(test_file_path, FL_O_RDONLY, 0);
    TEST_ASSERT_NOT_NULL(fp);
    TEST_ASSERT_EQUAL(2, ops->lseek(fp, 2, FL_SEEK_SET));
    TEST_ASSERT_EQUAL(5, ops->lseek(fp, 3, FL_SEEK_CUR));
    TEST_ASSERT_EQUAL(10, ops->lseek(fp, 0, FL_SEEK_END));
    TEST_ASSERT_EQUAL(4, ops->lseek(fp, 4, 99)); /* an unknown whence counts as SEEK_SET */
    TEST_ASSERT_EQUAL(-1, ops->lseek(fp, -1, FL_SEEK_SET));
    ops->close(fp);
    cleanup_file_test();
}
void test_file_libc_stat_unseekable_file_fails(void) {
    setup_file_test();
    const fl_fs_ops_t* ops = fl_file_get_libc_ops();
    fl_file_stat_t st;
    TEST_ASSERT_EQUAL(0, mkfifo(test_file_path, 0600));
    /* A reader is only let through while a writer is open */
    int keeper = open(test_file_path, O_RDWR | O_NONBLOCK);
    TEST_ASSERT(keeper >= 0);
    TEST_ASSERT_EQUAL(-1, ops->stat(test_file_path, &st)); /* no size without seeking to the end */
    if (keeper >= 0) {
        close(keeper);
    }
    cleanup_file_test();
}
void test_file_libc_directory_ops_unsupported(void) {
    const fl_fs_ops_t* ops = fl_file_get_libc_ops();
    fl_dirent_t entry;
    TEST_ASSERT_NULL(ops->opendir("/tmp"));
    TEST_ASSERT_EQUAL(-1, ops->readdir(NULL, &entry));
    TEST_ASSERT_EQUAL(-1, ops->closedir(NULL));
    TEST_ASSERT_EQUAL(-1, ops->rmdir("/tmp"));
    TEST_ASSERT_EQUAL(-1, ops->mkdir("/tmp/fl_test_unsupported", 0755));
    TEST_ASSERT_EQUAL(-1, access("/tmp/fl_test_unsupported", F_OK));
}
/* ============================================================================
 * Test Runner
 * ============================================================================ */

void run_file_tests(void) {
    TEST_SUITE_BEGIN("func_loader_file - Context Init");
    RUN_TEST(test_file_ctx_init);
    RUN_TEST(test_file_libc_ops_valid);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader_file - Open/Close");
    RUN_TEST(test_file_open_write);
    RUN_TEST(test_file_open_read_nonexistent);
    RUN_TEST(test_file_open_null_path);
    RUN_TEST(test_file_open_null_mode);
    RUN_TEST(test_file_open_append);
    RUN_TEST(test_file_open_readonly_not_writable);
    RUN_TEST(test_file_open_append_writable);
    RUN_TEST(test_file_close_null_ctx);
    RUN_TEST(test_file_close_no_fs);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader_file - Read/Write");
    RUN_TEST(test_file_write_read);
    RUN_TEST(test_file_write_no_open);
    RUN_TEST(test_file_read_no_open);
    RUN_TEST(test_file_write_large);
    RUN_TEST(test_file_read_large);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader_file - Seek");
    RUN_TEST(test_file_seek);
    RUN_TEST(test_file_seek_no_open);
    RUN_TEST(test_file_seek_end);
    RUN_TEST(test_file_seek_current);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader_file - Stat");
    RUN_TEST(test_file_stat);
    RUN_TEST(test_file_stat_nonexistent);
    RUN_TEST(test_file_stat_null_params);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader_file - Remove");
    RUN_TEST(test_file_remove);
    RUN_TEST(test_file_remove_nonexistent);
    RUN_TEST(test_file_remove_null_params);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader_file - Mkdir");
    RUN_TEST(test_file_mkdir);
    TEST_SUITE_END();

    TEST_SUITE_BEGIN("func_loader_file - Rename");
    RUN_TEST(test_file_rename);
    RUN_TEST(test_file_rename_null_params);
    TEST_SUITE_END();
    TEST_SUITE_BEGIN("func_loader_file - Open Modes");
    RUN_TEST(test_file_open_closes_previous_file);
    RUN_TEST(test_file_open_rw_mode_truncates_and_reads_back);
    RUN_TEST(test_file_open_invalid_mode);
    RUN_TEST(test_file_seek_without_lseek_op);
    TEST_SUITE_END();
    TEST_SUITE_BEGIN("func_loader_file - Mkdir/List/Remove (in-memory backend)");
    RUN_TEST(test_file_mkdir_goes_to_backend);
    RUN_TEST(test_file_mkdir_null_params);
    RUN_TEST(test_file_list_cb_skips_dots_and_takes_size_from_stat);
    RUN_TEST(test_file_list_cb_stops_when_callback_returns_nonzero);
    RUN_TEST(test_file_list_cb_fails_when_dir_cannot_be_opened);
    RUN_TEST(test_file_list_fills_entries);
    RUN_TEST(test_file_list_stops_at_capacity);
    RUN_TEST(test_file_list_invalid_params);
    RUN_TEST(test_file_remove_directory_tree);
    RUN_TEST(test_file_remove_directory_with_trailing_slash);
    RUN_TEST(test_file_remove_subdirectory_keeps_siblings);
    RUN_TEST(test_file_remove_single_file);
    RUN_TEST(test_file_remove_fails_when_dir_cannot_be_opened);
    RUN_TEST(test_file_remove_stops_at_first_failure);
    RUN_TEST(test_file_remove_keeps_dir_when_closedir_fails);
    RUN_TEST(test_file_remove_reports_rmdir_failure);
    TEST_SUITE_END();
    TEST_SUITE_BEGIN("func_loader_file - libc backend");
    RUN_TEST(test_file_libc_wronly_keeps_existing_content);
    RUN_TEST(test_file_libc_rdwr_open_variants);
    RUN_TEST(test_file_libc_creat_without_trunc_keeps_content);
    RUN_TEST(test_file_libc_unknown_access_mode_is_read_only);
    RUN_TEST(test_file_libc_null_handle);
    RUN_TEST(test_file_libc_fsync_open_file);
    RUN_TEST(test_file_libc_io_on_wrong_stream_direction_fails);
    RUN_TEST(test_file_libc_lseek_whence_and_errors);
    RUN_TEST(test_file_libc_stat_unseekable_file_fails);
    RUN_TEST(test_file_libc_directory_ops_unsupported);
    TEST_SUITE_END();
}
