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
 * @file   func_loader_file.c
 * @brief  File transfer module implementation
 */

#include "fl_file.h"
#include "fl_log.h"

#if FL_USE_FILE

#include <stdio.h>
#include <string.h>

int fl_file_open(fl_file_ctx_t* file_ctx, const char* path, const char* mode) {
    if (!file_ctx || !file_ctx->fs || !path || !mode) {
        return -1;
    }

    /* Close any previously open file */
    if (file_ctx->fp) {
        fl_println("Warning: Closing previously open file: %s", file_ctx->path);
        fl_file_close(file_ctx);
    }

    /* Parse mode string to flags */
    int flags = 0;
    bool writable = false;
    if (strchr(mode, 'r') && strchr(mode, 'w')) {
        flags = FL_O_RDWR | FL_O_CREAT | FL_O_TRUNC;
        writable = true;
    } else if (strchr(mode, 'r')) {
        flags = FL_O_RDONLY;
    } else if (strchr(mode, 'w')) {
        flags = FL_O_WRONLY | FL_O_CREAT | FL_O_TRUNC;
        writable = true;
    } else if (strchr(mode, 'a')) {
        flags = FL_O_WRONLY | FL_O_CREAT | FL_O_APPEND;
        writable = true;
    } else {
        fl_println("Invalid mode string: %s", mode);
        return -1;
    }

    void* fp = file_ctx->fs->open(path, flags, 0644);
    if (!fp) {
        return -1;
    }

    file_ctx->fp = fp;
    file_ctx->writable = writable;
    strncpy(file_ctx->path, path, FL_FILE_PATH_MAX - 1);
    file_ctx->path[FL_FILE_PATH_MAX - 1] = '\0';
    file_ctx->offset = 0;

    /* Get file size for read mode */
    if (strchr(mode, 'r')) {
        fl_file_stat_t st;
        if (file_ctx->fs->stat(path, &st) == 0) {
            file_ctx->total_size = st.size;
        }
    } else {
        file_ctx->total_size = 0;
    }

    return 0;
}

ssize_t fl_file_write(fl_file_ctx_t* file_ctx, const void* data, size_t len) {
    if (!file_ctx || !file_ctx->fs || !file_ctx->fp || !data) {
        return -1;
    }

    ssize_t written = file_ctx->fs->write(file_ctx->fp, data, len);
    if (written > 0) {
        file_ctx->offset += written;
        if (file_ctx->offset > file_ctx->total_size) {
            file_ctx->total_size = file_ctx->offset;
        }
    }

    return written;
}

ssize_t fl_file_read(fl_file_ctx_t* file_ctx, void* buf, size_t len) {
    if (!file_ctx || !file_ctx->fs || !file_ctx->fp || !buf) {
        return -1;
    }

    ssize_t nread = file_ctx->fs->read(file_ctx->fp, buf, len);
    if (nread > 0) {
        file_ctx->offset += nread;
    }

    return nread;
}

int fl_file_close(fl_file_ctx_t* file_ctx) {
    if (!file_ctx || !file_ctx->fs || !file_ctx->fp) {
        return -1;
    }

    /* Sync before close, only for writable files. fsync on a read-only fd is
     * meaningless and some backends reject it with EINVAL. */
    if (file_ctx->writable && file_ctx->fs->fsync) {
        file_ctx->fs->fsync(file_ctx->fp);
    }

    int ret = file_ctx->fs->close(file_ctx->fp);
    file_ctx->fp = NULL;
    file_ctx->path[0] = '\0';
    file_ctx->offset = 0;
    file_ctx->total_size = 0;
    file_ctx->writable = false;

    return ret;
}

off_t fl_file_seek(fl_file_ctx_t* file_ctx, off_t offset, int whence) {
    if (!file_ctx || !file_ctx->fs || !file_ctx->fp) {
        return -1;
    }

    if (!file_ctx->fs->lseek) {
        return -1;
    }

    off_t new_pos = file_ctx->fs->lseek(file_ctx->fp, offset, whence);
    if (new_pos >= 0) {
        file_ctx->offset = new_pos;
    }

    return new_pos;
}

int fl_file_stat(fl_file_ctx_t* file_ctx, const char* path, fl_file_stat_t* st) {
    if (!file_ctx || !file_ctx->fs || !path || !st) {
        return -1;
    }

    return file_ctx->fs->stat(path, st);
}

int fl_file_list_cb(fl_file_ctx_t* file_ctx, const char* path, fl_file_list_cb_t callback, void* user_data) {
    if (!file_ctx || !file_ctx->fs || !path || !callback) {
        return -1;
    }

    void* dirp = file_ctx->fs->opendir(path);
    if (!dirp) {
        return -1;
    }

    int count = 0;
    fl_dirent_t entry;

    while (file_ctx->fs->readdir(dirp, &entry) == 0) {
        /* Skip . and .. */
        if (strcmp(entry.name, ".") == 0 || strcmp(entry.name, "..") == 0) {
            continue;
        }

        /* Get file size for regular files */
        if (entry.type == FL_FILE_TYPE_REG) {
            char fullpath[FL_FILE_PATH_MAX];
            snprintf(fullpath, sizeof(fullpath), "%s/%s", path, entry.name);
            fl_file_stat_t st;
            if (file_ctx->fs->stat(fullpath, &st) == 0) {
                entry.size = st.size;
            }
        }

        count++;

        /* Call callback, stop if it returns non-zero */
        if (callback(&entry, user_data) != 0) {
            break;
        }
    }

    file_ctx->fs->closedir(dirp);
    return count;
}

