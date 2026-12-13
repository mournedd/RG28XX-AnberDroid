#!/usr/bin/env bash
# Build the freestanding adaptive-boot-env / Mini-OS binary.
#
#   build.sh aarch64  OUTPUT   cross-compile the device binary
#                              (aarch64-linux-gnu-gcc if present --
#                              the GitHub Actions kernel job's Linaro
#                              toolchain provides it -- else clang+lld)
#   build.sh host     OUTPUT   build for the build host (tests only;
#                              same source, host syscall numbers)
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)/adaptive_boot_env.c"
TARGET="${1:?usage: build.sh <aarch64|host> OUTPUT}"
OUT="${2:?usage: build.sh <aarch64|host> OUTPUT}"
case "$TARGET" in
    aarch64)
        if command -v aarch64-linux-gnu-gcc >/dev/null 2>&1; then
            aarch64-linux-gnu-gcc -O2 -static -nostdlib -ffreestanding \
                -fno-stack-protector -Wl,-e,_start -o "$OUT" "$SRC"
        else
            clang --target=aarch64-linux-gnu -O2 -static -nostdlib \
                -ffreestanding -fno-stack-protector -fuse-ld=lld \
                -Wl,-e,_start -o "$OUT" "$SRC"
        fi
        ;;
    host)
        cc -O2 -static -nostdlib -ffreestanding -fno-stack-protector \
            -Wl,-e,_start -o "$OUT" "$SRC" 2>/dev/null || \
        clang -O2 -static -nostdlib -ffreestanding -fno-stack-protector \
            -Wl,-e,_start -o "$OUT" "$SRC"
        ;;
    *) echo "unknown target: $TARGET" >&2; exit 2 ;;
esac
echo "built $OUT"
