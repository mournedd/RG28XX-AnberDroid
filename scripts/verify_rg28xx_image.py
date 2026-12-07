#!/usr/bin/env python3
"""Independently inspect a completed RG28XX raw image without building it.

This performs small, bounded reads of the GPT, boot partition, sunxi-package,
and ext4 directories/files. It does not mount or alter the image, decompress
all userdata, or require a complete partition in memory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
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
)


def mounted_read(root: Path, relative: str) -> bytes:
    result = subprocess.run(
        ["debugfs", "-R", f"cat {relative}", str(root)],
        check=True,
        capture_output=True,
    )
    return result.stdout


def mounted_stat(root: Path, relative: str) -> dict[str, object]:
    result = subprocess.run(
        ["debugfs", "-R", f"stat {relative}", str(root)],
        check=True,
        capture_output=True,
        text=True,
    )
    values = {"output": result.stdout}
    for key, expected in (
        ("uid", "Uid: 0/"),
        ("gid", "Gid: 0/"),
        ("selinux", "u:object_r:"),
    ):
        values[key] = expected in result.stdout
    return values


def verify_image(
    image: Path,
    kernel_dtb: Path,
    mali_module: Path,
    repo_root: Path,
    work_dir: Path,
) -> dict[str, object]:
    if image.stat().st_size != EXPECTED_RAW_BYTES:
        raise PortError(f"unexpected raw image size: {image.stat().st_size}")
    source_dtb = kernel_dtb.read_bytes()
    source_mali = mali_module.read_bytes()
    if not source_mali:
        raise PortError("empty source-built Mali module")

    with image.open("rb") as stream:
        verify_android_layout(stream)
        stream.seek(BOOT_OFFSET)
        boot = BootImage(stream.read(BOOT_SIZE))
        stream.seek(BOOT_PACKAGE_OFFSET)
        package = SunxiPackage(stream.read(BOOT_PACKAGE_SIZE))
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
        ("appfs", "/etc/dispconfigs/homlet-default.json", "vendor_configs_file", "0644"),
        ("appfs", "/build.prop", "vendor_file", "0644"),
        ("appfs", "/lib/modules/mali_kbase.ko", "vendor_file", "0644"),
        ("UDISK", "/app/RG28XXHome/RG28XXHome.apk", "system_file", "0644"),
    ]
    checked_files = []
    for partition, relative, context, mode in checks:
        stat_result = mounted_stat(partitions[partition], relative)
        if not all(stat_result[key] for key in ("uid", "gid", "selinux")):
            raise PortError(f"missing root ownership or SELinux context on {relative}")
        data = mounted_read(partitions[partition], relative)
        if partition == "appfs" and relative.endswith("mali_kbase.ko"):
            if data != source_mali:
                raise PortError("installed Mali module differs from the source-built module")
        if not context.encode() in stat_result["output"].encode():
            raise PortError(f"unexpected SELinux context on {relative}: {stat_result['output']}")
        mode_text = stat_result["output"]
        if f"Mode: {mode}" not in mode_text:
            raise PortError(f"unexpected mode on {relative}")
        checked_files.append(relative)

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

    mount_report = record_full_layout(image)
    mount_report.update(
        {
            "status": "PASS",
            "both_dtb_consumers_match": True,
            "mounted_file_checks": checked_files,
            "source_kernel_dtb_sha256": hashlib.sha256(source_dtb).hexdigest(),
            "source_mali_sha256": hashlib.sha256(source_mali).hexdigest(),
            "partition_images_used_for_debugfs": [str(path) for path in partitions.values()],
        }
    )
    return mount_report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--kernel-dtb", required=True, type=Path)
    parser.add_argument("--mali-module", required=True, type=Path)
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--work-dir", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = verify_image(
            args.image,
            args.kernel_dtb,
            args.mali_module,
            args.repo_root.resolve(),
            args.work_dir,
        )
    except (OSError, PortError, subprocess.CalledProcessError) as error:
        parser.exit(2, f"ERROR: {error}\n")
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
