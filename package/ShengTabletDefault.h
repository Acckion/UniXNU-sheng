// SPDX-License-Identifier: MIT
#pragma once
// Keep the R26 scheduler's build tag. The packer verifies the stock class hash
// before emitting this ADT. Without that class the board must not write defaults.
// The one old tag still accepted can only remove the exact shipped audio file.
enum { SHENG_PREFS_NONE, SHENG_PREFS_APPLY, SHENG_PREFS_UNDO_AUDIO };
static int sheng_tablet_profile(void)
{
    char tag[24] = {0};
    if (!PE_parse_boot_argn("build-tag", tag, sizeof tag)) return SHENG_PREFS_NONE;
    int undo = !memcmp(tag, "rf01n-rm", sizeof "rf01n-rm");
    if (!undo && memcmp(tag, "dual-r26", sizeof "dual-r26")) return SHENG_PREFS_NONE;
    DTEntry product = NULL;
    const void *value = NULL;
    unsigned size = 0;
    if (SecureDTLookupEntry(NULL, "/product", &product) != kSuccess ||
        SecureDTGetProperty(product, "unique-model", &value, &size) != kSuccess ||
        !value || size != sizeof "J820AP" || memcmp(value, "J820AP", size) ||
        SecureDTGetProperty(product, "product-id", &value, &size) != kSuccess ||
        !value || size != 20) return SHENG_PREFS_NONE;
    return undo ? SHENG_PREFS_UNDO_AUDIO : SHENG_PREFS_APPLY;
}

// Called during early Data setup, before preference daemons or apps run.
// All path arguments are constants owned by this board. Never replace a file.
enum { RF_PREF_FAILED, RF_PREF_CREATED, RF_PREF_MATCH, RF_PREF_REMOVED,
       RF_PREF_ABSENT, RF_PREF_CONFLICT };

// XNU rejects O_NOFOLLOW_ANY and O_NOFOLLOW together (EINVAL).
// Preserve the environment at scratch + 0x400. The staged file and its
// destination are siblings. link() cannot replace an existing destination.
static int rf_tablet_default(proc_t p, uint64_t scratch, const char *path,
                             const char *stage, uid_t owner, const char *contents,
                             size_t len, int remove_exact, uint32_t *result_state)
{
    if (result_state) *result_state = RF_PREF_FAILED;
    if (!contents || !len || (owner != 0 && owner != 501)) return EINVAL;
    int32_t result = 0;
    if (strlen(path) >= 256 || strlen(stage) >= 256 || len >= 0x200) return EINVAL;
    int err = copyout(path, scratch, strlen(path) + 1);
    if (!err) err = copyout(stage, scratch + 0x100, strlen(stage) + 1);
    if (err) return err;
    struct open_args op = {
        .path = scratch, .flags = O_NOFOLLOW_ANY | O_RDONLY | O_NONBLOCK,
        .mode = 0600
    };
    /* A second boot only checks the existing default. Do not stage or
     * unlink anything when a prior preference is already present. */
    err = open(p, &op, &result);
    if (remove_exact && err == ENOENT) {
        if (result_state) *result_state = RF_PREF_ABSENT;
        return 0;
    }
    const int install = !remove_exact && err == ENOENT;
    if (install) {
        op.path = scratch + 0x100;
        op.flags = O_NOFOLLOW_ANY | O_WRONLY | O_CREAT | O_EXCL;
        err = open(p, &op, &result);
    }
    if (err) return err;
    int fd = result;
    user_ssize_t n = 0;
    if (install) {
        struct write_args wr = {.fd = fd, .cbuf = scratch+0x200, .nbyte = len};
        struct fchown_args ch = {.fd = fd, .uid = (int)owner, .gid = (int)owner};
        struct fchmod_args mode = {.fd = fd, .mode = 0600};
        struct fsync_args sync = {.fd = fd};
        err = copyout(contents, wr.cbuf, len);
        if (!err) err = write(p, &wr, &n);
        if (!err && n != (user_ssize_t)len) err = EIO;
        if (!err) err = fchown(p, &ch, &result);
        if (!err) err = fchmod(p, &mode, &result);
        if (!err) err = fsync(p, &sync, &result);
    }
    struct fstat64_args sa = {.fd = fd, .ub = scratch+0x800};
    struct stat64 st = {0};
    if (!err) err = sys_fstat64(p, &sa, &result);
    if (!err) err = copyin(sa.ub, &st, sizeof st);
    if (!err && (!S_ISREG(st.st_mode) || st.st_nlink != 1 || st.st_uid != owner ||
            st.st_gid != owner || (st.st_mode & 07777) != 0600 || st.st_size != (off_t)len)) err = EINVAL;
    if (!install && err == EINVAL) err = EEXIST;
    if (!install && !err) {
        // An edited, reserialized or unrelated plist is never ours to remove.
        char current[0x200];
        struct read_args rd = {.fd = fd, .cbuf = scratch+0x200, .nbyte = len};
        err = read(p, &rd, &n);
        if (!err && n != (user_ssize_t)len) err = EIO;
        if (!err) err = copyin(rd.cbuf, current, len);
        if (!err && memcmp(current, contents, len)) err = EEXIST;
    }
    struct close_args cl = {.fd = fd};
    int closed = sys_close(p, &cl, &result);
    if (!err) err = closed;
    if (!install && !err && remove_exact) {
        // At this point launchd has not started. Only the exact single-link
        // file with the expected contents, mode, uid and gid may be removed.
        struct unlink_args rm = {.path = scratch};
        err = unlink(p, &rm, &result);
        if (!err && result_state) *result_state = RF_PREF_REMOVED;
    } else if (!install && !err && result_state) {
        *result_state = RF_PREF_MATCH;
    }
    if (install && !err) {
        struct link_args ln = {.path = op.path, .link = scratch};
        err = link(p, &ln, &result);
        if (!err && result_state) *result_state = RF_PREF_CREATED;
    }
    // Before launchd there are no userspace writers. On a failed creation
    // only remove the staging file we successfully opened with O_EXCL.
    if (install) {
        struct unlink_args rm = {.path = op.path};
        int removed = unlink(p, &rm, &result);
        if (!err) err = removed;
    }
    if (!install && err == EEXIST && result_state) *result_state = RF_PREF_CONFLICT;
    return err;
}
