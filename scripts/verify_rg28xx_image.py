#!/usr/bin/env python3
"""Independently inspect a completed RG28XX raw image without building it.

This performs small, bounded reads of the GPT, boot partition, sunxi-package,
and ext4 directories/files. It does not mount or alter the image, decompress
all userdata, or require a complete partition in memory.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import struct
import subprocess
import zipfile

from rg28xx_image import (
    BOOT_OFFSET,
    BOOT_PACKAGE_OFFSET,
    BOOT_PACKAGE_SIZE,
    BOOT_SIZE,
    EXPECTED_PARTITIONS,
    EXPECTED_RAW_BYTES,
    BootImage,
    PortError,
    SunxiPackage,
    parse_newc,
    record_compact_layout,
    record_full_layout,
    verify_android_layout,
)

from adaptive_boot import (
    ENV_DATA_SIZE,
    ENV_OFFSET,
    AdaptiveError,
    parse_env_blob,
    read_lcd_fields,
    state_from_env,
)


def eventhub_canonical_name(device_name: str) -> str:
    """Simulate AOSP's InputDeviceIdentifier::getCanonicalName().

    Duplicated from scripts/rg28xx_image.py (the two tools are
    standalone). EventHub probes usr/keylayout/<canonical>.kl in
    /odm, /vendor, /system order, where the canonical name
    replaces every character outside [0-9A-Za-z_-] with '_'. For
    "soc@03000000:gpio_keys" that is "soc_03000000_gpio_keys".
    """
    return "".join(
        ch
        if (ch.isascii() and (ch.isdigit() or ch.isalpha() or ch in "-_"))
        else "_"
        for ch in device_name
    )


def mounted_read(root: Path, relative: str) -> bytes:
    result = subprocess.run(
        ["debugfs", "-R", f"cat {relative}", str(root)],
        check=True,
        capture_output=True,
    )
    return result.stdout


def parse_debugfs_stat(
    output: str, expected_mode: str, expected_context: str, relative: str
) -> dict[str, object]:
    """Validate root-owned regular-file metadata emitted by debugfs stat."""
    # e2fsprogs prints, for example:
    # User:     0   Group:     0   Project:     0   Size: 239
    ownership = re.search(r"(?m)^User:\s*(\d+)\s+Group:\s*(\d+)(?:\s|$)", output)
    if not ownership:
        raise PortError("debugfs stat output is missing numeric user/group IDs")
    mode = re.search(r"(?m)^Inode:\s+\d+\s+Type:\s+regular\s+Mode:\s+(0[0-7]{3})\s", output)
    if not mode:
        raise PortError("debugfs stat output is missing a regular-file mode")
    if mode.group(1) != expected_mode:
        raise PortError(f"unexpected mode on {relative}: {mode.group(1)} (expected {expected_mode})")
    context = re.search(
        r'(?m)^\s*security\.selinux\s+\(\d+\)\s+=\s+"(u:[a-zA-Z0-9_]+:[a-zA-Z0-9_]+:s0(?::[0-9c.,]+)?)(?:\\000)?"\s*$',
        output,
    )
    if not context:
        raise PortError(f"missing valid SELinux context on {relative}: {output!r}")
    if context.group(1) != expected_context:
        raise PortError(f"unexpected SELinux context: {context.group(1)}")
    uid = int(ownership.group(1))
    gid = int(ownership.group(2))
    if uid != 0:
        raise PortError(f"non-root UID on {relative}: {uid}")
    if gid != 0:
        raise PortError(f"non-root GID on {relative}: {gid}")
    return {
        "uid": uid,
        "gid": gid,
        "mode": mode.group(1),
        "selinux": context.group(1),
        "output": output,
    }


def mounted_stat(root: Path, relative: str, mode: str, context: str) -> dict[str, object]:
    result = subprocess.run(
        ["debugfs", "-R", f"stat {relative}", str(root)],
        check=True,
        capture_output=True,
        text=True,
    )
    return parse_debugfs_stat(result.stdout, mode, context, relative)


def verify_adaptive_boot(
    image: Path,
    partitions: dict[str, Path],
    boot: BootImage,
    source_dtb: bytes,
) -> dict[str, object]:
    """Adaptive-boot checks (only for --adaptive-boot builds).

    Asserts the INTEGRATION.md contract on the finished image: the
    bundle is present and self-consistent, both DTB locations carry
    the safe variant the bundle declares, the env state is the
    disarmed locked default, and the ramdisk's first stage is the
    Mini-OS with the native init preserved as /init.android.
    """
    vendor = partitions["appfs"]
    manifest = json.loads(
        mounted_read(vendor, "/etc/adaptive-boot/bundle-manifest.json")
    )
    mounted_stat(
        vendor, "/etc/adaptive-boot/bundle-manifest.json",
        "0644", "u:object_r:vendor_configs_file:s0",
    )
    helper = mounted_read(vendor, "/bin/adaptive-boot-env")
    mounted_stat(
        vendor, "/bin/adaptive-boot-env",
        "0755", "u:object_r:vendor_file:s0",
    )
    if not helper.startswith(b"\x7fELF"):
        raise PortError("adaptive-boot-env in the finished image is not an ELF binary")
    profile = json.loads(
        mounted_read(vendor, "/etc/adaptive-boot/profiles/rg28xx.json")
    )
    if manifest.get("profile") != profile.get("id"):
        raise PortError("adaptive bundle manifest/profile mismatch")
    safe = manifest.get("safe_variant")
    variants = manifest.get("variants", {})
    if safe not in variants:
        raise PortError("adaptive bundle has no safe variant entry")
    if manifest.get("default_state") != "locked" or (
        manifest.get("default_locked_variant") != safe
    ):
        raise PortError("adaptive bundle does not default to locked safe variant")
    if manifest.get("env_helper_present") is not True:
        raise PortError("adaptive bundle claims no env helper is present")

    for variant_id, entry in variants.items():
        dtb = mounted_read(
            vendor, f"/etc/adaptive-boot/variants/{variant_id}/boot-dtb.bin"
        )
        package_data = mounted_read(
            vendor, f"/etc/adaptive-boot/variants/{variant_id}/sunxi-package.bin"
        )
        if hashlib.sha256(dtb).hexdigest() != entry["boot_dtb_sha256"]:
            raise PortError(f"adaptive variant {variant_id}: boot DTB hash mismatch")
        if hashlib.sha256(package_data).hexdigest() != entry["sunxi_package_sha256"]:
            raise PortError(f"adaptive variant {variant_id}: sunxi-package hash mismatch")
        if SunxiPackage(package_data).rg28xx_dtb() != dtb:
            raise PortError(
                f"adaptive variant {variant_id}: package DTB != boot DTB"
            )
        if read_lcd_fields(dtb) != entry["fields"]:
            raise PortError(f"adaptive variant {variant_id}: DTB fields != manifest")

    # The image's active configuration (both locations, already proven
    # equal to the source DTB above) must be the safe variant.
    if hashlib.sha256(source_dtb).hexdigest() != variants[safe]["boot_dtb_sha256"]:
        raise PortError("finished image's active DTB is not the safe variant")

    # Env state: the disarmed locked default, CRC-valid, in the
    # measured 128 KiB data area at the start of the env partition.
    with image.open("rb") as stream:
        stream.seek(ENV_OFFSET)
        env_blob = stream.read(ENV_DATA_SIZE)
    env = parse_env_blob(env_blob)
    state = state_from_env(env)
    if state is None:
        raise PortError("finished image has no adaptive_boot env state")
    if state["status"] != "locked" or state["locked_profile"] != safe \
            or state["current"] != safe or state["attempts"] != 0 \
            or state["candidates"]:
        raise PortError(f"finished image's adaptive env state is not disarmed/locked: {state}")

    # Ramdisk shape: /init is the Mini-OS (byte-identical to the
    # vendor helper -- one binary, two postings), /init.android is
    # the preserved native handoff init.
    import zlib as _zlib

    decompressor = _zlib.decompressobj(16 + _zlib.MAX_WBITS)
    cpio_data = decompressor.decompress(boot.ramdisk)
    if not decompressor.eof:
        raise PortError("boot ramdisk gzip member is truncated")
    entries = {entry["name"]: entry for entry in parse_newc(cpio_data)}
    if "init" not in entries or "init.android" not in entries:
        raise PortError("boot ramdisk lacks the Mini-OS /init + /init.android pair")
    if bytes(entries["init"]["body"]) != helper:
        raise PortError("ramdisk Mini-OS differs from the vendor adaptive-boot-env")
    if not bytes(entries["init.android"]["body"]).startswith(b"\x7fELF"):
        raise PortError("/init.android is not the native ELF init")

    return {
        "bundle_profile": manifest["profile"],
        "safe_variant": safe,
        "variants_verified": sorted(variants),
        "env_state": "locked",
        "env_locked_variant": safe,
        "minios_ramdisk": True,
        "env_helper_bytes": len(helper),
    }


def verify_image(
    image: Path,
    kernel_image: Path,
    kernel_dtb: Path,
    mali_module: Path,
    repo_root: Path,
    work_dir: Path,
    allow_compact_userdata: bool = False,
    adaptive_boot: bool = False,
) -> dict[str, object]:
    if allow_compact_userdata:
        if image.stat().st_size >= EXPECTED_RAW_BYTES:
            raise PortError(
                "compact verification expects an image smaller than the full "
                f"{EXPECTED_RAW_BYTES}-byte layout, found {image.stat().st_size}"
            )
    elif image.stat().st_size != EXPECTED_RAW_BYTES:
        raise PortError(f"unexpected raw image size: {image.stat().st_size}")
    source_kernel = kernel_image.read_bytes()
    try:
        unpacked_kernel = gzip.decompress(source_kernel)
    except (EOFError, OSError) as error:
        raise PortError("source-built kernel is not valid gzip data") from error
    if not unpacked_kernel:
        raise PortError("empty source-built kernel")
    source_dtb = kernel_dtb.read_bytes()
    source_mali = mali_module.read_bytes()
    if not source_mali:
        raise PortError("empty source-built Mali module")

    with image.open("rb") as stream:
        verify_android_layout(stream, allow_compact_userdata=allow_compact_userdata)
        stream.seek(BOOT_OFFSET)
        boot = BootImage(stream.read(BOOT_SIZE))
        stream.seek(BOOT_PACKAGE_OFFSET)
        package = SunxiPackage(stream.read(BOOT_PACKAGE_SIZE))
    if boot.kernel != source_kernel:
        raise PortError("Android boot does not contain the exact source-built kernel payload")
    if boot.dtb != source_dtb or package.rg28xx_dtb() != source_dtb:
        raise PortError("Android boot and U-Boot package do not contain the exact source DTB")

    work_dir.mkdir(parents=True, exist_ok=True)
    partitions: dict[str, Path] = {}
    for name, offset, size in EXPECTED_PARTITIONS:
        if name not in ("rootfs", "appfs", "UDISK"):
            continue
        destination = work_dir / f"{name}.img"
        with image.open("rb") as source, destination.open("wb") as target:
            source.seek(offset)
            target.truncate(size)
            source_offset = offset
            remaining = size
            while remaining:
                chunk = source.read(min(4 * 1024 * 1024, remaining))
                if not chunk:
                    raise PortError(f"truncated {name} partition")
                if chunk.count(0) != len(chunk):
                    target.seek(source_offset - offset)
                    target.write(chunk)
                source_offset += len(chunk)
                remaining -= len(chunk)
        partitions[name] = destination

    mount_roots = {"rootfs": "/system", "appfs": "/vendor", "UDISK": "/product"}
    checks = [
        (
            "appfs",
            "/etc/dispconfigs/homlet-default.json",
            "u:object_r:vendor_configs_file:s0",
            "0644",
        ),
        ("appfs", "/build.prop", "u:object_r:vendor_file:s0", "0644"),
        ("appfs", "/lib/modules/mali_kbase.ko", "u:object_r:vendor_file:s0", "0644"),
        ("UDISK", "/app/RG28XXHome/RG28XXHome.apk", "u:object_r:system_file:s0", "0644"),
    ]
    checked_files = []
    for partition, relative, context, mode in checks:
        stat_result = mounted_stat(partitions[partition], relative, mode, context)
        data = mounted_read(partitions[partition], relative)
        if partition == "appfs" and relative.endswith("mali_kbase.ko"):
            if data != source_mali:
                raise PortError("installed Mali module differs from the source-built module")
        checked_files.append(
            {
                "path": relative,
                "uid": stat_result["uid"],
                "gid": stat_result["gid"],
                "mode": stat_result["mode"],
                "selinux": stat_result["selinux"],
            }
        )

    config = json.loads(mounted_read(partitions["appfs"], "/etc/dispconfigs/homlet-default.json"))
    display = config["Display0"]
    if display["OverrideFramebufferSize"] != 0:
        raise PortError("finished vendor image still overrides physical framebuffer")
    if (display["FramebufferWidth"], display["FramebufferHeight"]) != (480, 640):
        raise PortError("finished vendor image has non-native framebuffer geometry")
    properties = mounted_read(partitions["appfs"], "/build.prop").decode()
    for required in (
        "ro.surface_flinger.primary_display_orientation=ORIENTATION_270",
        "ro.sf.lcd_density=280",
        "ro.product.vendor.device=rg28xx",
    ):
        if required not in properties.splitlines():
            raise PortError(f"finished vendor property missing: {required}")
    if any(line.startswith("ro.sf.hwrotation=") for line in properties.splitlines()):
        raise PortError("finished vendor properties still carry inert ro.sf.hwrotation")

    # Alpha.15/16: the gamepad keylayout Android actually loads
    # must be in the finished vendor image. EventHub selects by
    # evdev device name ("soc@03000000:gpio_keys") AFTER AOSP's
    # getCanonicalName() replaces every character outside
    # [0-9A-Za-z_-] with '_', so the probed file is
    # "soc_03000000_gpio_keys.kl" -- alpha.15 shipped only the
    # raw-name file and run #39 proved EventHub never probed it,
    # falling back to the donor's legacy-layout Generic.kl.
    # Assert the finished image the way EventHub performs the
    # lookup: simulate the derivation, then require the derived
    # file (and the raw-name copy kept beside it) to carry the
    # exact DTS maps. See ALPHA16.md workstream A.
    gamepad_device_name = "soc@03000000:gpio_keys"
    canonical_keylayout_name = eventhub_canonical_name(gamepad_device_name)
    if canonical_keylayout_name != "soc_03000000_gpio_keys":
        raise PortError(
            "EventHub canonical-name simulation drifted: "
            f"{gamepad_device_name!r} -> {canonical_keylayout_name!r}"
        )
    expected_image_keys = {
        304: "BUTTON_A",
        305: "BUTTON_B",
        306: "BUTTON_X",
        307: "BUTTON_Y",
        308: "BUTTON_L1",
        309: "BUTTON_R1",
        310: "BUTTON_SELECT",
        311: "BUTTON_START",
        312: "HOME",
        314: "BUTTON_L2",
        315: "BUTTON_R2",
        114: "VOLUME_DOWN",
        115: "VOLUME_UP",
    }
    for filename in (canonical_keylayout_name + ".kl", gamepad_device_name + ".kl"):
        keylayout_text = mounted_read(
            partitions["appfs"], f"/usr/keylayout/{filename}"
        ).decode()
        image_keys: dict[int, str] = {}
        image_axes: dict[int, str] = {}
        for line in keylayout_text.splitlines():
            fields = line.split()
            if len(fields) == 3 and fields[0] == "key":
                image_keys[int(fields[1], 0)] = fields[2]
            elif len(fields) == 3 and fields[0] == "axis":
                image_axes[int(fields[1], 0)] = fields[2]
        if image_keys != expected_image_keys:
            raise PortError(
                f"finished vendor image gamepad keylayout {filename} is "
                f"missing or drifted: {image_keys}"
            )
        if image_axes != {0x10: "HAT_X", 0x11: "HAT_Y"}:
            raise PortError(
                f"finished vendor image gamepad hat axes in {filename} "
                f"are missing or drifted: {image_axes}"
            )

    # Alpha.12: the org.lineageos.profiles feature must stay
    # undeclared in the finished system. If the donor's
    # org.lineageos.profiles.xml survives, LineageSystemServer
    # starts ProfileManagerService, which dereferences the absent
    # Wi-Fi manager at boot phase 550 and crash-loops
    # system_server -- the launcher is never reached (see
    # ALPHA12.md).
    permissions_listing = subprocess.run(
        ["debugfs", "-R", "ls /system/etc/permissions", str(partitions["rootfs"])],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    # Match whole directory entries only: apply_profiles_fix.py
    # leaves its audit backup org.lineageos.profiles.xml.orig in the
    # same directory (inert on-device -- Android's SystemConfig only
    # reads *.xml), and a plain substring test matches that backup
    # name and fails every correctly fixed image (run #35).
    if "org.lineageos.profiles.xml" in permissions_listing.split():
        raise PortError(
            "finished system still declares the org.lineageos.profiles "
            "feature (ProfileManagerService would start and crash-loop "
            "system_server)"
        )
    # Alpha.12: the installed boot animation must be the
    # re-authored 640x480 build; the donor's 720x480 animation is
    # cropped at the right edge on this panel (see ALPHA12.md).
    bootanimation = mounted_read(partitions["rootfs"], "/system/media/bootanimation.zip")
    with zipfile.ZipFile(io.BytesIO(bootanimation)) as archive:
        desc_line = (
            archive.read("desc.txt").decode("utf-8").strip().splitlines()[0].strip()
        )
        first_frame = archive.read("part0/00000.png")
    if desc_line != "640 480 24":
        raise PortError(
            f"finished boot animation has unexpected desc.txt geometry: {desc_line!r}"
        )
    frame_width, frame_height = struct.unpack_from(">II", first_frame, 16)
    if (frame_width, frame_height) != (640, 480):
        raise PortError(
            "finished boot animation frames are not 640x480: "
            f"{frame_width}x{frame_height}"
        )

    adaptive_report = None
    if adaptive_boot:
        adaptive_report = verify_adaptive_boot(image, partitions, boot, source_dtb)

    mount_report = (
        record_compact_layout(image)
        if allow_compact_userdata
        else record_full_layout(image)
    )
    if adaptive_report is not None:
        mount_report["adaptive_boot"] = adaptive_report
    mount_report.update(
        {
            "status": "PASS",
            "boot_kernel_matches_source": True,
            "both_dtb_consumers_match": True,
            "mounted_file_checks": checked_files,
            "profile_manager_feature_undeclared": True,
            "bootanimation_geometry": "640x480",
            "source_kernel_sha256": hashlib.sha256(source_kernel).hexdigest(),
            "source_kernel_dtb_sha256": hashlib.sha256(source_dtb).hexdigest(),
            "source_mali_sha256": hashlib.sha256(source_mali).hexdigest(),
            "partition_images_used_for_debugfs": [str(path) for path in partitions.values()],
        }
    )
    return mount_report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--kernel-image", required=True, type=Path)
    parser.add_argument("--kernel-dtb", required=True, type=Path)
    parser.add_argument("--mali-module", required=True, type=Path)
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--work-dir", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument(
        "--allow-compact-userdata",
        action="store_true",
        help="verify a compact image built with --compact-userdata-mib "
        "(patched native handoff, smaller userdata at the end of the image)",
    )
    parser.add_argument(
        "--adaptive-boot",
        action="store_true",
        help="also verify the adaptive-boot bundle, env state and "
        "Mini-OS ramdisk (only for builds made with --adaptive-boot)",
    )
    args = parser.parse_args()
    try:
        result = verify_image(
            args.image,
            args.kernel_image,
            args.kernel_dtb,
            args.mali_module,
            args.repo_root.resolve(),
            args.work_dir,
            allow_compact_userdata=args.allow_compact_userdata,
            adaptive_boot=args.adaptive_boot,
        )
    except (OSError, PortError, AdaptiveError, subprocess.CalledProcessError) as error:
        parser.exit(2, f"ERROR: {error}\n")
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
