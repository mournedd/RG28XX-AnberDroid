#!/usr/bin/env bash
# Build a flashable RG28XX Andr36oid image from an unmodified complete image.
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: sudo scripts/build_rg28xx_port.sh --launcher-apk APK --magisk-apk APK --magisk-version VERSION --kernel-image KERNEL.gz --kernel-dtb RG28XX.dtb --mali-module mali_kbase.ko BASE_IMAGE RG28XX_FIRMWARE OUTPUT.img.gz

BASE_IMAGE may be a raw .img or gzip-compressed .img.gz using the Andr36oid
eight-partition layout. RG28XX_FIRMWARE should be an RG28XX stock raw image;
only boot0, U-Boot and battery artwork are retained from it. The kernel, both
DTB copies, and the matching Mali module must be supplied by the source build.
The output includes an experimental Magisk patch with the supplied official APK.
Working root requires a successful device-side Magisk boot and `su` test. It preserves
a 512 MiB userdata seed when --storage-init is supplied. Its early wrapper restores
the V43 GPT before native startup; cards must still hold the original 12.1 GB layout.
EOF
}

USE_DONOR_KERNEL=0
LAUNCHER_APK=
MAGISK_APK=
MAGISK_VERSION=
KERNEL_IMAGE=
KERNEL_DTB=
MALI_MODULE=
STORAGE_INIT=
while [ "$#" -gt 0 ]; do
    case "$1" in
        --use-donor-kernel)
            USE_DONOR_KERNEL=1
            shift
            ;;
        --launcher-apk)
            [ "$#" -ge 2 ] || { echo "ERROR: --launcher-apk requires a path" >&2; exit 2; }
            LAUNCHER_APK="$(realpath "$2")"
            shift 2
            ;;
        --magisk-apk)
            [ "$#" -ge 2 ] || { echo "ERROR: --magisk-apk requires a path" >&2; exit 2; }
            MAGISK_APK="$(realpath "$2")"
            shift 2
            ;;
        --magisk-version)
            [ "$#" -ge 2 ] || { echo "ERROR: --magisk-version requires a value" >&2; exit 2; }
            MAGISK_VERSION="$2"
            shift 2
            ;;
        --kernel-image)
            [ "$#" -ge 2 ] || { echo "ERROR: --kernel-image requires a path" >&2; exit 2; }
            KERNEL_IMAGE="$(realpath "$2")"
            shift 2
            ;;
        --kernel-dtb)
            [ "$#" -ge 2 ] || { echo "ERROR: --kernel-dtb requires a path" >&2; exit 2; }
            KERNEL_DTB="$(realpath "$2")"
            shift 2
            ;;
        --storage-init)
            [ "$#" -ge 2 ] || { echo "ERROR: --storage-init requires a path" >&2; exit 2; }
            STORAGE_INIT="$(realpath "$2")"
            shift 2
            ;;
        --mali-module)
            [ "$#" -ge 2 ] || { echo "ERROR: --mali-module requires a path" >&2; exit 2; }
            MALI_MODULE="$(realpath "$2")"
            shift 2
            ;;
        --)
            shift
            break
            ;;
        -*)
            echo "ERROR: unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
        *) break ;;
    esac
done
if [ "$#" -ne 3 ]; then
    usage >&2
    exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BASE_IMAGE="$(realpath "$1")"
DONOR_SOURCE="$(realpath "$2")"
OUTPUT="$(realpath -m "$3")"
CHECKSUM_OUTPUT="${OUTPUT}.sha256"
MANIFEST_OUTPUT="${OUTPUT%.img.gz}.manifest.json"
BOOT_OUTPUT="${OUTPUT%.img.gz}.stock-boot.img"
BOOT_CHECKSUM_OUTPUT="${BOOT_OUTPUT}.sha256"
MAGISK_BOOT_OUTPUT="${OUTPUT%.img.gz}.magisk-boot.img"
MAGISK_BOOT_CHECKSUM_OUTPUT="${MAGISK_BOOT_OUTPUT}.sha256"
VERIFICATION_OUTPUT="${OUTPUT%.img.gz}.verification.json"
VERIFICATION_PARTIAL="${VERIFICATION_OUTPUT}.partial.$$"
BOOTLOGO="$REPO_ROOT/assets/boot/rg28xx-anberdroid-bootlogo.bmp"

