/*
 * adaptive-boot-env / Mini-OS -- one freestanding static binary.
 *
 * Why freestanding C (no libc, raw syscalls, static):
 *   - The RG28XX boot ramdisk contains exactly one ELF (/init, the
 *     Andr36oid native handoff) plus dev/console -- there is NO shell
 *     and NO toybox in the ramdisk, so the shell Mini-OS in
 *     adaptive-boot/minios/ cannot execute there. This binary is
 *     installed as the ramdisk /init by the builder (the native init
 *     is renamed to /init.android and exec'd when this stage is done).
 *   - The same binary is copied to /vendor/bin/adaptive-boot-env,
 *     where the Android-side scripts (adaptive-boot-lockin.sh) call
 *     it. A static binary has no libc/SELinux domain surprises in
 *     either environment.
 *
 * Modes (argv[0] basename "init" with no arguments, or subcommand
 * "minios", selects Mini-OS mode; anything else is helper mode):
 *   adaptive-boot-env env-dump   --device DEV [--offset N]
 *   adaptive-boot-env env-get    --device DEV [--offset N] KEY
 *   adaptive-boot-env env-set    --device DEV [--offset N] KEY=VALUE...
 *   adaptive-boot-env lockin     --device DEV [--offset N]
 *   adaptive-boot-env apply-decision --device ENVDEV --sunxi-dev DEV
 *                       [--sunxi-offset N] --boot-dev DEV --bundle DIR
 *                       --verdict V [--variant ID]
 *                       [--edit-field F] [--edit-value N]
 *   adaptive-boot-env minios
 *   adaptive-boot-env selftest
 *
 * The env format, state machine and variant table mirror
 * scripts/adaptive_boot.py (the host reference implementation):
 *   - env data area is 128 KiB at the start of the env partition:
 *     [CRC32 LE][0x00][key=value\0]...[\0][zero padding]; the CRC32
 *     covers bytes 4..131071 of the data area. Writes touch ONLY
 *     those 128 KiB; the rest of the 16 MiB partition is preserved.
 *   - variant pairs (sunxi-package.bin + boot-dtb.bin) come from the
 *     bundle; a pair is applied both-or-neither, guarded by the
 *     adaptive_boot.applying env marker: if power dies mid-apply, the
 *     next Mini-OS run re-applies the marked variant (idempotent)
 *     before making any new decision.
 *   - declared single-field edits (lcd_hv_clk_phase) are NOT done by
 *     editing FDT bytes on-device; the bundle carries a prebuilt
 *     variant pair for the edited field set (see the variant table),
 *     which is equivalent for every declared field and far safer.
 *
 * Fail-safe rule: any doubt (bad CRC, missing bundle file, unknown
 * verdict, short device) -> log, write nothing (except the decision
 * log), and hand over to Android unadapted.
 */

typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef unsigned long long u64;
typedef long long i64;
typedef unsigned long usize;
typedef long isize;

/* ---------------- syscalls ---------------- */
#if defined(__aarch64__)
static inline isize sc0(u64 n) {
    register u64 x8 __asm__("x8") = n;
    register u64 x0 __asm__("x0");
    __asm__ volatile("svc 0" : "=r"(x0) : "r"(x8) : "memory");
    return (isize)x0;
}
static inline isize sc1(u64 n, u64 a) {
    register u64 x8 __asm__("x8") = n;
    register u64 x0 __asm__("x0") = a;
    __asm__ volatile("svc 0" : "=r"(x0) : "r"(x8), "r"(x0) : "memory");
    return (isize)x0;
}
static inline isize sc2(u64 n, u64 a, u64 b) {
    register u64 x8 __asm__("x8") = n;
    register u64 x0 __asm__("x0") = a;
    register u64 x1 __asm__("x1") = b;
    __asm__ volatile("svc 0" : "=r"(x0) : "r"(x8), "r"(x0), "r"(x1) : "memory");
    return (isize)x0;
}
static inline isize sc3(u64 n, u64 a, u64 b, u64 c) {
    register u64 x8 __asm__("x8") = n;
    register u64 x0 __asm__("x0") = a;
    register u64 x1 __asm__("x1") = b;
    register u64 x2 __asm__("x2") = c;
    __asm__ volatile("svc 0" : "=r"(x0) : "r"(x8), "r"(x0), "r"(x1), "r"(x2) : "memory");
    return (isize)x0;
}
static inline isize sc4(u64 n, u64 a, u64 b, u64 c, u64 d) {
    register u64 x8 __asm__("x8") = n;
    register u64 x0 __asm__("x0") = a;
    register u64 x1 __asm__("x1") = b;
    register u64 x2 __asm__("x2") = c;
    register u64 x3 __asm__("x3") = d;
    __asm__ volatile("svc 0" : "=r"(x0) : "r"(x8), "r"(x0), "r"(x1), "r"(x2), "r"(x3) : "memory");
    return (isize)x0;
}
static inline isize sc5(u64 n, u64 a, u64 b, u64 c, u64 d, u64 e) {
    register u64 x8 __asm__("x8") = n;
    register u64 x0 __asm__("x0") = a;
    register u64 x1 __asm__("x1") = b;
    register u64 x2 __asm__("x2") = c;
    register u64 x3 __asm__("x3") = d;
    register u64 x4 __asm__("x4") = e;
    __asm__ volatile("svc 0" : "=r"(x0) : "r"(x8), "r"(x0), "r"(x1), "r"(x2), "r"(x3), "r"(x4) : "memory");
    return (isize)x0;
}
#define SYS_read 63
#define SYS_write 64
#define SYS_close 57
#define SYS_lseek 62
#define SYS_fsync 82
#define SYS_exit_group 94
#define SYS_nanosleep 101
#define SYS_mount 40
#define SYS_umount2 39
#define SYS_execve 221
#define SYS_getdents64 61
#define SYS_newfstatat 79
#define SYS_openat 56
#define SYS_mkdirat 34
#define AT_FDCWD ((u64)-100)
static int sys_open(const char *path, int flags, int mode) {
    return (int)sc4(SYS_openat, AT_FDCWD, (u64)path, (u64)flags, (u64)mode);
}
static int sys_mkdir(const char *path, int mode) {
    return (int)sc3(SYS_mkdirat, AT_FDCWD, (u64)path, (u64)mode);
}
static isize sys_fstatat(const char *path, void *buf) {
    return sc4(SYS_newfstatat, AT_FDCWD, (u64)path, (u64)buf, 0);
}
#elif defined(__x86_64__)
static inline isize sc1(u64 n, u64 a) {
    isize r;
    __asm__ volatile("syscall" : "=a"(r) : "a"(n), "D"(a) : "rcx", "r11", "memory");
    return r;
}
static inline isize sc2(u64 n, u64 a, u64 b) {
    isize r;
    __asm__ volatile("syscall" : "=a"(r) : "a"(n), "D"(a), "S"(b) : "rcx", "r11", "memory");
    return r;
}
static inline isize sc3(u64 n, u64 a, u64 b, u64 c) {
    isize r;
    __asm__ volatile("syscall" : "=a"(r) : "a"(n), "D"(a), "S"(b), "d"(c) : "rcx", "r11", "memory");
    return r;
}
static inline isize sc5(u64 n, u64 a, u64 b, u64 c, u64 d, u64 e) {
    isize r;
    register u64 r10 __asm__("r10") = d;
    register u64 r8 __asm__("r8") = e;
    __asm__ volatile("syscall" : "=a"(r) : "a"(n), "D"(a), "S"(b), "d"(c), "r"(r10), "r"(r8) : "rcx", "r11", "memory");
    return r;
}
#define SYS_read 0
#define SYS_write 1
#define SYS_close 3
#define SYS_lseek 8
#define SYS_fsync 74
#define SYS_exit_group 231
#define SYS_nanosleep 35
#define SYS_mount 165
#define SYS_umount2 166
#define SYS_execve 59
#define SYS_getdents64 217
#define SYS_newfstatat 262
#define SYS_open 2
#define SYS_mkdir 83
static int sys_open(const char *path, int flags, int mode) {
    return (int)sc3(SYS_open, (u64)path, (u64)flags, (u64)mode);
}
static int sys_mkdir(const char *path, int mode) {
    return (int)sc2(SYS_mkdir, (u64)path, (u64)mode);
}
static isize sys_fstatat(const char *path, void *buf) {
    return sc5(SYS_newfstatat, (u64)-100, (u64)path, (u64)buf, 0, 0);
}
#else
#error "unsupported architecture"
#endif

