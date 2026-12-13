#!/usr/bin/env python3
"""Board-level image tooling for the Andr36oid RG28XX port.

The RG34XX SP Android image and the RG28XX stock firmware share the
Allwinner H700 boot protocol, but their boot0, U-Boot package, device tree,
and rotated boot resources are board-specific.  This tool verifies those
boundaries before changing an image.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import xml.etree.ElementTree as ET
import zlib


SECTOR_SIZE = 512
BOOT0_OFFSET = 262_144
BOOT0_SIZE = 65_536
BOOT_PACKAGE_OFFSET = 16_793_600
BOOT_PACKAGE_SIZE = 1_310_720
RESOURCE_OFFSET = 171_966_464
RESOURCE_SIZE = 33_554_432
BOOT_OFFSET = 222_298_112
BOOT_SIZE = 67_108_864

EXPECTED_PARTITIONS = (
    ("Roms", 37_748_736, 134_217_728),
    ("boot-resource", RESOURCE_OFFSET, RESOURCE_SIZE),
    ("env", 205_520_896, 16_777_216),
    ("boot", BOOT_OFFSET, BOOT_SIZE),
    ("rootfs", 289_406_976, 2_147_483_648),
    ("appfs", 2_436_890_624, 536_870_912),
    ("UDISK", 2_973_761_536, 536_870_912),
    ("userdata", 3_510_632_448, 8_589_934_592),
)
MIN_USERDATA_BYTES = 512 * 1024 * 1024
EXPECTED_RAW_BYTES = 12_101_615_616
EXPECTED_BACKUP_GPT_LBA = EXPECTED_RAW_BYTES // SECTOR_SIZE - 1

KNOWN_DONOR_HASHES = {
    "boot0": "5defacaa2840dd31271c02138357465a41cf412b8b6ccf88bc616296c8834d05",
    "boot_package": "afc87289b6b913fb95cc431657cb8c5496f13f0cf69b91e37f1f8d890de5735f",
    "kernel": "b94efb27b3252f0915a650aa7db8a0337f24b506be4882730961fc9633c1a884",
    "bootlogo": "7907c80fa857a4c5ac05312f58e53ff094a37e038a99286decbf71e322eadd1d",
    "battery": "ad6cf8475773544e1c17607bc112d8e4792fff0e8287d9cbd71b05d6403882aa",
}

KNOWN_STOCK_HASHES = {
    "boot0": "8d66e173337cb56efee600c0f840fd59832f2a359c287c7f12b4743d8035888b",
    "boot_package": "5e786f05147e1550927a4ba87cd3add5a88eba71ee07ac60256a50ad4cf5ecf3",
    "kernel": "6443a34f0ab563b0d91b3bf1e4865b1852ae139916294404c2aa50489a3eb958",
    "dtb": "6660f087c3989d24a9df1a6cf5674f88d9855c573f7eea6c3812fde33c83717b",
    "battery_source": "ad6cf8475773544e1c17607bc112d8e4792fff0e8287d9cbd71b05d6403882aa",
}


class PortError(RuntimeError):
    """Raised when an input fails a port safety check."""


def align(value: int, alignment: int) -> int:
    return (value + alignment - 1) // alignment * alignment


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path, chunk_size: int = 16 * 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def eventhub_canonical_name(device_name: str) -> str:
    """Simulate AOSP's InputDeviceIdentifier::getCanonicalName().

    EventHub (Android 11 / LineageOS 18.1, frameworks/native
    libs/input/InputDevice.cpp) does not probe for a keylayout
    under the evdev device name verbatim: the canonical name
    replaces every character that is not [0-9A-Za-z_-] with '_',
    and getInputDeviceConfigurationFilePathByName() then probes
    /odm, /vendor and $ANDROID_ROOT (/system), in that order, for
    usr/keylayout/<canonical>.kl with access(R_OK). For the
    RG28XX gamepad ("soc@03000000:gpio_keys") the canonical name
    is "soc_03000000_gpio_keys" -- '@', ':' and '.' all become
    '_'. Alpha.15 shipped only the raw-name file; run #39 proved
    EventHub never probed it (see ALPHA16.md).
    """
    return "".join(
        ch
        if (ch.isascii() and (ch.isdigit() or ch.isalpha() or ch in "-_"))
        else "_"
        for ch in device_name
    )


def parse_keylayout_maps(text: str) -> tuple[dict[int, str], dict[int, str]]:
    """Parse the key/axis maps of an Android keylayout file."""
    keys: dict[int, str] = {}
    axes: dict[int, str] = {}
    for line in text.splitlines():
        fields = line.split()
        if len(fields) == 3 and fields[0] == "key":
            keys[int(fields[1], 0)] = fields[2]
        elif len(fields) == 3 and fields[0] == "axis":
            axes[int(fields[1], 0)] = fields[2]
    return keys, axes


class BootImage:
    """Parser/rebuilder for Android boot image header versions 0 through 2."""

    def __init__(self, data: bytes):
        if len(data) < 2_048 or data[:8] != b"ANDROID!":
            raise PortError("not an Android boot image")

        self.original = data
        self.kernel_size = struct.unpack_from("<I", data, 8)[0]
        self.ramdisk_size = struct.unpack_from("<I", data, 16)[0]
        self.second_size = struct.unpack_from("<I", data, 24)[0]
        self.page_size = struct.unpack_from("<I", data, 36)[0]
        self.header_version = struct.unpack_from("<I", data, 40)[0]

        if self.page_size not in (2_048, 4_096, 8_192, 16_384):
            raise PortError(f"unsupported boot page size: {self.page_size}")
        if self.header_version not in (0, 1, 2):
            raise PortError(f"unsupported boot header version: {self.header_version}")
        if len(data) < self.page_size:
            raise PortError("truncated boot header page")

        self.header = bytearray(data[: self.page_size])
        self.recovery_dtbo_size = 0
        self.dtb_size = 0
        if self.header_version >= 1:
            self.recovery_dtbo_size = struct.unpack_from("<I", data, 1_632)[0]
        if self.header_version >= 2:
            self.dtb_size = struct.unpack_from("<I", data, 1_648)[0]

        kernel_offset = self.page_size
        ramdisk_offset = kernel_offset + align(self.kernel_size, self.page_size)
        second_offset = ramdisk_offset + align(self.ramdisk_size, self.page_size)
        recovery_offset = second_offset + align(self.second_size, self.page_size)
        dtb_offset = recovery_offset + align(self.recovery_dtbo_size, self.page_size)
        end_offset = dtb_offset + align(self.dtb_size, self.page_size)
        if end_offset > len(data):
            raise PortError("boot image sections extend beyond the partition")

        self.kernel = data[kernel_offset : kernel_offset + self.kernel_size]
        self.ramdisk = data[ramdisk_offset : ramdisk_offset + self.ramdisk_size]
        self.second = data[second_offset : second_offset + self.second_size]
        self.recovery_dtbo = data[recovery_offset : recovery_offset + self.recovery_dtbo_size]
        self.dtb = data[dtb_offset : dtb_offset + self.dtb_size]

    @property
    def board_name(self) -> str:
        return bytes(self.header[48:64]).split(b"\0", 1)[0].decode("ascii", "replace")

    def _image_id(self) -> bytes:
        digest = hashlib.sha1()
        sections = [self.kernel, self.ramdisk, self.second]
        if self.header_version >= 1:
            sections.append(self.recovery_dtbo)
        if self.header_version >= 2:
            sections.append(self.dtb)
        for section in sections:
            digest.update(section)
            digest.update(struct.pack("<I", len(section)))
        return digest.digest()

    def build(self, partition_size: int | None = None) -> bytes:
        if self.header_version < 2 and self.dtb:
            raise PortError("a separate DTB requires Android boot header version 2")

        header = bytearray(self.header)
        struct.pack_into("<I", header, 8, len(self.kernel))
        struct.pack_into("<I", header, 16, len(self.ramdisk))
        struct.pack_into("<I", header, 24, len(self.second))
        if self.header_version >= 1:
            struct.pack_into("<I", header, 1_632, len(self.recovery_dtbo))
            recovery_offset = (
                self.page_size
                + align(len(self.kernel), self.page_size)
                + align(len(self.ramdisk), self.page_size)
                + align(len(self.second), self.page_size)
            )
            struct.pack_into("<Q", header, 1_636, recovery_offset if self.recovery_dtbo else 0)
        if self.header_version >= 2:
            struct.pack_into("<I", header, 1_648, len(self.dtb))
        header[576:608] = self._image_id() + bytes(12)

        output = bytearray(header)
        for section in (self.kernel, self.ramdisk, self.second):
            output.extend(section)
            output.extend(bytes(align(len(output), self.page_size) - len(output)))
        if self.header_version >= 1:
            output.extend(self.recovery_dtbo)
            output.extend(bytes(align(len(output), self.page_size) - len(output)))
        if self.header_version >= 2:
            output.extend(self.dtb)
            output.extend(bytes(align(len(output), self.page_size) - len(output)))

        if partition_size is not None:
            if len(output) > partition_size:
                raise PortError(
                    f"rebuilt boot image is {len(output)} bytes; partition is {partition_size} bytes"
                )
            output.extend(bytes(partition_size - len(output)))
        return bytes(output)

    def describe(self) -> dict[str, object]:
        return {
            "header_version": self.header_version,
            "page_size": self.page_size,
            "board_name": self.board_name,
            "kernel_bytes": len(self.kernel),
            "kernel_sha256": sha256_bytes(self.kernel),
            "ramdisk_bytes": len(self.ramdisk),
            "ramdisk_sha256": sha256_bytes(self.ramdisk),
            "dtb_bytes": len(self.dtb),
            "dtb_sha256": sha256_bytes(self.dtb) if self.dtb else None,
        }


class SunxiPackage:
    """Reader for the simple Allwinner ``sunxi-package`` item table."""

    ENTRY_STRIDE = 0x170
    NAME_OFFSET = 0x40
    INFO_OFFSET = 0x80
    CHECKSUM_OFFSET = 0x14
    CHECKSUM_STAMP = 0x5F0A6C39

    def __init__(self, data: bytes):
        if not data.startswith(b"sunxi-package"):
            raise PortError("donor boot package is not a sunxi-package")
        if len(data) % 4 or len(data) < self.NAME_OFFSET:
            raise PortError("sunxi-package length is invalid")
        item_count, declared_length = struct.unpack_from("<II", data, 0x20)
        if not 1 <= item_count <= 32 or declared_length != len(data):
            raise PortError("sunxi-package header geometry is invalid")
        stored_checksum = struct.unpack_from("<I", data, self.CHECKSUM_OFFSET)[0]
        checksum_input = bytearray(data)
        struct.pack_into(
            "<I", checksum_input, self.CHECKSUM_OFFSET, self.CHECKSUM_STAMP
        )
        calculated_checksum = sum(
            struct.unpack_from("<I", checksum_input, offset)[0]
            for offset in range(0, len(checksum_input), 4)
        ) & 0xFFFFFFFF
        if calculated_checksum != stored_checksum:
            raise PortError("sunxi-package additive checksum mismatch")
        self.data = data
        self.items: dict[str, bytes] = {}
        self.entries: dict[str, tuple[int, int, int]] = {}
        for index in range(item_count):
            name_offset = self.NAME_OFFSET + index * self.ENTRY_STRIDE
            info_offset = self.INFO_OFFSET + index * self.ENTRY_STRIDE
            if info_offset + 8 > len(data):
                break
            raw_name = data[name_offset : name_offset + 32].split(b"\0", 1)[0]
            if not raw_name:
                break
            try:
                name = raw_name.decode("ascii")
            except UnicodeDecodeError as error:
                raise PortError("invalid sunxi-package item name") from error
            offset, length = struct.unpack_from("<II", data, info_offset)
            if not length or offset + length > len(data):
                raise PortError(f"invalid sunxi-package range for {name}")
            if name in self.items:
                raise PortError(f"duplicate sunxi-package item: {name}")
            self.items[name] = data[offset : offset + length]
            self.entries[name] = (offset, length, info_offset)
        if "dtb" not in self.items:
            raise PortError("sunxi-package has no DTB item")

    def rg28xx_dtb(self) -> bytes:
        return validate_rg28xx_dtb(self.items["dtb"], require_model_name=True)

    def replace_dtb(self, dtb: bytes) -> bytes:
        """Replace the packaged FDT without moving any following firmware item."""

        payload = validate_rg28xx_dtb(dtb, require_model_name=True)
        offset, old_length, info_offset = self.entries["dtb"]
        following = [entry[0] for name, entry in self.entries.items() if name != "dtb" and entry[0] > offset]
        capacity = (min(following) if following else len(self.data)) - offset
        if len(payload) > capacity:
            raise PortError(
                f"source-built DTB is {len(payload)} bytes but the sunxi-package slot is {capacity} bytes"
            )
        output = bytearray(self.data)
        output[offset : offset + len(payload)] = payload
        if len(payload) < old_length:
            output[offset + len(payload) : offset + old_length] = bytes(old_length - len(payload))
        struct.pack_into("<I", output, info_offset + 4, len(payload))
        struct.pack_into(
            "<I", output, self.CHECKSUM_OFFSET, self.CHECKSUM_STAMP
        )
        checksum = sum(
            struct.unpack_from("<I", output, word_offset)[0]
            for word_offset in range(0, len(output), 4)
        ) & 0xFFFFFFFF
        struct.pack_into("<I", output, self.CHECKSUM_OFFSET, checksum)
        rebuilt = SunxiPackage(bytes(output))
        if rebuilt.rg28xx_dtb() != payload:
            raise PortError("source-built DTB did not survive sunxi-package replacement")
        return bytes(output)


def validate_rg28xx_dtb(
    dtb: bytes, *, require_model_name: bool = False, allow_padding: bool = False
) -> bytes:
    if len(dtb) < 40 or dtb[:4] != b"\xd0\r\xfe\xed":
        raise PortError("donor DTB has no flattened-device-tree header")
    declared_size = struct.unpack_from(">I", dtb, 4)[0]
    if declared_size > len(dtb) or (declared_size != len(dtb) and not allow_padding):
        raise PortError("donor DTB size does not match its header")
    payload = dtb[:declared_size]
    if require_model_name and b"Anbernic RG28XX" not in payload:
        raise PortError("donor DTB does not identify an Anbernic RG28XX")
    if not require_model_name and not any(
        marker in payload for marker in (b"Anbernic RG28XX", b"ANBERNIC-keys")
    ):
        raise PortError("stock DTB has no RG28XX board marker")
    if b"fog_fj035fhd05_v1" not in payload:
        raise PortError("donor DTB does not contain the RG28XX panel configuration")
    return payload


def validate_rg28xx_kernel(kernel: bytes) -> bytes:
    try:
        unpacked = gzip.decompress(kernel) if kernel.startswith(b"\x1f\x8b") else kernel
    except (EOFError, OSError) as error:
        raise PortError("stock RG28XX kernel is not valid gzip data") from error
    required = (
        b"binder.devices",
        b"ashmem: initialized",
        b"fog_fj035fhd05_v1",
    )
    missing = [marker.decode("ascii") for marker in required if marker not in unpacked]
    if missing:
        raise PortError(f"stock RG28XX kernel lacks required support: {', '.join(missing)}")
    return kernel


def parse_gpt(stream) -> list[dict[str, object]]:
    stream.seek(SECTOR_SIZE)
    header = stream.read(92)
    if len(header) != 92 or header[:8] != b"EFI PART":
        raise PortError("missing primary GPT header")
    header_size = struct.unpack_from("<I", header, 12)[0]
    header_crc = struct.unpack_from("<I", header, 16)[0]
    if not 92 <= header_size <= SECTOR_SIZE:
        raise PortError("invalid GPT header size")
    full_header = bytearray(header[:header_size])
    full_header[16:20] = bytes(4)
    if zlib.crc32(full_header) & 0xFFFFFFFF != header_crc:
        raise PortError("primary GPT header CRC mismatch")

    table_lba, entry_count, entry_size, table_crc = struct.unpack_from("<QIII", header, 72)
    if not 1 <= entry_count <= 256 or not 128 <= entry_size <= 1_024:
        raise PortError("unsupported GPT entry table geometry")
    stream.seek(table_lba * SECTOR_SIZE)
    table = stream.read(entry_count * entry_size)
    if len(table) != entry_count * entry_size:
        raise PortError("truncated GPT entry table")
    if zlib.crc32(table) & 0xFFFFFFFF != table_crc:
        raise PortError("primary GPT entry table CRC mismatch")

    partitions = []
    for index in range(entry_count):
        entry = table[index * entry_size : (index + 1) * entry_size]
        if entry[:16] == bytes(16):
            continue
        first_lba, last_lba, attributes = struct.unpack_from("<QQQ", entry, 32)
        if last_lba < first_lba:
            raise PortError(f"invalid GPT range in entry {index + 1}")
        name = entry[56:128].decode("utf-16le", "strict").rstrip("\0")
        partitions.append(
            {
                "index": index + 1,
                "name": name,
                "offset": first_lba * SECTOR_SIZE,
                "bytes": (last_lba - first_lba + 1) * SECTOR_SIZE,
                "attributes": attributes,
            }
        )
    return partitions


def verify_android_layout(
    stream, *, allow_compact_userdata: bool = False
) -> list[dict[str, object]]:
    partitions = parse_gpt(stream)
    actual = [(p["name"], p["offset"], p["bytes"]) for p in partitions]
    expected = list(EXPECTED_PARTITIONS)
    compact_ok = False
    if allow_compact_userdata and len(actual) == len(expected):
        compact_ok = (
            actual[:-1] == expected[:-1]
            and actual[-1][0] == expected[-1][0]
            and actual[-1][1] == expected[-1][1]
            and MIN_USERDATA_BYTES <= actual[-1][2] <= expected[-1][2]
            and actual[-1][2] % (1024 * 1024) == 0
        )
    if actual != expected and not compact_ok:
        expected_text = ", ".join(name for name, _, _ in EXPECTED_PARTITIONS)
        actual_text = ", ".join(str(p["name"]) for p in partitions)
        raise PortError(
            f"image is not the expected Andr36oid layout; expected [{expected_text}], got [{actual_text}]"
        )
    return partitions


def ext4_filesystem_bytes(stream, partition_offset: int) -> int:
    """Return the ext4 filesystem size after validating its superblock."""
    stream.seek(partition_offset + 1024)
    superblock = stream.read(1024)
    if len(superblock) != 1024 or superblock[0x38:0x3A] != b"\x53\xef":
        raise PortError("userdata has no valid ext4 superblock")
    blocks = struct.unpack_from("<I", superblock, 0x04)[0]
    log_block_size = struct.unpack_from("<I", superblock, 0x18)[0]
    incompat = struct.unpack_from("<I", superblock, 0x60)[0]
    if incompat & 0x80:
        blocks |= struct.unpack_from("<I", superblock, 0x150)[0] << 32
    if not blocks or log_block_size > 6:
        raise PortError("userdata ext4 geometry is invalid")
    return blocks * (1024 << log_block_size)


def _update_gpt_header_crc(header_sector: bytearray) -> None:
    header_size = struct.unpack_from("<I", header_sector, 12)[0]
    if not 92 <= header_size <= SECTOR_SIZE:
        raise PortError("invalid GPT header size")
    struct.pack_into("<I", header_sector, 16, 0)
    struct.pack_into(
        "<I", header_sector, 16, zlib.crc32(header_sector[:header_size]) & 0xFFFFFFFF
    )


def compact_userdata(image_path: Path, target_bytes: int) -> dict[str, object]:
    """Shrink partition 8 and relocate the backup GPT to the new image end."""
    if target_bytes < MIN_USERDATA_BYTES or target_bytes % (1024 * 1024):
        raise PortError("compact userdata must be at least 512 MiB and MiB-aligned")
    if target_bytes > EXPECTED_PARTITIONS[-1][2]:
        raise PortError("compact userdata cannot exceed the original partition")

    with image_path.open("r+b") as image:
        partitions = verify_android_layout(image)
        filesystem_bytes = ext4_filesystem_bytes(image, EXPECTED_PARTITIONS[-1][1])
        if filesystem_bytes > target_bytes:
            raise PortError(
                f"userdata filesystem is {filesystem_bytes} bytes; shrink it below "
                f"{target_bytes} bytes before compacting"
            )

        image.seek(SECTOR_SIZE)
        primary = bytearray(image.read(SECTOR_SIZE))
        if len(primary) != SECTOR_SIZE or primary[:8] != b"EFI PART":
            raise PortError("missing primary GPT header")
        table_lba, entry_count, entry_size, _ = struct.unpack_from("<QIII", primary, 72)
        table_bytes = entry_count * entry_size
        table_sectors = align(table_bytes, SECTOR_SIZE) // SECTOR_SIZE
        image.seek(table_lba * SECTOR_SIZE)
        table = bytearray(image.read(table_bytes))
        if len(table) != table_bytes:
            raise PortError("truncated GPT entry table")

        userdata = partitions[-1]
        entry_offset = (int(userdata["index"]) - 1) * entry_size
        first_lba = int(userdata["offset"]) // SECTOR_SIZE
        last_lba = first_lba + target_bytes // SECTOR_SIZE - 1
        struct.pack_into("<Q", table, entry_offset + 40, last_lba)
        table_crc = zlib.crc32(table) & 0xFFFFFFFF

        backup_table_lba = last_lba + 1
        backup_header_lba = backup_table_lba + table_sectors
        total_bytes = (backup_header_lba + 1) * SECTOR_SIZE

        struct.pack_into("<Q", primary, 32, backup_header_lba)
        struct.pack_into("<Q", primary, 48, last_lba)
        struct.pack_into("<I", primary, 88, table_crc)
        _update_gpt_header_crc(primary)

        backup = bytearray(primary)
        struct.pack_into("<Q", backup, 24, backup_header_lba)
        struct.pack_into("<Q", backup, 32, 1)
        struct.pack_into("<Q", backup, 72, backup_table_lba)
        _update_gpt_header_crc(backup)

        image.truncate(total_bytes)
        image.seek(table_lba * SECTOR_SIZE)
        image.write(table)
        image.seek(SECTOR_SIZE)
        image.write(primary)
        image.seek(backup_table_lba * SECTOR_SIZE)
        image.write(table)
        padding = table_sectors * SECTOR_SIZE - len(table)
        if padding:
            image.write(bytes(padding))
        image.seek(backup_header_lba * SECTOR_SIZE)
        image.write(backup)

        image.seek(0)
        protective_mbr = bytearray(image.read(SECTOR_SIZE))
        if len(protective_mbr) == SECTOR_SIZE and protective_mbr[510:512] == b"\x55\xaa":
            for offset in range(446, 510, 16):
                if protective_mbr[offset + 4] == 0xEE:
                    struct.pack_into(
                        "<I", protective_mbr, offset + 12, min(backup_header_lba, 0xFFFFFFFF)
                    )
                    image.seek(0)
                    image.write(protective_mbr)
                    break
        image.flush()
        os.fsync(image.fileno())

        compact = verify_android_layout(image, allow_compact_userdata=True)
        if compact[-1]["bytes"] != target_bytes:
            raise PortError("compacted userdata partition failed verification")
        image.seek(backup_header_lba * SECTOR_SIZE)
        backup_check = bytearray(image.read(SECTOR_SIZE))
        if backup_check[:8] != b"EFI PART":
            raise PortError("backup GPT header was not written")
        stored_crc = struct.unpack_from("<I", backup_check, 16)[0]
        struct.pack_into("<I", backup_check, 16, 0)
        header_size = struct.unpack_from("<I", backup_check, 12)[0]
        if zlib.crc32(backup_check[:header_size]) & 0xFFFFFFFF != stored_crc:
            raise PortError("backup GPT header CRC mismatch")

    return {
        "partitions": compact,
        "raw_image_bytes": total_bytes,
        "userdata_partition_bytes": target_bytes,
        "userdata_filesystem_bytes": filesystem_bytes,
        "backup_gpt_lba": backup_header_lba,
    }


def record_full_layout(image_path: Path) -> dict[str, object]:
    """Validate and describe the original layout required by the native handoff."""
    with image_path.open("rb") as image:
        partitions = verify_android_layout(image)
        filesystem_bytes = ext4_filesystem_bytes(
            image, EXPECTED_PARTITIONS[-1][1]
        )
        image.seek(SECTOR_SIZE)
        primary = image.read(SECTOR_SIZE)
        if len(primary) != SECTOR_SIZE or primary[:8] != b"EFI PART":
            raise PortError("missing primary GPT header")
        backup_gpt_lba = struct.unpack_from("<Q", primary, 32)[0]

    raw_image_bytes = image_path.stat().st_size
    if backup_gpt_lba != EXPECTED_BACKUP_GPT_LBA:
        raise PortError(
            "native handoff requires the original backup GPT at LBA "
            f"{EXPECTED_BACKUP_GPT_LBA}, found {backup_gpt_lba}"
        )
    if raw_image_bytes != EXPECTED_RAW_BYTES:
        raise PortError(
            "native handoff requires the original "
            f"{EXPECTED_RAW_BYTES}-byte image, found {raw_image_bytes} bytes"
        )

    return {
        "partitions": partitions,
        "raw_image_bytes": raw_image_bytes,
        "userdata_partition_bytes": partitions[-1]["bytes"],
        "userdata_filesystem_bytes": filesystem_bytes,
        "backup_gpt_lba": backup_gpt_lba,
        "compacted_userdata": False,
        "startup_layout": "andr36oid-v43-native",
    }


# ---------------------------------------------------------------------------
# Compact-layout support (Option 3). The Andr36oid native handoff /init
# validates the SD card layout before Android starts; its userdata range
# check requires userdata to span at least 8 GiB, which is the one check a
# compact GPT cannot pass. The threshold is a single MOVN immediate inside
# /init. The functions below patch exactly that immediate -- anchored by the
# surrounding instruction words, never by a bare offset -- and repack the
# ramdisk, so a compact image carries a native handoff whose minimum matches
# its geometry while every other check (layout profiles, GPT/FAT CRCs,
# userdata first LBA, card capacity) stays byte-identical. See COMPACT.md.
# ---------------------------------------------------------------------------

#: Instruction words around the native handoff's userdata minimum, in
#: program order. The threshold word itself is None: only its imm16 field
#: (bits 20:5) may differ, and it is validated separately.
NATIVE_INIT_MIN_USERDATA_ANCHOR = (
    0x10F7D94B,  # adr x11, expectation tables
    0xF942D26A,  # ldr x10, [x19, #0x5a0]  (userdata first LBA)
    0xF8695969,  # ldr x9, [x11, w9, uxtw #3]  (expected first LBA)
    0x2A1F03E0,  # mov w0, wzr
    0xEB09015F,  # cmp x10, x9
    0x54FFFE81,  # b.ne fail
    0xF942D669,  # ldr x9, [x19, #0x5a8]  (userdata last LBA)
    None,  # movn w11, #imm16, lsl #16  (minimum span threshold, sectors - 1)
    0x8B0B014A,  # add x10, x10, x11
    0xEB0A013F,  # cmp x9, x10
    0x54FFFDE3,  # b.lo fail
    0xEB08013F,  # cmp x9, x8
    0x54FFFDA8,  # b.hi fail
)
NATIVE_INIT_MOVN_WORD = 0x12BFE00B  # movn w11, #0xff00, lsl #16 -> 0xffffff
NATIVE_INIT_MOVN_IMM_MASK = 0xFFFF << 5
NATIVE_INIT_STOCK_THRESHOLD = 0xFFFFFF  # (8 GiB in sectors) - 1


def _decode_movn_threshold(word: int) -> int:
    """Decode a ``movn w11, #imm16, lsl #16`` word to its 32-bit value."""
    if word & ~NATIVE_INIT_MOVN_IMM_MASK != NATIVE_INIT_MOVN_WORD & ~NATIVE_INIT_MOVN_IMM_MASK:
        raise PortError(f"not the native handoff threshold instruction: {word:#010x}")
    imm16 = (word >> 5) & 0xFFFF
    return (~(imm16 << 16)) & 0xFFFFFFFF