if [ "$(id -u)" -ne 0 ]; then
    echo "ERROR: loop mounting ext4 partitions requires root; rerun with sudo." >&2
    exit 2
fi
if [ ! -f "$BASE_IMAGE" ]; then
    echo "ERROR: base image does not exist: $BASE_IMAGE" >&2
    exit 2
fi
if [ ! -f "$DONOR_SOURCE" ] && [ ! -d "$DONOR_SOURCE" ]; then
    echo "ERROR: RG28XX donor does not exist: $DONOR_SOURCE" >&2
    exit 2
fi
if [ -z "$LAUNCHER_APK" ] || [ ! -f "$LAUNCHER_APK" ]; then
    echo "ERROR: a built RG28XX Home APK is required via --launcher-apk" >&2
    exit 2
fi
if [ -z "$MAGISK_APK" ] || [ ! -f "$MAGISK_APK" ]; then
    echo "ERROR: an official Magisk APK is required via --magisk-apk" >&2
    exit 2
fi
if [ -z "$MAGISK_VERSION" ]; then
    echo "ERROR: the pinned Magisk release is required via --magisk-version" >&2
    exit 2
fi
if [ -z "$KERNEL_IMAGE" ] || [ ! -f "$KERNEL_IMAGE" ]; then
    echo "ERROR: a source-built RG28XX kernel is required via --kernel-image" >&2
    exit 2
fi
if [ -z "$KERNEL_DTB" ] || [ ! -f "$KERNEL_DTB" ]; then
    echo "ERROR: a source-compiled RG28XX DTB is required via --kernel-dtb" >&2
    exit 2
fi
if [ -z "$MALI_MODULE" ] || [ ! -f "$MALI_MODULE" ]; then
    echo "ERROR: the matching source-built Mali module is required via --mali-module" >&2
    exit 2
fi
if [ ! -f "$BOOTLOGO" ]; then
    echo "ERROR: custom RG28XX boot logo is missing: $BOOTLOGO" >&2
    exit 2
fi
case "$OUTPUT" in
    *.img.gz) ;;
    *) echo "ERROR: output must end in .img.gz" >&2; exit 2 ;;
esac
for artifact in "$OUTPUT" "$CHECKSUM_OUTPUT" "$MANIFEST_OUTPUT" "$BOOT_OUTPUT" \
    "$BOOT_CHECKSUM_OUTPUT" "$MAGISK_BOOT_OUTPUT" "$MAGISK_BOOT_CHECKSUM_OUTPUT" \
    "$VERIFICATION_OUTPUT"
do
    if [ -e "$artifact" ]; then
        echo "ERROR: refusing to overwrite existing output: $artifact" >&2
        exit 2
    fi
done
mkdir -p "$(dirname "$OUTPUT")"

for tool in python3 gzip losetup mount umount e2fsck resize2fs sha256sum cp find unzip debugfs; do
    command -v "$tool" >/dev/null || {
        echo "ERROR: required tool is missing: $tool" >&2
        exit 2
    }
done
if [ -n "$STORAGE_INIT" ]; then
    for tool in qemu-aarch64 readelf; do
        command -v "$tool" >/dev/null || {
            echo "ERROR: compact verification requires $tool (install qemu-user and binutils)" >&2
            exit 2
        }
    done
fi

WORK="$(mktemp -d -t rg28xx-port.XXXXXXXX)"
RAW="$WORK/rg28xx-port.img"
BOARD_MANIFEST="$WORK/rg28xx-board-manifest.json"
MNT_SYSTEM="$WORK/system"
MNT_VENDOR="$WORK/vendor"
MNT_PRODUCT="$WORK/product"
PARTIAL_OUTPUT="${OUTPUT}.partial.$$"
RAW_VERIFY="$WORK/verification"
LOOP_SYSTEM=
LOOP_VENDOR=
LOOP_PRODUCT=
LOOP_USERDATA=
MOUNTED_SYSTEM=0
MOUNTED_VENDOR=0
MOUNTED_PRODUCT=0
OUTPUT_CREATED=0
MANIFEST_CREATED=0
CHECKSUM_CREATED=0
BOOT_CREATED=0
BOOT_CHECKSUM_CREATED=0
MAGISK_BOOT_CREATED=0
MAGISK_BOOT_CHECKSUM_CREATED=0
BUILD_COMPLETE=0