#define O_RDONLY 0
#define O_WRONLY 1
#define O_RDWR 2
#define O_CREAT 64
#define O_TRUNC 512
#define O_APPEND 1024
#define SEEK_SET 0
#define SEEK_END 2

static isize sys_read(int fd, void *buf, usize n) { return sc3(SYS_read, (u64)fd, (u64)buf, n); }
static isize sys_write(int fd, const void *buf, usize n) { return sc3(SYS_write, (u64)fd, (u64)buf, n); }
static int sys_close(int fd) { return (int)sc1(SYS_close, (u64)fd); }
static i64 sys_lseek(int fd, i64 off, int whence) { return (i64)sc3(SYS_lseek, (u64)fd, (u64)off, (u64)whence); }
static void sys_sync_fd(int fd) { sc1(SYS_fsync, (u64)fd); }
static void sys_exit(int code) {
    sc1(SYS_exit_group, (u64)code);
    for (;;) { }
}
static void sys_sleep_1s(void) {
    u64 ts[2] = {1, 0};
    sc2(SYS_nanosleep, (u64)ts, 0);
}

/* ---------------- tiny libc ---------------- */
static usize slen(const char *s) { usize n = 0; while (s[n]) n++; return n; }
static int scmp(const char *a, const char *b) {
    while (*a && *a == *b) { a++; b++; }
    return (u8)*a - (u8)*b;
}
static int sncmp(const char *a, const char *b, usize n) {
    for (usize i = 0; i < n; i++) {
        if (a[i] != b[i] || !a[i]) return (u8)a[i] - (u8)b[i];
    }
    return 0;
}
static void *smemcpy(void *d, const void *s, usize n) {
    u8 *dd = d; const u8 *ss = s;
    for (usize i = 0; i < n; i++) dd[i] = ss[i];
    return d;
}
static void *smemset(void *d, int v, usize n) {
    u8 *dd = d;
    for (usize i = 0; i < n; i++) dd[i] = (u8)v;
    return d;
}
static int smemcmp(const void *a, const void *b, usize n) {
    const u8 *x = a, *y = b;
    for (usize i = 0; i < n; i++) if (x[i] != y[i]) return x[i] - y[i];
    return 0;
}
static char *sstr(const char *hay, const char *needle) {
    usize nl = slen(needle);
    if (!nl) return (char *)hay;
    for (usize i = 0; hay[i]; i++)
        if (!sncmp(hay + i, needle, nl)) return (char *)(hay + i);
    return 0;
}
static void sput_fd(int fd, const char *s) { sys_write(fd, s, slen(s)); }
static void sput(const char *s) { sput_fd(1, s); }
static void sput_err(const char *s) { sput_fd(2, s); }
static void sput_num_fd(int fd, i64 v) {
    char buf[24]; int i = 0, neg = 0;
    if (v < 0) { neg = 1; v = -v; }
    if (!v) buf[i++] = '0';
    while (v) { buf[i++] = (char)('0' + (v % 10)); v /= 10; }
    if (neg) sys_write(fd, "-", 1);
    while (i) { char c = buf[--i]; sys_write(fd, &c, 1); }
}
static i64 satol(const char *s) {
    i64 v = 0; int neg = 0;
    if (*s == '-') { neg = 1; s++; }
    while (*s >= '0' && *s <= '9') { v = v * 10 + (*s - '0'); s++; }
    return neg ? -v : v;
}
static void sput_kmsg(const char *s) {
    int fd = sys_open("/dev/kmsg", O_WRONLY, 0);
    if (fd >= 0) { sput_fd(fd, "adaptive-boot: "); sput_fd(fd, s); sput_fd(fd, "\n"); sys_close(fd); }
}
static void logline(const char *s) {
    sput_err("adaptive-boot: "); sput_err(s); sput_err("\n");
    sput_kmsg(s);
}

/* string builder into a caller buffer */
struct sb { char *buf; usize cap; usize len; };
static void sb_put(struct sb *b, const char *s) {
    usize n = slen(s);
    if (b->len + n >= b->cap) n = (b->cap > b->len) ? (b->cap - b->len - 1) : 0;
    smemcpy(b->buf + b->len, s, n); b->len += n; b->buf[b->len] = 0;
}
static void sb_putn(struct sb *b, i64 v) {
    char tmp[24]; struct sb t = {tmp, sizeof tmp, 0};
    char rev[24]; int i = 0, neg = 0; u64 u;
    if (v < 0) { neg = 1; u = (u64)(-v); } else u = (u64)v;
    if (!u) rev[i++] = '0';
    while (u) { rev[i++] = (char)('0' + (u % 10)); u /= 10; }
    if (neg) sb_put(&t, "-");
    while (i) { char c[2] = {rev[--i], 0}; sb_put(&t, c); }
    sb_put(b, tmp);
}
static void sb_ch(struct sb *b, char c) { char s[2] = {c, 0}; sb_put(b, s); }

/* ---------------- CRC32 (zlib polynomial) ---------------- */
static u32 crc_table[256];
static int crc_table_done = 0;
static void crc_init(void) {
    if (crc_table_done) return;
    for (u32 i = 0; i < 256; i++) {
        u32 c = i;
        for (int k = 0; k < 8; k++) c = (c & 1) ? (0xEDB88320u ^ (c >> 1)) : (c >> 1);
        crc_table[i] = c;
    }
    crc_table_done = 1;
}
static u32 crc32_calc(const u8 *buf, usize len) {
    crc_init();
    u32 c = 0xFFFFFFFFu;
    for (usize i = 0; i < len; i++) c = crc_table[(c ^ buf[i]) & 0xFF] ^ (c >> 8);
    return c ^ 0xFFFFFFFFu;
}

