/*
 * MIT License
 * Copyright (c) 2026 VIFEX
 *
 * In-memory file system backend (fl_fs_ops_t) with fault injection
 *
 * The libc backend cannot list or remove directories and cannot be made to
 * fail on demand. This backend keeps a small table of files and directories and
 * lets a test make any single operation fail, so that the error paths of
 * fl_file.c and the file commands can be driven.
 */
#ifndef __MOCK_FS_H
#define __MOCK_FS_H
#include "fl_file.h"
#ifdef __cplusplus
extern "C" {
#endif
/* Fault injection knobs. mock_fs_reset() clears them. */
typedef struct {
    int fail_open;                /* open() returns NULL */
    int fail_close;               /* close() returns -1 */
    int fail_lseek;               /* lseek() returns -1 */
    int fail_stat;                /* stat() returns -1 */
    int fail_opendir;             /* opendir() returns NULL */
    int fail_closedir;            /* closedir() returns -1 (the handle is still released) */
    int fail_rmdir;               /* rmdir() returns -1 */
    int fail_mkdir;               /* mkdir() returns -1 */
    int fail_rename;              /* rename() returns -1 */
    const char* fail_unlink_path; /* unlink() of exactly this path returns -1 */
    long write_limit;             /* write() accepts at most this many bytes, -1 = all */
    long read_result;             /* read() returns this without touching the buffer, -1 = 0 (EOF) */
} mock_fs_faults_t;
extern mock_fs_faults_t g_mock_fs_faults;
/* Clear the node table, the open handles and the fault knobs */
void mock_fs_reset(void);
const fl_fs_ops_t* mock_fs_get_ops(void);
/* Add a node. path must be absolute, without a trailing '/', at most 63 characters. */
void mock_fs_add_dir(const char* path);
void mock_fs_add_file(const char* path, uint32_t size);
/* Query the node table */
bool mock_fs_exists(const char* path);
int mock_fs_node_count(void);
/* Directory handles opened and not closed yet (a leak if non-zero after a call) */
int mock_fs_open_dir_count(void);
/* Number of unlink() / rmdir() calls that were made (failed or not) */
int mock_fs_unlink_calls(void);
int mock_fs_rmdir_calls(void);
#ifdef __cplusplus
}
#endif
#endif /* __MOCK_FS_H */