cleanup() {
    set +e
    sync
    if [ "$MOUNTED_PRODUCT" = 1 ]; then umount "$MNT_PRODUCT"; fi
    if [ "$MOUNTED_VENDOR" = 1 ]; then umount "$MNT_VENDOR"; fi
    if [ "$MOUNTED_SYSTEM" = 1 ]; then umount "$MNT_SYSTEM"; fi
    if [ -n "$LOOP_PRODUCT" ]; then losetup -d "$LOOP_PRODUCT"; fi
    if [ -n "$LOOP_VENDOR" ]; then losetup -d "$LOOP_VENDOR"; fi
    if [ -n "$LOOP_SYSTEM" ]; then losetup -d "$LOOP_SYSTEM"; fi
    if [ -n "$LOOP_USERDATA" ]; then losetup -d "$LOOP_USERDATA"; fi
    rm -f "$PARTIAL_OUTPUT" "$VERIFICATION_PARTIAL"
    if [ "$BUILD_COMPLETE" != 1 ]; then
        rm -f "$VERIFICATION_OUTPUT"
        if [ "$CHECKSUM_CREATED" = 1 ]; then rm -f "$CHECKSUM_OUTPUT"; fi
        if [ "$MANIFEST_CREATED" = 1 ]; then rm -f "$MANIFEST_OUTPUT"; fi
        if [ "$OUTPUT_CREATED" = 1 ]; then rm -f "$OUTPUT"; fi
        if [ "$BOOT_CHECKSUM_CREATED" = 1 ]; then rm -f "$BOOT_CHECKSUM_OUTPUT"; fi
        if [ "$BOOT_CREATED" = 1 ]; then rm -f "$BOOT_OUTPUT"; fi
        if [ "$MAGISK_BOOT_CHECKSUM_CREATED" = 1 ]; then rm -f "$MAGISK_BOOT_CHECKSUM_OUTPUT"; fi
        if [ "$MAGISK_BOOT_CREATED" = 1 ]; then rm -f "$MAGISK_BOOT_OUTPUT"; fi
    fi
    rm -rf "$WORK"
}
trap cleanup EXIT INT TERM

set_selinux() {
    local context="$1"
    shift
    python3 - "$context" "$@" <<'PY'
import os
import sys

value = sys.argv[1].encode("ascii") + b"\0"
for item in sys.argv[2:]:
    os.setxattr(item, b"security.selinux", value, follow_symlinks=False)
PY
}

check_ext4() {
    local device="$1"
    set +e
    e2fsck -pf "$device"
    local result=$?
    set -e
    if [ "$result" -gt 1 ]; then
        echo "ERROR: e2fsck failed for $device (status $result)" >&2
        exit 1
    fi
}

echo "[1/10] Validating repository port files"
python3 "$SCRIPT_DIR/rg28xx_image.py" validate-tree --repo-root "$REPO_ROOT" >/dev/null

echo "[2/10] Inflating the base image as a sparse raw file"
python3 "$SCRIPT_DIR/rg28xx_image.py" inflate-sparse "$BASE_IMAGE" "$RAW" >/dev/null

echo "[3/10] Installing RG28XX firmware plus source-built kernel and DTB"
PREPARE_ARGS=(prepare-board --image "$RAW" --manifest "$BOARD_MANIFEST" --bootlogo "$BOOTLOGO" \
    --kernel-image "$KERNEL_IMAGE" --kernel-dtb "$KERNEL_DTB")
if [ -f "$DONOR_SOURCE" ]; then
    if [ "$USE_DONOR_KERNEL" = 1 ]; then
        echo "ERROR: --use-donor-kernel is unnecessary with a matched stock image" >&2
        exit 2
    fi
    PREPARE_ARGS+=(--stock-image "$DONOR_SOURCE")
else
    PREPARE_ARGS+=(--donor-root "$DONOR_SOURCE")
    if [ "$USE_DONOR_KERNEL" = 1 ]; then PREPARE_ARGS+=(--use-donor-kernel); fi