/* ---------------- SHA1 (for the Android boot image ID) ---------------- */
struct sha1 { u32 h[5]; u64 len; u8 buf[64]; usize buflen; };
static u32 rol32(u32 v, int n) { return (v << n) | (v >> (32 - n)); }
static void sha1_block(struct sha1 *s, const u8 *p) {
    u32 w[80];
    for (int i = 0; i < 16; i++)
        w[i] = ((u32)p[i * 4] << 24) | ((u32)p[i * 4 + 1] << 16) | ((u32)p[i * 4 + 2] << 8) | p[i * 4 + 3];
    for (int i = 16; i < 80; i++) w[i] = rol32(w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1);
    u32 a = s->h[0], b = s->h[1], c = s->h[2], d = s->h[3], e = s->h[4];
    for (int i = 0; i < 80; i++) {
        u32 f, k;
        if (i < 20) { f = (b & c) | ((~b) & d); k = 0x5A827999; }
        else if (i < 40) { f = b ^ c ^ d; k = 0x6ED9EBA1; }
        else if (i < 60) { f = (b & c) | (b & d) | (c & d); k = 0x8F1BBCDC; }
        else { f = b ^ c ^ d; k = 0xCA62C1D6; }
        u32 tmp = rol32(a, 5) + f + e + k + w[i];
        e = d; d = c; c = rol32(b, 30); b = a; a = tmp;
    }
    s->h[0] += a; s->h[1] += b; s->h[2] += c; s->h[3] += d; s->h[4] += e;
}
static void sha1_init(struct sha1 *s) {
    s->h[0] = 0x67452301; s->h[1] = 0xEFCDAB89; s->h[2] = 0x98BADCFE;
    s->h[3] = 0x10325476; s->h[4] = 0xC3D2E1F0; s->len = 0; s->buflen = 0;
}
static void sha1_update(struct sha1 *s, const u8 *p, usize n) {
    s->len += n;
    while (n) {
        usize take = 64 - s->buflen; if (take > n) take = n;
        smemcpy(s->buf + s->buflen, p, take);
        s->buflen += take; p += take; n -= take;
        if (s->buflen == 64) { sha1_block(s, s->buf); s->buflen = 0; }
    }
}
static void sha1_final(struct sha1 *s, u8 out[20]) {
    u64 bits = s->len * 8;
    u8 pad = 0x80; sha1_update(s, &pad, 1);
    u8 zero = 0; while (s->buflen != 56) sha1_update(s, &zero, 1);
    u8 lenbuf[8];
    for (int i = 0; i < 8; i++) lenbuf[i] = (u8)(bits >> (56 - 8 * i));
    /* buflen is 56; feed the length through the block path manually */
    smemcpy(s->buf + 56, lenbuf, 8);
    sha1_block(s, s->buf);
    for (int i = 0; i < 5; i++) {
        out[i * 4] = (u8)(s->h[i] >> 24); out[i * 4 + 1] = (u8)(s->h[i] >> 16);
        out[i * 4 + 2] = (u8)(s->h[i] >> 8); out[i * 4 + 3] = (u8)s->h[i];
    }
}

/* ---------------- file helpers ---------------- */
static int read_full_at(int fd, u64 off, u8 *buf, usize n) {
    if (sys_lseek(fd, (i64)off, SEEK_SET) < 0) return -1;
    usize got = 0;
    while (got < n) {
        isize r = sys_read(fd, buf + got, n - got);
        if (r <= 0) return -1;
        got += (usize)r;
    }
    return 0;
}
static int write_full_at(int fd, u64 off, const u8 *buf, usize n) {
    if (sys_lseek(fd, (i64)off, SEEK_SET) < 0) return -1;
    usize put = 0;
    while (put < n) {
        isize r = sys_write(fd, buf + put, n - put);
        if (r <= 0) return -1;
        put += (usize)r;
    }
    return 0;
}
static i64 file_size_fd(int fd) { return sys_lseek(fd, 0, SEEK_END); }

/* ---------------- env store ---------------- */
#define ENV_DATA_SIZE 0x20000 /* 128 KiB, measured on real images */
#define MAX_ENV_ENTRIES 256
static u8 env_area[ENV_DATA_SIZE];
static char env_keys[MAX_ENV_ENTRIES][64];
static char env_vals[MAX_ENV_ENTRIES][512];
static int env_count = 0;

static u32 rd_le32(const u8 *p) { return p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24); }
static void wr_le32(u8 *p, u32 v) { p[0] = (u8)v; p[1] = (u8)(v >> 8); p[2] = (u8)(v >> 16); p[3] = (u8)(v >> 24); }
static u32 rd_be32(const u8 *p) { return ((u32)p[0] << 24) | ((u32)p[1] << 16) | ((u32)p[2] << 8) | p[3]; }

static int env_parse(void) {
    u32 stored = rd_le32(env_area);
    u32 calc = crc32_calc(env_area + 4, ENV_DATA_SIZE - 4);
    if (stored != calc) return -1;
    env_count = 0;
    usize off = 4;
    if (env_area[off] == 0) off++; /* Allwinner leading NUL */
    while (off < ENV_DATA_SIZE) {
        usize end = off;
        while (end < ENV_DATA_SIZE && env_area[end]) end++;
        if (end == off) break; /* terminator */
        if (end >= ENV_DATA_SIZE) return -1;
        /* find '=' */
        usize eq = off;
        while (eq < end && env_area[eq] != '=') eq++;
        if (eq == end) return -1;
        if (env_count >= MAX_ENV_ENTRIES) return -1;
        usize kl = eq - off, vl = end - eq - 1;
        if (kl >= 64 || vl >= 512) return -1;
        smemcpy(env_keys[env_count], env_area + off, kl); env_keys[env_count][kl] = 0;
        smemcpy(env_vals[env_count], env_area + eq + 1, vl); env_vals[env_count][vl] = 0;
        env_count++;
        off = end + 1;
    }
    return 0;
}

static int env_serialize(void) {
    static u8 body[ENV_DATA_SIZE];
    usize pos = 0;
    body[pos++] = 0; /* leading NUL */
    for (int i = 0; i < env_count; i++) {
        usize kl = slen(env_keys[i]), vl = slen(env_vals[i]);
        if (pos + kl + 1 + vl + 2 > ENV_DATA_SIZE - 4) return -1;
        smemcpy(body + pos, env_keys[i], kl); pos += kl;
        body[pos++] = '=';
        smemcpy(body + pos, env_vals[i], vl); pos += vl;
        body[pos++] = 0;
    }
    body[pos++] = 0; /* terminator */
    while (pos < ENV_DATA_SIZE - 4) body[pos++] = 0;
    wr_le32(env_area, crc32_calc(body, ENV_DATA_SIZE - 4));
    smemcpy(env_area + 4, body, ENV_DATA_SIZE - 4);
    return 0;
}

static const char *env_get(const char *key) {
    for (int i = 0; i < env_count; i++)
        if (!scmp(env_keys[i], key)) return env_vals[i];
    return 0;
}
static void env_set(const char *key, const char *value) {
    for (int i = 0; i < env_count; i++) {
        if (!scmp(env_keys[i], key)) {
            usize vl = slen(value); if (vl >= 512) vl = 511;
            smemcpy(env_vals[i], value, vl); env_vals[i][vl] = 0;
            return;
        }
    }
    if (env_count >= MAX_ENV_ENTRIES) return;
    usize kl = slen(key); if (kl >= 64) return;
    usize vl = slen(value); if (vl >= 512) vl = 511;
    smemcpy(env_keys[env_count], key, kl); env_keys[env_count][kl] = 0;
    smemcpy(env_vals[env_count], value, vl); env_vals[env_count][vl] = 0;
    env_count++;
}
static void env_del(const char *key) {
    for (int i = 0; i < env_count; i++) {
        if (!scmp(env_keys[i], key)) {
            for (int j = i; j + 1 < env_count; j++) {
                smemcpy(env_keys[j], env_keys[j + 1], 64);
                smemcpy(env_vals[j], env_vals[j + 1], 512);
            }
            env_count--;
            return;
        }
    }
}

