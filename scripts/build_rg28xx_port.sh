#!/usr/bin/env bash
# Build a flashable RG28XX Andr36oid image from an unmodified complete image.
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: sudo scripts/build_rg28xx_port.sh --launcher-apk APK --kernel-image KERNEL.gz --kernel-dtb RG28XX.dtb --mali-module mali_kbase.ko BASE_IMAGE RG28XX_FIRMWARE OUTPUT.img.gz

BASE_IMAGE may be a raw .img or gzip-compressed .img.gz using the Andr36oid
eight-partition layout. RG28XX_FIRMWARE should be an RG28XX stock raw image;
only boot0, U-Boot and battery artwork are retained from it. The kernel, both
DTB copies, and the matching Mali module must be supplied by the source build.
Alpha.7: no Magisk. The image ships the stock (source-built) boot image only;
see MAGISK.md. It preserves
the complete V43 GPT and 8 GiB userdata partition required by native startup.

With --compact-userdata-mib MIB (512-8192, multiple of 32) the build instead
produces the opt-in compact variant described in COMPACT.md: the native
handoff's userdata minimum is patched to match, userdata is shrunk to MIB,
and the GPT ends at the compacted userdata. Compact images still require a
physical card of at least 12 GB.

With --adaptive-boot --adaptive-boot-env BINARY the build instead produces
the opt-in Adaptive Boot variant described in ADAPTIVE_BOOT.md: the DTB is
normalised to the safe (true-stock timing) variant, the profile bundle is
installed into /vendor/etc/adaptive-boot, the compiled Mini-OS binary
(BINARY, built from adaptive-boot/src/) becomes the boot ramdisk's
first-stage /init (the native init is preserved as /init.android) and is
also installed as /vendor/bin/adaptive-boot-env, and the env partition is
seeded with the disarmed, locked-safe-variant state. Without the flag the
build is unchanged in every byte.
EOF
}

USE_DONOR_KERNEL=0
COMPACT_USERDATA_MIB=
ADAPTIVE_BOOT=0
ADAPTIVE_BOOT_ENV=
LAUNCHER_APK=
KERNEL_IMAGE=
KERNEL_DTB=
MALI_MODULE=
while [ "$#" -gt 0 ]; do
    case "$1" in
        --use-donor-kernel)
            USE_DONOR_KERNEL=1
            shift
            ;;
        --adaptive-boot)
            ADAPTIVE_BOOT=1
            shift
            ;;
        --adaptive-boot-env)
            [ "$#" -ge 2 ] || { echo "ERROR: --adaptive-boot-env requires a path" >&2; exit 2; }
            ADAPTIVE_BOOT_ENV="$(realpath "$2")"
            shift 2
            ;;
        --compact-userdata-mib)
            [ "$#" -ge 2 ] || { echo "ERROR: --compact-userdata-mib requires a size in MiB" >&2; exit 2; }
            COMPACT_USERDATA_MIB="$2"
            shift 2
            ;;
        --launcher-apk)
            [ "$#" -ge 2 ] || { echo "ERROR: --launcher-apk requires a path" >&2; exit 2; }
            LAUNCHER_APK="$(realpath "$2")"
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
VERIFICATION_OUTPUT="${OUTPUT%.img.gz}.verification.json"
VERIFICATION_PARTIAL="${VERIFICATION_OUTPUT}.partial.$$"
BOOTLOGO="$REPO_ROOT/assets/boot/rg28xx-anberdroid-bootlogo.bmp"
ADAPTIVE_PROFILE="$REPO_ROOT/adaptive-boot/profiles/rg28xx.json"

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
if [ "$ADAPTIVE_BOOT" = 1 ]; then
    if [ -z "$ADAPTIVE_BOOT_ENV" ] || [ ! -f "$ADAPTIVE_BOOT_ENV" ]; then
        echo "ERROR: --adaptive-boot requires a compiled Mini-OS/helper binary via --adaptive-boot-env (see adaptive-boot/src/build.sh)" >&2
        exit 2
    fi
    if [ ! -f "$ADAPTIVE_PROFILE" ]; then
        echo "ERROR: adaptive-boot profile is missing: $ADAPTIVE_PROFILE" >&2
        exit 2
    fi
    if ! python3 -c 'import sys; sys.exit(0 if open(sys.argv[1], "rb").read(4) == b"\x7fELF" else 1)' "$ADAPTIVE_BOOT_ENV"; then
        echo "ERROR: --adaptive-boot-env is not an ELF binary: $ADAPTIVE_BOOT_ENV" >&2
        exit 2
    fi