fi
python3 "$SCRIPT_DIR/rg28xx_image.py" "${PREPARE_ARGS[@]}" >/dev/null

echo "[4/10] Mounting Android system, vendor, and product"
mkdir -p "$MNT_SYSTEM" "$MNT_VENDOR" "$MNT_PRODUCT"
LOOP_SYSTEM="$(losetup --find --show --offset 289406976 --sizelimit 2147483648 "$RAW")"
LOOP_VENDOR="$(losetup --find --show --offset 2436890624 --sizelimit 536870912 "$RAW")"
LOOP_PRODUCT="$(losetup --find --show --offset 2973761536 --sizelimit 536870912 "$RAW")"
mount -t ext4 -o rw "$LOOP_SYSTEM" "$MNT_SYSTEM"
MOUNTED_SYSTEM=1
mount -t ext4 -o rw "$LOOP_VENDOR" "$MNT_VENDOR"
MOUNTED_VENDOR=1
mount -t ext4 -o rw "$LOOP_PRODUCT" "$MNT_PRODUCT"
MOUNTED_PRODUCT=1

SYSTEM_ROOT="$MNT_SYSTEM/system"
VENDOR_ROOT="$MNT_VENDOR"
PRODUCT_ROOT="$MNT_PRODUCT"
for required in \
    "$SYSTEM_ROOT/build.prop" \
    "$SYSTEM_ROOT/bin/e2fsck" \
    "$SYSTEM_ROOT/bin/resize2fs" \
    "$SYSTEM_ROOT/bin/tune2fs" \
    "$SYSTEM_ROOT/bin/hw/android.hidl.allocator@1.0-service" \
    "$VENDOR_ROOT/build.prop" \
    "$VENDOR_ROOT/bin/rg34xx-grow-storage" \
    "$VENDOR_ROOT/bin/rg34xx-usb-debug.sh" \
    "$VENDOR_ROOT/etc/init/hw/init.sun50iw9p1.usb.rc" \
    "$VENDOR_ROOT/etc/vintf/manifest.xml" \
    "$PRODUCT_ROOT/build.prop"
do
    if [ ! -f "$required" ]; then
        echo "ERROR: base partition is missing ${required#"$WORK"/}" >&2
        exit 1
    fi
done