static int env_load(const char *dev, u64 offset) {
    int fd = sys_open(dev, O_RDONLY, 0);
    if (fd < 0) return -1;
    int rc = read_full_at(fd, offset, env_area, ENV_DATA_SIZE);
    sys_close(fd);
    if (rc) return -1;
    return env_parse();
}
static int env_store(const char *dev, u64 offset) {
    if (env_serialize()) return -1;
    int fd = sys_open(dev, O_RDWR, 0);
    if (fd < 0) return -1;
    int rc = write_full_at(fd, offset, env_area, ENV_DATA_SIZE);
    if (!rc) sys_sync_fd(fd);
    sys_close(fd);
    return rc;
}

/* ---------------- variant table (mirrors profiles/rg28xx.json) ----
 * A host test asserts these ids match the profile JSON exactly.
 * SAFE variant is the fallback and is never a trial candidate. */
static const char *SAFE_VARIANT = "rg28xx-stock-timing";
static const char *TRIAL_VARIANTS[] = {
    "rg28xx-knulli-timing",
    "rg28xx-stock-timing-clkphase-alt",
};
#define N_TRIAL_VARIANTS 2
/* Declared single-field edit mapping: field=value -> variant whose
 * field set is exactly the safe set with that one field flipped. */
static const char *EDIT_FIELD = "lcd_hv_clk_phase";
static const char *EDIT_VARIANT_FOR_1 = "rg28xx-stock-timing-clkphase-alt";

/* ---------------- state helpers (keys under adaptive_boot.) -------- */
static const char *st_status(void) { const char *v = env_get("adaptive_boot.status"); return v ? v : ""; }
static const char *st_current(void) { const char *v = env_get("adaptive_boot.current"); return v ? v : ""; }
static int st_attempts(void) { const char *v = env_get("adaptive_boot.attempts"); return v ? (int)satol(v) : 0; }
static int st_bootlimit(void) { const char *v = env_get("adaptive_boot.bootlimit"); return v ? (int)satol(v) : 3; }

static void state_write(const char *status, const char *candidates_csv,
                        const char *current, int attempts,
                        const char *locked) {
    char num[16]; struct sb b = {num, sizeof num, 0}; sb_putn(&b, attempts);
    env_set("adaptive_boot.status", status);
    env_set("adaptive_boot.candidates", candidates_csv);
    env_set("adaptive_boot.current", current);
    env_set("adaptive_boot.attempts", num);
    char bl[16]; struct sb bb = {bl, sizeof bl, 0}; sb_putn(&bb, st_bootlimit() ? st_bootlimit() : 3);
    env_set("adaptive_boot.bootlimit", bl);
    env_set("adaptive_boot.safe_profile", SAFE_VARIANT);
    env_set("adaptive_boot.locked_profile", locked);
}

static void history_append(const char *profile, const char *result, int attempts) {
    const char *old = env_get("adaptive_boot.history");
    char rec[256]; struct sb b = {rec, sizeof rec, 0};
    sb_put(&b, "{\"profile\":\""); sb_put(&b, profile);
    sb_put(&b, "\",\"result\":\""); sb_put(&b, result);
    sb_put(&b, "\",\"attempts\":"); sb_putn(&b, attempts); sb_put(&b, "}");
    static char hist[4096];
    struct sb h = {hist, sizeof hist, 0};
    if (!old || !old[0] || !scmp(old, "[]")) {
        sb_put(&h, "["); sb_put(&h, rec); sb_put(&h, "]");
    } else {
        usize l = slen(old);
        if (l > 2) { smemcpy(hist, old, l - 1); h.len = l - 1; hist[h.len] = 0; }
        sb_put(&h, ","); sb_put(&h, rec); sb_put(&h, "]");
    }
    env_set("adaptive_boot.history", hist);
}

static int edits_contains(const char *field, const char *value) {
    const char *e = env_get("adaptive_boot.edits_tried");
    if (!e) return 0;
    char needle[96]; struct sb b = {needle, sizeof needle, 0};
    sb_put(&b, field); sb_put(&b, "="); sb_put(&b, value);
    return sstr(e, needle) != 0;
}
static void edits_add(const char *field, const char *value) {
    const char *e = env_get("adaptive_boot.edits_tried");
    static char out[512]; struct sb b = {out, sizeof out, 0};
    if (e && e[0]) { sb_put(&b, e); sb_put(&b, ","); }
    sb_put(&b, field); sb_put(&b, "="); sb_put(&b, value);
    env_set("adaptive_boot.edits_tried", out);
}

/* ---------------- applying a variant pair -------------------------- */
#define SUNXI_PACKAGE_SIZE 1310720
#define BOOT_PAGE_MAX 16384
static u8 io_buf[65536];

static int stream_copy(int src_fd, u64 src_off, int dst_fd, u64 dst_off, u64 total) {
    u64 done = 0;
    while (done < total) {
        usize chunk = (total - done > sizeof io_buf) ? sizeof io_buf : (usize)(total - done);
        if (read_full_at(src_fd, src_off + done, io_buf, chunk)) return -1;
        if (write_full_at(dst_fd, dst_off + done, io_buf, chunk)) return -1;
        done += chunk;
    }
    return 0;
}

static int apply_sunxi(const char *sunxi_dev, u64 sunxi_off, const char *pkg_path) {
    int src = sys_open(pkg_path, O_RDONLY, 0);
    if (src < 0) { logline("apply: cannot open bundle sunxi-package"); return -1; }
    i64 sz = file_size_fd(src);
    if (sz != SUNXI_PACKAGE_SIZE) { sys_close(src); logline("apply: bundle sunxi-package has wrong size"); return -1; }
    u8 magic[16];
    if (read_full_at(src, 0, magic, 13) || smemcmp(magic, "sunxi-package", 13)) {
        sys_close(src); logline("apply: bundle file is not a sunxi-package"); return -1;
    }
    int dst = sys_open(sunxi_dev, O_RDWR, 0);
    if (dst < 0) { sys_close(src); logline("apply: cannot open sunxi device"); return -1; }
    int rc = stream_copy(src, 0, dst, sunxi_off, SUNXI_PACKAGE_SIZE);
    if (!rc) sys_sync_fd(dst);
    sys_close(dst); sys_close(src);
    return rc;
}

static u32 align_up(u32 v, u32 a) { return (v + a - 1) & ~(a - 1); }