/* Helper struct for fl_file_list wrapper */
typedef struct {
    fl_dirent_t* entries;
    int max_entries;
    int count;
} fl_file_list_ctx_t;

static int fl_file_list_cb_wrapper(const fl_dirent_t* entry, void* user_data) {
    fl_file_list_ctx_t* ctx = (fl_file_list_ctx_t*)user_data;
    if (ctx->count >= ctx->max_entries) {
        return 1; /* Stop iteration */
    }
    ctx->entries[ctx->count++] = *entry;
    return 0; /* Continue */
}

int fl_file_list(fl_file_ctx_t* file_ctx, const char* path, fl_dirent_t* entries, int max_entries) {
    if (!entries || max_entries <= 0) {
        return -1;
    }

    fl_file_list_ctx_t ctx = {.entries = entries, .max_entries = max_entries, .count = 0};

    int result = fl_file_list_cb(file_ctx, path, fl_file_list_cb_wrapper, &ctx);
    if (result < 0) {
        return result;
    }

    return ctx.count;
}

/**
 * @brief Find the first entry of a directory, skipping "." and ".."
 * @return 1 when an entry was found, 0 when the directory is empty, -1 on error
 *
 * The directory is closed again before returning, so only one directory handle is open at a
 * time. A back-end with a single handle (the FatFS default) can then remove nested directories.
 */
static int fl_file_first_entry(fl_file_ctx_t* file_ctx, const char* path, fl_dirent_t* entry) {
    void* dirp = file_ctx->fs->opendir(path);
    if (!dirp) {
        return -1;
    }
    int found = 0;
    while (file_ctx->fs->readdir(dirp, entry) == 0) {
        if (strcmp(entry->name, ".") == 0 || strcmp(entry->name, "..") == 0) {
            continue;
        }
        found = 1;
        break;
    }
    if (file_ctx->fs->closedir(dirp) < 0) {
        return -1;
    }
    return found;
}
/**
 * @brief Internal recursive remove implementation
 * @param file_ctx File context
 * @param path Path buffer (will be modified in place, must be FL_FILE_PATH_MAX size)
 * @param st Stat buffer (reused across calls)
 * @return 0 on success, -1 on error
 *
 * Removes the first entry, then looks again, instead of walking the directory while entries
 * disappear from it: not every file system keeps the position of an open directory valid when
 * an entry is removed.
 */
static int fl_file_remove_recursive(fl_file_ctx_t* file_ctx, char* path, fl_file_stat_t* st) {
    if (file_ctx->fs->stat(path, st) != 0) {
        return -1;
    }
    if (st->type != FL_FILE_TYPE_DIR) {
        return file_ctx->fs->unlink(path);
    }
    size_t len = strlen(path);
    if (len > 0 && path[len - 1] == '/') {
        path[--len] = '\0';
    }
    fl_dirent_t entry;
    char last[sizeof(entry.name)] = "";
    for (;;) {
        int found = fl_file_first_entry(file_ctx, path, &entry);
        if (found < 0) {
            return -1;
        }
        if (found == 0) {
            break;
        }
        /* The entry was removed in the previous round: if it is still there, stop */
        if (strcmp(entry.name, last) == 0) {
            return -1;
        }
        snprintf(last, sizeof(last), "%s", entry.name);
        snprintf(&path[len], FL_FILE_PATH_MAX - len, "/%s", entry.name);
        int ret = fl_file_remove_recursive(file_ctx, path, st);
        path[len] = '\0';
        if (ret < 0) {
            return ret;
        }
    }
    return file_ctx->fs->rmdir(path);
}
int fl_file_remove(fl_file_ctx_t* file_ctx, const char* path) {
    if (!file_ctx || !file_ctx->fs || !path) {
        return -1;
    }

    /* Use a local buffer for path manipulation */
    char pathbuf[FL_FILE_PATH_MAX];
    fl_file_stat_t st;

    strncpy(pathbuf, path, FL_FILE_PATH_MAX - 1);
    pathbuf[FL_FILE_PATH_MAX - 1] = '\0';

    return fl_file_remove_recursive(file_ctx, pathbuf, &st);
}

int fl_file_mkdir(fl_file_ctx_t* file_ctx, const char* path) {
    if (!file_ctx || !file_ctx->fs || !path) {
        return -1;
    }

    return file_ctx->fs->mkdir(path, 0755);
}

int fl_file_rename(fl_file_ctx_t* file_ctx, const char* oldpath, const char* newpath) {
    if (!file_ctx || !file_ctx->fs || !oldpath || !newpath) {
        return -1;
    }

    return file_ctx->fs->rename(oldpath, newpath);
}

#endif /* FL_USE_FILE */