echo "[5/10] Applying the RG28XX Android hardware overlay"
# The donor ships an Android 12 AIDL KeyMint service alongside the working
# Android 11 keymaster 3.0 stack. It crashes against this platform's libbinder.
# Keep the older HAL and its private keymaster30 libraries intact.
rm -f "$VENDOR_ROOT/etc/init/android.hardware.security.keymint-service.rc"
for fragment in "$VENDOR_ROOT/etc/vintf/manifest.xml" "$VENDOR_ROOT"/etc/vintf/manifest/*.xml; do
    [ ! -f "$fragment" ] || python3 "$SCRIPT_DIR/rg28xx_image.py" patch-vintf "$fragment" >/dev/null
done
rm -f \
    "$VENDOR_ROOT/bin/rg34xx-boot-trim.sh" \
    "$VENDOR_ROOT/bin/rg34xx-default-home.sh" \
    "$VENDOR_ROOT/bin/rg34xx-hardware-v27.sh" \
    "$VENDOR_ROOT/bin/rg34xx-joymouse" \
    "$VENDOR_ROOT/bin/rg34xx-lid-sleep.sh" \
    "$VENDOR_ROOT/bin/rg34xx-owner-setup.sh" \
    "$VENDOR_ROOT/bin/rg34xx-ram-profile.sh" \
    "$VENDOR_ROOT/etc/init/rg34xx-default-home.rc" \
    "$VENDOR_ROOT/etc/init/rg34xx-owner-setup.rc"
rm -rf \
    "$VENDOR_ROOT/etc/rg34xx-disabled-init" \
    "$VENDOR_ROOT/etc/rg34xx-disabled-features"

find "$VENDOR_ROOT/etc/init" -maxdepth 1 -type f \
    \( -iname '*bluetooth*' -o -iname '*camera*' -o -iname '*wlan*' -o -iname '*wifi*' \) \
    -delete
for feature in \
    android.hardware.bluetooth.xml \
    android.hardware.bluetooth_le.xml \
    android.hardware.camera.external.xml \
    android.hardware.camera.flash-autofocus.xml \
    android.hardware.camera.front.xml \
    android.hardware.ethernet.xml \
    android.hardware.touchscreen.xml \
    android.hardware.touchscreen.multitouch.xml \
    android.hardware.wifi.xml \
    android.hardware.wifi.direct.xml \
    android.hardware.wifi.passpoint.xml \
    rg34xx-handheld.xml \
    id.hardware.camera.xml
do
    rm -f "$VENDOR_ROOT/etc/permissions/$feature"
done

cp -a "$REPO_ROOT/devices/rg28xx/vendor/." "$VENDOR_ROOT/"
# cp -a preserves checkout UID/GID on directories too (1001 in Actions).
# Only normalize directories supplied by our overlay and their vendor root.
while IFS= read -r -d '' directory; do
    relative=${directory#"$REPO_ROOT/devices/rg28xx/vendor"}
    chown 0:0 "$VENDOR_ROOT$relative"
    chmod 0755 "$VENDOR_ROOT$relative"
done < <(find "$REPO_ROOT/devices/rg28xx/vendor" -type d -print0)
mkdir -p "$VENDOR_ROOT/lib/modules"
cp "$MALI_MODULE" "$VENDOR_ROOT/lib/modules/mali_kbase.ko"
chown 0:0 "$VENDOR_ROOT/lib/modules/mali_kbase.ko"
chmod 0644 "$VENDOR_ROOT/lib/modules/mali_kbase.ko"
mkdir -p "$VENDOR_ROOT/etc/rg28xx/retroarch"
cp "$REPO_ROOT/configs/retroarch/retroarch.cfg" \
    "$REPO_ROOT/configs/retroarch/Anbernic_RG28XX_Controller.cfg" \
    "$VENDOR_ROOT/etc/rg28xx/retroarch/"

mkdir -p "$PRODUCT_ROOT/app/RG28XXHome"
cp "$LAUNCHER_APK" "$PRODUCT_ROOT/app/RG28XXHome/RG28XXHome.apk"
chown 0:0 "$PRODUCT_ROOT/app/RG28XXHome" "$PRODUCT_ROOT/app/RG28XXHome/RG28XXHome.apk"
chmod 0755 "$PRODUCT_ROOT/app/RG28XXHome"
chmod 0644 "$PRODUCT_ROOT/app/RG28XXHome/RG28XXHome.apk"
set_selinux u:object_r:system_file:s0 \
    "$PRODUCT_ROOT/app/RG28XXHome" \
    "$PRODUCT_ROOT/app/RG28XXHome/RG28XXHome.apk"

mkdir -p "$PRODUCT_ROOT/app/Magisk"
cp "$MAGISK_APK" "$PRODUCT_ROOT/app/Magisk/Magisk.apk"
chown 0:0 "$PRODUCT_ROOT/app/Magisk" "$PRODUCT_ROOT/app/Magisk/Magisk.apk"
chmod 0755 "$PRODUCT_ROOT/app/Magisk"
chmod 0644 "$PRODUCT_ROOT/app/Magisk/Magisk.apk"
set_selinux u:object_r:system_file:s0 \
    "$PRODUCT_ROOT/app/Magisk" \
    "$PRODUCT_ROOT/app/Magisk/Magisk.apk"

python3 "$SCRIPT_DIR/rg28xx_image.py" patch-properties vendor "$VENDOR_ROOT/build.prop" >/dev/null
python3 "$SCRIPT_DIR/rg28xx_image.py" patch-properties system "$SYSTEM_ROOT/build.prop" >/dev/null
python3 "$SCRIPT_DIR/rg28xx_image.py" patch-properties product "$PRODUCT_ROOT/build.prop" >/dev/null
python3 "$SCRIPT_DIR/rg28xx_image.py" patch-vintf "$VENDOR_ROOT/etc/vintf/manifest.xml" >/dev/null

chown 0:0 "$VENDOR_ROOT/build.prop"
chmod 0644 "$VENDOR_ROOT/build.prop"
find "$VENDOR_ROOT/bin" -maxdepth 1 -type f -name 'rg28xx-*.sh' -exec chown 0:0 {} +
find "$VENDOR_ROOT/bin" -maxdepth 1 -type f -name 'rg28xx-*.sh' -exec chmod 0755 {} +
find "$VENDOR_ROOT/etc" -type f \
    \( -name 'rg28xx-*' -o -name 'Anbernic_RG28XX_Controller.kl' -o -name 'ANBERNIC-keys.kl' \
       -o -name 'axp2202-pek.kl' -o -name 'gameconsole_unavailable_features.xml' \
       -o -name 'init.sun50iw9p1.rc' -o -name 'fstab.sun50iw9p1' -o -path '*/rg28xx/retroarch/*' \
       -o -path '*/dispconfigs/homlet-default.json' \) \
    -exec chown 0:0 {} + -exec chmod 0644 {} +