static int apply_boot_dtb(const char *boot_dev, const char *dtb_path) {
    int src = sys_open(dtb_path, O_RDONLY, 0);
    if (src < 0) { logline("apply: cannot open bundle boot-dtb"); return -1; }
    i64 dtb_sz = file_size_fd(src);
    if (dtb_sz < 40 || dtb_sz > 1048576) { sys_close(src); logline("apply: bundle boot-dtb size implausible"); return -1; }
    u8 hdr4[4];
    if (read_full_at(src, 0, hdr4, 4) || hdr4[0] != 0xD0 || hdr4[1] != 0x0D || hdr4[2] != 0xFE || hdr4[3] != 0xED) {
        sys_close(src); logline("apply: bundle boot-dtb is not an FDT"); return -1;
    }
    int dst = sys_open(boot_dev, O_RDWR, 0);
    if (dst < 0) { sys_close(src); logline("apply: cannot open boot device"); return -1; }
    static u8 header[BOOT_PAGE_MAX];
    if (read_full_at(dst, 0, header, 2048)) { sys_close(dst); sys_close(src); return -1; }
    if (smemcmp(header, "ANDROID!", 8)) { sys_close(dst); sys_close(src); logline("apply: boot device is not an Android boot image"); return -1; }
    u32 kernel_sz = rd_le32(header + 8), ramdisk_sz = rd_le32(header + 16),
        second_sz = rd_le32(header + 24), page = rd_le32(header + 36),
        version = rd_le32(header + 40);
    if (version != 2 || (page != 2048 && page != 4096 && page != 8192 && page != 16384)) {
        sys_close(dst); sys_close(src); logline("apply: unsupported boot header"); return -1;
    }
    if (read_full_at(dst, 0, header, page)) { sys_close(dst); sys_close(src); return -1; }
    u32 recovery_sz = rd_le32(header + 1632), old_dtb_sz = rd_le32(header + 1648);
    u32 dtb_off = page + align_up(kernel_sz, page) + align_up(ramdisk_sz, page)
                + align_up(second_sz, page) + align_up(recovery_sz, page);
    /* 1. write the new DTB data first */
    if (stream_copy(src, 0, dst, dtb_off, (u64)dtb_sz)) { sys_close(dst); sys_close(src); return -1; }
    /* zero any remainder of the old DTB's page span */
    if ((u32)dtb_sz < align_up(old_dtb_sz, page)) {
        smemset(io_buf, 0, sizeof io_buf);
        u64 zfrom = dtb_off + (u32)dtb_sz, zto = dtb_off + align_up(old_dtb_sz, page);
        while (zfrom < zto) {
            usize chunk = (zto - zfrom > sizeof io_buf) ? sizeof io_buf : (usize)(zto - zfrom);
            if (write_full_at(dst, zfrom, io_buf, chunk)) { sys_close(dst); sys_close(src); return -1; }
            zfrom += chunk;
        }
    }
    sys_sync_fd(dst);
    /* 2. recompute the image ID (SHA1 over sections + sizes, header v2) */
    struct sha1 sha; sha1_init(&sha);
    u32 sizes[5] = {kernel_sz, ramdisk_sz, second_sz, recovery_sz, (u32)dtb_sz};
    u64 offs[5]; offs[0] = page;
    for (int i = 1; i < 5; i++) offs[i] = offs[i - 1] + align_up(sizes[i - 1], page);
    for (int i = 0; i < 5; i++) {
        u64 done = 0;
        while (done < sizes[i]) {
            usize chunk = (sizes[i] - done > sizeof io_buf) ? sizeof io_buf : (usize)(sizes[i] - done);
            if (i == 4) { if (read_full_at(src, done, io_buf, chunk)) { sys_close(dst); sys_close(src); return -1; } }
            else if (read_full_at(dst, offs[i] + done, io_buf, chunk)) { sys_close(dst); sys_close(src); return -1; }
            sha1_update(&sha, io_buf, chunk);
            done += chunk;
        }
        u8 szb[4]; wr_le32(szb, sizes[i]); sha1_update(&sha, szb, 4);
    }
    u8 digest[20]; sha1_final(&sha, digest);
    /* 3. patch and write back the header page */
    wr_le32(header + 1648, (u32)dtb_sz);
    smemcpy(header + 576, digest, 20);
    smemset(header + 576 + 20, 0, 12);
    if (write_full_at(dst, 0, header, page)) { sys_close(dst); sys_close(src); return -1; }
    sys_sync_fd(dst);
    sys_close(dst); sys_close(src);
    return 0;
}

/* Apply a variant pair both-or-neither, guarded by the env marker.
 * env is already loaded; this stores env itself around the pair write. */
static int apply_variant(const char *env_dev, u64 env_off, const char *sunxi_dev,
                         u64 sunxi_off, const char *boot_dev, const char *bundle,
                         const char *variant) {
    char pkg[512], dtb[512];
    struct sb b1 = {pkg, sizeof pkg, 0};
    sb_put(&b1, bundle); sb_put(&b1, "/variants/"); sb_put(&b1, variant); sb_put(&b1, "/sunxi-package.bin");
    struct sb b2 = {dtb, sizeof dtb, 0};
    sb_put(&b2, bundle); sb_put(&b2, "/variants/"); sb_put(&b2, variant); sb_put(&b2, "/boot-dtb.bin");
    /* both files must exist before anything is written */
    int t = sys_open(pkg, O_RDONLY, 0); if (t < 0) { logline("apply: bundle package missing"); return -1; } sys_close(t);
    t = sys_open(dtb, O_RDONLY, 0); if (t < 0) { logline("apply: bundle dtb missing"); return -1; } sys_close(t);
    env_set("adaptive_boot.applying", variant);
    if (env_store(env_dev, env_off)) { logline("apply: cannot write applying marker"); return -1; }
    if (apply_sunxi(sunxi_dev, sunxi_off, pkg)) { logline("apply: sunxi write failed; marker left for retry"); return -1; }
    if (apply_boot_dtb(boot_dev, dtb)) { logline("apply: boot dtb write failed; marker left for retry"); return -1; }
    env_del("adaptive_boot.applying");
    return env_store(env_dev, env_off);
}

/* ---------------- state transitions -------------------------------- */
static int csv_split(const char *csv, char out[][64], int maxn) {
    int n = 0;
    if (!csv) return 0;
    while (*csv && n < maxn) {
        usize i = 0;
        while (csv[i] && csv[i] != ',' && i < 63) { out[n][i] = csv[i]; i++; }
        out[n][i] = 0;
        if (out[n][0]) n++;
        csv += i;
        if (*csv == ',') csv++;
    }
    return n;
}
static void csv_join(char out[][64], int n, char *buf, usize cap) {
    struct sb b = {buf, cap, 0};
    for (int i = 0; i < n; i++) { if (i) sb_put(&b, ","); sb_put(&b, out[i]); }
}

static int do_lockin(const char *env_dev, u64 env_off) {
    if (!scmp(st_status(), "trialing")) {
        char cur[64]; smemcpy(cur, st_current(), slen(st_current()) + 1);
        history_append(cur, "locked", st_attempts());
        state_write("locked", "", cur, 0, cur);
    } else if (!env_get("adaptive_boot.status")) {
        state_write("locked", "", SAFE_VARIANT, 0, SAFE_VARIANT);
    }
    env_del("adaptive_boot.bootnext");
    env_del("adaptive_boot.applying");
    return env_store(env_dev, env_off);
}

struct apply_ctx {
    const char *env_dev; u64 env_off;
    const char *sunxi_dev; u64 sunxi_off;
    const char *boot_dev; const char *bundle;
};