fi
if [ -n "$COMPACT_USERDATA_MIB" ]; then
    case "$COMPACT_USERDATA_MIB" in
        ''|*[!0-9]*)
            echo "ERROR: --compact-userdata-mib must be a whole number of MiB" >&2
            exit 2
            ;;
    esac
    if [ "$COMPACT_USERDATA_MIB" -lt 512 ] || [ "$COMPACT_USERDATA_MIB" -gt 8192 ] \
        || [ $((COMPACT_USERDATA_MIB % 32)) -ne 0 ]; then
        echo "ERROR: --compact-userdata-mib must be a multiple of 32 between 512 and 8192" >&2
        exit 2
    fi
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
    "$BOOT_CHECKSUM_OUTPUT" \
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

echo "[1/9] Validating repository port files"
python3 "$SCRIPT_DIR/rg28xx_image.py" validate-tree --repo-root "$REPO_ROOT" >/dev/null

echo "[2/9] Inflating the base image as a sparse raw file"
python3 "$SCRIPT_DIR/rg28xx_image.py" inflate-sparse "$BASE_IMAGE" "$RAW" >/dev/null

if [ "$ADAPTIVE_BOOT" = 1 ]; then
    echo "[2b/9] Adaptive Boot: normalising the DTB to the safe variant"
    python3 "$SCRIPT_DIR/adaptive_boot.py" safe-dtb "$KERNEL_DTB" \
        --profile "$ADAPTIVE_PROFILE" \
        --output "$WORK/rg28xx-adaptive-safe.dtb" >/dev/null
    KERNEL_DTB="$WORK/rg28xx-adaptive-safe.dtb"
fi

echo "[3/9] Installing RG28XX firmware plus source-built kernel and DTB"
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

if [ -n "$COMPACT_USERDATA_MIB" ]; then
    echo "[3b/9] Patching the native handoff for a ${COMPACT_USERDATA_MIB} MiB userdata (compact variant, see COMPACT.md)"
    python3 "$SCRIPT_DIR/rg28xx_image.py" extract-boot "$RAW" "$WORK/boot-before-compact.img" >/dev/null
    python3 "$SCRIPT_DIR/rg28xx_image.py" patch-compact-boot \
        "$WORK/boot-before-compact.img" "$WORK/boot-compact.img" \
        --min-userdata-mib "$COMPACT_USERDATA_MIB" \
        --manifest "$BOARD_MANIFEST" >/dev/null
    python3 "$SCRIPT_DIR/rg28xx_image.py" replace-boot "$RAW" "$WORK/boot-compact.img" >/dev/null
fi

if [ "$ADAPTIVE_BOOT" = 1 ]; then
    echo "[3c/9] Adaptive Boot: Mini-OS ramdisk, profile bundle, env seed"
    # Mini-OS first stage (after any compact patch, which edits the
    # native /init this step renames to /init.android).
    python3 "$SCRIPT_DIR/rg28xx_image.py" extract-boot "$RAW" "$WORK/boot-before-adaptive.img" >/dev/null
    python3 "$SCRIPT_DIR/adaptive_boot.py" patch-minios "$WORK/boot-before-adaptive.img" \
        --minios "$ADAPTIVE_BOOT_ENV" --output "$WORK/boot-adaptive.img" >/dev/null
    python3 "$SCRIPT_DIR/rg28xx_image.py" replace-boot "$RAW" "$WORK/boot-adaptive.img" >/dev/null
    # Profile bundle (derived from the image's own package + DTB).
    python3 "$SCRIPT_DIR/adaptive_boot.py" build-bundle "$RAW" \
        --profile "$ADAPTIVE_PROFILE" --out-dir "$WORK/adaptive-bundle" >/dev/null
    python3 "$SCRIPT_DIR/adaptive_boot.py" verify-bundle "$WORK/adaptive-bundle" \
        --profile "$ADAPTIVE_PROFILE" >/dev/null
    cp "$WORK/adaptive-bundle/bundle-manifest.json" "$WORK/adaptive-boot-manifest.json"
    # Env seed: disarmed, safe variant locked (arming is a separate,
    # deliberate host step on a finished image -- see ADAPTIVE_BOOT.md).
    python3 "$SCRIPT_DIR/adaptive_boot.py" seed-env "$RAW" \
        --profile "$ADAPTIVE_PROFILE" >/dev/null
