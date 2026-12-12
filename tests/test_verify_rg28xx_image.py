from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import rg28xx_image as port  # noqa: E402
import verify_rg28xx_image as verifier  # noqa: E402
from rg28xx_image import PortError  # noqa: E402
from validate_verification_report import validate_verification_report  # noqa: E402


# Representative output from e2fsprogs debugfs stat. Its implementation prints
# User and Group using "User: %5d   Group: %5d", not Uid/Gid labels.
ROOT_DEBUGFS_STAT = """\
Inode: 12   Type: regular    Mode:  0644   Flags: 0x80000
Generation: 0    Version: 0x00000000:00000000
User:     0   Group:     0   Project:     0   Size: 239
File ACL: 0
Links: 1   Blockcount: 8
Fragment:  Address: 0    Number: 0    Size: 0
 ctime: 0x6b169ce8:00000000 -- Mon Dec  7 11:47:52 2026
 atime: 0x6b169ce8:00000000 -- Mon Dec  7 11:47:52 2026
 mtime: 0x6b169ce8:00000000 -- Mon Dec  7 11:47:52 2026
crtime: 0x6b169ce8:00000000 -- Mon Dec  7 11:47:52 2026
Size of extra inode fields: 32
Extended attributes:
  security.selinux (33) = "u:object_r:vendor_configs_file:s0"
Inode checksum: 0x32c9d8fc
EXTENTS:
(0):24
"""


class DebugfsMetadataTests(unittest.TestCase):
    relative = "/etc/dispconfigs/homlet-default.json"
    context = "u:object_r:vendor_configs_file:s0"

    def parse(self, output: str) -> dict[str, object]:
        return verifier.parse_debugfs_stat(output, "0644", self.context, self.relative)

    def test_root_owned_file_with_real_debugfs_format_passes(self) -> None:
        result = self.parse(ROOT_DEBUGFS_STAT)
        self.assertEqual((result["uid"], result["gid"]), (0, 0))
        self.assertEqual(result["mode"], "0644")
        self.assertEqual(result["selinux"], self.context)

    def test_nul_terminated_selinux_context_from_ci_debugfs_passes(self) -> None:
        output = ROOT_DEBUGFS_STAT.replace(
            'security.selinux (33) = "u:object_r:vendor_configs_file:s0"',
            'security.selinux (34) = "u:object_r:vendor_configs_file:s0\\000"',
        )
        result = self.parse(output)
        self.assertEqual(result["selinux"], self.context)
        self.assertEqual((result["uid"], result["gid"], result["mode"]), (0, 0, "0644"))

    def test_uid_and_gid_are_validated_independently(self) -> None:
        for field, old, new in (
            ("UID", "User:     0", "User:  1000"),
            ("GID", "Group:     0", "Group:  1000"),
        ):
            with self.subTest(field=field):
                output = ROOT_DEBUGFS_STAT.replace(old, new)
                with self.assertRaisesRegex(PortError, f"non-root {field}"):
                    self.parse(output)

    def test_missing_or_invalid_ownership_is_rejected(self) -> None:
        for output in (
            ROOT_DEBUGFS_STAT.replace("User:     0   Group:     0", "Uid: 0/   Gid: 0/"),
            ROOT_DEBUGFS_STAT.replace("User:     0   Group:     0", "User: root   Group: root"),
            ROOT_DEBUGFS_STAT.replace("User:     0   Group:     0", "User:     0"),
            ROOT_DEBUGFS_STAT.replace("Group:     0", "Group: unknown"),
            "",
        ):
            with self.subTest(output=output.splitlines()[0] if output else "empty"):
                with self.assertRaisesRegex(PortError, "numeric user/group"):
                    self.parse(output)

    def test_missing_or_incorrect_mode_is_rejected(self) -> None:
        output = ROOT_DEBUGFS_STAT.replace("Mode:  0644", "Mode:  0664")
        with self.assertRaisesRegex(PortError, "unexpected mode on .*homlet-default.json"):
            self.parse(output)
        output = ROOT_DEBUGFS_STAT.replace("Type: regular", "Type: directory")
        with self.assertRaisesRegex(PortError, "regular-file mode"):
            self.parse(output)

    def test_missing_or_incorrect_selinux_context_is_rejected(self) -> None:
        output = ROOT_DEBUGFS_STAT.replace(
            "u:object_r:vendor_configs_file:s0", "u:object_r:vendor_file:s0"
        )
        with self.assertRaisesRegex(PortError, "unexpected SELinux context"):
            self.parse(output)
        output = "\n".join(
            line for line in ROOT_DEBUGFS_STAT.splitlines()
            if "security.selinux" not in line
        )
        with self.assertRaisesRegex(PortError, "missing valid SELinux context"):
            self.parse(output)

    def test_each_finished_file_uses_its_complete_expected_context(self) -> None:
        source = (REPO_ROOT / "scripts/verify_rg28xx_image.py").read_text(encoding="utf-8")
        checks = source.split("    checks = [", 1)[1].split("    ]", 1)[0]
        for context in (
            "u:object_r:vendor_configs_file:s0",
            "u:object_r:vendor_file:s0",
            "u:object_r:system_file:s0",
        ):
            self.assertIn(f'"{context}"', checks)
        self.assertEqual(checks.count("u:object_r:vendor_file:s0"), 2)
        for path, context in (
            (self.relative, self.context),
            ("/build.prop", "u:object_r:vendor_file:s0"),
            ("/lib/modules/mali_kbase.ko", "u:object_r:vendor_file:s0"),
            ("/app/RG28XXHome/RG28XXHome.apk", "u:object_r:system_file:s0"),
        ):
            with self.subTest(path=path):
                output = ROOT_DEBUGFS_STAT.replace(self.context, context).replace(
                    "security.selinux (33)", f"security.selinux ({len(context) + 1})"
                )
                result = verifier.parse_debugfs_stat(output, "0644", context, path)
                self.assertEqual(result["selinux"], context)

    def test_mounted_stat_parses_actual_command_output(self) -> None:
        completed = subprocess.CompletedProcess([], 0, stdout=ROOT_DEBUGFS_STAT, stderr="")
        with mock.patch.object(verifier.subprocess, "run", return_value=completed) as run:
            result = verifier.mounted_stat(
                Path("vendor.img"), self.relative, "0644", self.context
            )
        self.assertEqual(result["uid"], 0)
        self.assertEqual(result["gid"], 0)
        self.assertEqual(
            run.call_args.args[0],
            ["debugfs", "-R", f"stat {self.relative}", "vendor.img"],
        )