/* record_attempt + apply the resulting current variant if it changed */
static int do_advance(struct apply_ctx *ctx) {
    if (scmp(st_status(), "trialing")) return 0;
    int limit = st_bootlimit(); if (limit < 1) limit = 3;
    int attempts = st_attempts() + 1;
    char cur[64]; smemcpy(cur, st_current(), slen(st_current()) + 1);
    if (attempts < limit) {
        const char *cand = env_get("adaptive_boot.candidates");
        char csv[512]; struct sb b = {csv, sizeof csv, 0}; sb_put(&b, cand ? cand : "");
        state_write("trialing", csv, cur, attempts, "");
        return env_store(ctx->env_dev, ctx->env_off);
    }
    history_append(cur, "failed", attempts);
    char items[8][64];
    int n = csv_split(env_get("adaptive_boot.candidates"), items, 8);
    if (n > 1) {
        char rest[8][64]; int m = 0;
        for (int i = 1; i < n; i++) { smemcpy(rest[m], items[i], 64); m++; }
        char csv[512]; csv_join(rest, m, csv, sizeof csv);
        state_write("trialing", csv, rest[0], 0, "");
        return apply_variant(ctx->env_dev, ctx->env_off, ctx->sunxi_dev,
                             ctx->sunxi_off, ctx->boot_dev, ctx->bundle, rest[0]);
    }
    state_write("fallback", "", SAFE_VARIANT, 0, "");
    return apply_variant(ctx->env_dev, ctx->env_off, ctx->sunxi_dev,
                         ctx->sunxi_off, ctx->boot_dev, ctx->bundle, SAFE_VARIANT);
}

static int do_fallback(struct apply_ctx *ctx) {
    char cur[64]; smemcpy(cur, st_current(), slen(st_current()) + 1);
    history_append(cur, "fallback", st_attempts());
    state_write("fallback", "", SAFE_VARIANT, 0, "");
    return apply_variant(ctx->env_dev, ctx->env_off, ctx->sunxi_dev,
                         ctx->sunxi_off, ctx->boot_dev, ctx->bundle, SAFE_VARIANT);
}

static int do_retry_edit(struct apply_ctx *ctx, const char *field,
                         const char *value, const char *variant_override) {
    if (scmp(st_status(), "trialing")) return 0;
    if (edits_contains(field, value)) return do_advance(ctx);
    const char *target = variant_override;
    if (!target || !target[0]) {
        if (!scmp(field, EDIT_FIELD) && !scmp(value, "1")) target = EDIT_VARIANT_FOR_1;
        else return do_advance(ctx); /* undeclared edit: advance instead */
    }
    edits_add(field, value);
    const char *cand = env_get("adaptive_boot.candidates");
    char csv[512]; struct sb b = {csv, sizeof csv, 0}; sb_put(&b, cand ? cand : "");
    state_write("trialing", csv, target, 0, "");
    return apply_variant(ctx->env_dev, ctx->env_off, ctx->sunxi_dev,
                         ctx->sunxi_off, ctx->boot_dev, ctx->bundle, target);
}

/* ---------------- argument helpers --------------------------------- */
static const char *arg_value(int argc, char **argv, const char *name) {
    for (int i = 0; i + 1 < argc; i++)
        if (!scmp(argv[i], name)) return argv[i + 1];
    return 0;
}
static int arg_has(int argc, char **argv, const char *name) {
    for (int i = 0; i < argc; i++) if (!scmp(argv[i], name)) return 1;
    return 0;
}

/* ---------------- selftest ------------------------------------------ */
static int selftest(void) {
    int fails = 0;
    if (crc32_calc((const u8 *)"123456789", 9) != 0xCBF43926u) { sput("selftest FAIL crc32\n"); fails++; }
    struct sha1 s; sha1_init(&s); sha1_update(&s, (const u8 *)"abc", 3);
    u8 d[20]; sha1_final(&s, d);
    static const u8 want[20] = {0xa9, 0x99, 0x3e, 0x36, 0x47, 0x06, 0x81, 0x6a, 0xba, 0x3e,
                                0x25, 0x71, 0x78, 0x50, 0xc2, 0x6c, 0x9c, 0xd0, 0xd8, 0x9d};
    if (smemcmp(d, want, 20)) { sput("selftest FAIL sha1\n"); fails++; }
    env_count = 0;
    env_set("bootcmd", "run distro_bootcmd");
    env_set("adaptive_boot.status", "trialing");
    if (env_serialize()) { sput("selftest FAIL env serialize\n"); fails++; }
    else {
        static u8 saved[ENV_DATA_SIZE];
        smemcpy(saved, env_area, ENV_DATA_SIZE);
        env_count = 0;
        smemcpy(env_area, saved, ENV_DATA_SIZE);
        if (env_parse() || scmp(env_get("bootcmd") ? env_get("bootcmd") : "", "run distro_bootcmd")
            || scmp(env_get("adaptive_boot.status") ? env_get("adaptive_boot.status") : "", "trialing")) {
            sput("selftest FAIL env round-trip\n"); fails++;
        }
    }
    if (!fails) sput("selftest PASS\n");
    return fails ? 1 : 0;
}

/* ---------------- Mini-OS (Tier 0) ---------------------------------- */
static char **g_envp;
static const char *ab_getenv(const char *name) {
    usize nl = slen(name);
    if (!g_envp) return 0;
    for (int i = 0; g_envp[i]; i++) {
        if (!sncmp(g_envp[i], name, nl) && g_envp[i][nl] == '=') return g_envp[i] + nl + 1;
    }
    return 0;
}
static const char *cfg(const char *name, const char *dflt) {
    const char *v = ab_getenv(name);
    return (v && v[0]) ? v : dflt;
}

static int try_open_any(const char *a, const char *b, char *chosen, usize cap) {
    int fd = sys_open(a, O_RDONLY, 0);
    if (fd >= 0) { sys_close(fd); struct sb s = {chosen, cap, 0}; sb_put(&s, a); return 0; }
    fd = sys_open(b, O_RDONLY, 0);
    if (fd >= 0) { sys_close(fd); struct sb s = {chosen, cap, 0}; sb_put(&s, b); return 0; }
    return -1;
}

static int do_mount(const char *dev, const char *mnt, const char *type, u64 flags) {
#if defined(__aarch64__)
    return (int)sc5(SYS_mount, (u64)dev, (u64)mnt, (u64)type, flags, (u64)"");
#else
    return (int)sc5(SYS_mount, (u64)dev, (u64)mnt, (u64)type, flags, (u64)"");
#endif
}

static void handoff(void) {
    if (ab_getenv("AB_NO_EXEC")) { sput("HANDOFF\n"); sys_exit(0); }
    const char *init = cfg("AB_INIT_ANDROID", "/init.android");
    char *const args[] = {(char *)init, (char *)0};
    sc3(SYS_execve, (u64)init, (u64)args, (u64)g_envp);
    logline("exec of Android init failed; halting instead of panicking");
    for (;;) sys_sleep_1s();
}

/* streaming substring counter (handles matches spanning chunks) */
static u64 count_in_file(const char *path, const char *needle) {
    int fd = sys_open(path, O_RDONLY, 0);
    if (fd < 0) return 0;
    usize nl = slen(needle);
    static u8 buf[16384];
    u64 count = 0;
    usize carry = 0;
    int eof = 0;
    while (!eof) {
        isize r = sys_read(fd, buf + carry, sizeof buf - carry);
        if (r <= 0) eof = 1;
        usize avail = carry + (r > 0 ? (usize)r : 0);
        usize upto;
        if (avail < nl) upto = 0;
        else if (eof) upto = avail - nl + 1;
        else upto = (avail >= 2 * nl - 1) ? (avail - 2 * nl + 2) : 0;
        for (usize i = 0; i < upto; i++)
            if (!sncmp((const char *)buf + i, needle, nl)) count++;
        if (!eof && upto) {
            usize keep = avail - upto;
            smemcpy(buf, buf + upto, keep);
            carry = keep;
        } else if (!eof) {
            carry = avail;
            if (carry == sizeof buf) carry = 0; /* needle longer than buf: give up cleanly */
        }
    }
    sys_close(fd);
    return count;
}