fi

echo "[4/9] Mounting Android system, vendor, and product"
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

echo "[5/9] Applying the RG28XX Android hardware overlay"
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
mkdir -p "$VENDOR_ROOT/lib/modules"
cp "$MALI_MODULE" "$VENDOR_ROOT/lib/modules/mali_kbase.ko"
chown 0:0 "$VENDOR_ROOT/lib/modules/mali_kbase.ko"
chmod 0644 "$VENDOR_ROOT/lib/modules/mali_kbase.ko"
mkdir -p "$VENDOR_ROOT/etc/rg28xx/retroarch"
cp "$REPO_ROOT/configs/retroarch/retroarch.cfg" \
    "$REPO_ROOT/configs/retroarch/Anbernic_RG28XX_Controller.cfg" \
    "$VENDOR_ROOT/etc/rg28xx/retroarch/"

if [ "$ADAPTIVE_BOOT" = 1 ]; then
    echo "[5b/9] Adaptive Boot: installing bundle, helper and Android-side pieces"
    mkdir -p "$VENDOR_ROOT/etc/adaptive-boot"
    cp -a "$WORK/adaptive-bundle/." "$VENDOR_ROOT/etc/adaptive-boot/"
    cp "$ADAPTIVE_BOOT_ENV" "$VENDOR_ROOT/bin/adaptive-boot-env"
    cp "$REPO_ROOT/adaptive-boot/android/adaptive-boot-probe.sh" \
       "$REPO_ROOT/adaptive-boot/android/adaptive-boot-lockin.sh" \
       "$VENDOR_ROOT/bin/"
    cp "$REPO_ROOT/adaptive-boot/android/adaptive-boot.rc" "$VENDOR_ROOT/etc/init/"
    chown 0:0 "$VENDOR_ROOT/bin/adaptive-boot-env" \
        "$VENDOR_ROOT/bin/adaptive-boot-probe.sh" \
        "$VENDOR_ROOT/bin/adaptive-boot-lockin.sh" \
        "$VENDOR_ROOT/etc/init/adaptive-boot.rc"
    chmod 0755 "$VENDOR_ROOT/bin/adaptive-boot-env" \
        "$VENDOR_ROOT/bin/adaptive-boot-probe.sh" \
        "$VENDOR_ROOT/bin/adaptive-boot-lockin.sh"
    chmod 0644 "$VENDOR_ROOT/etc/init/adaptive-boot.rc"
    find "$VENDOR_ROOT/etc/adaptive-boot" -type f -exec chown 0:0 {} + -exec chmod 0644 {} +
    set_selinux u:object_r:vendor_file:s0 \
        "$VENDOR_ROOT/bin/adaptive-boot-env" \
        "$VENDOR_ROOT/bin/adaptive-boot-probe.sh" \
        "$VENDOR_ROOT/bin/adaptive-boot-lockin.sh"
    while IFS= read -r -d '' file; do
        set_selinux u:object_r:vendor_configs_file:s0 "$file"
    done < <(find "$VENDOR_ROOT/etc/adaptive-boot" -type f -print0)
    set_selinux u:object_r:vendor_configs_file:s0 "$VENDOR_ROOT/etc/init/adaptive-boot.rc"
fi

