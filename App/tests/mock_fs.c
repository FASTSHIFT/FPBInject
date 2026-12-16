/*
 * MIT License
 * Copyright (c) 2026 VIFEX
 *
 * In-memory file system backend (fl_fs_ops_t) with fault injection
 */
#include "mock_fs.h"
#include <stdio.h>
#include <string.h>
#define MOCK_FS_MAX_NODES 16
#define MOCK_FS_MAX_DIR_HANDLES 8
#define MOCK_FS_PATH_MAX 64
typedef struct {
    bool used;
    char path[MOCK_FS_PATH_MAX];
    uint8_t type;
    uint32_t size;
} mock_fs_node_t;
typedef struct {
    bool used;
    char path[MOCK_FS_PATH_MAX];
    int pos; /* 0 = ".", 1 = "..", then one step per node slot */
} mock_fs_dir_t;
mock_fs_faults_t g_mock_fs_faults;
static mock_fs_node_t s_nodes[MOCK_FS_MAX_NODES];
static mock_fs_dir_t s_dirs[MOCK_FS_MAX_DIR_HANDLES];
static int s_file_handle; /* the address is the (only) file handle */
static int s_unlink_calls;
static int s_rmdir_calls;
/* Copy path without a trailing '/' (the root is left alone) */
static void normalize(const char* path, char* out) {
    snprintf(out, MOCK_FS_PATH_MAX, "%s", path);
    size_t len = strlen(out);
    while (len > 1 && out[len - 1] == '/') {
        out[--len] = '\0';
    }
}
static mock_fs_node_t* find_node(const char* path) {
    char norm[MOCK_FS_PATH_MAX];
    normalize(path, norm);
    for (int i = 0; i < MOCK_FS_MAX_NODES; i++) {
        if (s_nodes[i].used && strcmp(s_nodes[i].path, norm) == 0) {
            return &s_nodes[i];
        }
    }
    return NULL;
}
static bool is_child_of(const char* dir, const char* path, const char** name) {
    size_t n = strlen(dir);
    if (strncmp(path, dir, n) != 0 || path[n] != '/' || path[n + 1] == '\0' || strchr(path + n + 1, '/')) {
        return false;
    }
    *name = path + n + 1;
    return true;
}
static bool has_children(const char* dir) {
    const char* name;
    for (int i = 0; i < MOCK_FS_MAX_NODES; i++) {
        if (s_nodes[i].used && is_child_of(dir, s_nodes[i].path, &name)) {
            return true;
        }
    }
    return false;
}
static void add_node(const char* path, uint8_t type, uint32_t size) {
    for (int i = 0; i < MOCK_FS_MAX_NODES; i++) {
        if (!s_nodes[i].used) {
            s_nodes[i].used = true;
            normalize(path, s_nodes[i].path);
            s_nodes[i].type = type;
            s_nodes[i].size = size;
            return;
        }
    }
}
/* ============================================================================
 * fl_fs_ops_t implementation
 * ============================================================================ */