set_selinux u:object_r:vendor_file:s0 \
    "$VENDOR_ROOT"/bin/rg28xx-*.sh \
    "$VENDOR_ROOT/build.prop" \
    "$VENDOR_ROOT/lib/modules/mali_kbase.ko"
while IFS= read -r -d '' file; do
    set_selinux u:object_r:vendor_configs_file:s0 "$file"
done < <(find "$VENDOR_ROOT/etc" -type f \
    \( -name 'rg28xx-*' -o -name 'Anbernic_RG28XX_Controller.kl' -o -name 'ANBERNIC-keys.kl' \
       -o -name 'axp2202-pek.kl' -o -name 'gameconsole_unavailable_features.xml' \
       -o -name 'init.sun50iw9p1.rc' -o -name 'fstab.sun50iw9p1' -o -path '*/rg28xx/retroarch/*' \
       -o -path '*/dispconfigs/homlet-default.json' \) -print0)

sync
umount "$MNT_PRODUCT"; MOUNTED_PRODUCT=0
umount "$MNT_VENDOR"; MOUNTED_VENDOR=0
umount "$MNT_SYSTEM"; MOUNTED_SYSTEM=0
check_ext4 "$LOOP_PRODUCT"
check_ext4 "$LOOP_VENDOR"
check_ext4 "$LOOP_SYSTEM"
losetup -d "$LOOP_PRODUCT"; LOOP_PRODUCT=
losetup -d "$LOOP_VENDOR"; LOOP_VENDOR=
losetup -d "$LOOP_SYSTEM"; LOOP_SYSTEM=

echo "[6/10] Extracting the stock boot image for recovery"
python3 "$SCRIPT_DIR/rg28xx_image.py" extract-boot "$RAW" "$BOOT_OUTPUT" >/dev/null
BOOT_CREATED=1
BOOT_OUTPUT_DIR="$(dirname "$BOOT_OUTPUT")"
BOOT_OUTPUT_NAME="$(basename "$BOOT_OUTPUT")"
(
    cd "$BOOT_OUTPUT_DIR"
    sha256sum "$BOOT_OUTPUT_NAME" > "${BOOT_OUTPUT_NAME}.sha256"
)
BOOT_CHECKSUM_CREATED=1

echo "[7/10] Patching and installing Magisk $MAGISK_VERSION"
PATCHED_BOOT="$WORK/magisk-patched.img"
"$SCRIPT_DIR/patch_magisk_boot.sh" "$MAGISK_APK" "$BOOT_OUTPUT" "$PATCHED_BOOT"
python3 "$SCRIPT_DIR/rg28xx_image.py" replace-boot "$RAW" "$PATCHED_BOOT" >/dev/null
python3 "$SCRIPT_DIR/rg28xx_image.py" extract-boot "$RAW" "$MAGISK_BOOT_OUTPUT" >/dev/null
MAGISK_BOOT_CREATED=1
MAGISK_BOOT_OUTPUT_DIR="$(dirname "$MAGISK_BOOT_OUTPUT")"
MAGISK_BOOT_OUTPUT_NAME="$(basename "$MAGISK_BOOT_OUTPUT")"
(
    cd "$MAGISK_BOOT_OUTPUT_DIR"
    sha256sum "$MAGISK_BOOT_OUTPUT_NAME" > "${MAGISK_BOOT_OUTPUT_NAME}.sha256"
)
MAGISK_BOOT_CHECKSUM_CREATED=1