def _encode_movn_threshold(threshold: int) -> int:
    """Encode a threshold as the imm16 field of the MOVN threshold word.

    The MOVN form can only express thresholds whose low 16 bits are all set
    and whose value fits in 24 bits, i.e. minimum sizes that are a multiple
    of 32 MiB up to 8 GiB.
    """
    if threshold > NATIVE_INIT_STOCK_THRESHOLD or threshold & 0xFFFF != 0xFFFF:
        raise PortError(
            f"userdata minimum of {threshold + 1} sectors cannot be encoded "
            "in the native handoff threshold instruction; use a multiple "
            "of 32 MiB up to 8 GiB"
        )
    imm16 = ((~threshold) >> 16) & 0xFFFF
    word = (NATIVE_INIT_MOVN_WORD & ~NATIVE_INIT_MOVN_IMM_MASK) | (imm16 << 5)
    if _decode_movn_threshold(word) != threshold:
        raise PortError("internal error encoding the native handoff threshold")
    return word


def patch_native_init(init_data: bytes, min_userdata_bytes: int) -> tuple[bytes, dict[str, object]]:
    """Lower the native handoff's minimum userdata span in an /init binary.

    The patch is located by the surrounding instruction-word anchor and is
    refused unless the anchor matches exactly once, the stock 8 GiB
    threshold is present, and the result differs from the input in only the
    threshold instruction's imm16 field.
    """
    if min_userdata_bytes % SECTOR_SIZE or min_userdata_bytes < MIN_USERDATA_BYTES:
        raise PortError(
            "native handoff userdata minimum must be sector-aligned and at "
            f"least {MIN_USERDATA_BYTES} bytes"
        )
    threshold = min_userdata_bytes // SECTOR_SIZE - 1
    new_word = _encode_movn_threshold(threshold)

    words = struct.unpack(f"<{len(init_data) // 4}I", init_data[: len(init_data) // 4 * 4])
    matches: list[int] = []
    anchor_len = len(NATIVE_INIT_MIN_USERDATA_ANCHOR)
    for index in range(len(words) - anchor_len + 1):
        window = words[index : index + anchor_len]
        if all(
            expected is None or actual == expected
            for actual, expected in zip(window, NATIVE_INIT_MIN_USERDATA_ANCHOR)
        ):
            matches.append(index)
    if len(matches) != 1:
        raise PortError(
            "native handoff userdata range check not found exactly once "
            f"in /init (found {len(matches)}); refusing to patch"
        )
    word_index = matches[0] + NATIVE_INIT_MIN_USERDATA_ANCHOR.index(None)
    old_word = words[word_index]
    old_threshold = _decode_movn_threshold(old_word)
    if old_threshold != NATIVE_INIT_STOCK_THRESHOLD:
        raise PortError(
            "native handoff threshold is not the stock 8 GiB minimum "
            f"(found span {old_threshold + 1} sectors); refusing to patch"
        )

    patched = bytearray(init_data)
    struct.pack_into("<I", patched, word_index * 4, new_word)
    if _decode_movn_threshold(new_word) != threshold:
        raise PortError("patched native handoff threshold does not decode back")
    changed = [i for i, (a, b) in enumerate(zip(init_data, patched)) if a != b]
    word_start = word_index * 4
    if changed and (min(changed) < word_start or max(changed) >= word_start + 4):
        raise PortError("native handoff patch changed bytes outside the threshold word")
    if not changed and new_word != old_word:
        raise PortError("native handoff patch produced no change")
    return bytes(patched), {
        "native_init_threshold_word_offset": word_start,
        "native_init_threshold_old": old_threshold,
        "native_init_threshold_new": threshold,
        "native_init_min_userdata_bytes": min_userdata_bytes,
        "native_init_sha256_before": sha256_bytes(init_data),
        "native_init_sha256_after": sha256_bytes(bytes(patched)),
    }


def parse_newc(data: bytes) -> list[dict[str, object]]:
    """Parse a newc cpio archive, preserving every header field."""
    entries: list[dict[str, object]] = []
    offset = 0
    while True:
        if offset + 110 > len(data) or data[offset : offset + 6] != b"070701":
            raise PortError(f"invalid newc cpio header at offset {offset}")
        fields = [
            int(data[offset + 6 + i * 8 : offset + 14 + i * 8], 16) for i in range(13)
        ]
        (
            ino,
            mode,
            uid,
            gid,
            nlink,
            mtime,
            filesize,
            devmajor,
            devminor,
            rdevmajor,
            rdevminor,
            namesize,
            check,
        ) = fields
        if namesize < 1:
            raise PortError("newc cpio entry has no name")
        name_start = offset + 110
        name = data[name_start : name_start + namesize - 1].decode("utf-8", "strict")
        body_start = offset + align(110 + namesize, 4)
        body_end = body_start + filesize
        if body_end > len(data):
            raise PortError(f"newc cpio entry {name!r} is truncated")
        entries.append(
            {
                "name": name,
                "ino": ino,
                "mode": mode,
                "uid": uid,
                "gid": gid,
                "nlink": nlink,
                "mtime": mtime,
                "devmajor": devmajor,
                "devminor": devminor,
                "rdevmajor": rdevmajor,
                "rdevminor": rdevminor,
                "check": check,
                "body": bytes(data[body_start:body_end]),
            }
        )
        offset = body_start + align(filesize, 4)
        if name == "TRAILER!!!":
            break
    if data[offset:].strip(b"\0"):
        raise PortError("unexpected non-zero data after the newc cpio trailer")
    return entries


def build_newc(entries: list[dict[str, object]]) -> bytes:
    """Rebuild a newc cpio archive from parse_newc entries, field-faithful."""
    output = bytearray()
    for entry in entries:
        name = str(entry["name"]).encode("utf-8")
        body = bytes(entry["body"])  # type: ignore[arg-type]
        fields = [
            int(entry["ino"]),  # type: ignore[arg-type]
            int(entry["mode"]),  # type: ignore[arg-type]
            int(entry["uid"]),  # type: ignore[arg-type]
            int(entry["gid"]),  # type: ignore[arg-type]
            int(entry["nlink"]),  # type: ignore[arg-type]
            int(entry["mtime"]),  # type: ignore[arg-type]
            len(body),
            int(entry["devmajor"]),  # type: ignore[arg-type]
            int(entry["devminor"]),  # type: ignore[arg-type]
            int(entry["rdevmajor"]),  # type: ignore[arg-type]
            int(entry["rdevminor"]),  # type: ignore[arg-type]
            len(name) + 1,
            int(entry["check"]),  # type: ignore[arg-type]
        ]
        output.extend(b"070701")
        for value in fields:
            output.extend(f"{value:08x}".encode("ascii"))
        output.extend(name + b"\0")
        output.extend(bytes(align(len(output), 4) - len(output)))
        output.extend(body)
        output.extend(bytes(align(len(output), 4) - len(output)))
    return bytes(output)


def patch_compact_boot(
    boot_data: bytes, min_userdata_bytes: int
) -> tuple[bytes, dict[str, object]]:
    """Patch the native handoff /init inside an Android boot image.

    Only the /init entry of the ramdisk cpio changes, and only in the two
    imm16 bytes of its userdata-minimum instruction; the ramdisk keeps its
    original declared size (zero padding after the gzip member) and the boot
    image ID is regenerated by BootImage.build().
    """
    boot = BootImage(boot_data)
    ramdisk = boot.ramdisk
    decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
    cpio_data = decompressor.decompress(ramdisk)
    if not decompressor.eof:
        raise PortError("ramdisk gzip member is truncated")
    padding = ramdisk[len(ramdisk) - len(decompressor.unused_data) :]
    if padding.strip(b"\0"):
        raise PortError("unexpected non-zero data after the ramdisk gzip member")

    entries = parse_newc(cpio_data)
    init_entries = [entry for entry in entries if entry["name"] == "init"]
    if len(init_entries) != 1:
        raise PortError(
            f"ramdisk must contain exactly one /init entry, found {len(init_entries)}"
        )
    init_entry = init_entries[0]
    if int(init_entry["mode"]) & 0o170000 != 0o100000:  # type: ignore[arg-type]
        raise PortError("ramdisk /init is not a regular file")
    patched_init, report = patch_native_init(
        bytes(init_entry["body"]), min_userdata_bytes  # type: ignore[arg-type]
    )
    init_entry["body"] = patched_init

    new_cpio = build_newc(entries)
    reparsed = parse_newc(new_cpio)
    if len(reparsed) != len(entries):
        raise PortError("rebuilt ramdisk cpio changed its entry count")
    for before, after in zip(entries, reparsed):
        for key in before:
            if key == "body" and before["name"] == "init":
                continue
            if before[key] != after[key]:
                raise PortError(f"rebuilt ramdisk cpio changed entry field {key!r}")

    new_gzip = gzip.compress(new_cpio, compresslevel=9, mtime=0)
    if len(new_gzip) > len(ramdisk):
        raise PortError("patched ramdisk gzip exceeds the original ramdisk size")
    boot.ramdisk = new_gzip + bytes(len(ramdisk) - len(new_gzip))
    new_boot = boot.build()
    check = BootImage(new_boot)
    if check.kernel != boot.kernel or check.dtb != boot.dtb:
        raise PortError("patched boot image changed its kernel or DTB")
    report.update(
        {
            "ramdisk_bytes": len(ramdisk),
            "ramdisk_sha256_before": sha256_bytes(ramdisk),
            "ramdisk_sha256_after": sha256_bytes(boot.ramdisk),
            "boot_sha256_after": sha256_bytes(new_boot),
        }
    )
    return new_boot, report


def record_compact_layout(image_path: Path) -> dict[str, object]:
    """Validate and describe a compact image for the patched native handoff."""
    raw_image_bytes = image_path.stat().st_size
    with image_path.open("rb") as image:
        partitions = verify_android_layout(image, allow_compact_userdata=True)
        filesystem_bytes = ext4_filesystem_bytes(image, EXPECTED_PARTITIONS[-1][1])
        image.seek(SECTOR_SIZE)
        primary = image.read(SECTOR_SIZE)
        if len(primary) != SECTOR_SIZE or primary[:8] != b"EFI PART":
            raise PortError("missing primary GPT header")
        backup_gpt_lba = struct.unpack_from("<Q", primary, 32)[0]
        if backup_gpt_lba != raw_image_bytes // SECTOR_SIZE - 1:
            raise PortError(
                "compact image backup GPT is not at the end of the image: "
                f"LBA {backup_gpt_lba}, image has {raw_image_bytes} bytes"
            )
        image.seek(backup_gpt_lba * SECTOR_SIZE)
        backup = bytearray(image.read(SECTOR_SIZE))
        if len(backup) != SECTOR_SIZE or backup[:8] != b"EFI PART":
            raise PortError("compact image backup GPT header is missing")
        stored_crc = struct.unpack_from("<I", backup, 16)[0]
        struct.pack_into("<I", backup, 16, 0)
        header_size = struct.unpack_from("<I", backup, 12)[0]
        if zlib.crc32(backup[:header_size]) & 0xFFFFFFFF != stored_crc:
            raise PortError("compact image backup GPT header CRC mismatch")

    return {
        "partitions": partitions,
        "raw_image_bytes": raw_image_bytes,
        "userdata_partition_bytes": partitions[-1]["bytes"],
        "userdata_filesystem_bytes": filesystem_bytes,
        "backup_gpt_lba": backup_gpt_lba,
        "compacted_userdata": True,
        "startup_layout": "andr36oid-v43-native-compact-patched",
    }


class Fat16Image:
    """Minimal FAT16 reader/writer used for same-size boot artwork replacement."""

    def __init__(self, data: bytes):
        self.data = bytearray(data)
        if len(data) < 512 or data[510:512] != b"\x55\xaa":
            raise PortError("boot-resource image has no FAT boot signature")
        self.bytes_per_sector = struct.unpack_from("<H", data, 11)[0]
        self.sectors_per_cluster = data[13]
        self.reserved_sectors = struct.unpack_from("<H", data, 14)[0]
        self.fat_count = data[16]
        self.root_entries = struct.unpack_from("<H", data, 17)[0]
        self.fat_sectors = struct.unpack_from("<H", data, 22)[0]
        if (
            self.bytes_per_sector not in (512, 1_024, 2_048, 4_096)
            or not self.sectors_per_cluster
            or not self.fat_count
            or not self.root_entries
            or not self.fat_sectors
        ):
            raise PortError("boot-resource image is not FAT16")
        self.cluster_size = self.bytes_per_sector * self.sectors_per_cluster
        self.fat_offset = self.reserved_sectors * self.bytes_per_sector
        self.root_offset = (
            self.reserved_sectors + self.fat_count * self.fat_sectors
        ) * self.bytes_per_sector
        self.root_size = self.root_entries * 32
        root_sectors = align(self.root_size, self.bytes_per_sector) // self.bytes_per_sector
        self.data_offset = (
            self.reserved_sectors + self.fat_count * self.fat_sectors + root_sectors
        ) * self.bytes_per_sector
        if self.data_offset >= len(data):
            raise PortError("FAT16 data area lies outside the resource image")

    @staticmethod
    def _short_name(entry: bytes) -> str:
        base = entry[:8].decode("ascii", "replace").rstrip()
        extension = entry[8:11].decode("ascii", "replace").rstrip()
        return f"{base}.{extension}" if extension else base

    def _cluster_offset(self, cluster: int) -> int:
        if cluster < 2:
            raise PortError("invalid FAT16 data cluster")
        offset = self.data_offset + (cluster - 2) * self.cluster_size
        if offset + self.cluster_size > len(self.data):
            raise PortError("FAT16 cluster lies outside the resource image")
        return offset

    def _cluster_chain(self, first_cluster: int) -> list[int]:
        chain = []
        seen = set()
        cluster = first_cluster
        while 2 <= cluster < 0xFFF8:
            if cluster in seen:
                raise PortError("FAT16 cluster loop detected")
            seen.add(cluster)
            chain.append(cluster)
            entry_offset = self.fat_offset + cluster * 2
            if entry_offset + 2 > len(self.data):
                raise PortError("FAT16 table entry lies outside the image")
            cluster = struct.unpack_from("<H", self.data, entry_offset)[0]
        if not chain or cluster < 0xFFF8:
            raise PortError("invalid FAT16 cluster chain terminator")
        return chain

    def _directory_entries(self, cluster: int | None):
        if cluster is None:
            ranges = ((self.root_offset, self.root_size),)
        else:
            ranges = tuple(
                (self._cluster_offset(item), self.cluster_size)
                for item in self._cluster_chain(cluster)
            )
        for start, length in ranges:
            for offset in range(start, start + length, 32):
                yield offset, bytes(self.data[offset : offset + 32])

    def _find_entry(self, path: str) -> tuple[int, int, int]:
        parts = [part.upper() for part in path.strip("/").split("/") if part]
        if not parts:
            raise PortError("empty FAT16 path")
        directory_cluster: int | None = None
        for part_index, part in enumerate(parts):
            found = None
            found_offset = 0
            for offset, entry in self._directory_entries(directory_cluster):
                if len(entry) < 32 or entry[0] == 0x00:
                    break
                if entry[0] == 0xE5 or entry[11] == 0x0F or entry[11] & 0x08:
                    continue
                if self._short_name(entry).upper() == part:
                    found = entry
                    found_offset = offset
                    break
            if found is None:
                raise PortError(f"{path} is missing from the boot-resource image")
            cluster = struct.unpack_from("<H", found, 26)[0]
            size = struct.unpack_from("<I", found, 28)[0]
            is_directory = bool(found[11] & 0x10)
            if part_index < len(parts) - 1:
                if not is_directory:
                    raise PortError(f"{part} is not a FAT16 directory")
                directory_cluster = cluster
            else:
                if is_directory:
                    raise PortError(f"{path} is a directory, not a file")
                return cluster, size, found_offset
        raise AssertionError("unreachable")

    def replace_same_size(self, path: str, replacement: bytes) -> None:
        _, old_size, _ = self._find_entry(path)
        if len(replacement) != old_size:
            raise PortError(
                f"{path} donor size is {len(replacement)} bytes; resource file is {old_size} bytes"
            )
        self.replace_file(path, replacement)

    def read_file(self, path: str) -> bytes:
        first_cluster, size, _ = self._find_entry(path)
        data = bytearray()
        for cluster in self._cluster_chain(first_cluster):
            offset = self._cluster_offset(cluster)
            data.extend(self.data[offset : offset + self.cluster_size])
        if len(data) < size:
            raise PortError(f"{path} is truncated in the boot-resource image")
        return bytes(data[:size])

    def _write_fat(self, cluster: int, value: int) -> None:
        for fat_index in range(self.fat_count):
            offset = (
                self.fat_offset
                + fat_index * self.fat_sectors * self.bytes_per_sector
                + cluster * 2
            )
            if offset + 2 > len(self.data):
                raise PortError("FAT16 table entry lies outside the resource image")
            struct.pack_into("<H", self.data, offset, value)

    def replace_file(self, path: str, replacement: bytes) -> None:
        """Replace a FAT16 file, allocating free clusters when it grows."""

        first_cluster, _, entry_offset = self._find_entry(path)
        chain = self._cluster_chain(first_cluster)
        needed = max(1, align(len(replacement), self.cluster_size) // self.cluster_size)
        if needed > len(chain):
            data_clusters = (len(self.data) - self.data_offset) // self.cluster_size
            free = []
            for cluster in range(2, data_clusters + 2):
                fat_entry = self.fat_offset + cluster * 2
                if fat_entry + 2 > len(self.data):
                    break
                value = struct.unpack_from("<H", self.data, fat_entry)[0]
                if value == 0:
                    free.append(cluster)
                    if len(free) == needed - len(chain):
                        break
            if len(free) != needed - len(chain):
                raise PortError(f"not enough FAT16 space to grow {path}")
            chain.extend(free)

        active_chain = chain[:needed]
        for index, cluster in enumerate(active_chain):
            next_cluster = active_chain[index + 1] if index + 1 < len(active_chain) else 0xFFFF
            self._write_fat(cluster, next_cluster)
        for cluster in chain[needed:]:
            self._write_fat(cluster, 0)

        struct.pack_into("<H", self.data, entry_offset + 26, active_chain[0])
        struct.pack_into("<I", self.data, entry_offset + 28, len(replacement))
        position = 0
        for cluster in active_chain:
            count = min(self.cluster_size, len(replacement) - position)
            offset = self._cluster_offset(cluster)
            self.data[offset : offset + self.cluster_size] = bytes(self.cluster_size)
            if count:
                self.data[offset : offset + count] = replacement[position : position + count]
            position += count
        if position != len(replacement):
            raise PortError(f"failed to replace all bytes of {path}")


def donor_paths(root: Path) -> dict[str, Path]:
    candidates = {
        "boot0": (
            root / "boot0.img",
            root / "board/allwinner/h700/rg28xx/partitions/boot0.img",
        ),
        "boot_package": (
            root / "boot_package.fex",
            root / "board/allwinner/h700/rg28xx/partitions/boot_package.fex",
        ),
        "kernel": (
            root / "boot.img-zImage",
            root / "package/boot/uboot-h700/rg28xx/boot/boot.img-zImage",
        ),
        "bootlogo": (
            root / "bootlogo.bmp",
            root / "board/allwinner/h700/rg28xx/boot/bootlogo.bmp",
        ),
        "battery": (
            root / "bat/battery.bmp",
            root / "board/allwinner/h700/rg28xx/boot/bat/battery.bmp",
        ),
    }
    resolved = {}
    for name, paths in candidates.items():
        match = next((path for path in paths if path.is_file()), None)
        if match is None and name != "kernel":
            rendered = " or ".join(str(path) for path in paths)
            raise PortError(f"missing RG28XX donor {name}: expected {rendered}")
        if match is not None:
            resolved[name] = match
    return resolved


def validate_bmp(
    path: Path, expected_width: int, expected_height: int, expected_bits: int
) -> bytes:
    data = path.read_bytes()
    if len(data) < 54 or data[:2] != b"BM":
        raise PortError(f"{path} is not a BMP image")
    width, height, planes, bits = struct.unpack_from("<iiHH", data, 18)
    if (
        width != expected_width
        or abs(height) != expected_height
        or planes != 1
        or bits != expected_bits
    ):
        raise PortError(
            f"{path} must be a {expected_bits}-bit "
            f"{expected_width}x{expected_height} RG28XX bitmap"
        )
    return data


def rotate_bmp_180(data: bytes) -> bytes:
    """Rotate an RGB or 32-bit bitfield BMP while preserving its header."""

    if len(data) < 54 or data[:2] != b"BM":
        raise PortError("cannot rotate data that is not a BMP image")
    pixel_offset = struct.unpack_from("<I", data, 10)[0]
    width, height, planes, bits = struct.unpack_from("<iiHH", data, 18)
    compression = struct.unpack_from("<I", data, 30)[0]
    supported_pixels = compression == 0 or (bits == 32 and compression == 3)
    if width <= 0 or height == 0 or planes != 1 or bits not in (24, 32) or not supported_pixels:
        raise PortError("only RGB 24/32-bit or 32-bit bitfield BMP rotation is supported")
    bytes_per_pixel = bits // 8
    row_bytes = width * bytes_per_pixel
    row_stride = align(row_bytes, 4)
    rows = abs(height)
    if pixel_offset + rows * row_stride > len(data):
        raise PortError("BMP pixel array is truncated")

    output = bytearray(data)
    source_rows = [
        data[pixel_offset + row * row_stride : pixel_offset + (row + 1) * row_stride]
        for row in range(rows)
    ]
    for row in range(rows):
        source = source_rows[rows - row - 1]
        pixels = [
            source[column : column + bytes_per_pixel]
            for column in range(0, row_bytes, bytes_per_pixel)
        ]
        start = pixel_offset + row * row_stride
        output[start : start + row_bytes] = b"".join(reversed(pixels))
        output[start + row_bytes : start + row_stride] = source[row_bytes:row_stride]
    return bytes(output)


def _partition(partitions: list[dict[str, object]], name: str) -> dict[str, object]:
    matches = [item for item in partitions if str(item["name"]).lower() == name.lower()]
    if len(matches) != 1:
        raise PortError(f"stock image must contain exactly one {name!r} partition")
    return matches[0]


def stock_donor(image_path: Path) -> dict[str, bytes]:
    """Read a matched kernel/DTB/firmware set from an RG28XX stock image."""

    with image_path.open("rb") as image:
        partitions = parse_gpt(image)
        resource = _partition(partitions, "boot-resource")
        boot_partition = _partition(partitions, "boot")
        if resource["bytes"] != RESOURCE_SIZE or boot_partition["bytes"] != BOOT_SIZE:
            raise PortError("stock RG28XX boot-resource/boot sizes are unexpected")

        image.seek(BOOT0_OFFSET)
        boot0 = image.read(BOOT0_SIZE)
        image.seek(BOOT_PACKAGE_OFFSET)
        package_data = image.read(BOOT_PACKAGE_SIZE)
        image.seek(int(resource["offset"]))
        resource_data = image.read(int(resource["bytes"]))
        image.seek(int(boot_partition["offset"]))
        boot_data = image.read(int(boot_partition["bytes"]))

    if len(boot0) != BOOT0_SIZE or len(package_data) != BOOT_PACKAGE_SIZE:
        raise PortError("stock RG28XX image is truncated in its board firmware")
    package = SunxiPackage(package_data)
    validate_rg28xx_dtb(package.items["dtb"], allow_padding=True)
    boot = BootImage(boot_data)
    if boot.header_version != 2 or not boot.dtb:
        raise PortError("stock RG28XX boot partition is not Android boot header v2")
    kernel = validate_rg28xx_kernel(boot.kernel)
    dtb = validate_rg28xx_dtb(boot.dtb)
    resources = Fat16Image(resource_data)
    battery_source = resources.read_file("/BAT/BATTERY.BMP")
    if len(battery_source) < 54:
        raise PortError("stock RG28XX battery bitmap is truncated")
    width, height, planes, bits = struct.unpack_from("<iiHH", battery_source, 18)
    if width != 250 or abs(height) != 120 or planes != 1 or bits != 32:
        raise PortError("stock RG28XX battery bitmap must be 250x120 32-bit BMP")
    return {
        "boot0": boot0,
        "boot_package": package_data,
        "kernel": kernel,
        "dtb": dtb,
        "battery_source": battery_source,
        # Alpha.12: the stock battery artwork is installed
        # byte-identical. Alpha.11 and earlier rotated it 180
        # degrees by analogy with the bootlogo, but the analogy was
        # wrong: the bootlogo asset is this port's own artwork,
        # while battery.bmp is Anbernic's production artwork for
        # the bootloader charge display in the stock boot-resource
        # /BAT set, authored upright for the stock boot0/U-Boot
        # (which this build keeps unchanged). Rendering both files
        # confirms the stock source reads upright as authored and
        # the rotated install reads upside-down -- matching the
        # run #34 report that the charger-mode battery art is
        # wrongly rotated. See ALPHA12.md.
        "battery": battery_source,
        "boot_header": bytes(boot.header),
    }


def prepare_board(
    image_path: Path,
    donor_root: Path | None = None,
    stock_image: Path | None = None,
    use_donor_kernel: bool = False,
    bootlogo_path: Path | None = None,
    kernel_path: Path | None = None,
    dtb_path: Path | None = None,
) -> dict[str, object]:
    if (donor_root is None) == (stock_image is None):
        raise PortError("select exactly one RG28XX donor root or stock image")

    if (kernel_path is None) != (dtb_path is None):
        raise PortError("--kernel-image and --kernel-dtb must be supplied together")
    source_built = kernel_path is not None
    source_kernel = validate_rg28xx_kernel(kernel_path.read_bytes()) if kernel_path else None
    source_dtb = (
        validate_rg28xx_dtb(dtb_path.read_bytes(), require_model_name=True)
        if dtb_path
        else None
    )

    stock = None
    if stock_image is not None:
        if use_donor_kernel:
            raise PortError("--use-donor-kernel is only valid with the legacy KNULLI donor")
        stock = stock_donor(stock_image)
        boot0 = stock["boot0"]
        package_data = stock["boot_package"]
        dtb = stock["dtb"]
        kernel = stock["kernel"]
        battery = stock["battery"]
        if bootlogo_path is None:
            raise PortError("the stock-image path requires validated 480x640 boot artwork")
        selected_bootlogo = bootlogo_path
        kernel_source = "rg28xx-stock-baseos"
        donor_kind = "matched-rg28xx-stock-image"
        donor_hashes = {
            "boot0": sha256_bytes(boot0),
            "boot_package": sha256_bytes(package_data),
            "kernel": sha256_bytes(kernel),
            "dtb": sha256_bytes(dtb),
            "battery_source": sha256_bytes(stock["battery_source"]),
            "battery_installed": sha256_bytes(battery),
        }
        recognized = {
            key: donor_hashes[key] == expected
            for key, expected in KNOWN_STOCK_HASHES.items()
        }
    else:
        assert donor_root is not None
        paths = donor_paths(donor_root)
        boot0 = paths["boot0"].read_bytes()
        package_data = paths["boot_package"].read_bytes()
        if len(boot0) != BOOT0_SIZE:
            raise PortError(f"RG28XX boot0 must be {BOOT0_SIZE} bytes")
        if len(package_data) != BOOT_PACKAGE_SIZE:
            raise PortError(f"RG28XX boot package must be {BOOT_PACKAGE_SIZE} bytes")
        package = SunxiPackage(package_data)
        dtb = package.rg28xx_dtb()
        selected_bootlogo = bootlogo_path if bootlogo_path is not None else paths["bootlogo"]
        battery = validate_bmp(paths["battery"], 250, 120, 32)
        kernel = (
            paths["kernel"].read_bytes()
            if use_donor_kernel and "kernel" in paths
            else b""
        )
        if use_donor_kernel and not kernel:
            raise PortError("--use-donor-kernel requires boot.img-zImage in the donor tree")
        if use_donor_kernel:
            validate_rg28xx_kernel(kernel)
        kernel_source = "legacy-knulli-donor" if use_donor_kernel else "andr36oid-android-base"
        donor_kind = "legacy-knulli-tree"
        donor_hashes = {
            "boot0": sha256_bytes(boot0),
            "boot_package": sha256_bytes(package_data),
            "dtb": sha256_bytes(dtb),
            "battery": sha256_bytes(battery),
        }
        if use_donor_kernel:
            donor_hashes["kernel"] = sha256_bytes(kernel)
        recognized = {
            key: donor_hashes[key] == KNOWN_DONOR_HASHES[key]
            for key in donor_hashes
            if key in KNOWN_DONOR_HASHES
        }

    if source_built:
        assert source_kernel is not None and source_dtb is not None
        original_package_hash = sha256_bytes(package_data)
        package_data = SunxiPackage(package_data).replace_dtb(source_dtb)
        kernel = source_kernel
        dtb = source_dtb
        kernel_source = "source-built-orange-pi-h700"
        donor_hashes.update(
            {
                "boot_package_firmware_input": original_package_hash,
                "boot_package_with_source_dtb": sha256_bytes(package_data),
                "source_kernel": sha256_bytes(kernel),
                "source_dtb": sha256_bytes(dtb),
            }
        )

    # Alpha.13: the bootlogo asset is authored in the vendor
    # convention for this device: a 480x640, 24-bit, uncompressed
    # BMP holding exactly the pixels the portrait panel scans
    # out, installed as-is. Alpha.14 verified the format against
    # the stock file itself, extracted from the BaseOS image's
    # boot-resource (480x640, 24-bit, BI_RGB, 921654 bytes --
    # geometry-identical to this asset), and root-caused the
    # doubled logo of runs #36/#37 to the reserved-FB handoff
    # re-timing, not the file: the tiling changed whenever the
    # kernel DTB timing set changed, with this file and the
    # bootloader held constant. Alpha.14's stock-identical
    # kernel timings remove the re-timing (see ALPHA14.md).
    bootlogo = validate_bmp(selected_bootlogo, 480, 640, 24)
    donor_hashes["bootlogo_source"] = sha256_bytes(bootlogo)
    donor_hashes["bootlogo_installed"] = sha256_bytes(bootlogo)

    with image_path.open("r+b") as image:
        partitions = verify_android_layout(image)
        image.seek(0, os.SEEK_END)
        if image.tell() < BOOT_OFFSET + BOOT_SIZE:
            raise PortError("image is truncated before the Android boot partition")

        image.seek(BOOT_OFFSET)
        base_boot = BootImage(image.read(BOOT_SIZE))
        if base_boot.header_version != 2 or not base_boot.dtb:
            raise PortError("base Android boot image must use header v2 with a separate DTB")
        old_boot = base_boot.describe()
        if stock is not None:
            for label, offset in (
                ("kernel address", 12),
                ("ramdisk address", 20),
                ("second-stage address", 28),
                ("tags address", 32),
                ("page size", 36),
            ):
                stock_value = struct.unpack_from("<I", stock["boot_header"], offset)[0]
                base_value = struct.unpack_from("<I", base_boot.header, offset)[0]
                if stock_value != base_value:
                    raise PortError(
                        f"stock/base Android boot {label} differs: "
                        f"{stock_value:#x} vs {base_value:#x}"
                    )
            base_boot.kernel = kernel
        base_boot.dtb = dtb
        if (use_donor_kernel or source_built) and stock is None:
            base_boot.kernel = kernel
        new_boot_data = base_boot.build(BOOT_SIZE)

        image.seek(RESOURCE_OFFSET)
        resources = Fat16Image(image.read(RESOURCE_SIZE))
        resources.replace_file("/BOOTLOGO.BMP", bootlogo)
        resources.replace_file("/BAT/BATTERY.BMP", battery)

        # Write only after every structural and compatibility check has passed.
        image.seek(BOOT0_OFFSET)
        image.write(boot0)
        image.seek(BOOT_PACKAGE_OFFSET)
        image.write(package_data)
        image.seek(RESOURCE_OFFSET)
        image.write(resources.data)
        image.seek(BOOT_OFFSET)
        image.write(new_boot_data)
        image.flush()
        os.fsync(image.fileno())

    return {
        "target": "Anbernic RG28XX",
        "image": str(image_path),
        "partitions": partitions,
        "donor_kind": donor_kind,
        "kernel_source": kernel_source,
        "old_boot": old_boot,
        "new_boot": base_boot.describe(),
        "donor_hashes": donor_hashes,
        "recognized_reference_hashes": recognized,
        "bootlogo_source": selected_bootlogo.name,
        # Alpha.13: the bootlogo asset is pre-turned at authoring
        # time (vendor convention), so no install-time rotation.
        # It was 180 through alpha.12.
        "bootlogo_rotation_degrees": 0,
        # Alpha.12: stock battery artwork is installed unrotated
        # (see stock_donor); it was 180 in alpha.11 and earlier.
        "battery_rotation_degrees": 0,
        "android_primary_display_orientation": "ORIENTATION_270",
        "preserved_android_env_partition": True,
        "preserved_android_ramdisk": True,
        "source_built_kernel_and_dtb": source_built,
    }


def inflate_sparse(source: Path, destination: Path, chunk_size: int = 4 * 1024 * 1024) -> None:
    opener = gzip.open if source.suffix.lower() == ".gz" else open
    with opener(source, "rb") as input_stream, destination.open("wb") as output_stream:
        while chunk := input_stream.read(chunk_size):
            if chunk.count(0) == len(chunk):
                output_stream.seek(len(chunk), os.SEEK_CUR)
            else:
                output_stream.write(chunk)
        output_stream.truncate()


PROPERTY_SETS = {
    "vendor": {
        "ro.product.vendor.brand": "Anbernic",
        "ro.product.vendor.device": "rg28xx",
        "ro.product.vendor.manufacturer": "Anbernic",
        "ro.product.vendor.model": "RG28XX",
        "ro.product.vendor.name": "rg28xx",
        "ro.product.board": "rg28xx",
        "ro.vendor.rg28xx.port_revision": "6",
        # Alpha.11: ro.sf.hwrotation was REMOVED -- it is inert on
        # Android 11 (AOSP removed its consumption), and in every run
        # through #33 no rotation was applied at all (UI composited
        # portrait 480x640, rotation 0). The live mechanism is the
        # SurfaceFlinger sysprop below. ORIENTATION_270 matches the
        # panel mounting proven by ROCKNIX's shipping RG28XX device
        # tree (panel rotation = <270>). The density is pinned to
        # the panel's physical ~277-280 dpi (480x640 on ~44x58 mm);
        # the donor's 160 was wrong for this panel. bootdetails=0
        # pins the donor boot animation's on-screen boot-log marker
        # off by default (see ALPHA11.md and apply_bootlog_fix.py).
        "ro.surface_flinger.primary_display_orientation": "ORIENTATION_270",
        "ro.sf.lcd_density": "280",
        "persist.andr36oid.bootdetails": "0",
        "persist.logd.size": "262144",
        "ro.logd.size.stats": "65536",
    },
    "system": {
        "ro.product.system.brand": "Anbernic",
        "ro.product.system.device": "rg28xx",
        "ro.product.system.manufacturer": "Anbernic",
        "ro.product.system.model": "RG28XX",
        "ro.product.system.name": "rg28xx",
        "ro.config.low_ram": "true",
        "ro.config.nocheckin": "1",
        "ro.config.max_starting_bg": "4",
        "ro.radio.noril": "true",
        # Alpha.11: ro.* properties are first-loaded-wins and the
        # system build.prop loads before vendor, so the display
        # orientation/density are pinned here as well as in vendor
        # (see the vendor set). Donor values must never win.
        "ro.surface_flinger.primary_display_orientation": "ORIENTATION_270",
        "ro.sf.lcd_density": "280",
        "ro.surface_flinger.supports_background_blur": "0",
        "persist.sys.sf.disable_blurs": "1",
        "ro.surface_flinger.has_wide_color_display": "false",
        "ro.surface_flinger.has_HDR_display": "false",
        "debug.hwui.renderer": "opengl",
        "debug.hwui.render_dirty_regions": "true",
        "ro.hwui.render_dirty_regions": "true",
        "ro.hwui.use_buffer_age": "true",
        "ro.hwui.texture_cache_size": "24",
        "ro.hwui.layer_cache_size": "16",
        "ro.hwui.path_cache_size": "4",
        "ro.hwui.gradient_cache_size": "1",
        "ro.hwui.drop_shadow_cache_size": "2",
        "ro.hwui.r_buffer_cache_size": "2",
        "ro.lmk.use_minfree_levels": "true",
        "ro.lmk.low": "1001",
        "ro.lmk.medium": "800",
        "ro.lmk.critical": "0",
        "ro.lmk.critical_upgrade": "true",
        "ro.lmk.upgrade_pressure": "100",
        "ro.lmk.downgrade_pressure": "60",
        "ro.lmk.kill_heaviest_task": "false",
        "ro.lmk.kill_timeout_ms": "100",
        "ro.sys.fw.bg_apps_limit": "8",
        "ro.sys.fw.bservice_limit": "4",
    },
    "product": {
        "ro.product.product.brand": "Anbernic",
        "ro.product.product.device": "rg28xx",
        "ro.product.product.manufacturer": "Anbernic",
        "ro.product.product.model": "RG28XX",
        "ro.product.product.name": "rg28xx",
        "ro.product.brand": "Anbernic",
        "ro.product.device": "rg28xx",
        "ro.product.manufacturer": "Anbernic",
        "ro.product.model": "RG28XX",
        "ro.product.name": "rg28xx",
        "ro.andr36oid.version": "rg28xx-port-v6",
    },
}

PROPERTY_REMOVALS = {
    "vendor": {
        "ro.vendor.rg34xx.port_revision",
        "persist.vendor.bluetooth_port",
        "persist.log.tag.bluetooth_vendor",
        "persist.log.tag.bluetooth_support",
        # Alpha.11: the inert Android-11 property must not survive
        # from the donor in any partition (see the vendor set).
        "ro.sf.hwrotation",
    },
    "system": {"ro.sf.hwrotation"},
    "product": {"ro.sf.hwrotation"},
}


def patch_properties(path: Path, namespace: str) -> None:
    if namespace not in PROPERTY_SETS:
        raise PortError(f"unknown property namespace: {namespace}")
    original = path.read_text(encoding="utf-8")
    updates = PROPERTY_SETS[namespace]
    removals = PROPERTY_REMOVALS[namespace]
    output = []
    for line in original.splitlines():
        if line == "# RG28XX board port":
            continue
        if "=" not in line or line.lstrip().startswith("#"):
            output.append(line)
            continue
        key = line.split("=", 1)[0]
        if key in removals:
            continue
        if key in updates:
            continue
        output.append(line)
    while output and not output[-1].strip():
        output.pop()
    output.extend(["", "# RG28XX board port"])
    for key, value in updates.items():
        output.append(f"{key}={value}")
    path.write_text("\n".join(output).rstrip() + "\n", encoding="utf-8")


def patch_vintf(path: Path) -> list[str]:
    tree = ET.parse(path)
    root = tree.getroot()
    removed = []
    for hal in list(root.findall("hal")):
        name = hal.findtext("name")
        if name in {"android.hardware.bluetooth", "android.hardware.camera.provider", "android.hardware.tv.cec"}:
            root.remove(hal)
            removed.append(name)
    tree.write(path, encoding="unicode", xml_declaration=False)
    with path.open("a", encoding="utf-8") as output:
        output.write("\n")
    return removed


def validate_tree(repo_root: Path) -> dict[str, object]:
    required = [
        repo_root / "devices/rg28xx/vendor/etc/init/hw/init.sun50iw9p1.rc",
        repo_root / "devices/rg28xx/vendor/usr/keylayout/Anbernic_RG28XX_Controller.kl",
        repo_root / "configs/retroarch/Anbernic_RG28XX_Controller.cfg",
        repo_root / "scripts/build_rg28xx_port.sh",
        repo_root / ".github/workflows/build-rg28xx-image.yml",
        repo_root / "CREDITS.md",
        repo_root / "launcher/app/src/main/AndroidManifest.xml",
        repo_root / "launcher/app/src/main/java/dev/mournedd/rg28xx/home/ConsoleHomeView.java",
        repo_root / "assets/boot/rg28xx-anberdroid-bootlogo.bmp",
        repo_root / "devices/rg28xx/vendor/bin/rg28xx-performance.sh",
        repo_root / "devices/rg28xx/vendor/bin/rg28xx-offline-profile.sh",
        repo_root / "devices/rg28xx/vendor/bin/rg28xx-fstrim.sh",
        repo_root / "COMPACT.md",
        repo_root / "scripts/build_rg28xx_kernel.sh",
        repo_root / "scripts/apply_keymint_fix.py",
        repo_root / "scripts/apply_bootlog_fix.py",
        repo_root / "kernel/panel/rg28xx_panel.c",
        repo_root / "kernel/patches/0001-rg28xx-panel.patch",
        repo_root / "kernel/patches/0007-allwinner-vsync-queue-consume.patch",
        repo_root / "kernel/patches/0003-allwinner-vsync-timestamp-compat.patch",
        repo_root / "kernel/patches/0004-rg28xx-legacy-audio-bindings.patch",
        repo_root / "kernel/patches/0005-rg28xx-legacy-audio-drivers.patch",
        repo_root / "kernel/patches/0006-sunxi-ion-cma-failure.patch",
        repo_root / "kernel/patches/0008-rg28xx-axp2202-power-wiring.patch",
        repo_root / "kernel/patches/0009-rg28xx-axp2202-usb-type-4.9.patch",
        repo_root / "kernel/patches/0010-rg28xx-alpha9-dts-fixes.patch",
        repo_root / "ALPHA9.md",
        repo_root / "kernel/patches/0011-rg28xx-alpha10-acin-gpio-cells.patch",
        repo_root / "kernel/patches/0012-rg28xx-alpha10-disp-hv-lcd-div.patch",
        repo_root / "ALPHA10.md",
        repo_root / "kernel/axp2202/axp2101.h",
        repo_root / "kernel/axp2202/axp2101.c",
        repo_root / "kernel/axp2202/axp2101-i2c.c",
        repo_root / "kernel/axp2202/axp2101-regulator.c",
        repo_root / "kernel/axp2202/axp2101-pek.c",
        repo_root / "kernel/axp2202/axp2202_battery.c",
        repo_root / "kernel/axp2202/axp2202_charger.h",
        repo_root / "kernel/axp2202/axp2202_usb_power.c",
        repo_root / "kernel/axp2202/axp2202_gpio_power.c",
        repo_root / "scripts/verify_rg28xx_image.py",
        repo_root / "scripts/validate_verification_report.py",
        repo_root / "devices/rg28xx/vendor/etc/dispconfigs/homlet-default.json",
    ]
    missing = [str(path.relative_to(repo_root)) for path in required if not path.is_file()]
    if missing:
        raise PortError(f"missing RG28XX port files: {', '.join(missing)}")

    init_text = required[0].read_text(encoding="utf-8")
    forbidden_init = ("lid-sleep", "8821cs", "rtl_btlpm", "persist.vendor.bluetooth_port")
    found = [token for token in forbidden_init if token in init_text]
    if found:
        raise PortError(f"RG28XX init still contains unsupported hardware: {', '.join(found)}")
    if "RG28XX_VENDOR_REVISION" not in init_text or "rg28xx-hidl-memory" not in init_text:
        raise PortError("RG28XX init is missing its board identity or video allocator service")

    display_config = json.loads(required[-1].read_text(encoding="utf-8"))
    display0 = display_config.get("Display0", {})
    if display0.get("OverrideFramebufferSize") != 0:
        raise PortError("RG28XX display config still overrides the native framebuffer")
    if (display0.get("FramebufferWidth"), display0.get("FramebufferHeight")) != (480, 640):
        raise PortError("RG28XX display config is not the native 480x640 scanout")

    keylayout = required[1].read_text(encoding="utf-8")
    forbidden_input = ("BUTTON_THUMBL", "BUTTON_THUMBR", "axis 0x02", "axis 0x03")
    found = [token for token in forbidden_input if token in keylayout]
    if found:
        raise PortError(f"RG28XX keylayout still declares analog controls: {', '.join(found)}")

    # Alpha.15/16: Android's EventHub selects a keylayout by the
    # input device's evdev name, which for the gpio-keys-polled
    # platform device is "soc@03000000:gpio_keys" (run #38 logcat).
    # The Anbernic_RG28XX_Controller.kl name never matches, so the
    # gamepad fell back to the donor's legacy-layout Generic.kl
    # (306=BUTTON_C, 310=BUTTON_L1, 312=BUTTON_L2, ...). But the
    # raw evdev name is not the probed filename either: AOSP's
    # getCanonicalName() replaces every character outside
    # [0-9A-Za-z_-] with '_', so EventHub probes
    # "soc_03000000_gpio_keys.kl" in /odm, /vendor, /system order.
    # Alpha.15 shipped only the raw-name file and run #39 proved
    # it is never loaded (EventHub still logged Generic.kl).
    # Alpha.16 ships BOTH files with identical maps and asserts
    # them the way EventHub performs the lookup: simulate the
    # derivation, then require the derived file to exist and to
    # cover every code the DTS gpio_keys node emits (EV_KEY
    # 0x130-0x13b less the unpopulated 0x139, volume 0x72/0x73,
    # EV_ABS hat axes 0x10/0x11). See ALPHA16.md workstream A.
    gamepad_device_name = "soc@03000000:gpio_keys"
    canonical_keylayout_name = eventhub_canonical_name(gamepad_device_name)
    if canonical_keylayout_name != "soc_03000000_gpio_keys":
        raise PortError(
            "EventHub canonical-name simulation drifted: "
            f"{gamepad_device_name!r} -> {canonical_keylayout_name!r}"
        )
    expected_keys = {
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
    expected_axes = {0x10: "HAT_X", 0x11: "HAT_Y"}
    keylayout_dir = repo_root / "devices/rg28xx/vendor/usr/keylayout"
    for filename in (gamepad_device_name + ".kl", canonical_keylayout_name + ".kl"):
        keylayout_path = keylayout_dir / filename
        if not keylayout_path.is_file():
            raise PortError(
                f"gamepad keylayout {filename} is missing; "
                "Android would fall back to Generic.kl for the gamepad"
            )
        device_keys, device_axes = parse_keylayout_maps(
            keylayout_path.read_text(encoding="utf-8")
        )
        if device_keys != expected_keys:
            raise PortError(
                f"gamepad keylayout {filename} key map drifted from the "
                f"DTS gpio_keys codes: {device_keys}"
            )
        if device_axes != expected_axes:
            raise PortError(
                f"gamepad keylayout {filename} hat axes drifted from "
                f"the DTS: {device_axes}"
            )

    # Alpha.15: the vsync timestamp arm/fallback patch must be in
    # the tree and wired into the kernel build (see ALPHA15.md).
    vsync_patch = (
        repo_root / "kernel/patches/0022-rg28xx-alpha15-vsync-timestamp-arm.patch"
    )
    if not vsync_patch.is_file():
        raise PortError("alpha.15 vsync timestamp patch 0022 is missing")
    kernel_build = (repo_root / "scripts/build_rg28xx_kernel.sh").read_text(
        encoding="utf-8"
    )
    if "0022-rg28xx-alpha15-vsync-timestamp-arm.patch" not in kernel_build:
        raise PortError("kernel build does not apply the alpha.15 vsync patch 0022")

    # Alpha.16: the lcd_frm A/B patch must be in the tree and
    # wired into the kernel build (see ALPHA16.md workstream B).
    frm_patch = (
        repo_root / "kernel/patches/0023-rg28xx-alpha16-frm-bypass.patch"
    )
    if not frm_patch.is_file():
        raise PortError("alpha.16 frm bypass patch 0023 is missing")
    if "0023-rg28xx-alpha16-frm-bypass.patch" not in kernel_build:
        raise PortError("kernel build does not apply the alpha.16 frm patch 0023")

    # Alpha.17: the porch-revert patch must be in the tree and
    # wired into the kernel build (see ALPHA17.md). It reverts
    # lcd_ht/lcd_hbp to the run-#36 contract as one variable.
    porch_patch = (
        repo_root / "kernel/patches/0024-rg28xx-alpha17-porch-revert.patch"
    )
    if not porch_patch.is_file():
        raise PortError("alpha.17 porch revert patch 0024 is missing")
    if "0024-rg28xx-alpha17-porch-revert.patch" not in kernel_build:
        raise PortError("kernel build does not apply the alpha.17 porch patch 0024")

    retroarch = required[2].read_text(encoding="utf-8")
    if 'input_device = "soc@03000000:gpio_keys"' not in retroarch:
        raise PortError("RetroArch autoconfig does not target the RG28XX input device")
    if any(token in retroarch for token in ("input_l3_btn", "input_r3_btn", "_axis")):
        raise PortError("RetroArch autoconfig still declares RG34XX SP analog controls")

    global_retroarch = (repo_root / "configs/retroarch/retroarch.cfg").read_text(
        encoding="utf-8"
    )
    if any(token in global_retroarch for token in ("input_player1_l3_btn", "input_player1_r3_btn", "input_player1_l_x_plus_axis")):
        raise PortError("RetroArch defaults still declare controls absent from RG28XX")
    if 'input_toggle_fast_forward_btn = "105"' not in global_retroarch:
        raise PortError("RetroArch fast-forward is not mapped to RG28XX R2")

    workflow = required[4].read_text(encoding="utf-8")
    if "da3cb4309ac77278dcda9978d713c9d239c0bb94b13cb2b4d4c325861a7a4aea" not in workflow:
        raise PortError("GitHub image build does not pin the validated RG28XX stock donor")
    if "pvaibhav/BaseOS/releases/download/v1.5.4" not in workflow:
        raise PortError("GitHub image build is missing the matched RG28XX BaseOS image")
    if "scripts/build_rg28xx_port.sh" not in workflow or "actions/upload-artifact@v4" not in workflow:
        raise PortError("GitHub image build is missing the builder or artifact upload")
    if "67681fd18292427b829063b1fcc93f3c4b8fbe6948eed65a69ea6e9f30979e31" not in workflow:
        raise PortError("GitHub image build is missing the verified V43 base checksum")
    if "icameronrb/RG34XXSP-AnberDroid/releases/download/v43" not in workflow:
        raise PortError("GitHub image build is missing the credited V43 release URL")
    workflow_markers = (
        "0cd0547ea405b84b5b60fbc92978ac1bc2b68055",
        "sun50iw9p1smp_h700_android_defconfig",
        "0f40677ff8a4440af8e105b2be433b1aec0e04258cbc0c53c4f05f7c458698dd",
        "--kernel-image",
        "--kernel-dtb",
        "--mali-module",
    )
    missing_workflow = [marker for marker in workflow_markers if marker not in workflow]
    if missing_workflow:
        raise PortError(
            f"GitHub image build is missing source pins: {', '.join(missing_workflow)}"
        )
    if "magisk" in workflow.lower():
        raise PortError("alpha.7 removed Magisk; the image workflow must not reference it")

    credits = required[5].read_text(encoding="utf-8")
    credit_markers = (
        "Andr36oid",
        "icameronrb",
        "BaseOS",
        "pvaibhav",
        "KNULLI",
        "Mikhailzrick",
        "Batocera",
        "RetroArch",
    )
    missing_credits = [marker for marker in credit_markers if marker not in credits]
    if missing_credits:
        raise PortError(f"credits are missing required upstreams: {', '.join(missing_credits)}")

    launcher_manifest = required[6].read_text(encoding="utf-8")
    launcher_source = required[7].read_text(encoding="utf-8")
    if "android.intent.category.HOME" not in launcher_manifest:
        raise PortError("RG28XX Home does not declare the Android HOME category")
    for marker in ("EXPORT DIAGNOSTICS", "RECOVERY CENTER", "KEYCODE_DPAD_CENTER"):
        if marker not in launcher_source:
            raise PortError(f"RG28XX Home is missing controller feature: {marker}")
    for forbidden in ("runRoot", "topjohnwu", "MAGISK", "ROOT"):
        if forbidden in launcher_source:
            raise PortError(f"RG28XX Home still contains removed root UI: {forbidden}")
    validate_bmp(required[8], 480, 640, 24)

    performance = required[9].read_text(encoding="utf-8")
    performance_markers = (
        "write_if()",
        "comp_algorithm",
        "lowmemorykiller/parameters/minfree",
        "mmcblk*/queue",
        "scaling_available_governors",
        "/sys/class/devfreq/",
        "/sys/class/thermal/thermal_zone*",
    )
    missing_performance = [marker for marker in performance_markers if marker not in performance]
    if missing_performance:
        raise PortError(
            f"RG28XX guarded performance profile is incomplete: {', '.join(missing_performance)}"
        )
    forbidden_performance = ("touchboost", "trip_point", "cooling_device", "voltage",
                             "rg28xx-game-boost", "set_boost_mode")
    found = [marker for marker in forbidden_performance if marker in performance.lower()]
    if found:
        raise PortError(f"RG28XX performance profile contains unsafe or irrelevant tuning: {', '.join(found)}")

    offline = required[10].read_text(encoding="utf-8")
    if any(marker not in offline for marker in ("window_animation_scale", "deviceidle disable", "logcat -G 256K")):
        raise PortError("RG28XX offline Android profile is incomplete")
    trim = required[11].read_text(encoding="utf-8")
    if "604800" not in trim or "for mountpoint in /data /cache" not in trim:
        raise PortError("RG28XX periodic fstrim guard is incomplete")

    # Alpha.8: the vendored AXP2202 PMIC driver family must stay complete
    # and wired into the kernel build. These are the load-bearing markers:
    # the DT compatible match, the CLDO rail the audio codec's avcc supply
    # names, the battery power-supply registration, and the build wiring.
    axp_checks = {
        "kernel/axp2202/axp2101-i2c.c": ('.compatible = "x-powers,axp2202"',),
        "kernel/axp2202/axp2101.c": ("axp2202_cells", "axp2202_regmap_config"),
        "kernel/axp2202/axp2101-regulator.c": ("AXP2202_CLDO1", "AXP2202_CPUSLDO"),
        "kernel/axp2202/axp2202_battery.c": (
            "axp2202-bat-power-supply",
            "power_supply_register",
            "pmu_init_chgvol",
            "adapt reset gauge: soc <= 5",
        ),
        "kernel/axp2202/axp2202_usb_power.c": ("axp2202-usb-power-supply",),
        "kernel/patches/0008-rg28xx-axp2202-power-wiring.patch": (
            "CONFIG_AXP2202_POWER",
            "axp2202_battery.o",
        ),
        "kernel/patches/0009-rg28xx-axp2202-usb-type-4.9.patch": (
            "axp2202_usb_is_sdp_type",
        ),
        "kernel/patches/0010-rg28xx-alpha9-dts-fixes.patch": (
            "gpio_power_supply",
            "vcc33_audio-supply",
            "clocks = <0x78 0x07 0x102>;",
        ),
        "kernel/patches/0011-rg28xx-alpha10-acin-gpio-cells.patch": (
            "pmu_vbus_det_gpio",
            "pmu_acin_det_gpio",
            "0xffffffff 0xffffffff 0xffffffff",
        ),
        "kernel/patches/0012-rg28xx-alpha10-disp-hv-lcd-div.patch": (
            "disp_al_tcon.c",
            "{LCD_IF_HV, 6, 2, 1, 0}",
        ),
        "scripts/build_rg28xx_kernel.sh": (
            "kernel/axp2202",
            "--enable AXP2202_POWER",
            "CONFIG_AXP2202_POWER=y",
            "pmu_init_chgvol",
            "0009-rg28xx-axp2202-usb-type-4.9.patch",
            "0010-rg28xx-alpha9-dts-fixes.patch",
            "0011-rg28xx-alpha10-acin-gpio-cells.patch",
            "0012-rg28xx-alpha10-disp-hv-lcd-div.patch",
        ),
    }
    for relative, markers in axp_checks.items():
        text = (repo_root / relative).read_text(encoding="utf-8")
        missing_markers = [marker for marker in markers if marker not in text]
        if missing_markers:
            raise PortError(
                f"alpha.8 AXP2202 support is incomplete in {relative}: "
                f"{', '.join(missing_markers)}"
            )

    # Compact variant (Option 3): the design/safety document must stay with
    # the tooling that implements it.
    compact_doc = (repo_root / "COMPACT.md").read_text(encoding="utf-8")
    compact_markers = (
        "STARTUP_LAYOUT_VALID",
        "patch-compact-boot",
        "--compact-userdata-mib",
        "12,000,000,000",
    )
    missing_compact = [marker for marker in compact_markers if marker not in compact_doc]
    if missing_compact:
        raise PortError(
            f"COMPACT.md is missing required content: {', '.join(missing_compact)}"
        )

    # Alpha.9: the hardware-diagnosis document must stay with the fixes it
    # justifies (acin enable, codec clocks/supply, gauge SOC guard).
    alpha9_doc = (repo_root / "ALPHA9.md").read_text(encoding="utf-8")
    alpha9_markers = (
        "bat_radio:4",
        "gpio_power_supply",
        "moduleclk not exist",
        "vcc33_audio-supply",
        "STARTUP_LAYOUT_VALID=1",
    )
    missing_alpha9 = [marker for marker in alpha9_markers if marker not in alpha9_doc]
    if missing_alpha9:
        raise PortError(
            f"ALPHA9.md is missing required content: {', '.join(missing_alpha9)}"
        )

    # Alpha.10: the diagnosis document must stay with the fixes it
    # justifies (six-cell PMU GPIO specifiers, DISP HV lcd_div=2).
    alpha10_doc = (repo_root / "ALPHA10.md").read_text(encoding="utf-8")
    alpha10_markers = (
        "arguments longer than property",
        "#gpio-cells",
        "lcd_div",
        "dclk(24000000)",
        "STARTUP_LAYOUT_VALID=1",
    )
    missing_alpha10 = [marker for marker in alpha10_markers if marker not in alpha10_doc]
    if missing_alpha10:
        raise PortError(
            f"ALPHA10.md is missing required content: {', '.join(missing_alpha10)}"
        )

    # Alpha.13: the forensic document must stay with the changes it
    # justifies (mainline timing set via patches 0019/0020, the
    # vendor-format 480x640 bootlogo, and the run #36 milestone).
    alpha13_doc = (repo_root / "ALPHA13.md").read_text(encoding="utf-8")
    alpha13_markers = (
        "BOOT_COMPLETED",
        "rg28xx_mode",
        "tcon_div(13)",
        "dclk(22153846)",
        "480x640",
    )
    missing_alpha13 = [marker for marker in alpha13_markers if marker not in alpha13_doc]
    if missing_alpha13:
        raise PortError(
            f"ALPHA13.md is missing required content: {', '.join(missing_alpha13)}"
        )

    # Alpha.14: the forensic document must stay with the changes it
    # justifies (the true stock timing set -- ht 606 / hbp 66 /
    # frm 1 from both DTBs in the stock BaseOS image, boot_package
    # included -- via patch 0021, the alpha.12 chain re-derived to
    # b8d6ebd8..., and lcd_hv_clk_phase held at 0 as the next
    # single-variable test).
    alpha14_doc = (repo_root / "ALPHA14.md").read_text(encoding="utf-8")
    alpha14_markers = (
        "BOOT_COMPLETED",
        "606",
        "boot_package",
        "b8d6ebd8",
        "lcd_hv_clk_phase",
    )
    missing_alpha14 = [marker for marker in alpha14_markers if marker not in alpha14_doc]
    if missing_alpha14:
        raise PortError(
            f"ALPHA14.md is missing required content: {', '.join(missing_alpha14)}"
        )

    # Alpha.16: the forensic document must stay with the changes
    # it justifies (the EventHub canonical-name keylayout fix --
    # getCanonicalName() maps the gamepad to
    # soc_03000000_gpio_keys -- and the lcd_frm single-variable
    # A/B via patch 0023, chain hash a860e976...).
    alpha16_doc = (repo_root / "ALPHA16.md").read_text(encoding="utf-8")
    alpha16_markers = (
        "BOOT_COMPLETED",
        "soc_03000000_gpio_keys",
        "getCanonicalName",
        "a860e976",
        "lcd_frm",
    )
    missing_alpha16 = [marker for marker in alpha16_markers if marker not in alpha16_doc]
    if missing_alpha16:
        raise PortError(
            f"ALPHA16.md is missing required content: {', '.join(missing_alpha16)}"
        )

    # Alpha.17: the test-design document must stay with the
    # change it justifies (the lcd_ht/lcd_hbp porch revert to
    # the run-#36 contract via patch 0024, chain hash
    # b8d6ebd8..., framed as a deliberate deviation test --
    # alpha.14's true-stock finding stands).
    alpha17_doc = (repo_root / "ALPHA17.md").read_text(encoding="utf-8")
    alpha17_markers = (
        "BOOT_COMPLETED",
        "0024",
        "b8d6ebd8",
        "lcd_ht",
        "lcd_hbp",
    )
    missing_alpha17 = [marker for marker in alpha17_markers if marker not in alpha17_doc]
    if missing_alpha17:
        raise PortError(
            f"ALPHA17.md is missing required content: {', '.join(missing_alpha17)}"
        )
    return {"status": "PASS", "target": "Anbernic RG28XX", "files_checked": len(required)}


def command_inspect(args) -> dict[str, object]:
    with args.image.open("rb") as image:
        partitions = verify_android_layout(image, allow_compact_userdata=True)
        image.seek(BOOT_OFFSET)
        boot = BootImage(image.read(BOOT_SIZE))
    return {"image": str(args.image), "partitions": partitions, "boot": boot.describe()}


def command_prepare(args) -> dict[str, object]:
    result = prepare_board(
        args.image,
        donor_root=args.donor_root,
        stock_image=args.stock_image,
        use_donor_kernel=args.use_donor_kernel,
        bootlogo_path=args.bootlogo,
        kernel_path=args.kernel_image,
        dtb_path=args.kernel_dtb,
    )
    if args.manifest:
        args.manifest.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def command_extract_boot(args) -> dict[str, object]:
    if args.output.exists():
        raise PortError(f"refusing to overwrite existing boot image: {args.output}")
    with args.image.open("rb") as image:
        verify_android_layout(image, allow_compact_userdata=True)
        image.seek(BOOT_OFFSET)
        boot_data = image.read(BOOT_SIZE)
    if len(boot_data) != BOOT_SIZE:
        raise PortError("image is truncated inside the Android boot partition")
    boot = BootImage(boot_data)
    args.output.write_bytes(boot_data)
    return {
        "output": str(args.output),
        "bytes": len(boot_data),
        "sha256": sha256_bytes(boot_data),
        "boot": boot.describe(),
    }


def command_replace_boot(args) -> dict[str, object]:
    patched = args.boot_image.read_bytes()
    if len(patched) > BOOT_SIZE:
        raise PortError(f"patched boot image exceeds the {BOOT_SIZE}-byte boot partition")
    boot = BootImage(patched)
    padded = patched + bytes(BOOT_SIZE - len(patched))
    with args.image.open("r+b") as image:
        verify_android_layout(image, allow_compact_userdata=True)
        image.seek(BOOT_OFFSET)
        image.write(padded)
        image.flush()
        os.fsync(image.fileno())
    return {
        "image": str(args.image),
        "boot_image": str(args.boot_image),
        "boot_sha256": sha256_bytes(padded),
        "boot": boot.describe(),
    }


def command_patch_compact_boot(args) -> dict[str, object]:
    if args.output.exists():
        raise PortError(f"refusing to overwrite existing boot image: {args.output}")
    boot_data = args.boot_image.read_bytes()
    patched, result = patch_compact_boot(
        boot_data, args.min_userdata_mib * 1024 * 1024
    )
    args.output.write_bytes(patched)
    result.update(
        {"boot_image": str(args.boot_image), "output": str(args.output)}
    )
    if args.manifest:
        try:
            manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise PortError(f"invalid board manifest: {error}") from error
        manifest.update(result)
        args.manifest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return result


def command_compact_userdata(args) -> dict[str, object]:
    result = compact_userdata(args.image, args.size_mib * 1024 * 1024)
    if args.manifest:
        try:
            manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise PortError(f"invalid board manifest: {error}") from error
        manifest.update(result)
        args.manifest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return result


def command_record_full_layout(args) -> dict[str, object]:
    result = record_full_layout(args.image)
    if args.manifest:
        try:
            manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise PortError(f"invalid board manifest: {error}") from error
        manifest.update(result)
        args.manifest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return result


def command_record_compact_layout(args) -> dict[str, object]:
    result = record_compact_layout(args.image)
    if args.manifest:
        try:
            manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise PortError(f"invalid board manifest: {error}") from error
        manifest.update(result)
        args.manifest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return result


def command_finalize_manifest(args) -> dict[str, object]:
    try:
        data = json.loads(args.board_manifest.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise PortError(f"invalid board manifest: {error}") from error
    if data.get("target") != "Anbernic RG28XX":
        raise PortError("board manifest is not for Anbernic RG28XX")
    data.pop("image", None)
    data.update(
        {
            "source_image": args.source_image.name,
            "output_image": args.output_image.name,
            "output_bytes": args.output_image.stat().st_size,
            "output_sha256": sha256_file(args.output_image),
            "builder": "scripts/build_rg28xx_port.sh",
        }
    )
    boot_image = getattr(args, "boot_image", None)
    if boot_image is not None:
        data.update(
            {
                "stock_boot_image": boot_image.name,
                "stock_boot_bytes": boot_image.stat().st_size,
                "stock_boot_sha256": sha256_file(boot_image),
                "root": "none-stock-boot",
            }
        )
    args.manifest.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return {
        "manifest": str(args.manifest),
        "output_sha256": data["output_sha256"],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    inspect_parser = subparsers.add_parser("inspect", help="verify and describe an Andr36oid raw image")
    inspect_parser.add_argument("image", type=Path)
    inspect_parser.set_defaults(handler=command_inspect)

    prepare_parser = subparsers.add_parser(
        "prepare-board", help="replace board-specific boot data and RG28XX boot artwork"
    )
    prepare_parser.add_argument("--image", required=True, type=Path)
    donor_group = prepare_parser.add_mutually_exclusive_group(required=True)
    donor_group.add_argument("--stock-image", type=Path)
    donor_group.add_argument("--donor-root", type=Path)
    prepare_parser.add_argument("--manifest", type=Path)
    prepare_parser.add_argument(
        "--bootlogo",
        type=Path,
        help="validated custom 640x480 32-bit BMP boot artwork",
    )
    prepare_parser.add_argument(
        "--kernel-image",
        type=Path,
        help="source-built gzip-compressed RG28XX Linux kernel",
    )
    prepare_parser.add_argument(
        "--kernel-dtb",
        type=Path,
        help="source-compiled RG28XX DTB installed into Android boot and U-Boot package",
    )
    prepare_parser.add_argument(
        "--use-donor-kernel",
        action="store_true",
        help="legacy KNULLI mode: replace the Android kernel as well as the DTB",
    )
    prepare_parser.set_defaults(handler=command_prepare)

    extract_boot_parser = subparsers.add_parser(
        "extract-boot", help="extract the validated Android boot partition"
    )
    extract_boot_parser.add_argument("image", type=Path)
    extract_boot_parser.add_argument("output", type=Path)
    extract_boot_parser.set_defaults(handler=command_extract_boot)

    replace_boot_parser = subparsers.add_parser(
        "replace-boot", help="safely install a replacement boot image into a raw image"
    )
    replace_boot_parser.add_argument("image", type=Path)
    replace_boot_parser.add_argument("boot_image", type=Path)
    replace_boot_parser.set_defaults(handler=command_replace_boot)

    compact_boot_parser = subparsers.add_parser(
        "patch-compact-boot",
        help="lower the native handoff userdata minimum inside a boot image",
    )
    compact_boot_parser.add_argument("boot_image", type=Path)
    compact_boot_parser.add_argument("output", type=Path)
    compact_boot_parser.add_argument("--min-userdata-mib", type=int, default=2048)
    compact_boot_parser.add_argument("--manifest", type=Path)
    compact_boot_parser.set_defaults(handler=command_patch_compact_boot)

    compact_parser = subparsers.add_parser(
        "compact-userdata", help="shrink userdata GPT geometry after resize2fs"
    )
    compact_parser.add_argument("image", type=Path)
    compact_parser.add_argument("--size-mib", type=int, default=512)
    compact_parser.add_argument("--manifest", type=Path)
    compact_parser.set_defaults(handler=command_compact_userdata)

    full_layout_parser = subparsers.add_parser(
        "record-full-layout",
        help="validate and record the original GPT layout required by native startup",
    )
    full_layout_parser.add_argument("image", type=Path)
    full_layout_parser.add_argument("--manifest", type=Path)
    full_layout_parser.set_defaults(handler=command_record_full_layout)

    compact_layout_parser = subparsers.add_parser(
        "record-compact-layout",
        help="validate and record a compact GPT layout for the patched native handoff",
    )
    compact_layout_parser.add_argument("image", type=Path)
    compact_layout_parser.add_argument("--manifest", type=Path)
    compact_layout_parser.set_defaults(handler=command_record_compact_layout)

    manifest_parser = subparsers.add_parser(
        "finalize-manifest", help="add final image metadata to a board manifest"
    )
    manifest_parser.add_argument("--board-manifest", required=True, type=Path)
    manifest_parser.add_argument("--source-image", required=True, type=Path)
    manifest_parser.add_argument("--output-image", required=True, type=Path)
    manifest_parser.add_argument("--manifest", required=True, type=Path)
    manifest_parser.add_argument("--boot-image", type=Path)
    manifest_parser.set_defaults(handler=command_finalize_manifest)

    inflate_parser = subparsers.add_parser("inflate-sparse", help="decompress an image while preserving zero holes")
    inflate_parser.add_argument("source", type=Path)
    inflate_parser.add_argument("destination", type=Path)
    inflate_parser.set_defaults(handler=lambda args: inflate_sparse(args.source, args.destination) or {"status": "OK"})

    properties_parser = subparsers.add_parser("patch-properties", help="apply RG28XX Android identity properties")
    properties_parser.add_argument("namespace", choices=sorted(PROPERTY_SETS))
    properties_parser.add_argument("path", type=Path)
    properties_parser.set_defaults(handler=lambda args: patch_properties(args.path, args.namespace) or {"status": "OK"})

    vintf_parser = subparsers.add_parser("patch-vintf", help="remove unsupported RG28XX HAL declarations")
    vintf_parser.add_argument("path", type=Path)
    vintf_parser.set_defaults(handler=lambda args: patch_vintf(args.path) or {"status": "OK"})

    tree_parser = subparsers.add_parser("validate-tree", help="check repository RG28XX invariants")
    tree_parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    tree_parser.set_defaults(handler=lambda args: validate_tree(args.repo_root.resolve()))
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = args.handler(args)
    except (OSError, PortError, ET.ParseError) as error:
        parser.exit(2, f"ERROR: {error}\n")
    if result is not None:
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

