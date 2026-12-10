from __future__ import annotations
import gzip
import io
import itertools
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import rg28xx_image as port
import compact_rg28xx_image as compact
import test_rg28xx_image as fixtures


def fixture(path):
    fixtures.LayoutAndPatchTests().write_gpt(path)
    with path.open('r+b') as f:
        f.seek(512)
        primary = bytearray(f.read(512))
        f.seek(1024)
        table = f.read(1024)
        backup = bytearray(primary)
        lba = port.EXPECTED_BACKUP_GPT_LBA
        struct.pack_into('<QQ', backup, 24, lba, 1)
        struct.pack_into('<Q', backup, 72, lba - 2)
        port._update_gpt_header_crc(backup)
        f.seek((lba - 2) * 512)
        f.write(table + backup)
        f.seek(port.EXPECTED_PARTITIONS[-1][1] + 1024)
        superblock = bytearray(1024)
        struct.pack_into('<I', superblock, 4, 496 * 1024 * 1024 // 4096)
        struct.pack_into('<I', superblock, 24, 2)
        superblock[56:58] = b'\x53\xef'
        f.write(superblock)


class CompactStorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.binary = Path(cls.temp.name) / 'storage-test'
        subprocess.run(['gcc', '-std=gnu99', '-Wall', '-Wextra', '-Werror', '-DSTORAGE_TEST',
                        str(ROOT / 'native/rg28xx-storage-init.c'), '-o', str(cls.binary)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def prepare(self, root):
        image = root / 'card'
        fixture(image)
        compact.validate_gpt_pair(image)
        with image.open('rb') as f:
            head = f.read(compact.HEAD)
            f.seek(port.EXPECTED_RAW_BYTES - compact.TAIL)
            tail = f.read(compact.TAIL)
        port.compact_userdata(image, 512 * 1024 * 1024)
        compact.validate_gpt_pair(image)
        with image.open('rb') as f:
            small = f.read(compact.HEAD)
        for n, d in [('native-head', head), ('compact-head', small), ('native-tail', tail)]:
            (root / n).write_bytes(d)
        return image, head, small, tail

    def test_restore_retry_and_preserve_userdata(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image, head, small, tail = self.prepare(root)
            with image.open('r+b') as f:
                f.truncate(32 * 1024**3)
                f.seek(port.EXPECTED_PARTITIONS[-1][1])
                f.write(b'userdata sentinel')
            # Exercise every combination of completed primary sector writes.
            changed = [i for i in range(0, compact.HEAD, 512) if head[i:i+512] != small[i:i+512]]
            for bits in itertools.product([False, True], repeat=len(changed)):
                mixed = bytearray(small)
                for i, done in zip(changed, bits):
                    if done: mixed[i:i+512] = head[i:i+512]
                with image.open('r+b') as f:
                    f.write(mixed)
                result = subprocess.run([str(self.binary), str(image), str(root)])
                self.assertEqual(result.returncode, int(bytes(mixed) != head))
                with image.open('rb') as f:
                    self.assertEqual(f.read(compact.HEAD), head)
                    f.seek(port.EXPECTED_RAW_BYTES - compact.TAIL)
                    self.assertEqual(f.read(compact.TAIL), tail)
                    f.seek(port.EXPECTED_PARTITIONS[-1][1])
                    self.assertEqual(f.read(17), b'userdata sentinel')
            self.assertEqual(subprocess.run([str(self.binary), str(image), str(root)]).returncode, 0)

    def test_small_card_and_unknown_layout_never_written(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image, head, small, tail = self.prepare(root)
            self.assertEqual(subprocess.run([str(self.binary), str(image), str(root)]).returncode, 2)
            with image.open('rb') as f:
                self.assertEqual(f.read(compact.HEAD), small)
            # A 16 GB card fits the native layout, but the donor grower rejects
            # it. Refuse before writes rather than boot with a 496 MiB /data.
            for capacity in (16 * 1024**3, compact.MIN_CARD_BYTES - 512,
                             (2 << 40) + 512):
                with image.open('r+b') as f:
                    f.truncate(capacity)
                self.assertEqual(subprocess.run([str(self.binary), str(image), str(root)]).returncode, 2)
                with image.open('rb') as f:
                    self.assertEqual(f.read(compact.HEAD), small)
            with image.open('r+b') as f:
                f.truncate(16 * 1024**3)
                f.seek(1600)
                f.write(b'unknown layout')
                f.seek(0)
                unknown = f.read(compact.HEAD)
            self.assertEqual(subprocess.run([str(self.binary), str(image), str(root)]).returncode, 0)
            with image.open('rb') as f:
                self.assertEqual(f.read(compact.HEAD), unknown)

    def test_rejects_missing_templates_without_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image, head, small, tail = self.prepare(root)
            (root / 'native-tail').unlink()
            self.assertEqual(subprocess.run([str(self.binary), str(image), str(root)]).returncode, 2)
            with image.open('rb') as f:
                self.assertEqual(f.read(compact.HEAD), small)

    def test_minimum_supported_capacity_restores_native_layout(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image, head, small, tail = self.prepare(root)
            with image.open('r+b') as f:
                f.truncate(compact.MIN_CARD_BYTES)
            self.assertEqual(subprocess.run([str(self.binary), str(image), str(root)]).returncode, 1)
            with image.open('rb') as f:
                self.assertEqual(f.read(compact.HEAD), head)
                f.seek(port.EXPECTED_RAW_BYTES - compact.TAIL)
                self.assertEqual(f.read(compact.TAIL), tail)

    def test_backup_crc_and_table_are_checked(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / 'image'
            fixture(image)
            with image.open('r+b') as f:
                f.seek(port.EXPECTED_RAW_BYTES - 512 + 56)
                f.write(b'bad!')
            with self.assertRaisesRegex(port.PortError, 'CRC'):
                compact.validate_gpt_pair(image)

    def test_wrap_preserves_native_init_and_archive_metadata(self):
        original, _ = fixtures.BootImageTests().make_boot_image()
        boot = port.BootImage(original)
        entries = [('init', stat.S_IFREG | 0o755, b'native payload', b''),
                   ('dev', stat.S_IFDIR | 0o755, b'', b'')]
        boot.ramdisk = gzip.compress(compact.write_cpio(entries))
        helper = bytearray(120)
        helper[:6] = b'\x7fELF\x02\x01'
        struct.pack_into('<H', helper, 18, 183)
        struct.pack_into('<Q', helper, 32, 64)
        struct.pack_into('<HH', helper, 54, 56, 1)
        struct.pack_into('<I', helper, 64, 1)
        result = compact.wrap_boot(boot.build(65536), bytes(helper), {'native-head': b'template'})
        parsed = port.BootImage(result)
        files = {n: (m, d) for n, m, d, _ in compact.read_cpio(gzip.decompress(parsed.ramdisk))}
        self.assertEqual(files['init.rg28xx-next'], (stat.S_IFREG | 0o755, b'native payload'))
        self.assertEqual(files['init'][1], bytes(helper))
        self.assertEqual(parsed.kernel, boot.kernel)
        with self.assertRaisesRegex(port.PortError, 'already installed'):
            compact.wrap_boot(result, bytes(helper), {})
        struct.pack_into('<I', helper, 64, 3)
        with self.assertRaisesRegex(port.PortError, 'statically linked'):
            compact.wrap_boot(boot.build(65536), bytes(helper), {})

    def test_cpio_truncation_and_duplicate_paths_refused(self):
        data = compact.write_cpio([('init', stat.S_IFREG | 0o755, b'x', b'')])
        with self.assertRaises(port.PortError):
            compact.read_cpio(data[:115])
        with self.assertRaises(port.PortError):
            compact.read_cpio(compact.write_cpio([('init', 0, b'', b'')] * 2))
