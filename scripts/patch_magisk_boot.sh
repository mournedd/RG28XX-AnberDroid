#!/usr/bin/env bash
# Reproducibly patch an RG28XX Android boot image with an official Magisk APK.
set -euo pipefail

usage() {
    echo "Usage: scripts/patch_magisk_boot.sh MAGISK.apk STOCK-BOOT.img OUTPUT.img" >&2
}

if [ "$#" -ne 3 ]; then
    usage
    exit 2
fi

APK="$(realpath "$1")"
STOCK_BOOT="$(realpath "$2")"
OUTPUT="$(realpath -m "$3")"
for input in "$APK" "$STOCK_BOOT"; do
    [ -f "$input" ] || { echo "ERROR: input does not exist: $input" >&2; exit 2; }
done
[ ! -e "$OUTPUT" ] || { echo "ERROR: refusing to overwrite: $OUTPUT" >&2; exit 2; }
for tool in python3 unzip realpath; do
    command -v "$tool" >/dev/null || { echo "ERROR: missing required tool: $tool" >&2; exit 2; }
done

WORK="$(mktemp -d -t rg28xx-magisk.XXXXXXXX)"
cleanup() { rm -rf "$WORK"; }
trap cleanup EXIT INT TERM
mkdir -p "$WORK/patch/tmp"

# The Andr36oid ramdisk section includes zero fill after the valid gzip member.
# Android accepts it, but current magiskboot intentionally rejects trailing
# bytes. Normalize only the temporary patch input; the recovery boot stays
# byte-for-byte unchanged.
NORMALIZED_BOOT="$WORK/stock-normalized.img"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
python3 - "$SCRIPT_DIR" "$STOCK_BOOT" "$NORMALIZED_BOOT" <<'PY'
from pathlib import Path
import sys
import zlib

sys.path.insert(0, sys.argv[1])
from rg28xx_image import BootImage, PortError

source = Path(sys.argv[2])
output = Path(sys.argv[3])
data = source.read_bytes()
boot = BootImage(data)
if not boot.ramdisk.startswith(b"\x1f\x8b"):
    raise PortError("Magisk patch input ramdisk is not gzip-compressed")
decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
decoder.decompress(boot.ramdisk)
decoder.flush()
if not decoder.eof:
    raise PortError("Magisk patch input contains a truncated ramdisk gzip member")
member_bytes = len(boot.ramdisk) - len(decoder.unused_data)
boot.ramdisk = boot.ramdisk[:member_bytes]
output.write_bytes(boot.build(len(data)))
PY

extract() {
    archive_path="$1"
    output_name="$2"
    if ! unzip -p "$APK" "$archive_path" > "$WORK/patch/$output_name"; then
        echo "ERROR: Magisk APK is missing $archive_path" >&2
        exit 1
    fi
    [ -s "$WORK/patch/$output_name" ] || {
        echo "ERROR: empty Magisk APK component: $archive_path" >&2
        exit 1
    }
}

extract assets/boot_patch.sh boot_patch.sh
extract assets/util_functions.sh util_functions.sh
extract lib/x86_64/libmagiskboot.so magiskboot
extract lib/x86_64/libbusybox.so busybox
extract lib/arm64-v8a/libmagiskinit.so magiskinit
extract lib/arm64-v8a/libmagisk.so magisk
extract lib/arm64-v8a/libinit-ld.so init-ld
chmod 0755 "$WORK/patch/boot_patch.sh" "$WORK/patch/magiskboot" "$WORK/patch/busybox" \
    "$WORK/patch/magiskinit" "$WORK/patch/magisk" "$WORK/patch/init-ld"

(
    cd "$WORK/patch"
    # PREINITDEVICE avoids attempting to execute the ARM64 magisk binary on
    # the x86_64 build host. Magisk finds a raw kernel DEVNAME, not the GPT
    # "userdata" label, so select the actual userdata block partition.
    BOOTMODE=true \
    TMPDIR="$WORK/patch/tmp" \
    PREINITDEVICE=mmcblk0p8 \
    KEEPVERITY=true \
    KEEPFORCEENCRYPT=true \
    PATCHVBMETAFLAG=false \
    RECOVERYMODE=false \
    LEGACYSAR=false \
    ASH_STANDALONE=1 \
        ./busybox ash ./boot_patch.sh "$NORMALIZED_BOOT"
)

[ -s "$WORK/patch/new-boot.img" ] || {
    echo "ERROR: Magisk did not produce new-boot.img" >&2
    exit 1
}
mkdir -p "$WORK/verify"
(
    cd "$WORK/verify"
    "$WORK/patch/magiskboot" unpack "$WORK/patch/new-boot.img" >/dev/null
    "$WORK/patch/magiskboot" cpio ramdisk.cpio 'exists .backup/.magisk'
    "$WORK/patch/magiskboot" cpio ramdisk.cpio 'exists overlay.d/sbin/magisk.xz'
    "$WORK/patch/magiskboot" cpio ramdisk.cpio 'extract .backup/.magisk config'
    grep -Fxq 'PREINITDEVICE=mmcblk0p8' config
    grep -Fxq 'RECOVERYMODE=false' config
)
mv "$WORK/patch/new-boot.img" "$OUTPUT"
echo "Created Magisk-patched boot image: $OUTPUT"