mkdir -p "$PRODUCT_ROOT/app/RG28XXHome"
cp "$LAUNCHER_APK" "$PRODUCT_ROOT/app/RG28XXHome/RG28XXHome.apk"
chown 0:0 "$PRODUCT_ROOT/app/RG28XXHome" "$PRODUCT_ROOT/app/RG28XXHome/RG28XXHome.apk"
chmod 0755 "$PRODUCT_ROOT/app/RG28XXHome"
chmod 0644 "$PRODUCT_ROOT/app/RG28XXHome/RG28XXHome.apk"
set_selinux u:object_r:system_file:s0 \
    "$PRODUCT_ROOT/app/RG28XXHome" \
    "$PRODUCT_ROOT/app/RG28XXHome/RG28XXHome.apk"

python3 "$SCRIPT_DIR/rg28xx_image.py" patch-properties vendor "$VENDOR_ROOT/build.prop" >/dev/null
python3 "$SCRIPT_DIR/rg28xx_image.py" patch-properties system "$SYSTEM_ROOT/build.prop" >/dev/null
python3 "$SCRIPT_DIR/rg28xx_image.py" patch-properties product "$PRODUCT_ROOT/build.prop" >/dev/null
python3 "$SCRIPT_DIR/rg28xx_image.py" patch-vintf "$VENDOR_ROOT/etc/vintf/manifest.xml" >/dev/null
# Alpha.7: disable the donor's Android 12 keymint-service, which cannot link
# on Android 11 and crash-loops every 5 s (upstream fix, see
# scripts/apply_keymint_fix.py).
python3 "$SCRIPT_DIR/apply_keymint_fix.py" "$VENDOR_ROOT" >/dev/null
# Alpha.11: disable the donor boot animation's on-screen boot-log
# overlay (the "jumbled errors" on the panel in every hardware test
# so far) by redirecting its /dev/input Select-key scan to a
# nonexistent path in the staged libbootanimation.so. See
# scripts/apply_bootlog_fix.py and ALPHA11.md.
python3 "$SCRIPT_DIR/apply_bootlog_fix.py" "$SYSTEM_ROOT" >/dev/null
# Alpha.12: undeclare the org.lineageos.profiles feature so the
# donor's LineageSystemServer skips ProfileManagerService via its
# own feature gate. The service dereferences the (nonexistent)
# Wi-Fi manager at boot phase 550 and crash-loops system_server,
# which is why no build ever reached the launcher. See
# scripts/apply_profiles_fix.py and ALPHA12.md.
python3 "$SCRIPT_DIR/apply_profiles_fix.py" "$SYSTEM_ROOT" >/dev/null
# Alpha.12: install the boot animation re-authored at the panel's
# real 640x480 landscape geometry; the donor's is 720x480 and is
# cropped at the right edge on this panel. See
# scripts/apply_bootanimation_fix.py and ALPHA12.md.
python3 "$SCRIPT_DIR/apply_bootanimation_fix.py" "$SYSTEM_ROOT" \
    "$REPO_ROOT/assets/boot/rg28xx-bootanimation.zip" >/dev/null