class KernelPayloadVerificationTests(unittest.TestCase):
    @staticmethod
    def make_boot(kernel: bytes) -> bytes:
        page_size = 4096
        header = bytearray(page_size)
        header[:8] = b"ANDROID!"
        struct.pack_into("<I", header, 8, len(kernel))
        struct.pack_into("<I", header, 16, 0)
        struct.pack_into("<I", header, 24, 0)
        struct.pack_into("<I", header, 36, page_size)
        struct.pack_into("<I", header, 40, 2)
        struct.pack_into("<I", header, 1632, 0)
        struct.pack_into("<I", header, 1648, 0)
        return bytes(header) + kernel + bytes(-len(kernel) % page_size)

    def test_kernel_payload_comparison_uses_embedded_gzip_bytes(self) -> None:
        kernel = b"source-built ARM64 Image"
        with tempfile.TemporaryDirectory() as directory:
            kernel_image = Path(directory) / "kernel.img.gz"
            kernel_image.write_bytes(gzip.compress(kernel, mtime=0))
            source_kernel = kernel_image.read_bytes()
            self.assertNotEqual(source_kernel, kernel)
            embedded_kernel = port.BootImage(self.make_boot(source_kernel)).kernel
            self.assertEqual(embedded_kernel, source_kernel)
            self.assertEqual(gzip.decompress(embedded_kernel), kernel)
            self.assertEqual(
                hashlib.sha256(embedded_kernel).hexdigest(),
                hashlib.sha256(source_kernel).hexdigest(),
            )
            different_kernel = port.BootImage(self.make_boot(kernel)).kernel
            self.assertNotEqual(different_kernel, source_kernel)
            self.assertNotEqual(
                port.BootImage(self.make_boot(gzip.compress(kernel + b"changed", mtime=0))).kernel,
                source_kernel,
            )

    def test_embedded_kernel_comparison_is_required_by_verifier(self) -> None:
        source = (REPO_ROOT / "scripts/verify_rg28xx_image.py").read_text(encoding="utf-8")
        builder = (REPO_ROOT / "scripts/build_rg28xx_port.sh").read_text(encoding="utf-8")
        self.assertIn("boot.kernel != source_kernel", source)
        self.assertIn("source_kernel = kernel_image.read_bytes()", source)
        self.assertIn("gzip.decompress(source_kernel)", source)
        self.assertIn('"boot_kernel_matches_source": True', source)
        self.assertIn('--kernel-image "$KERNEL_IMAGE"', builder)


