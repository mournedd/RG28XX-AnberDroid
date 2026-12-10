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
import json
import io
import struct
from pathlib import Path
import re
import subprocess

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
    record_full_layout,
    verify_android_layout,
    ext4_filesystem_bytes,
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


def verify_image(
    image: Path,
    kernel_image: Path,
    kernel_dtb: Path,
    mali_module: Path,
    repo_root: Path,
    work_dir: Path,
    storage_init: Path | None = None,
) -> dict[str, object]:
    if storage_init is None and image.stat().st_size != EXPECTED_RAW_BYTES:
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
        partitions_layout = verify_android_layout(stream, allow_compact_userdata=storage_init is not None)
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
    overlay_root = repo_root / "devices/rg28xx/vendor"
    overlay_files = sorted(path for path in overlay_root.rglob("*") if path.is_file())
    for path in overlay_files:
        relative = "/" + str(path.relative_to(overlay_root))
        is_script = relative.startswith("/bin/")
        checks.append(("appfs", relative,
                       "u:object_r:vendor_file:s0" if is_script else "u:object_r:vendor_configs_file:s0",
                       "0755" if is_script else "0644"))
        if mounted_read(partitions["appfs"], relative) != path.read_bytes():
            raise PortError(f"installed overlay differs from source: {relative}")
    keymint_rc = mounted_read(partitions["appfs"], "/etc/init/android.hardware.security.keymint-service.rc")
    if keymint_rc:
        raise PortError("incompatible Android 12 KeyMint service is still enabled")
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
    for required in ("ro.sf.hwrotation=270", "ro.product.vendor.device=rg28xx"):
        if required not in properties.splitlines():
            raise PortError(f"finished vendor property missing: {required}")

    if storage_init is None:
        mount_report = record_full_layout(image)
    else:
        from compact_rg28xx_image import read_cpio, validate_gpt_pair, HEAD, TAIL, MIN_CARD_BYTES
        validate_gpt_pair(image)
        entries = {n: d for n, _, d, _ in read_cpio(gzip.decompress(boot.ramdisk))}
        if entries.get('init') != storage_init.read_bytes() or not entries.get('init.rg28xx-next'):
            raise PortError('compact image lacks the exact early storage init or next init')
        native_head = entries.get('rg28xx-storage/native-head', b'')
        native_tail = entries.get('rg28xx-storage/native-tail', b'')
        if len(native_head) != HEAD or len(native_tail) != TAIL:
            raise PortError('compact image lacks native GPT restoration templates')
        verify_android_layout(io.BytesIO(native_head))
        if struct.unpack_from('<Q', native_head, 544)[0] != EXPECTED_RAW_BYTES // 512 - 1:
            raise PortError('restoration template does not point at native backup GPT')
        with image.open('rb') as stream:
            if stream.read(HEAD) != entries.get('rg28xx-storage/compact-head'):
                raise PortError('compact GPT does not match early init template')
            filesystem_bytes = ext4_filesystem_bytes(stream, EXPECTED_PARTITIONS[-1][1])
        if not 0 < filesystem_bytes <= partitions_layout[-1]['bytes'] == 512 * 1024 * 1024:
            raise PortError('compact filesystem does not fit the seed partition')
        mount_report = {
            'partitions': partitions_layout, 'raw_image_bytes': image.stat().st_size,
            'userdata_filesystem_bytes': filesystem_bytes,
            'userdata_partition_bytes': partitions_layout[-1]['bytes'],
            'compacted_userdata': True, 'startup_layout': 'rg28xx-pre-handoff-restore-v1',
            'minimum_card_bytes': MIN_CARD_BYTES,
            'storage_init_sha256': hashlib.sha256(storage_init.read_bytes()).hexdigest(),
        }
        from verify_storage_runtime import verify_storage_runtime
        mount_report['storage_runtime_checks'] = verify_storage_runtime(
            image, partitions['rootfs'], partitions['appfs'], native_head, native_tail)
        if mount_report['storage_runtime_checks']['android_tune2fs_filesystem_bytes'] != filesystem_bytes:
            raise PortError('Android and host filesystem geometry checks disagree')
    mount_report.update(
        {
            "status": "PASS",
            "boot_kernel_matches_source": True,
            "both_dtb_consumers_match": True,
            "mounted_file_checks": checked_files,
            "source_kernel_sha256": hashlib.sha256(source_kernel).hexdigest(),
            "source_kernel_dtb_sha256": hashlib.sha256(source_dtb).hexdigest(),
            "source_mali_sha256": hashlib.sha256(source_mali).hexdigest(),
            "partition_images_used_for_debugfs": [str(path) for path in partitions.values()],
        }
    )
    return mount_report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--storage-init", type=Path)
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--kernel-image", required=True, type=Path)
    parser.add_argument("--kernel-dtb", required=True, type=Path)
    parser.add_argument("--mali-module", required=True, type=Path)
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--work-dir", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = verify_image(
            args.image,
            args.kernel_image,
            args.kernel_dtb,
            args.mali_module,
            args.repo_root.resolve(),
            args.work_dir,
            args.storage_init,
        )
    except (OSError, PortError, subprocess.CalledProcessError) as error:
        parser.exit(2, f"ERROR: {error}\n")
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