static u64 rd_le64(const u8 *p) {
    u64 v = 0; for (int i = 7; i >= 0; i--) v = (v << 8) | p[i];
    return v;
}
static int name_match(const char *name, const char *needle) {
    return sstr(name, needle) != 0;
}
static i64 file_mtime(const char *path) {
    static u8 st[128];
    smemset(st, 0, sizeof st);
    if (sys_fstatat(path, st) < 0) return -1;
    return (i64)rd_le64(st + 88); /* st_mtime offset on aarch64 and x86_64 */
}

static void find_newest(const char *dir, const char *needle, char *out, usize cap) {
    char dirpath[512]; struct sb b0 = {dirpath, sizeof dirpath, 0}; sb_put(&b0, dir);
    int fd = sys_open(dirpath, O_RDONLY, 0);
    if (fd < 0) { out[0] = 0; return; }
    static u8 dbuf[8192];
    i64 best_mtime = -1; out[0] = 0;
    for (;;) {
        isize n = sc3(SYS_getdents64, (u64)fd, (u64)dbuf, sizeof dbuf);
        if (n <= 0) break;
        isize pos = 0;
        while (pos < n) {
            u16 reclen = (u16)(dbuf[pos + 16] | ((u16)dbuf[pos + 17] << 8));
            const char *name = (const char *)(dbuf + pos + 19);
            if (reclen == 0) break;
            if (name_match(name, needle)) {
                char full[640]; struct sb b = {full, sizeof full, 0};
                sb_put(&b, dirpath); sb_put(&b, "/"); sb_put(&b, name);
                i64 mt = file_mtime(full);
                if (mt >= best_mtime) {
                    best_mtime = mt;
                    struct sb o = {out, cap, 0}; sb_put(&o, full);
                }
            }
            pos += reclen;
        }
    }
    sys_close(fd);
}