class VerificationArtifactTests(unittest.TestCase):
    def test_report_validator_accepts_pass_and_rejects_invalid_reports(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "verification.json"
            report.write_text(json.dumps({"status": "PASS", "checks": []}), encoding="utf-8")
            self.assertEqual(validate_verification_report(report)["status"], "PASS")

            for content in (
                '{"status": "FAIL"}',
                '{"checks": []}',
                '[]',
                '{not json',
                '',
            ):
                with self.subTest(content=content):
                    report.write_text(content, encoding="utf-8")
                    with self.assertRaises(ValueError):
                        validate_verification_report(report)
            with self.assertRaises(ValueError):
                validate_verification_report(report.with_name("missing.json"))

    def test_builder_saves_only_a_validated_report_in_dist(self) -> None:
        builder = (REPO_ROOT / "scripts/build_rg28xx_port.sh").read_text(encoding="utf-8")
        self.assertIn('chown 0:0 "$VENDOR_ROOT/build.prop"', builder)
        self.assertIn('chmod 0644 "$VENDOR_ROOT/build.prop"', builder)
        self.assertIn(
            'VERIFICATION_OUTPUT="${OUTPUT%.img.gz}.verification.json"', builder
        )
        self.assertIn('"$VERIFICATION_OUTPUT"', builder)
        self.assertIn('--output "$VERIFICATION_PARTIAL"', builder)
        self.assertLess(
            builder.index('validate_verification_report.py" "$VERIFICATION_PARTIAL"'),
            builder.index('mv "$VERIFICATION_PARTIAL" "$VERIFICATION_OUTPUT"'),
        )
        self.assertIn('rm -f "$PARTIAL_OUTPUT" "$VERIFICATION_PARTIAL"', builder)
        self.assertNotIn('--output "$WORK/verification.json"', builder)

    def test_cleanup_preserves_report_only_after_complete_build(self) -> None:
        builder = (REPO_ROOT / "scripts/build_rg28xx_port.sh").read_text(encoding="utf-8")
        cleanup = builder.split("cleanup() {", 1)[1].split("\n}", 1)[0]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            variables = {
                "MOUNTED_PRODUCT": "0",
                "MOUNTED_VENDOR": "0",
                "MOUNTED_SYSTEM": "0",
                "LOOP_PRODUCT": "",
                "LOOP_VENDOR": "",
                "LOOP_SYSTEM": "",
                "LOOP_USERDATA": "",
                "OUTPUT_CREATED": "0",
                "MANIFEST_CREATED": "0",
                "CHECKSUM_CREATED": "0",
                "BOOT_CREATED": "0",
                "BOOT_CHECKSUM_CREATED": "0",
                "MAGISK_BOOT_CREATED": "0",
                "MAGISK_BOOT_CHECKSUM_CREATED": "0",
            }
            for complete in (False, True):
                with self.subTest(build_complete=complete):
                    case = root / str(complete)
                    work = case / "work"
                    work.mkdir(parents=True)
                    report = case / "output.verification.json"
                    report.write_text('{"status": "PASS"}', encoding="utf-8")
                    partial = case / "output.verification.json.partial"
                    partial.write_text('{"status":', encoding="utf-8")
                    environment = {
                        **variables,
                        "BUILD_COMPLETE": str(int(complete)),
                        "WORK": str(work),
                        "PARTIAL_OUTPUT": str(case / "output.partial"),
                        "VERIFICATION_PARTIAL": str(partial),
                        "VERIFICATION_OUTPUT": str(report),
                        "CHECKSUM_OUTPUT": str(case / "output.sha256"),
                        "MANIFEST_OUTPUT": str(case / "output.manifest.json"),
                        "OUTPUT": str(case / "output.img.gz"),
                        "BOOT_OUTPUT": str(case / "stock.img"),
                        "BOOT_CHECKSUM_OUTPUT": str(case / "stock.sha256"),
                        "MAGISK_BOOT_OUTPUT": str(case / "magisk.img"),
                        "MAGISK_BOOT_CHECKSUM_OUTPUT": str(case / "magisk.sha256"),
                    }
                    assignments = "\n".join(
                        f"{key}={json.dumps(value)}" for key, value in environment.items()
                    )
                    subprocess.run(
                        ["/bin/bash", "-c", "sync() { :; }\n" + assignments + "\ncleanup() {" + cleanup + "\n}\ncleanup"],
                        check=True,
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(report.exists(), complete)
                    self.assertFalse(partial.exists())
                    self.assertFalse(work.exists())

    def test_workflow_validates_and_uploads_the_dist_report(self) -> None:
        workflow_path = REPO_ROOT / ".github/workflows/build-rg28xx-image.yml"
        workflow = workflow_path.read_text(encoding="utf-8")
        verify_step = workflow.split("- name: Verify build products", 1)[1].split(
            "- name: Copy source-build provenance", 1
        )[0]
        upload_step = workflow.split("- name: Upload flashable image", 1)[1]
        report_path = "dist/${OUTPUT_NAME}.verification.json"
        validator = "scripts/validate_verification_report.py"
        # Alpha.7: the workflow validates the dist verification report in
        # the verify step and publishes it only as part of the uploaded run
        # artifact (the upload step covers all of dist/). The alpha.6
        # "Publish experimental prerelease" step -- in-place release
        # replacement, alpha.6 review blocker B4 -- is gone for good.
        self.assertIn(validator, verify_step)
        self.assertIn(report_path, verify_step)
        self.assertNotIn("- name: Publish experimental prerelease", workflow)
        self.assertNotIn("gh release", workflow)
        self.assertNotIn("RUNNER_TEMP", workflow)
        self.assertIn("actions/upload-artifact@v4", upload_step)
        self.assertIn("path: dist/", upload_step)
        self.assertIn("if-no-files-found: error", upload_step)

if __name__ == "__main__":
    unittest.main()