chown 0:0 "$VENDOR_ROOT/build.prop"
chmod 0644 "$VENDOR_ROOT/build.prop"
find "$VENDOR_ROOT/bin" -maxdepth 1 -type f -name 'rg28xx-*.sh' -exec chown 0:0 {} +
find "$VENDOR_ROOT/bin" -maxdepth 1 -type f -name 'rg28xx-*.sh' -exec chmod 0755 {} +
find "$VENDOR_ROOT/etc" -type f \
    \( -name 'rg28xx-*' -o -name 'Anbernic_RG28XX_Controller.kl' -o -name 'ANBERNIC-keys.kl' \
       -o -name 'axp2202-pek.kl' -o -name 'gameconsole_unavailable_features.xml' \
       -o -name 'fstab.sun50iw9p1' -o -path '*/rg28xx/retroarch/*' \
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
       -o -name 'fstab.sun50iw9p1' -o -path '*/rg28xx/retroarch/*' \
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

echo "[6/9] Extracting the stock boot image"
python3 "$SCRIPT_DIR/rg28xx_image.py" extract-boot "$RAW" "$BOOT_OUTPUT" >/dev/null
BOOT_CREATED=1
BOOT_OUTPUT_DIR="$(dirname "$BOOT_OUTPUT")"
BOOT_OUTPUT_NAME="$(basename "$BOOT_OUTPUT")"
(
    cd "$BOOT_OUTPUT_DIR"
    sha256sum "$BOOT_OUTPUT_NAME" > "${BOOT_OUTPUT_NAME}.sha256"
)
BOOT_CHECKSUM_CREATED=1


if [ -n "$COMPACT_USERDATA_MIB" ]; then
    echo "[7/9] Shrinking userdata and validating the compact layout for the patched native handoff"
else
    echo "[7/9] Validating the full native startup layout"
fi
LOOP_USERDATA="$(losetup --find --show --offset 3510632448 --sizelimit 8589934592 "$RAW")"
check_ext4 "$LOOP_USERDATA"
if [ -n "$COMPACT_USERDATA_MIB" ]; then
    resize2fs "$LOOP_USERDATA" "${COMPACT_USERDATA_MIB}M"
    check_ext4 "$LOOP_USERDATA"
fi
losetup -d "$LOOP_USERDATA"; LOOP_USERDATA=
VERIFY_COMPACT_ARGS=()
if [ "$ADAPTIVE_BOOT" = 1 ]; then
    VERIFY_COMPACT_ARGS+=(--adaptive-boot)
    # Record the bundle manifest in the board manifest (finalised at
    # step 9) so a flagged build is identifiable from its manifest.
    python3 - "$BOARD_MANIFEST" "$WORK/adaptive-boot-manifest.json" <<'PY'
import json
import sys

board_path, bundle_path = sys.argv[1], sys.argv[2]
with open(board_path, encoding="utf-8") as fh:
    board = json.load(fh)
with open(bundle_path, encoding="utf-8") as fh:
    bundle = json.load(fh)
board["adaptive_boot"] = bundle
with open(board_path, "w", encoding="utf-8") as fh:
    json.dump(board, fh, indent=2)
    fh.write("\n")
PY
fi
if [ -n "$COMPACT_USERDATA_MIB" ]; then
    python3 "$SCRIPT_DIR/rg28xx_image.py" compact-userdata "$RAW" \
        --size-mib "$COMPACT_USERDATA_MIB" --manifest "$BOARD_MANIFEST" >/dev/null
    python3 "$SCRIPT_DIR/rg28xx_image.py" record-compact-layout "$RAW" \
        --manifest "$BOARD_MANIFEST" >/dev/null
    VERIFY_COMPACT_ARGS=(--allow-compact-userdata)
else
    python3 "$SCRIPT_DIR/rg28xx_image.py" record-full-layout "$RAW" \
        --manifest "$BOARD_MANIFEST" >/dev/null
fi
python3 "$SCRIPT_DIR/verify_rg28xx_image.py" \
    --image "$RAW" \
    --kernel-image "$KERNEL_IMAGE" \
    --kernel-dtb "$KERNEL_DTB" \
    --mali-module "$MALI_MODULE" \
    --repo-root "$REPO_ROOT" \
    --work-dir "$RAW_VERIFY" \
    --output "$VERIFICATION_PARTIAL" "${VERIFY_COMPACT_ARGS[@]}" >/dev/null
python3 "$SCRIPT_DIR/validate_verification_report.py" "$VERIFICATION_PARTIAL"
mv "$VERIFICATION_PARTIAL" "$VERIFICATION_OUTPUT"

echo "[8/9] Compressing the flashable image"
gzip -n -9 -c "$RAW" > "$PARTIAL_OUTPUT"
mv "$PARTIAL_OUTPUT" "$OUTPUT"
OUTPUT_CREATED=1

echo "[9/9] Writing checksum and board manifest"
python3 "$SCRIPT_DIR/rg28xx_image.py" finalize-manifest \
    --board-manifest "$BOARD_MANIFEST" \
    --source-image "$BASE_IMAGE" \
    --output-image "$OUTPUT" \
    --boot-image "$BOOT_OUTPUT" \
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
echo "Verification: $VERIFICATION_OUTPUT"

