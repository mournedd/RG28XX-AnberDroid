/* Run before the inherited native/Magisk init, with no mounted card partitions.
 * Restore the exact build-time V43 GPT only on a recognized compact image.
 * No filesystem changes here. Android grows ext4 later, before mounting /data.
 */
#define _GNU_SOURCE
#define _FILE_OFFSET_BITS 64
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>
#include <linux/fs.h>

#define HEAD (34 * 512)
#define TAIL (33 * 512)
#define NATIVE_BYTES UINT64_C(12101615616)
/* The inherited grower accepts 30 GB through 2 TiB, independently of GPT fit. */
#define MIN_CARD_BYTES UINT64_C(30000000000)
#define MAX_CARD_BYTES (UINT64_C(2) << 40)
static unsigned char original[HEAD], compact[HEAD], current[HEAD], tail[TAIL];

static int read_exact(int fd, void *data, size_t size, off_t offset) {
    unsigned char *p = data;
    while (size) {
        ssize_t n = pread(fd, p, size, offset);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return -1;
        p += n; size -= n; offset += n;
    }
    return 0;
}
static int write_exact(int fd, const void *data, size_t size, off_t offset) {
    const unsigned char *p = data;
    while (size) {
        ssize_t n = pwrite(fd, p, size, offset);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return -1;
        p += n; size -= n; offset += n;
    }
    return fsync(fd);
}
static int load(const char *dir, const char *name, void *data, size_t size) {
    char path[4096]; struct stat st;
    if (snprintf(path, sizeof(path), "%s/%s", dir, name) >= (int)sizeof(path)) return -1;
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return -1;
    int result = fstat(fd, &st) || st.st_size != (off_t)size || read_exact(fd, data, size, 0);
    close(fd); return result ? -1 : 0;
}
/* Returns 1 after restoration, 0 without writes, -1 on a recognized unsafe case.
 * Each sector may be old or new, allowing retry after power loss between writes.
 * Unrecognized media is left to the existing native validator, never repaired.
 */
static int restore(int fd, uint64_t capacity, const char *dir) {
    if (load(dir, "native-head", original, HEAD) ||
        load(dir, "compact-head", compact, HEAD) ||
        load(dir, "native-tail", tail, TAIL) ||
        read_exact(fd, current, HEAD, 0)) return -1;
    if (!memcmp(current, original, HEAD)) return 0;
    for (size_t i = 0; i < HEAD; i += 512)
        if (memcmp(current + i, original + i, 512) &&
            memcmp(current + i, compact + i, 512)) return 0;
    if (capacity < MIN_CARD_BYTES || capacity > MAX_CARD_BYTES) return -1;
    /* Backup first; primary entries next; primary header last. Each stage is
     * flushed before the next, and native init never runs with stale partitions. */
    if (write_exact(fd, tail, TAIL, NATIVE_BYTES - TAIL) ||
        write_exact(fd, original + 1024, HEAD - 1024, 1024) ||
        write_exact(fd, original, 512, 0) ||
        write_exact(fd, original + 512, 512, 512)) return -1;
    if (read_exact(fd, current, HEAD, 0) || memcmp(current, original, HEAD)) return -1;
    unsigned char check[TAIL];
    if (read_exact(fd, check, TAIL, NATIVE_BYTES - TAIL) || memcmp(check, tail, TAIL)) return -1;
    return 1;
}

#ifdef STORAGE_TEST
/* Host harness uses regular sparse fixtures only; cannot open block devices. */
int main(int argc, char **argv) {
    struct stat st;
    if (argc != 3) return 2;
    int fd = open(argv[1], O_RDWR | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0 || fstat(fd, &st) || !S_ISREG(st.st_mode)) return 2;
    int result = restore(fd, st.st_size, argv[2]);
    close(fd);
    return result < 0 ? 2 : result;
}
#else
static void stop(void) {
    dprintf(2, "RG28_STORAGE_INIT: stopped; restore original image or inspect card\n");
    for (;;) pause(); /* PID 1 must never exit or continue after a partial write. */
}
int main(int argc, char **argv, char **envp) {
    (void)argc;
    if (getpid() != 1) return 2;
    mknod("/rg28xx-kmsg", S_IFCHR | 0600, makedev(1, 11));
    int log = open("/rg28xx-kmsg", O_WRONLY | O_CLOEXEC);
    if (log >= 0) {
        if (log != 2) { dup2(log, 2); close(log); }
        else fcntl(log, F_SETFD, 0);
    }
    if (mknod("/rg28xx-card", S_IFBLK | 0600, makedev(179, 0)) && errno != EEXIST) stop();
    int fd = -1; uint64_t capacity = 0;
    for (int i = 0; i < 30; ++i) {
        fd = open("/rg28xx-card", O_RDWR | O_CLOEXEC);
        if (fd >= 0 && !ioctl(fd, BLKGETSIZE64, &capacity)) break;
        if (fd >= 0) close(fd);
        fd = -1; sleep(1);
    }
    if (fd < 0) stop();
    int result = restore(fd, capacity, "/rg28xx-storage");
    if (result < 0) stop();
    if (result == 1 && ioctl(fd, BLKRRPART) < 0) {
        dprintf(2, "RG28_STORAGE_INIT: GPT restored; rebooting to refresh partitions\n");
        sync(); reboot(RB_AUTOBOOT); stop();
    }
    close(fd);
    unlink("/rg28xx-card"); unlink("/rg28xx-kmsg");
    dprintf(2, "RG28_STORAGE_INIT: native handoff ready restored=%d\n", result);
    /* Magisk/native init may reopen /init by name. Put its original inode
     * back there before exec, not merely argv[0]. This only changes RAM. */
    if (rename("/init.rg28xx-next", "/init")) stop();
    argv[0] = "/init";
    execve("/init", argv, envp);
    stop();
    return 1;
}
#endif
