"""Execute the Android shell coordinator with fake block-device commands."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class StorageBootTests(unittest.TestCase):
    def run_boot(self, *, disk=100000, partition=10000, blocks=1250,
                 probe=10, grow=10, fsck=0, resize=0, mounted=False,
                 superblock_status=0):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def file(name, content, executable=False):
                path = root / name
                path.write_text(content)
                if executable: path.chmod(0o755)
                return path
            for name, value in [('disk', disk), ('start', 1000), ('part', partition), ('blocks', blocks)]:
                file(name, str(value))
            file('device', '179:8')
            file('mountinfo', '1 2 179:8 / /elsewhere rw - ext4 /dev/alias rw\n' if mounted else '')
            file('mounts', '/dev/block/mmcblk0p8 /data ext4 rw 0 0\n' if mounted else '')
            commands = root / 'commands'
            commands.mkdir()
            def command(name, body):
                file('commands/' + name, '#!/bin/sh\n' + body + '\n', True)
            command('tune2fs', f'''[ "$1" = -l ] || exit 2
echo "Block count: $(cat {root}/blocks)"
echo "Block size: 4096"
exit {superblock_status}''')
            command('grower', f'''echo "$1" >> {root}/calls
if [ "$1" = --probe ]; then exit {probe}; fi
[ {grow} != 10 ] || echo $(({disk} - 1000 - 2048)) > {root}/part
exit {grow}''')
            command('e2fsck', f'echo fsck >> {root}/calls; exit {fsck}')
            command('resize2fs', f'''echo resize >> {root}/calls
[ {resize} != 0 ] || echo $(($(cat {root}/part) / 8)) > {root}/blocks
exit {resize}''')
            for name in ['mount', 'umount', 'sync']:
                command(name, 'exit 0')
            command('setprop', f'echo reboot >> {root}/calls')
            script = (ROOT / 'devices/rg28xx/vendor/bin/rg28xx-grow-storage.sh').read_text()
            replacements = {
                'export PATH=/system/bin:/vendor/bin': f'export PATH={commands}:/usr/bin:/bin',
                '/dev/kmsg': str(root / 'log'),
                '/sys/class/block/mmcblk0p8/size': str(root / 'part'),
                '/sys/class/block/mmcblk0p8/start': str(root / 'start'),
                '/sys/class/block/mmcblk0/size': str(root / 'disk'),
                '/proc/mounts': str(root / 'mounts'),
                '/proc/self/mountinfo': str(root / 'mountinfo'),
                '/sys/class/block/mmcblk0p8/dev': str(root / 'device'),
                '/vendor/bin/rg34xx-grow-storage': str(commands / 'grower'),
                '/dev/rg28xx-storage-probe.txt': str(root / 'probe'),
                '/mnt/vendor/rg28xx-storage': str(root / 'save'),
                '/system/bin/e2fsck': str(commands / 'e2fsck'),
                '/system/bin/resize2fs': str(commands / 'resize2fs'),
                'while :; do sleep 1; done': 'exit 77',
            }
            for old, new in replacements.items(): script = script.replace(old, new)
            result = subprocess.run(['/bin/sh', str(file('boot.sh', script))], timeout=5, capture_output=True)
            calls = (root / 'calls').read_text().splitlines() if (root / 'calls').exists() else []
            success = (root / 'save/RG28XX-STORAGE-EXPANDED-v1.txt').exists()
            return result.returncode, calls, success

    def test_full_filesystem_on_small_partition_still_grows(self):
        code, calls, success = self.run_boot()
        self.assertEqual(code, 0)
        self.assertEqual(calls, ['--probe', 'fsck', '--grow', 'resize'])
        self.assertTrue(success)

    def test_complete_partition_resumes_filesystem_without_gpt_write(self):
        code, calls, success = self.run_boot(partition=96952, probe=0)
        self.assertEqual(calls, ['--probe', 'fsck', 'resize'])
        self.assertTrue(success)

    def test_complete_geometry_skips_every_mutation(self):
        code, calls, success = self.run_boot(partition=96951, blocks=12118)
        self.assertEqual(code, 0)
        self.assertEqual(calls, [])

    def test_mounted_userdata_is_never_checked_or_resized(self):
        self.assertEqual(self.run_boot(mounted=True)[1], [])

    def test_check_failure_stops_before_partition_write(self):
        _, calls, success = self.run_boot(fsck=4)
        self.assertEqual(calls, ['--probe', 'fsck'])
        self.assertFalse(success)

    def test_failed_resize_is_not_marked_complete(self):
        self.assertFalse(self.run_boot(resize=1)[2])

    def test_failed_superblock_read_cannot_mark_complete(self):
        self.assertFalse(self.run_boot(superblock_status=1)[2])

    def test_stale_kernel_partition_requires_reboot_before_resize(self):
        code, calls, success = self.run_boot(grow=11)
        self.assertEqual(code, 77)
        self.assertEqual(calls, ['--probe', 'fsck', '--grow', 'reboot'])
        self.assertFalse(success)

    def test_unrecognized_probe_never_mutates(self):
        self.assertEqual(self.run_boot(probe=2)[1], ['--probe'])
