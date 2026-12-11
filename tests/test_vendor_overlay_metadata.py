"""Exercise the same metadata walk used by the image build without root mounts."""
from pathlib import Path
import os
import shutil
import stat
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / 'scripts/vendor_overlay_metadata.sh'


class VendorOverlayMetadataTests(unittest.TestCase):
    def run_metadata(self, source, vendor, log):
        # chmod runs for real. Record privileged ownership/xattr operations;
        # the final-image verifier independently checks these inside ext4 in CI.
        script = '''
set -euo pipefail
source "$1"
chown() { printf 'owner|%s|%s\\n' "$1" "$2" >> "$METADATA_LOG"; }
set_selinux() { printf 'label|%s|%s\\n' "$1" "$2" >> "$METADATA_LOG"; }
set_vendor_overlay_metadata "$2" "$3"
'''
        return subprocess.run(['bash', '-c', script, 'metadata-test', str(HELPER),
                               str(source), str(vendor)], capture_output=True, text=True,
                              env=dict(os.environ, METADATA_LOG=str(log)))

    def test_all_actual_overlay_files_include_usr_keylayouts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = ROOT / 'devices/rg28xx/vendor'
            vendor = root / 'vendor with spaces'
            shutil.copytree(source, vendor)
            unrelated = vendor / 'unrelated'
            unrelated.write_text('leave alone')
            unrelated.chmod(0o600)
            for path in vendor.rglob('*'):
                if path.is_file() and path != unrelated: path.chmod(0o600)
            log = root / 'calls'
            result = self.run_metadata(source, vendor, log)
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = log.read_text().splitlines()
            files = sorted(p for p in source.rglob('*') if p.is_file())
            for src in files:
                relative = src.relative_to(source)
                target = vendor / relative
                is_script = relative.parts[0] == 'bin'
                context = 'vendor_file' if is_script else 'vendor_configs_file'
                self.assertIn(f'owner|0:0|{target}', calls)
                self.assertIn(f'label|u:object_r:{context}:s0|{target}', calls)
                self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o755 if is_script else 0o644)
                self.assertEqual(target.read_bytes(), src.read_bytes())
            for name in ['ANBERNIC-keys.kl', 'Anbernic_RG28XX_Controller.kl', 'axp2202-pek.kl']:
                self.assertIn(f'label|u:object_r:vendor_configs_file:s0|{vendor / "usr/keylayout" / name}', calls)
            self.assertEqual(stat.S_IMODE(unrelated.stat().st_mode), 0o600)
            self.assertFalse(any(str(unrelated) in call for call in calls))
            self.assertEqual(sum(call.startswith('label|') for call in calls), len(files))
            for src in [source, *(p for p in source.rglob('*') if p.is_dir())]:
                target = vendor / src.relative_to(source)
                self.assertIn(f'owner|0:0|{target}', calls)
                self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o755)

    def test_missing_or_symlinked_install_is_rejected(self):
        for symlink in (False, True):
            with self.subTest(symlink=symlink), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                source = root / 'source'
                vendor = root / 'vendor'
                source.mkdir(); vendor.mkdir()
                (source / 'config').write_text('config')
                outside = root / 'outside'
                outside.write_text('do not modify')
                outside.chmod(0o600)
                if symlink: (vendor / 'config').symlink_to(outside)
                result = self.run_metadata(source, vendor, root / 'calls')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('installed overlay file is missing or a symlink', result.stderr)
                self.assertEqual(stat.S_IMODE(outside.stat().st_mode), 0o600)