echo "[8/10] Validating the full native startup layout"
LOOP_USERDATA="$(losetup --find --show --offset 3510632448 --sizelimit 8589934592 "$RAW")"
check_ext4 "$LOOP_USERDATA"
if [ -n "$STORAGE_INIT" ]; then
    resize2fs "$LOOP_USERDATA" 496M
    check_ext4 "$LOOP_USERDATA"
fi
losetup -d "$LOOP_USERDATA"; LOOP_USERDATA=
VERIFY_STORAGE_ARGS=()
if [ -n "$STORAGE_INIT" ]; then
    python3 "$SCRIPT_DIR/compact_rg28xx_image.py" --image "$RAW" \
        --helper "$STORAGE_INIT" --stock-boot "$BOOT_OUTPUT" \
        --magisk-boot "$MAGISK_BOOT_OUTPUT" --manifest "$BOARD_MANIFEST"
    (cd "$BOOT_OUTPUT_DIR" && sha256sum "$BOOT_OUTPUT_NAME" > "${BOOT_OUTPUT_NAME}.sha256")
    (cd "$MAGISK_BOOT_OUTPUT_DIR" && sha256sum "$MAGISK_BOOT_OUTPUT_NAME" > "${MAGISK_BOOT_OUTPUT_NAME}.sha256")
    VERIFY_STORAGE_ARGS=(--storage-init "$STORAGE_INIT")
else
    python3 "$SCRIPT_DIR/rg28xx_image.py" record-full-layout "$RAW" \
        --manifest "$BOARD_MANIFEST" >/dev/null
fi
python3 "$SCRIPT_DIR/verify_rg28xx_image.py" \
    --image "$RAW" "${VERIFY_STORAGE_ARGS[@]}" \
    --kernel-image "$KERNEL_IMAGE" \
    --kernel-dtb "$KERNEL_DTB" \
    --mali-module "$MALI_MODULE" \
    --repo-root "$REPO_ROOT" \
    --work-dir "$RAW_VERIFY" \
    --output "$VERIFICATION_PARTIAL" >/dev/null
python3 "$SCRIPT_DIR/validate_verification_report.py" "$VERIFICATION_PARTIAL"
mv "$VERIFICATION_PARTIAL" "$VERIFICATION_OUTPUT"

echo "[9/10] Compressing the flashable image"
gzip -n -9 -c "$RAW" > "$PARTIAL_OUTPUT"
mv "$PARTIAL_OUTPUT" "$OUTPUT"
OUTPUT_CREATED=1

echo "[10/10] Writing checksum and board manifest"
python3 "$SCRIPT_DIR/rg28xx_image.py" finalize-manifest \
    --board-manifest "$BOARD_MANIFEST" \
    --source-image "$BASE_IMAGE" \
    --output-image "$OUTPUT" \
    --boot-image "$BOOT_OUTPUT" \
    --magisk-boot "$MAGISK_BOOT_OUTPUT" \
    --magisk-apk "$MAGISK_APK" \
    --magisk-version "$MAGISK_VERSION" \
    --manifest "$MANIFEST_OUTPUT" >/dev/null
MANIFEST_CREATED=1
OUTPUT_DIR="$(dirname "$OUTPUT")"
OUTPUT_NAME="$(basename "$OUTPUT")"
(
    cd "$OUTPUT_DIR"
    sha256sum "$OUTPUT_NAME" > "${OUTPUT_NAME}.sha256"
)
CHECKSUM_CREATED=1
BUILD_COMPLETE=1

echo "Created: $OUTPUT"
echo "Checksum: $CHECKSUM_OUTPUT"
echo "Manifest: $MANIFEST_OUTPUT"
echo "Stock boot: $BOOT_OUTPUT"
echo "Stock boot checksum: $BOOT_CHECKSUM_OUTPUT"
echo "Magisk boot: $MAGISK_BOOT_OUTPUT"
echo "Magisk boot checksum: $MAGISK_BOOT_CHECKSUM_OUTPUT"
echo "Verification: $VERIFICATION_OUTPUT"