static void decision_log(const char *roms, const char *verdict, const char *reason,
                         const char *report, const char *logcat,
                         const char *edit_field, const char *edit_value,
                         const char *next_variant) {
    char path[640]; struct sb p = {path, sizeof path, 0};
    sb_put(&p, roms); sb_put(&p, "/ADAPTIVE-BOOT-DECISIONS.jsonl");
    int fd = sys_open(path, O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (fd < 0) return;
    char line[1024]; struct sb b = {line, sizeof line, 0};
    sb_put(&b, "{\"ts\":\"0\",\"verdict\":\""); sb_put(&b, verdict);
    sb_put(&b, "\",\"reason\":\""); sb_put(&b, reason);
    sb_put(&b, "\",\"report\":\""); sb_put(&b, report);
    sb_put(&b, "\",\"logcat\":\""); sb_put(&b, logcat);
    sb_put(&b, "\",\"edit_field\":\""); sb_put(&b, edit_field);
    sb_put(&b, "\",\"edit_value\":\""); sb_put(&b, edit_value);
    sb_put(&b, "\",\"next_variant\":\""); sb_put(&b, next_variant);
    sb_put(&b, "\"}\n");
    sys_write(fd, line, b.len);
    sys_sync_fd(fd);
    sys_close(fd);
}
static const char *base_name(const char *path) {
    const char *base = path;
    for (const char *p = path; *p; p++) if (*p == '/') base = p + 1;
    return base;
}

static int run_minios(void) {
    const char *roms_mnt = cfg("AB_ROMS_MNT", "/roms");
    const char *bundle = cfg("AB_BUNDLE", "/vendor/etc/adaptive-boot");
    /* /dev first (ramdisk starts almost empty) */
    do_mount("devtmpfs", "/dev", "devtmpfs", 0);
    sys_mkdir(roms_mnt, 0755);
    sys_mkdir("/vendor", 0755);

    char env_dev[128];
    const char *env_override = ab_getenv("AB_ENV_DEV");
    if (env_override) { struct sb s = {env_dev, sizeof env_dev, 0}; sb_put(&s, env_override); }
    else if (try_open_any("/dev/block/mmcblk0p3", "/dev/mmcblk0p3", env_dev, sizeof env_dev)) {
        logline("minios: env device not found; handing off unadapted");
        handoff();
    }
    u64 env_off = 0;
    { const char *o = ab_getenv("AB_ENV_OFFSET"); if (o) env_off = (u64)satol(o); }
    if (env_load(env_dev, env_off)) {
        logline("minios: env unreadable (CRC or format); handing off unadapted");
        handoff();
    }

    char sunxi_dev[128], boot_dev[128];
    const char *so = ab_getenv("AB_SUNXI_DEV");
    if (so) { struct sb s = {sunxi_dev, sizeof sunxi_dev, 0}; sb_put(&s, so); }
    else if (try_open_any("/dev/block/mmcblk0", "/dev/mmcblk0", sunxi_dev, sizeof sunxi_dev))
        sunxi_dev[0] = 0;
    const char *bo = ab_getenv("AB_BOOT_DEV");
    if (bo) { struct sb s = {boot_dev, sizeof boot_dev, 0}; sb_put(&s, bo); }
    else if (try_open_any("/dev/block/mmcblk0p4", "/dev/mmcblk0p4", boot_dev, sizeof boot_dev))
        boot_dev[0] = 0;
    u64 sunxi_off = 16793600;
    { const char *o = ab_getenv("AB_SUNXI_OFFSET"); if (o) sunxi_off = (u64)satol(o); }

    struct apply_ctx ctx = {env_dev, env_off, sunxi_dev, sunxi_off, boot_dev, bundle};

    /* interrupted apply? finish it before any new decision */
    const char *applying = env_get("adaptive_boot.applying");
    if (applying && applying[0]) {
        char variant[64]; smemcpy(variant, applying, slen(applying) + 1);
        logline("minios: re-applying interrupted variant write");
        do_mount("/dev/block/mmcblk0p1", roms_mnt, "vfat", 0);
        apply_variant(env_dev, env_off, sunxi_dev, sunxi_off, boot_dev, bundle, variant);
        decision_log(roms_mnt, "inconclusive-need-more-evidence",
                     "re-applied interrupted variant write", "", "", "", "", variant);
        handoff();
    }

    /* locked: fast exit, no mounts, no writes */
    if (!scmp(st_status(), "locked")) handoff();

    /* mount the evidence + bundle partitions (best effort) */
    {
        const char *rd = ab_getenv("AB_ROMS_DEV");
        if (rd) do_mount(rd, roms_mnt, "vfat", 0);
        else if (do_mount("/dev/block/mmcblk0p1", roms_mnt, "vfat", 0))
            do_mount("/dev/mmcblk0p1", roms_mnt, "vfat", 0);
        char probe[640]; struct sb pb = {probe, sizeof probe, 0};
        sb_put(&pb, bundle); sb_put(&pb, "/bundle-manifest.json");
        int t = sys_open(probe, O_RDONLY, 0);
        if (t < 0) {
            if (do_mount("/dev/block/mmcblk0p6", "/vendor", "ext4", 1))
                do_mount("/dev/mmcblk0p6", "/vendor", "ext4", 1);
        } else sys_close(t);
    }

    char report[640], logcat[640];
    find_newest(roms_mnt, "BOOT-REPORT", report, sizeof report);
    find_newest(roms_mnt, "LOGCAT", logcat, sizeof logcat);
    const char *report_base = report[0] ? base_name(report) : "";
    const char *logcat_base = logcat[0] ? base_name(logcat) : "";

    if (!report[0] && !logcat[0]) {
        decision_log(roms_mnt, "inconclusive-need-more-evidence",
                     "no previous-boot logs found on Roms", "", "", "", "", "");
        handoff();
    }

    if (logcat[0] && (count_in_file(logcat, "Posting BOOT_COMPLETED")
                      || count_in_file(logcat, "action.BOOT_COMPLETED]"))) {
        if (!scmp(st_status(), "trialing")) do_lockin(env_dev, env_off);
        decision_log(roms_mnt, "locked-success", "BOOT_COMPLETED present in previous logcat",
                     report_base, logcat_base, "", "", st_current());
        handoff();
    }

    u64 dup = logcat[0] ? count_in_file(logcat, "Ignoring duplicate VSYNC event") : 0;
    u64 fail = logcat[0] ? count_in_file(logcat, "failed to send onVsync") : 0;
    if (dup >= 5 || fail >= 5) {
        char reason[128]; struct sb rb = {reason, sizeof reason, 0};
        sb_put(&rb, "vsync failure signature duplicate="); sb_putn(&rb, (i64)dup);
        sb_put(&rb, " send_failure="); sb_putn(&rb, (i64)fail);
        if (!edits_contains(EDIT_FIELD, "1")) {
            do_retry_edit(&ctx, EDIT_FIELD, "1", EDIT_VARIANT_FOR_1);
            decision_log(roms_mnt, "retry-with-edit", reason, report_base, logcat_base,
                         EDIT_FIELD, "1", EDIT_VARIANT_FOR_1);
        } else {
            do_advance(&ctx);
            decision_log(roms_mnt, "advance-candidate", reason, report_base, logcat_base,
                         "", "", st_current());
        }
        handoff();
    }

    int panic = 0;
    if (report[0] && count_in_file(report, "Kernel panic")) panic = 1;
    if (logcat[0] && count_in_file(logcat, "Kernel panic")) panic = 1;
    if (panic) {
        do_advance(&ctx);
        decision_log(roms_mnt, "advance-candidate", "kernel panic in previous boot",
                     report_base, logcat_base, "", "", st_current());
        handoff();
    }

    do_advance(&ctx);
    {
        const char *verdict = !scmp(st_status(), "fallback") ? "fallback-safe" : "advance-candidate";
        decision_log(roms_mnt, verdict,
                     "previous boot produced logs but never reached BOOT_COMPLETED",
                     report_base, logcat_base, "", "", st_current());
    }
    handoff();
    return 0;
}

/* ---------------- main ------------------------------------------------ */
static const char *base_name_static(const char *path) { return base_name(path); }

static int real_main(int argc, char **argv) {
    if (argc >= 2 && !scmp(argv[1], "selftest")) return selftest();

    /* Mini-OS mode: installed as ramdisk /init (kernel runs it with
     * argv = {"/init"}) or invoked explicitly as `minios`. */
    if (argc >= 2 && !scmp(argv[1], "minios")) return run_minios();
    if (argc == 1 && argv[0] && !scmp(base_name_static(argv[0]), "init")) return run_minios();

    if (argc < 2) {
        sput_err("usage: adaptive-boot-env <env-dump|env-get|env-set|lockin|apply-decision|minios|selftest> ...\n");
        return 2;
    }
    const char *cmd = argv[1];
    const char *dev = arg_value(argc, argv, "--device");
    u64 off = 0;
    { const char *o = arg_value(argc, argv, "--offset"); if (o) off = (u64)satol(o); }

    if (!scmp(cmd, "env-dump")) {
        if (!dev || env_load(dev, off)) { logline("env-dump: cannot load env"); return 1; }
        for (int i = 0; i < env_count; i++) {
            sput(env_keys[i]); sput("="); sput(env_vals[i]); sput("\n");
        }
        return 0;
    }
    if (!scmp(cmd, "env-get")) {
        if (!dev || argc < 3 || env_load(dev, off)) return 1;
        const char *v = env_get(argv[argc - 1]);
        if (!v) return 1;
        sput(v); sput("\n");
        return 0;
    }
    if (!scmp(cmd, "env-set")) {
        if (!dev || env_load(dev, off)) { logline("env-set: cannot load env"); return 1; }
        for (int i = 2; i < argc; i++) {
            if (argv[i][0] == '-') { i++; continue; }
            char *eq = sstr(argv[i], "=");
            if (eq) {
                *eq = 0;
                env_set(argv[i], eq + 1);
            } else env_del(argv[i]);
        }
        return env_store(dev, off) ? 1 : 0;
    }
    if (!scmp(cmd, "lockin")) {
        if (!dev || env_load(dev, off)) { logline("lockin: cannot load env"); return 1; }
        return do_lockin(dev, off) ? 1 : 0;
    }
    if (!scmp(cmd, "apply-decision")) {
        const char *sunxi_dev = arg_value(argc, argv, "--sunxi-dev");
        const char *boot_dev = arg_value(argc, argv, "--boot-dev");
        const char *bundle = arg_value(argc, argv, "--bundle");
        const char *verdict = arg_value(argc, argv, "--verdict");
        u64 sunxi_off = 16793600;
        { const char *o = arg_value(argc, argv, "--sunxi-offset"); if (o) sunxi_off = (u64)satol(o); }
        if (!dev || !sunxi_dev || !boot_dev || !bundle || !verdict) {
            sput_err("apply-decision: missing required arguments\n");
            return 2;
        }
        if (env_load(dev, off)) { logline("apply-decision: cannot load env"); return 1; }
        struct apply_ctx ctx = {dev, off, sunxi_dev, sunxi_off, boot_dev, bundle};
        int rc = 0;
        if (!scmp(verdict, "locked-success")) rc = do_lockin(dev, off);
        else if (!scmp(verdict, "advance-candidate")) rc = do_advance(&ctx);
        else if (!scmp(verdict, "fallback-safe")) rc = do_fallback(&ctx);
        else if (!scmp(verdict, "retry-with-edit")) {
            const char *f = arg_value(argc, argv, "--edit-field");
            const char *v = arg_value(argc, argv, "--edit-value");
            const char *variant = arg_value(argc, argv, "--variant");
            if (!f || !v) { sput_err("apply-decision: retry-with-edit needs --edit-field and --edit-value\n"); return 2; }
            rc = do_retry_edit(&ctx, f, v, variant);
        } else if (!scmp(verdict, "inconclusive-need-more-evidence")) {
            rc = 0; /* nothing to write, by design */
        } else {
            sput_err("apply-decision: unknown verdict\n");
            return 2;
        }
        return rc ? 1 : 0;
    }
    sput_err("adaptive-boot-env: unknown command\n");
    return 2;
}

__attribute__((used)) int entry(u64 *stack) {
    int argc = (int)stack[0];
    char **argv = (char **)&stack[1];
    g_envp = argv + argc + 1;
    int rc = real_main(argc, argv);
    sys_exit(rc);
    return rc;
}

#if defined(__aarch64__)
__asm__(
    ".global _start\n"
    "_start:\n"
    "  mov x0, sp\n"
    "  bl entry\n"
    "  b .\n");
#else
__asm__(
    ".global _start\n"
    "_start:\n"
    "  mov %rsp, %rdi\n"
    "  and $-16, %rsp\n"
    "  call entry\n"
    "  hlt\n");
#endif