static void* mock_fs_open(const char* path, int flags, int mode) {
    (void)path;
    (void)flags;
    (void)mode;
    return g_mock_fs_faults.fail_open ? NULL : &s_file_handle;
}
static int mock_fs_close(void* fp) {
    (void)fp;
    return g_mock_fs_faults.fail_close ? -1 : 0;
}
static ssize_t mock_fs_read(void* fp, void* buf, size_t count) {
    (void)fp;
    (void)buf;
    (void)count;
    return g_mock_fs_faults.read_result >= 0 ? (ssize_t)g_mock_fs_faults.read_result : 0;
}
static ssize_t mock_fs_write(void* fp, const void* buf, size_t count) {
    (void)fp;
    (void)buf;
    if (g_mock_fs_faults.write_limit >= 0 && count > (size_t)g_mock_fs_faults.write_limit) {
        return (ssize_t)g_mock_fs_faults.write_limit;
    }
    return (ssize_t)count;
}
static off_t mock_fs_lseek(void* fp, off_t offset, int whence) {
    (void)fp;
    (void)whence;
    return g_mock_fs_faults.fail_lseek ? -1 : offset;
}
static int mock_fs_fsync(void* fp) {
    (void)fp;
    return 0;
}
static int mock_fs_stat(const char* path, fl_file_stat_t* st) {
    mock_fs_node_t* node = find_node(path);
    if (g_mock_fs_faults.fail_stat || !node) {
        return -1;
    }
    st->size = node->size;
    st->mtime = 0;
    st->type = node->type;
    return 0;
}
static void* mock_fs_opendir(const char* path) {
    mock_fs_node_t* node = find_node(path);
    if (g_mock_fs_faults.fail_opendir || !node || node->type != FL_FILE_TYPE_DIR) {
        return NULL;
    }
    for (int i = 0; i < MOCK_FS_MAX_DIR_HANDLES; i++) {
        if (!s_dirs[i].used) {
            s_dirs[i].used = true;
            s_dirs[i].pos = 0;
            normalize(path, s_dirs[i].path);
            return &s_dirs[i];
        }
    }
    return NULL;
}
/* Entries carry no size on purpose: fl_file_list_cb() must ask stat() for it */
static int mock_fs_readdir(void* dirp, fl_dirent_t* entry) {
    mock_fs_dir_t* d = dirp;
    memset(entry, 0, sizeof(*entry));
    if (d->pos == 0 || d->pos == 1) {
        snprintf(entry->name, sizeof(entry->name), "%s", d->pos == 0 ? "." : "..");
        entry->type = FL_FILE_TYPE_DIR;
        d->pos++;
        return 0;
    }
    while (d->pos - 2 < MOCK_FS_MAX_NODES) {
        const mock_fs_node_t* node = &s_nodes[d->pos - 2];
        const char* name;
        d->pos++;
        if (node->used && is_child_of(d->path, node->path, &name)) {
            snprintf(entry->name, sizeof(entry->name), "%s", name);
            entry->type = node->type;
            return 0;
        }
    }
    return -1;
}
static int mock_fs_closedir(void* dirp) {
    ((mock_fs_dir_t*)dirp)->used = false;
    return g_mock_fs_faults.fail_closedir ? -1 : 0;
}
static int mock_fs_unlink(const char* path) {
    mock_fs_node_t* node = find_node(path);
    s_unlink_calls++;
    if (!node || node->type == FL_FILE_TYPE_DIR) {
        return -1;
    }
    if (g_mock_fs_faults.fail_unlink_path && strcmp(g_mock_fs_faults.fail_unlink_path, path) == 0) {
        return -1;
    }
    node->used = false;
    return 0;
}
static int mock_fs_rmdir(const char* path) {
    mock_fs_node_t* node = find_node(path);
    s_rmdir_calls++;
    if (g_mock_fs_faults.fail_rmdir || !node || node->type != FL_FILE_TYPE_DIR || has_children(node->path)) {
        return -1;
    }
    node->used = false;
    return 0;
}
static int mock_fs_mkdir(const char* path, int mode) {
    (void)mode;
    if (g_mock_fs_faults.fail_mkdir || find_node(path)) {
        return -1;
    }
    add_node(path, FL_FILE_TYPE_DIR, 0);
    return 0;
}
static int mock_fs_rename(const char* oldpath, const char* newpath) {
    mock_fs_node_t* node = find_node(oldpath);
    if (g_mock_fs_faults.fail_rename || !node || find_node(newpath)) {
        return -1;
    }
    normalize(newpath, node->path);
    return 0;
}
static const fl_fs_ops_t s_mock_fs_ops = {
    .open = mock_fs_open,
    .close = mock_fs_close,
    .read = mock_fs_read,
    .write = mock_fs_write,
    .lseek = mock_fs_lseek,
    .fsync = mock_fs_fsync,
    .stat = mock_fs_stat,
    .opendir = mock_fs_opendir,
    .readdir = mock_fs_readdir,
    .closedir = mock_fs_closedir,
    .unlink = mock_fs_unlink,
    .rmdir = mock_fs_rmdir,
    .mkdir = mock_fs_mkdir,
    .rename = mock_fs_rename,
};
/* ============================================================================
 * Test control
 * ============================================================================ */
void mock_fs_reset(void) {
    memset(s_nodes, 0, sizeof(s_nodes));
    memset(s_dirs, 0, sizeof(s_dirs));
    memset(&g_mock_fs_faults, 0, sizeof(g_mock_fs_faults));
    g_mock_fs_faults.write_limit = -1;
    g_mock_fs_faults.read_result = -1;
    s_unlink_calls = 0;
    s_rmdir_calls = 0;
}
const fl_fs_ops_t* mock_fs_get_ops(void) {
    return &s_mock_fs_ops;
}
void mock_fs_add_dir(const char* path) {
    add_node(path, FL_FILE_TYPE_DIR, 0);
}
void mock_fs_add_file(const char* path, uint32_t size) {
    add_node(path, FL_FILE_TYPE_REG, size);
}
bool mock_fs_exists(const char* path) {
    return find_node(path) != NULL;
}
int mock_fs_node_count(void) {
    int count = 0;
    for (int i = 0; i < MOCK_FS_MAX_NODES; i++) {
        count += s_nodes[i].used ? 1 : 0;
    }
    return count;
}
int mock_fs_open_dir_count(void) {
    int count = 0;
    for (int i = 0; i < MOCK_FS_MAX_DIR_HANDLES; i++) {
        count += s_dirs[i].used ? 1 : 0;
    }
    return count;
}
int mock_fs_unlink_calls(void) {
    return s_unlink_calls;
}
int mock_fs_rmdir_calls(void) {
    return s_rmdir_calls;
}
