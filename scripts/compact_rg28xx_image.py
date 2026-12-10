#!/usr/bin/env python3
"""Package a compact seed with a pre-handoff, exact-GPT restoration init.

Run only after offline e2fsck/resize2fs and after the optional Magisk patch.
The wrapper is outside Magisk so even its preinit sees the restored geometry.
"""
from __future__ import annotations
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import stat
import struct

from rg28xx_image import (BOOT_OFFSET, BOOT_SIZE, BootImage, PortError,
    EXPECTED_RAW_BYTES, compact_userdata, record_full_layout, verify_android_layout)

HEAD = 34 * 512
TAIL = 33 * 512
PREFIX = 'rg28xx-storage/'
MIN_CARD_BYTES = 30_000_000_000


def read_cpio(data: bytes) -> list[tuple[str, int, bytes, bytes]]:
    """Read newc without extracting paths onto the build host."""
    entries = []
    seen = set()
    offset = 0
    while offset + 110 <= len(data):
        header = data[offset:offset + 110]
        if header[:6] != b'070701':
            raise PortError('ramdisk is not a newc archive')
        fields = [int(header[i:i + 8], 16) for i in range(6, 110, 8)]
        size, namesize = fields[6], fields[11]
        name_start = offset + 110
        start = (name_start + namesize + 3) & ~3
        end = start + size
        if namesize < 1 or end > len(data) or data[name_start + namesize - 1] != 0:
            raise PortError('truncated newc entry')
        name = data[name_start:name_start + namesize - 1].decode('utf-8')
        if name == 'TRAILER!!!':
            return entries
        if name in seen or name.startswith('/') or '..' in name.split('/'):
            raise PortError('unsafe or duplicate ramdisk entry')
        seen.add(name)
        entries.append((name, fields[1], data[start:end], header))
        offset = (end + 3) & ~3
    raise PortError('ramdisk has no newc trailer')


def write_cpio(entries: list[tuple[str, int, bytes, bytes]]) -> bytes:
    output = bytearray()
    for index, (name, mode, data, old_header) in enumerate(
            entries + [('TRAILER!!!', stat.S_IFREG, b'', b'')]):
        encoded = name.encode() + b'\0'
        fields = ([int(old_header[i:i + 8], 16) for i in range(6, 110, 8)]
                  if old_header else [index + 1000, mode, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0])
        fields[1], fields[6], fields[11] = mode, len(data), len(encoded)
        output.extend(b'070701' + ''.join(f'{v:08x}' for v in fields).encode())
        output.extend(encoded)
        output.extend(bytes(-len(output) % 4))
        output.extend(data)
        output.extend(bytes(-len(output) % 4))
    output.extend(bytes(-len(output) % 512))
    return bytes(output)


def wrap_boot(data: bytes, helper: bytes, templates: dict[str, bytes]) -> bytes:
    # Only a statically linked AArch64 executable belongs on the device.
    if (len(helper) < 64 or helper[:6] != b'\x7fELF\x02\x01' or
            struct.unpack_from('<H', helper, 18)[0] != 183):
        raise PortError('storage init must be an AArch64 ELF64 executable')
    phoff = struct.unpack_from('<Q', helper, 32)[0]
    entsize, count = struct.unpack_from('<HH', helper, 54)
    if entsize < 56 or not count or phoff + entsize * count > len(helper):
        raise PortError('invalid storage init ELF program headers')
    if any(struct.unpack_from('<I', helper, phoff + i * entsize)[0] == 3 for i in range(count)):
        raise PortError('storage init must be statically linked (no PT_INTERP)')
    boot = BootImage(data)
    entries = read_cpio(gzip.decompress(boot.ramdisk))
    if any(n == 'init.rg28xx-next' or n.startswith(PREFIX) for n, *_ in entries):
        raise PortError('storage wrapper already installed')
    existing = [e for e in entries if e[0] == 'init']
    if len(existing) != 1 or not stat.S_ISREG(existing[0][1]) or not existing[0][2]:
        raise PortError('expected one regular executable ramdisk init')
    entries = [('init.rg28xx-next' if n == 'init' else n, m, d, h) for n, m, d, h in entries]
    entries += [('init', stat.S_IFREG | 0o755, helper, b''),
                ('rg28xx-storage', stat.S_IFDIR | 0o700, b'', b'')]
    entries += [(PREFIX + name, stat.S_IFREG | 0o600, payload, b'')
                for name, payload in templates.items()]
    boot.ramdisk = gzip.compress(write_cpio(entries), mtime=0)
    result = boot.build(len(data))
    check = {n: d for n, _, d, _ in read_cpio(gzip.decompress(BootImage(result).ramdisk))}
    if check['init'] != helper or check['init.rg28xx-next'] != existing[0][2]:
        raise PortError('init did not survive ramdisk repack')
    return result


def validate_gpt_pair(image: Path) -> None:
    """Check both GPT copies, including exact table bytes and disk bounds."""
    import zlib
    with image.open('rb') as f:
        verify_android_layout(f, allow_compact_userdata=True)
        f.seek(512)
        primary = f.read(512)
        backup_lba = struct.unpack_from('<Q', primary, 32)[0]
        table_lba, count, size, crc = struct.unpack_from('<QIII', primary, 72)
        if table_lba != 2 or not 1 <= count <= 128 or size != 128:
            raise PortError('unsupported restoration GPT table')
        if (backup_lba + 1) * 512 != image.stat().st_size:
            raise PortError('backup GPT is not at image end')
        f.seek(table_lba * 512)
        table = f.read(count * size)
        f.seek(backup_lba * 512)
        backup = bytearray(f.read(512))
        if len(backup) != 512 or backup[:8] != b'EFI PART':
            raise PortError('missing backup GPT')
        saved_crc = struct.unpack_from('<I', backup, 16)[0]
        struct.pack_into('<I', backup, 16, 0)
        hsize = struct.unpack_from('<I', backup, 12)[0]
        if not 92 <= hsize <= 512 or zlib.crc32(backup[:hsize]) & 0xffffffff != saved_crc:
            raise PortError('backup GPT header CRC mismatch')
        if (struct.unpack_from('<QQ', backup, 24) != (backup_lba, 1) or
                backup[40:72] != primary[40:72] or backup[80:92] != primary[80:92]):
            raise PortError('GPT copies disagree')
        backup_table = struct.unpack_from('<Q', backup, 72)[0]
        if backup_table != backup_lba - (count * size + 511) // 512:
            raise PortError('unexpected backup table position')
        f.seek(backup_table * 512)
        if f.read(count * size) != table:
            raise PortError('backup GPT table mismatch')


def compact(image: Path, helper: Path, boots: list[Path], manifest: Path) -> dict:
    record_full_layout(image)
    validate_gpt_pair(image)
    with image.open('rb') as f:
        native_head = f.read(HEAD)
        f.seek(EXPECTED_RAW_BYTES - TAIL)
        native_tail = f.read(TAIL)
    result = compact_userdata(image, 512 * 1024 * 1024)
    validate_gpt_pair(image)
    with image.open('rb') as f:
        compact_head = f.read(HEAD)
    templates = {'native-head': native_head, 'native-tail': native_tail, 'compact-head': compact_head}
    for boot_path in boots:
        boot_path.write_bytes(wrap_boot(boot_path.read_bytes(), helper.read_bytes(), templates))
    # Last boot is the flashed (Magisk) boot; stock boot gets the same wrapper.
    with image.open('r+b') as f:
        f.seek(BOOT_OFFSET)
        payload = boots[-1].read_bytes()
        if len(payload) != BOOT_SIZE:
            raise PortError('wrong boot partition size')
        f.write(payload)
    result.update(compacted_userdata=True, startup_layout='rg28xx-pre-handoff-restore-v1',
                  minimum_card_bytes=MIN_CARD_BYTES,
                  storage_init_sha256=hashlib.sha256(helper.read_bytes()).hexdigest())
    existing = json.loads(manifest.read_text())
    existing.update(result)
    manifest.write_text(json.dumps(existing, indent=2) + '\n')
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--image', type=Path, required=True)
    p.add_argument('--helper', type=Path, required=True)
    p.add_argument('--stock-boot', type=Path, required=True)
    p.add_argument('--magisk-boot', type=Path, required=True)
    p.add_argument('--manifest', type=Path, required=True)
    a = p.parse_args()
    compact(a.image, a.helper, [a.stock_boot, a.magisk_boot], a.manifest)
