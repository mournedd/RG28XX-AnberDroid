from __future__ import annotations

import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
import zlib


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import rg28xx_image as port  # noqa: E402


def padded(data: bytes, page_size: int) -> bytes:
    return data + bytes(port.align(len(data), page_size) - len(data))


class BootImageTests(unittest.TestCase):
    def make_boot_image(self) -> tuple[bytes, tuple[bytes, ...]]:
        page = 4096
        kernel = b"android-kernel"
        ramdisk = b"android-ramdisk"
        second = b"second-stage"
        recovery = b"recovery-dtbo"
        dtb = b"old-device-tree"
        header = bytearray(page)
        header[:8] = b"ANDROID!"
        struct.pack_into("<I", header, 8, len(kernel))
        struct.pack_into("<I", header, 16, len(ramdisk))
        struct.pack_into("<I", header, 24, len(second))
        struct.pack_into("<I", header, 36, page)
        struct.pack_into("<I", header, 40, 2)
        header[48:55] = b"H700-A1"
        struct.pack_into("<I", header, 1632, len(recovery))
        recovery_offset = page + sum(port.align(len(item), page) for item in (kernel, ramdisk, second))
        struct.pack_into("<Q", header, 1636, recovery_offset)
        struct.pack_into("<I", header, 1648, len(dtb))
        image = bytes(header) + b"".join(padded(item, page) for item in (kernel, ramdisk, second, recovery, dtb))
        return image, (kernel, ramdisk, second, recovery, dtb)

    def test_v2_round_trip_and_dtb_replacement(self) -> None:
        original, sections = self.make_boot_image()
        boot = port.BootImage(original)
        self.assertEqual((boot.kernel, boot.ramdisk, boot.second, boot.recovery_dtbo, boot.dtb), sections)
        boot.dtb = b"Anbernic RG28XX replacement DTB"
        rebuilt = boot.build(128 * 1024)
        parsed = port.BootImage(rebuilt)
        self.assertEqual(parsed.dtb, boot.dtb)
        self.assertEqual(parsed.kernel, sections[0])
        self.assertEqual(len(rebuilt), 128 * 1024)

        expected = hashlib.sha1()
        for section in (parsed.kernel, parsed.ramdisk, parsed.second, parsed.recovery_dtbo, parsed.dtb):
            expected.update(section)
            expected.update(struct.pack("<I", len(section)))
        self.assertEqual(rebuilt[576:596], expected.digest())

    def test_rejects_truncated_boot_image(self) -> None:
        original, _ = self.make_boot_image()
        with self.assertRaises(port.PortError):
            port.BootImage(original[:-4096])


class DonorAndFatTests(unittest.TestCase):
    @staticmethod
    def finalize_package(package: bytearray, item_count: int) -> None:
        struct.pack_into("<II", package, 0x20, item_count, len(package))
        struct.pack_into("<I", package, 0x14, port.SunxiPackage.CHECKSUM_STAMP)
        checksum = sum(
            struct.unpack_from("<I", package, offset)[0]
            for offset in range(0, len(package), 4)
        ) & 0xFFFFFFFF
        struct.pack_into("<I", package, 0x14, checksum)

    def test_sunxi_package_selects_rg28xx_dtb(self) -> None:
        marker = b"Anbernic RG28XX\0fog_fj035fhd05_v1\0"
        dtb = bytearray(64 + len(marker))
        dtb[:4] = b"\xd0\r\xfe\xed"
        struct.pack_into(">I", dtb, 4, len(dtb))
        dtb[64:] = marker
        package = bytearray(8192)
        package[:13] = b"sunxi-package"
        package[0x40:0x43] = b"dtb"
        struct.pack_into("<II", package, 0x80, 4096, len(dtb))
        package[4096 : 4096 + len(dtb)] = dtb
        self.finalize_package(package, 1)
        self.assertEqual(port.SunxiPackage(bytes(package)).rg28xx_dtb(), bytes(dtb))

    def test_sunxi_package_replaces_dtb_in_place(self) -> None:
        def make_dtb(marker: bytes) -> bytes:
            output = bytearray(64 + len(marker))
            output[:4] = b"\xd0\r\xfe\xed"
            struct.pack_into(">I", output, 4, len(output))
            output[64:] = marker
            return bytes(output)

        old = make_dtb(b"Anbernic RG28XX\0fog_fj035fhd05_v1\0old")
        new = make_dtb(b"Anbernic RG28XX\0fog_fj035fhd05_v1\0source-built")
        package = bytearray(16384)
        package[:13] = b"sunxi-package"
        package[0x40:0x43] = b"dtb"
        struct.pack_into("<II", package, 0x80, 4096, len(old))
        package[0x40 + 0x170 : 0x45 + 0x170] = b"uboot"
        struct.pack_into("<II", package, 0x80 + 0x170, 8192, 16)
        package[4096 : 4096 + len(old)] = old
        package[8192:8208] = b"firmware-remains"
        self.finalize_package(package, 2)

        replaced = port.SunxiPackage(bytes(package)).replace_dtb(new)
        parsed = port.SunxiPackage(replaced)
        self.assertEqual(parsed.rg28xx_dtb(), new)
        self.assertEqual(parsed.items["uboot"], b"firmware-remains")

    def make_fat16(self) -> bytearray:
        image = bytearray(8 * 512)
        struct.pack_into("<H", image, 11, 512)
        image[13] = 1
        struct.pack_into("<H", image, 14, 1)
        image[16] = 1
        struct.pack_into("<H", image, 17, 16)
        struct.pack_into("<H", image, 22, 1)
        image[510:512] = b"\x55\xaa"
        struct.pack_into("<HHHHH", image, 512, 0xFFF8, 0xFFFF, 0xFFFF, 0xFFFF, 0xFFFF)

        root = 1024
        image[root : root + 11] = b"BOOTLOGOBMP"
        image[root + 11] = 0x20
        struct.pack_into("<H", image, root + 26, 2)
        struct.pack_into("<I", image, root + 28, 5)
        image[root + 32 : root + 43] = b"BAT        "
        image[root + 32 + 11] = 0x10
        struct.pack_into("<H", image, root + 32 + 26, 3)

        image[1536:1541] = b"old01"
        directory = 2048
        image[directory : directory + 11] = b"BATTERY BMP"
        image[directory + 11] = 0x20
        struct.pack_into("<H", image, directory + 26, 4)
        struct.pack_into("<I", image, directory + 28, 5)
        image[2560:2565] = b"old02"
        return image

    def test_fat16_replaces_only_same_size_files(self) -> None:
        fat = port.Fat16Image(bytes(self.make_fat16()))
        self.assertEqual(fat.read_file("/BOOTLOGO.BMP"), b"old01")
        self.assertEqual(fat.read_file("/BAT/BATTERY.BMP"), b"old02")
        fat.replace_same_size("/BOOTLOGO.BMP", b"new01")
        fat.replace_same_size("/BAT/BATTERY.BMP", b"new02")
        self.assertEqual(fat.data[1536:1541], b"new01")
        self.assertEqual(fat.data[2560:2565], b"new02")
        with self.assertRaises(port.PortError):
            fat.replace_same_size("/BOOTLOGO.BMP", b"wrong-size")

    def test_bmp_rotation_is_reversible(self) -> None:
        header = bytearray(54)
        header[:2] = b"BM"
        struct.pack_into("<I", header, 2, 70)
        struct.pack_into("<I", header, 10, 54)
        struct.pack_into("<I", header, 14, 40)
        struct.pack_into("<iiHH", header, 18, 2, -2, 1, 32)
        pixels = bytes(range(16))
        original = bytes(header) + pixels
        rotated = port.rotate_bmp_180(original)
        self.assertEqual(rotated[54:], bytes((12, 13, 14, 15, 8, 9, 10, 11, 4, 5, 6, 7, 0, 1, 2, 3)))
        self.assertEqual(port.rotate_bmp_180(rotated), original)

    def test_bmp_rotation_accepts_32_bit_bitfields(self) -> None:
        header = bytearray(54)
        header[:2] = b"BM"
        struct.pack_into("<I", header, 2, 70)
        struct.pack_into("<I", header, 10, 54)
        struct.pack_into("<I", header, 14, 40)
        struct.pack_into("<iiHH", header, 18, 2, 2, 1, 32)
        struct.pack_into("<I", header, 30, 3)
        original = bytes(header) + bytes(range(16))
        self.assertEqual(port.rotate_bmp_180(port.rotate_bmp_180(original)), original)

    def test_fat16_allocates_clusters_when_file_grows(self) -> None:
        fat = port.Fat16Image(bytes(self.make_fat16()))
        replacement = bytes((index % 251 for index in range(700)))
        fat.replace_file("/BOOTLOGO.BMP", replacement)
        first_cluster, size, _ = fat._find_entry("/BOOTLOGO.BMP")
        chain = fat._cluster_chain(first_cluster)
        self.assertEqual(size, len(replacement))
        self.assertEqual(len(chain), 2)
        rebuilt = b"".join(
            fat.data[fat._cluster_offset(cluster) : fat._cluster_offset(cluster) + 512]
            for cluster in chain
        )
        self.assertEqual(rebuilt[: len(replacement)], replacement)


class LayoutAndPatchTests(unittest.TestCase):
    def write_gpt(self, path: Path) -> None:
        # The production Andr36oid GPT exposes exactly eight entries. Keep the
        # fixture aligned with the complete layout required by native startup.
        entries = bytearray(8 * 128)
        for index, (name, offset, size) in enumerate(port.EXPECTED_PARTITIONS):
            entry = index * 128
            entries[entry : entry + 16] = bytes([index + 1]) * 16
            entries[entry + 16 : entry + 32] = bytes([index + 17]) * 16
            first_lba = offset // port.SECTOR_SIZE
            last_lba = (offset + size) // port.SECTOR_SIZE - 1
            struct.pack_into("<QQQ", entries, entry + 32, first_lba, last_lba, 0)
            encoded = name.encode("utf-16le")
            entries[entry + 56 : entry + 56 + len(encoded)] = encoded

        header = bytearray(92)
        header[:8] = b"EFI PART"
        struct.pack_into("<I", header, 8, 0x00010000)
        struct.pack_into("<I", header, 12, 92)
        struct.pack_into("<Q", header, 24, 1)
        struct.pack_into("<Q", header, 32, port.EXPECTED_BACKUP_GPT_LBA)
        struct.pack_into("<Q", header, 40, 34)
        struct.pack_into("<Q", header, 48, port.EXPECTED_BACKUP_GPT_LBA - 3)
        header[56:72] = b"rg28xx-test-guid"
        struct.pack_into("<QIII", header, 72, 2, 8, 128, zlib.crc32(entries) & 0xFFFFFFFF)
        crc_header = bytearray(header)
        struct.pack_into("<I", crc_header, 16, 0)
        struct.pack_into("<I", header, 16, zlib.crc32(crc_header) & 0xFFFFFFFF)

        with path.open("wb") as image:
            image.truncate(port.EXPECTED_RAW_BYTES)
            image.seek(512)
            image.write(header)
            image.seek(1024)
            image.write(entries)

    def test_expected_gpt_layout(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            image_path = Path(directory) / "layout.img"
            self.write_gpt(image_path)
            with image_path.open("rb") as image:
                partitions = port.verify_android_layout(image)
            self.assertEqual(partitions[-1]["name"], "userdata")

    def test_record_full_layout_preserves_native_handoff_geometry(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            image_path = Path(directory) / "full.img"
            self.write_gpt(image_path)
            superblock = bytearray(1024)
            struct.pack_into("<I", superblock, 0x04, (8 * 1024 * 1024 * 1024) // 4096)
            struct.pack_into("<I", superblock, 0x18, 2)
            superblock[0x38:0x3A] = b"\x53\xef"
            with image_path.open("r+b") as image:
                image.seek(port.EXPECTED_PARTITIONS[-1][1] + 1024)
                image.write(superblock)

            result = port.record_full_layout(image_path)
            self.assertEqual(result["raw_image_bytes"], port.EXPECTED_RAW_BYTES)
            self.assertEqual(
                result["backup_gpt_lba"], port.EXPECTED_BACKUP_GPT_LBA
            )
            self.assertEqual(result["startup_layout"], "andr36oid-v43-native")
            self.assertFalse(result["compacted_userdata"])

    def test_compact_userdata_relocates_backup_gpt(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            image_path = Path(directory) / "compact.img"
            self.write_gpt(image_path)
            superblock = bytearray(1024)
            struct.pack_into("<I", superblock, 0x04, (496 * 1024 * 1024) // 4096)
            struct.pack_into("<I", superblock, 0x18, 2)
            superblock[0x38:0x3A] = b"\x53\xef"
            with image_path.open("r+b") as image:
                image.seek(port.EXPECTED_PARTITIONS[-1][1] + 1024)
                image.write(superblock)

            result = port.compact_userdata(image_path, 512 * 1024 * 1024)
            self.assertEqual(result["raw_image_bytes"], 4_047_504_896)
            self.assertEqual(image_path.stat().st_size, 4_047_504_896)
            self.assertEqual(result["partitions"][-1]["bytes"], 512 * 1024 * 1024)
            with image_path.open("rb") as image:
                partitions = port.verify_android_layout(
                    image, allow_compact_userdata=True
                )
                image.seek(result["backup_gpt_lba"] * port.SECTOR_SIZE)
                self.assertEqual(image.read(8), b"EFI PART")
            self.assertEqual(partitions[-1]["bytes"], 512 * 1024 * 1024)

    def test_property_patch_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "build.prop"
            path.write_text(
                "ro.product.vendor.model=T95\nro.vendor.rg34xx.port_revision=48\n",
                encoding="utf-8",
            )
            port.patch_properties(path, "vendor")
            first = path.read_text(encoding="utf-8")
            port.patch_properties(path, "vendor")
            self.assertEqual(path.read_text(encoding="utf-8"), first)
            self.assertIn("ro.product.vendor.model=RG28XX", first)
            self.assertNotIn("ro.vendor.rg34xx", first)
            self.assertEqual(first.count("# RG28XX board port"), 1)
            # Alpha.11 supersedes the alpha.10-era hwrotation pin:
            # the Android 11 mechanism is the SurfaceFlinger sysprop.
            self.assertIn(
                "ro.surface_flinger.primary_display_orientation=ORIENTATION_270",
                first,
            )
            self.assertIn("ro.sf.lcd_density=280", first)
            self.assertNotIn("ro.sf.hwrotation", first)

    def test_vintf_patch_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.xml"
            path.write_text(
                "<manifest><hal><name>android.hardware.bluetooth</name></hal>"
                "<hal><name>android.hardware.camera.provider</name></hal>"
                "<hal><name>android.hardware.audio</name></hal></manifest>",
                encoding="utf-8",
            )
            removed = port.patch_vintf(path)
            self.assertEqual(set(removed), {"android.hardware.bluetooth", "android.hardware.camera.provider"})
            self.assertEqual(port.patch_vintf(path), [])
            names = [node.findtext("name") for node in ET.parse(path).getroot().findall("hal")]
            self.assertEqual(names, ["android.hardware.audio"])

    def test_sparse_gzip_inflation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.img.gz"
            destination = Path(directory) / "destination.img"
            content = b"prefix" + bytes(1024 * 1024) + b"suffix"
            with gzip.open(source, "wb") as output:
                output.write(content)
            port.inflate_sparse(source, destination, chunk_size=64 * 1024)
            self.assertEqual(destination.read_bytes(), content)

    def test_final_manifest_has_portable_output_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            board = root / "board.json"
            source = root / "base.img.gz"
            output = root / "result.img.gz"
            stock_boot = root / "result.stock-boot.img"
            final = root / "result.manifest.json"
            board.write_text(
                json.dumps({"target": "Anbernic RG28XX", "image": "/tmp/transient.img"}),
                encoding="utf-8",
            )
            source.write_bytes(b"base")
            output.write_bytes(b"result-image")
            stock_boot.write_bytes(b"stock-boot")
            args = type(
                "Args",
                (),
                {
                    "board_manifest": board,
                    "source_image": source,
                    "output_image": output,
                    "boot_image": stock_boot,
                    "manifest": final,
                },
            )()
            port.command_finalize_manifest(args)
            data = json.loads(final.read_text(encoding="utf-8"))
            self.assertNotIn("image", data)
            self.assertEqual(data["source_image"], source.name)
            self.assertEqual(data["output_image"], output.name)
            self.assertEqual(data["output_sha256"], hashlib.sha256(b"result-image").hexdigest())
            self.assertEqual(data["stock_boot_image"], stock_boot.name)
            self.assertEqual(data["stock_boot_sha256"], hashlib.sha256(b"stock-boot").hexdigest())
            self.assertEqual(data["root"], "none-stock-boot")
            self.assertNotIn("magisk_boot_image", data)

    def test_extract_and_replace_boot_partition(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image_path = root / "layout.img"
            extracted = root / "stock-boot.img"
            patched_path = root / "replacement-boot.img"
            self.write_gpt(image_path)

            original, _ = BootImageTests().make_boot_image()
            original_partition = port.BootImage(original).build(port.BOOT_SIZE)
            with image_path.open("r+b") as image:
                image.seek(port.BOOT_OFFSET)
                image.write(original_partition)

            extract_args = type("Args", (), {"image": image_path, "output": extracted})()
            port.command_extract_boot(extract_args)
            self.assertEqual(extracted.read_bytes(), original_partition)

            patched = port.BootImage(original)
            patched.dtb = b"replacement-rg28xx-dtb"
            patched_partition = patched.build(port.BOOT_SIZE)
            patched_path.write_bytes(patched_partition)
            replace_args = type(
                "Args", (), {"image": image_path, "boot_image": patched_path}
            )()
            port.command_replace_boot(replace_args)
            with image_path.open("rb") as image:
                image.seek(port.BOOT_OFFSET)
                installed = image.read(port.BOOT_SIZE)
            self.assertEqual(installed, patched_partition)
            self.assertEqual(port.BootImage(installed).dtb, patched.dtb)

    def test_repository_invariants(self) -> None:
        self.assertEqual(port.validate_tree(REPO_ROOT)["status"], "PASS")

    def test_workflow_verifies_checksum_from_dist_directory(self) -> None:
        workflow = (REPO_ROOT / ".github/workflows/build-rg28xx-image.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            '(cd dist && sha256sum --check "${OUTPUT_NAME}.img.gz.sha256")',
            workflow,
        )
        self.assertIn(
            '(cd dist && sha256sum --check "${OUTPUT_NAME}.stock-boot.img.sha256")',
            workflow,
        )
        self.assertNotIn(
            'sha256sum --check "dist/${OUTPUT_NAME}.img.gz.sha256"',
            workflow,
        )

    def test_workflow_is_artifact_only_for_alpha7(self) -> None:
        workflow = (REPO_ROOT / ".github/workflows/build-rg28xx-image.yml").read_text(
            encoding="utf-8"
        )
        # Alpha.7: no in-place release replacement (alpha.6 review blocker
        # B4). The workflow uploads a run artifact only; publishing a
        # release is a separate, deliberate step.
        self.assertIn("RELEASE_TAG: v1.0.0-alpha.7", workflow)
        self.assertIn("baseos-rg28xx-1.5.4.img.zip", workflow)
        self.assertNotIn("inputs.use_donor_kernel", workflow)
        self.assertNotIn("git push --force", workflow)
        self.assertNotIn("gh release upload", workflow)
        self.assertNotIn("--clobber", workflow)
        self.assertNotIn("gh release create", workflow)

    def test_workflow_builds_launcher_and_publishes_recovery_assets(self) -> None:
        workflow = (REPO_ROOT / ".github/workflows/build-rg28xx-image.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn(":app:assembleDebug :app:lintDebug", workflow)
        self.assertIn("--launcher-apk launcher/app/build/outputs/apk/debug/app-debug.apk", workflow)
        self.assertIn('${OUTPUT_NAME}.stock-boot.img.sha256', workflow)
        self.assertNotIn("magisk", workflow.lower())

    def test_workflow_builds_kernel_dtb_and_mali_from_pinned_sources(self) -> None:
        workflow = (REPO_ROOT / ".github/workflows/build-rg28xx-image.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("0cd0547ea405b84b5b60fbc92978ac1bc2b68055", workflow)
        self.assertIn("0f40677ff8a4440af8e105b2be433b1aec0e04258cbc0c53c4f05f7c458698dd", workflow)
        self.assertIn("scripts/build_rg28xx_kernel.sh", workflow)
        self.assertIn("--kernel-image work/kernel/rg28xx-kernel.img.gz", workflow)
        self.assertIn("--kernel-dtb work/kernel/rg28xx.dtb", workflow)
        self.assertIn("--mali-module work/kernel/mali_kbase.ko", workflow)
        self.assertNotIn("magisk", workflow.lower())
        self.assertIn("12101615616", workflow)
        kernel_builder = (REPO_ROOT / "scripts/build_rg28xx_kernel.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn("--enable MOTORCOMM_PHY", kernel_builder)
        self.assertIn("CONFIG_MOTORCOMM_PHY=y", kernel_builder)
        for marker in (
            "--enable FHANDLE",
            "--enable CGROUP_DEVICE",
            "--enable CGROUP_PERF",
            "--enable HZ_100",
            "--enable INPUT_JOYDEV",
            "--enable KEYBOARD_GPIO_POLLED",
            "CONFIG_HZ=100",
        ):
            self.assertIn(marker, kernel_builder)

    def test_rg28xx_panel_stream_matches_documented_firmware_sequence(self) -> None:
        source = (REPO_ROOT / "kernel/panel/rg28xx_panel.c").read_text(encoding="utf-8")
        body = re.search(r"rg28xx_init_sequence\[\] = \{(.*?)\};", source, re.S)
        self.assertIsNotNone(body)
        values = []
        for token in body.group(1).replace("\n", " ").split(","):
            token = token.strip()
            if not token:
                continue
            if token.startswith("RG28XX_DELAY"):
                values.append(0x8000 | int(token.split("|")[1].strip()))
            else:
                values.append(int(token, 0))
        encoded = b"".join(struct.pack("<H", value) for value in values)
        self.assertEqual(len(values), 253)
        self.assertEqual(
            hashlib.sha256(encoded).hexdigest(),
            "1c2f6d1950d9e850e28c69deb7489ed815f0e04fb8c68a2e0ede32774df95c8a",
        )

    def test_launcher_uses_scoped_package_visibility(self) -> None:
        manifest = (
            REPO_ROOT / "launcher/app/src/main/AndroidManifest.xml"
        ).read_text(encoding="utf-8")
        self.assertIn("<queries>", manifest)
        self.assertIn("android.intent.category.LAUNCHER", manifest)
        self.assertNotIn("com.topjohnwu.magisk", manifest)
        self.assertNotIn("QUERY_ALL_PACKAGES", manifest)

    def test_rg28xx_performance_profile_is_guarded_and_hardware_specific(self) -> None:
        performance = (
            REPO_ROOT / "devices/rg28xx/vendor/bin/rg28xx-performance.sh"
        ).read_text(encoding="utf-8")
        init = (
            REPO_ROOT / "devices/rg28xx/vendor/etc/init/hw/init.sun50iw9p1.rc"
        ).read_text(encoding="utf-8")
        fstab = (
            REPO_ROOT / "devices/rg28xx/vendor/etc/fstab.sun50iw9p1"
        ).read_text(encoding="utf-8")

        self.assertIn('[ -e "$path" ] && [ -w "$path" ]', performance)
        self.assertIn("choose_word", performance)
        self.assertIn("zstd lz4 lzo-rle lzo", performance)
        self.assertIn("402653184", performance)
        self.assertIn("mq-deadline kyber none deadline noop", performance)
        self.assertIn("/sys/devices/system/cpu/cpu3", performance)
        self.assertIn("simple_ondemand schedutil performance", performance)
        self.assertIn("if [ \"$hottest\" -ge 80000 ]", performance)
        self.assertNotIn("trip_point", performance.lower())
        self.assertNotIn("touchboost", performance.lower())
        self.assertNotIn("randomize_va_space 0", init)
        self.assertNotRegex(init, r"write /sys/(block|class|devices|kernel)")
        self.assertNotRegex(init, r"write /proc/sys/(vm|kernel)")
        self.assertIn("noatime,nodiratime", fstab)

    def test_offline_profile_keeps_diagnostics_and_guards_packages(self) -> None:
        offline = (
            REPO_ROOT / "devices/rg28xx/vendor/bin/rg28xx-offline-profile.sh"
        ).read_text(encoding="utf-8")
        self.assertIn('cmd package path "$package"', offline)
        self.assertIn("window_animation_scale 0.0", offline)
        self.assertIn("app_standby_enabled 0", offline)
        self.assertIn("dumpsys deviceidle disable", offline)
        self.assertIn("logcat -G 256K", offline)
        self.assertNotIn("ctl.stop logd", offline)
        self.assertNotIn("com.android.phone", offline)

    def test_performance_properties_target_low_ram_graphics_and_lmk(self) -> None:
        system_properties = port.PROPERTY_SETS["system"]
        self.assertEqual(system_properties["ro.config.low_ram"], "true")
        self.assertEqual(
            system_properties["ro.surface_flinger.supports_background_blur"], "0"
        )
        self.assertEqual(system_properties["debug.hwui.renderer"], "opengl")
        self.assertEqual(system_properties["ro.lmk.use_minfree_levels"], "true")
        self.assertEqual(system_properties["ro.sys.fw.bg_apps_limit"], "8")

    def test_display_config_uses_native_rg28xx_scanout(self) -> None:
        config = json.loads(
            (
                REPO_ROOT
                / "devices/rg28xx/vendor/etc/dispconfigs/homlet-default.json"
            ).read_text(encoding="utf-8")
        )
        display = config["Display0"]
        self.assertEqual(display["OverrideFramebufferSize"], 0)
        self.assertEqual((display["FramebufferWidth"], display["FramebufferHeight"]), (480, 640))
        # Alpha.11: hwrotation removed (inert on Android 11); the SF
        # orientation sysprop and physical density are pinned instead.
        self.assertNotIn("ro.sf.hwrotation", port.PROPERTY_SETS["vendor"])
        self.assertEqual(
            port.PROPERTY_SETS["vendor"][
                "ro.surface_flinger.primary_display_orientation"
            ],
            "ORIENTATION_270",
        )
        self.assertEqual(port.PROPERTY_SETS["vendor"]["ro.sf.lcd_density"], "280")
        self.assertEqual(display["DpiX"], 280)
        self.assertEqual(display["DpiY"], 280)


class HardwareFixTests(unittest.TestCase):
    def test_vsync_uses_irq_derived_timestamp_without_consuming_queue(self) -> None:
        patch = (REPO_ROOT / "kernel/patches/0003-allwinner-vsync-timestamp-compat.patch").read_text()
        self.assertIn("ktime_t vsync_latest_timestamp", patch)
        self.assertIn("return -ENODATA;", patch)
        self.assertIn("tmp = (start_delay - cur_line) * period", patch)
        self.assertNotIn("ktime_to_ns(ktime_get())", patch)
        self.assertNotIn("ret = bsp_disp_vsync_event_enable(0, true)", patch)

    def test_alpha7_vsync_consumes_each_timestamp_once(self) -> None:
        # Alpha.6 hardware logcat: 835 "Ignoring duplicate VSYNC event"
        # lines because patch 0003 returned a non-consuming snapshot.
        # Patch 0007 consumes one ring-buffer entry per call.
        patch = (REPO_ROOT / "kernel/patches/0007-allwinner-vsync-queue-consume.patch").read_text()
        self.assertIn("vsync_ioctl_tail", patch)
        self.assertIn("g_fbi.vsync_timestamp[disp][idx]", patch)
        self.assertIn("msleep(1)", patch)

    def test_alpha7_stock_panel_timings_and_no_magisk(self) -> None:
        builder = (REPO_ROOT / "scripts/build_rg28xx_kernel.sh").read_text()
        # Patch 0002 itself stays gone, but alpha.14 (see
        # ALPHA14.md) proved its values were the genuine stock
        # ones all along: both DTBs inside the stock BaseOS image
        # carry hbp 66 / ht 606 / frm 1, and patch 0021 sets
        # exactly those fields over the Knulli U-Boot DTS values
        # (56 / 586 / 0) the alpha.12 contract used. Alpha.17
        # (patch 0024) then deliberately reverts ht/hbp to
        # 586/56 as a single-variable test -- see the alpha.17
        # test; the compiled-DTB contract asserted here is the
        # current one.
        self.assertFalse((REPO_ROOT / "kernel/patches/0002-rg28xx-stock-panel-timing.patch").exists())
        self.assertIn('"lcd_hbp": 0x38', builder)
        self.assertIn('"lcd_ht": 0x24a', builder)
        self.assertIn('"lcd_frm": 0', builder)
        # Patched-DTS hash: stock + 0004 (alpha.7) + 0010 (alpha.9)
        # + 0011 (alpha.10) + 0014/0015 (alpha.11) + 0021
        # (alpha.14 true-stock timings) + 0023 (alpha.16 frm)
        # + 0024 (alpha.17 porch revert -- the chain lands back
        # on the alpha.12 file byte-for-byte).
        self.assertIn("b8d6ebd8e769dcd549185ae1dd9df7f6b282f20443896cb2dc2177d151d0bd93", builder)
        self.assertIn("x-powers,axp2202", builder)
        # Magisk is fully removed from the build path.
        self.assertFalse((REPO_ROOT / "scripts/patch_magisk_boot.sh").exists())
        port_builder = (REPO_ROOT / "scripts/build_rg28xx_port.sh").read_text()
        self.assertNotIn("--magisk-apk", port_builder)
        self.assertNotIn("patch_magisk_boot", port_builder)
        self.assertIn("apply_keymint_fix.py", port_builder)

    def test_audio_bindings_and_cma_error_paths_are_present(self) -> None:
        dts_patch = (REPO_ROOT / "kernel/patches/0004-rg28xx-legacy-audio-bindings.patch").read_text()
        for marker in ("gpio-spk", "sunxi,cpudai-controller", "sunxi,audio-codec", "sndcodec"):
            self.assertIn(marker, dts_patch)
        audio_patch = (REPO_ROOT / "kernel/patches/0005-rg28xx-legacy-audio-drivers.patch").read_text()
        for marker in ("sunxi-snd-codec", "sunxi-snd-mach", "sunxi-snd-plat-aaudio"):
            self.assertIn(marker, audio_patch)
        ion_patch = (REPO_ROOT / "kernel/patches/0006-sunxi-ion-cma-failure.patch").read_text()
        self.assertIn("IS_ERR(ipdev->heaps[i])", ion_patch)
        self.assertIn("return -ENOMEM;", ion_patch)
        self.assertNotIn("+return ION_CMA_ALLOCATE_FAILED;", ion_patch)

    def test_alpha8_axp2202_driver_is_vendored_and_enabled(self) -> None:
        # Alpha.8: the AXP2202 PMIC driver family is vendored under
        # kernel/axp2202/ (Allwinner BSP 4.9, via YuzukiHD/TinyVision) and
        # installed over the pinned tree's axp2101 family by the kernel
        # build, because the pinned tree has no AXP2202 variant at all.
        axp_dir = REPO_ROOT / "kernel/axp2202"
        i2c = (axp_dir / "axp2101-i2c.c").read_text()
        self.assertIn('.compatible = "x-powers,axp2202"', i2c)
        self.assertIn("AXP2202_ID", i2c)
        core = (axp_dir / "axp2101.c").read_text()
        self.assertIn("axp2202_cells", core)
        self.assertIn("axp2202_regmap_config", core)
        self.assertIn("axp2202_irq_chip", core)
        regulator = (axp_dir / "axp2101-regulator.c").read_text()
        # Every rail the stock DTS names, including cldo1 (codec avcc).
        for rail in ("DCDC1", "DCDC2", "DCDC3", "DCDC4", "ALDO1", "BLDO1",
                     "CLDO1", "CLDO2", "CLDO3", "CLDO4", "CPUSLDO"):
            self.assertIn(f"AXP2202_{rail}", regulator)
        self.assertIn('(AXP2202, RTCLDO, "rtcldo"', regulator)
        battery = (axp_dir / "axp2202_battery.c").read_text()
        self.assertIn("axp2202-bat-power-supply", battery)
        self.assertIn("power_supply_register", battery)
        # Charge limits come from the DTS (pmu_* properties), not from
        # hardcoded driver defaults.
        self.assertIn("pmu_init_chgvol", battery)
        self.assertIn("pmu_runtime_chgcur", battery)
        usb = (axp_dir / "axp2202_usb_power.c").read_text()
        self.assertIn("axp2202-usb-power-supply", usb)
        pek = (axp_dir / "axp2101-pek.c").read_text()
        self.assertIn("AXP2202_ID", pek)
        wiring = (REPO_ROOT / "kernel/patches/0008-rg28xx-axp2202-power-wiring.patch").read_text()
        self.assertIn("config AXP2202_POWER", wiring)
        self.assertIn("axp2202_battery.o", wiring)
        self.assertIn("axp2202_usb_power.o", wiring)
        builder = (REPO_ROOT / "scripts/build_rg28xx_kernel.sh").read_text()
        self.assertIn("kernel/axp2202", builder)
        self.assertIn("--enable AXP2202_POWER", builder)
        self.assertIn("CONFIG_AXP2202_POWER=y", builder)
        self.assertIn("0008-rg28xx-axp2202-power-wiring.patch", builder)
        self.assertIn("0009-rg28xx-axp2202-usb-type-4.9.patch", builder)
        # Patch 0009 adapts the vendored USB supply to the pinned 4.9
        # power_supply API: no POWER_SUPPLY_PROP_USB_TYPE there, so the
        # SDP/DCP answer gpio_power needs becomes an internal helper.
        adapt = (REPO_ROOT / "kernel/patches/0009-rg28xx-axp2202-usb-type-4.9.patch").read_text()
        self.assertIn("axp2202_usb_is_sdp_type", adapt)
        self.assertIn("-\tcase POWER_SUPPLY_PROP_USB_TYPE:", adapt)
        # Stock charge contract asserted in the compiled DTB: 4100 mV
        # charge target, 1500 mA charge currents, 3000 mAh capacity.
        self.assertIn('"pmu_init_chgvol": 0x1004', builder)
        self.assertIn('"pmu_runtime_chgcur": 0x5dc', builder)
        self.assertIn('"pmu_battery_cap": 0xbb8', builder)

    def test_alpha9_dts_fixes_and_gauge_guard(self) -> None:
        # Patch 0010 repairs the three DTS defects the first hardware
        # test proved (see ALPHA9.md): the disabled acin/gpio supply
        # that dead-ended the AXP2202 vbus-det path, the codec's
        # missing third clock and vcc33_audio rail, and codec_plat's
        # missing reg window.
        patch = (REPO_ROOT / "kernel/patches/0010-rg28xx-alpha9-dts-fixes.patch").read_text()
        self.assertIn("gpio_power_supply", patch)
        self.assertIn('-status = "disabled";', patch.replace("\t", ""))
        self.assertIn('+status = "okay";', patch.replace("\t", ""))
        self.assertIn("clocks = <0x78 0x07 0x102>;", patch)
        self.assertIn("vcc33_audio-supply = <0x5c>;", patch)
        self.assertIn("reg = <0x00 0x5096000 0x00 0x31c>;", patch)
        builder = (REPO_ROOT / "scripts/build_rg28xx_kernel.sh").read_text()
        self.assertIn("0010-rg28xx-alpha9-dts-fixes.patch", builder)
        self.assertIn("vcc33_audio-supply", builder)
        # Alpha.11 supersedes alpha.9's enabling of gpio_power_supply:
        # the node names a nonexistent pin (PH14) and is disabled in
        # stock and every shipping AXP2202 product; the builder now
        # requires status=disabled (patch 0014, see ALPHA11.md).
        # Patch 0010 itself is unchanged.
        self.assertIn("gpio_power_supply is not status=disabled", builder)
        # The gauge guard mirrors the vendor's own SOC/voltage sanity
        # check for the opposite mismatch (SOC 4% at 3710 mV on
        # hardware) and always logs the measured cell voltage.
        battery = (REPO_ROOT / "kernel/axp2202/axp2202_battery.c").read_text()
        self.assertIn("adapt reset gauge: soc <= 5%% , bat_vol >= 3600", battery)
        self.assertIn("adapt reset gauge: soc > 60%% , bat_vol < 3500", battery)
        doc = (REPO_ROOT / "ALPHA9.md").read_text()
        self.assertIn("bat_radio:4", doc)
        self.assertIn("STARTUP_LAYOUT_VALID=1", doc)

    def test_alpha10_acin_gpio_cells_and_disp_lcd_div(self) -> None:
        # Patch 0011 (see ALPHA10.md): the three PMU detect-GPIO
        # specifiers in the stock DTS carry only three argument cells
        # while the sunxi pinctrl declares #gpio-cells = 6, so the OF
        # parser rejected them ("arguments longer than property") and
        # the AXP2202 acin/vbus-det path stayed dead even after
        # alpha.9 enabled the gpio_power_supply node. 0011 pads them
        # to the full six-cell form with 0xffffffff fillers.
        dts_patch = (REPO_ROOT / "kernel/patches/0011-rg28xx-alpha10-acin-gpio-cells.patch").read_text()
        for marker in (
            "pmu_acin_usbid_drv = <0x4b 0x07 0x0c 0x01 0xffffffff 0xffffffff 0xffffffff>;",
            "pmu_vbus_det_gpio = <0x4b 0x07 0x0d 0x01 0xffffffff 0xffffffff 0xffffffff>;",
            "pmu_acin_det_gpio = <0x4b 0x07 0x0e 0x01 0xffffffff 0xffffffff 0xffffffff>;",
        ):
            self.assertIn(marker, dts_patch)
        # Patch 0012: DISP's fixed TCON divider (6) made it request a
        # 144 MHz PLL that pll_video0x4 cannot represent (288 MHz
        # floor), doubling the real pixel clock to 48 MHz / ~119 Hz.
        # lcd_div=2 for the LCD_IF_HV row of the lowlevel_v33x clock
        # table (the only DE directory built for sun50iw9) makes the
        # request a legal 288 MHz and dclk the designed 24 MHz.
        disp_patch = (REPO_ROOT / "kernel/patches/0012-rg28xx-alpha10-disp-hv-lcd-div.patch").read_text()
        self.assertIn("lowlevel_v33x/disp_al_tcon.c", disp_patch)
        self.assertIn("-{LCD_IF_HV, 6, 1, 1, 0},", disp_patch.replace("\t", ""))
        self.assertIn("+{LCD_IF_HV, 6, 2, 1, 0},", disp_patch.replace("\t", ""))
        builder = (REPO_ROOT / "scripts/build_rg28xx_kernel.sh").read_text()
        self.assertIn("0011-rg28xx-alpha10-acin-gpio-cells.patch", builder)
        self.assertIn("0012-rg28xx-alpha10-disp-hv-lcd-div.patch", builder)
        self.assertIn("pmu_vbus_det_gpio", builder)
        self.assertIn("six-cell GPIO specifier", builder)
        # Rotation in alpha.10: hwrotation=270 was kept pending a
        # sharp picture. Alpha.11 supersedes this: hwrotation is
        # inert on Android 11 and was removed; the manifest now
        # records the live SF orientation value (see ALPHA11.md).
        image_tool = (REPO_ROOT / "scripts/rg28xx_image.py").read_text()
        self.assertIn(
            '"android_primary_display_orientation": "ORIENTATION_270"',
            image_tool,
        )
        doc = (REPO_ROOT / "ALPHA10.md").read_text()
        self.assertIn("arguments longer than property", doc)
        self.assertIn("dclk(24000000)", doc)
        self.assertIn("STARTUP_LAYOUT_VALID=1", doc)

    def test_alpha11_tcon_div_clock_and_pmic_vbus(self) -> None:
        # Alpha.11 display fix (see ALPHA11.md): run #33 proved patch
        # 0012 fixed only the request side of the DISP clock math --
        # clk(144000000) requested but clk real(288000000),
        # dclk(48000000). sun50iw9's tcon_lcd CCU clock is mux+gate
        # only (clk-sun50iw9.c periph divider fields are all zero and
        # clk-periph.c set_rate no-ops without a divider register), so
        # lcd_div can never divide and the real pixel clock is
        # pll/6 = 48 MHz in every build. The shipped fix is Option A
        # (the timing trick muOS ships on the RG28XX): patch 0016
        # reverts lcd_div to the stock row, DTS patch 0017 declares
        # lcd_dclk_freq=48 + lcd_ht=1172 for an honest 59.7 Hz, and
        # patch 0013 adds an unconditional DE_WRN self-report in
        # lcd_clk_config. Option C (tcon_div 6->12, a true 24 MHz
        # pixel clock) was prepared as patch 0018 but NOT applied.
        # Alpha.12 supersedes the Option A ship decision: 0018 is
        # now applied and the DTS timing patch is dropped (stock
        # totals restored); the alpha.12 assertions live in
        # test_alpha12_option_c_and_launcher_crash_loop. The
        # remaining alpha.11 assertions below (self-report, ACIN
        # revert, codec cells, boot-log overlay, rotation props)
        # are unaffected.
        builder = (REPO_ROOT / "scripts/build_rg28xx_kernel.sh").read_text()
        self.assertIn("0013-rg28xx-alpha11-dclk-self-report.patch", builder)
        self.assertIn("0016-rg28xx-alpha11-revert-lcd-div.patch", builder)
        self.assertIn(
            "EXPECTED_DTS_SHA256=b8d6ebd8e769dcd549185ae1dd9df7f6b282f20443896cb2dc2177d151d0bd93",
            builder,
        )
        self_report = (REPO_ROOT / "kernel/patches/0013-rg28xx-alpha11-dclk-self-report.patch").read_text()
        self.assertIn("de/disp_lcd.c", self_report)
        self.assertIn("rg28xx dclk check", self_report)
        revert = (REPO_ROOT / "kernel/patches/0016-rg28xx-alpha11-revert-lcd-div.patch").read_text()
        self.assertIn("-{LCD_IF_HV, 6, 2, 1, 0},", revert.replace("\t", ""))
        self.assertIn("+{LCD_IF_HV, 6, 1, 1, 0},", revert.replace("\t", ""))
        timings = (REPO_ROOT / "kernel/patches/0017-rg28xx-alpha11-dclk48-timings.patch").read_text()
        self.assertIn("+lcd_dclk_freq = <0x30>;", timings.replace("\t", ""))
        self.assertIn("+lcd_ht = <0x494>;", timings.replace("\t", ""))
        option_c = (REPO_ROOT / "kernel/patches/0018-rg28xx-alpha11-option-c-fallback-tcon-div.patch").read_text()
        self.assertIn("+{LCD_IF_HV, 12, 1, 1, 0},", option_c.replace("\t", ""))
        # The compiled-DTB assertions pin every display field
        # (alpha.14: the true stock timing set, see the alpha.14
        # test; polarity/clk_phase fields unchanged from stock).
        for marker in ('"lcd_ht": 0x24a', '"lcd_dclk_freq": 0x18',
                       '"lcd_hv_if": 0', '"lcd_vt": 0x2ae',
                       '"lcd_hv_sync_polarity": 0', "lcd_hv_smode"):
            self.assertIn(marker, builder)
        # Patch 0014: gpio_power_supply returns to its stock/donor
        # status="disabled". Its pmu_acin_det_gpio names PH14, which
        # does not exist on sun50iw9p1 (PH has pins 0-10), so the
        # enabled node only produced gpio_to_irq() -EINVAL probe
        # failures; VBUS detection is PMIC-internal (COMM_STAT0).
        dts_patch = (REPO_ROOT / "kernel/patches/0014-rg28xx-alpha11-gpio-power-off.patch").read_text()
        self.assertIn('-status = "okay";', dts_patch.replace("\t", ""))
        self.assertIn('+status = "disabled";', dts_patch.replace("\t", ""))
        self.assertIn('gpio_power_supply is not status=disabled', builder)
        # Patch 0015: the codec node's gpio-spk gets the same
        # six-cell padding (it was the last short GPIO specifier;
        # its OF parse failure zeroed the codec's DT defaults).
        spk_patch = (REPO_ROOT / "kernel/patches/0015-rg28xx-alpha11-codec-gpio-spk-cells.patch").read_text()
        self.assertIn(
            "+gpio-spk = <0x4b 0x08 0x05 0x01 0xffffffff 0xffffffff 0xffffffff>;",
            spk_patch.replace("\t", ""),
        )
        self.assertIn("0015-rg28xx-alpha11-codec-gpio-spk-cells.patch", builder)
        # The vendored usb_power probe must survive a vbus-det GPIO
        # failure: the -22 that killed the whole USB supply probe in
        # run #33 must be impossible now.
        usb_power = (REPO_ROOT / "kernel/axp2202/axp2202_usb_power.c").read_text()
        self.assertIn("using PMIC-internal vbus detection", usb_power)
        self.assertNotIn("failed to register axp2202-acin function", usb_power)
        # Clean boot: the donor boot animation's boot-log overlay is
        # neutralised at staging time, and fbcon stays off.
        bootlog_fix = (REPO_ROOT / "scripts/apply_bootlog_fix.py").read_text()
        self.assertIn("libbootanimation.so", bootlog_fix)
        self.assertIn("/dev/inpux", bootlog_fix)
        port_builder = (REPO_ROOT / "scripts/build_rg28xx_port.sh").read_text()
        self.assertIn("apply_bootlog_fix.py", port_builder)
        self.assertIn("--disable FRAMEBUFFER_CONSOLE", builder)
        self.assertIn("CONFIG_FRAMEBUFFER_CONSOLE must not be enabled", builder)
        # Rotation: the Android 11 SF sysprop, pinned in vendor AND
        # system (ro.* is first-loaded-wins), density at the panel's
        # physical value, hwrotation gone, CEC HAL undeclared.
        image_tool = (REPO_ROOT / "scripts/rg28xx_image.py").read_text()
        self.assertIn(
            '"android_primary_display_orientation": "ORIENTATION_270"',
            image_tool,
        )
        self.assertNotIn('"ro.sf.hwrotation":', image_tool)
        self.assertIn("android.hardware.tv.cec", image_tool)
        verifier = (REPO_ROOT / "scripts/verify_rg28xx_image.py").read_text()
        self.assertIn(
            "ro.surface_flinger.primary_display_orientation=ORIENTATION_270",
            verifier,
        )
        doc = (REPO_ROOT / "ALPHA11.md").read_text()
        self.assertIn("tcon_div", doc)
        self.assertIn("PH13", doc)
        self.assertIn("STARTUP_LAYOUT_VALID=1", doc)

    def test_alpha12_option_c_and_launcher_crash_loop(self) -> None:
        # Alpha.12 (see ALPHA12.md). Two headline changes:
        #
        # (1) The launcher blocker: run #34's logcat root-caused the
        # system_server crash loop that has existed in every
        # donor-based build -- LineageOS ProfileManagerService
        # dereferences the absent Wi-Fi manager at boot phase 550
        # (ProfileTriggerHelper.getActiveSSID on a null WifiManager)
        # and SystemServiceManager treats the onBootPhase exception
        # as fatal. The fix uses LineageSystemServer's own feature
        # gate: ProfileManagerService.getFeatureDeclaration() is
        # "org.lineageos.profiles", declared only by
        # /system/etc/permissions/org.lineageos.profiles.xml, and
        # apply_profiles_fix.py removes that declaration at staging
        # time so the service is never started.
        port_builder = (REPO_ROOT / "scripts/build_rg28xx_port.sh").read_text()
        self.assertIn("apply_profiles_fix.py", port_builder)
        profiles_fix = (REPO_ROOT / "scripts/apply_profiles_fix.py").read_text()
        self.assertIn("org.lineageos.profiles", profiles_fix)
        self.assertIn("ProfileManagerService", profiles_fix)
        self.assertIn("etc/permissions/org.lineageos.profiles.xml", profiles_fix)
        # The final-image verifier must fail any image in which the
        # feature declaration survives.
        verifier = (REPO_ROOT / "scripts/verify_rg28xx_image.py").read_text()
        self.assertIn("org.lineageos.profiles.xml", verifier)
        self.assertIn("profile_manager_feature_undeclared", verifier)
        #
        # (2) Option C activated: run #34 proved Option A's refresh
        # fix landed (self-report dclk(48000000) == target) yet the
        # picture stayed wavy/blurry at a 48 MHz pixel clock, so
        # patch 0018 (clk_tbl HV tcon_div 6->12) is now applied for
        # a true 24 MHz pixel clock, and the alpha.11 DTS timing
        # patch is no longer applied (stock totals restored, hence
        # the new patched-DTS hash).
        builder = (REPO_ROOT / "scripts/build_rg28xx_kernel.sh").read_text()
        self.assertIn("0018-rg28xx-alpha11-option-c-fallback-tcon-div.patch", builder)
        self.assertNotIn("0017-rg28xx-alpha11-dclk48-timings.patch", builder)
        self.assertIn(
            "EXPECTED_DTS_SHA256=b8d6ebd8e769dcd549185ae1dd9df7f6b282f20443896cb2dc2177d151d0bd93",
            builder,
        )
        # The boot animation is re-authored at the panel's real
        # geometry: the donor's 720x480 animation is cropped at the
        # right edge on the 640x480 landscape surface.
        self.assertIn("apply_bootanimation_fix.py", port_builder)
        self.assertIn("rg28xx-bootanimation.zip", port_builder)
        bootanim_fix = (REPO_ROOT / "scripts/apply_bootanimation_fix.py").read_text()
        self.assertIn("720 480", bootanim_fix)
        self.assertIn("640 480", bootanim_fix)
        asset = REPO_ROOT / "assets/boot/rg28xx-bootanimation.zip"
        self.assertTrue(asset.is_file())
        with zipfile.ZipFile(asset) as archive:
            desc = archive.read("desc.txt").decode().strip().splitlines()[0].strip()
            frame = archive.read("part0/00000.png")
        self.assertEqual(desc, "640 480 24")
        self.assertEqual(struct.unpack_from(">II", frame, 16), (640, 480))
        self.assertIn("640 480 24", verifier)
        self.assertIn("bootanimation_geometry", verifier)
        # The stock battery artwork is installed byte-identical
        # again: alpha.11's 180-degree rotation (by analogy with
        # the port's own bootlogo asset) made Anbernic's production
        # artwork read upside-down in the charger display.
        # Alpha.13 also retires the bootlogo rotation: the asset
        # is re-authored pre-turned in the vendor 480x640 format
        # and installed as-is (see the alpha.13 test).
        image_tool = (REPO_ROOT / "scripts/rg28xx_image.py").read_text()
        self.assertNotIn("rotate_bmp_180(battery_source)", image_tool)
        self.assertIn('"battery": battery_source', image_tool)
        self.assertIn('"battery_rotation_degrees": 0', image_tool)
        self.assertNotIn("rotate_bmp_180(bootlogo_source)", image_tool)
        self.assertIn('"bootlogo_rotation_degrees": 0', image_tool)
        doc = (REPO_ROOT / "ALPHA12.md").read_text()
        self.assertIn("ProfileManagerService", doc)
        self.assertIn("phase 550", doc)
        self.assertIn("dclk(24000000)", doc)
        self.assertIn("STARTUP_LAYOUT_VALID=1", doc)

    def test_alpha13_mainline_timings_and_bootlogo(self) -> None:
        # Alpha.13 (see ALPHA13.md) adopted the mainline
        # panel-sitronix-st7701 rg28xx_mode (DTS patch 0020 + clk
        # patch 0019) and re-authored the bootlogo in the stock
        # file format. Run #37 REJECTED the mainline timings on
        # hardware, and alpha.14 supersedes them (see the alpha.14
        # test below / ALPHA14.md): patches 0019/0020 stay in the
        # tree as the record of the experiment but are no longer
        # applied. The bootlogo half of alpha.13 stands: the
        # asset's geometry is byte-identical to the stock file
        # extracted from the BaseOS image (480x640, 24-bit,
        # uncompressed, 921654 bytes), installed with no rotation.
        builder = (REPO_ROOT / "scripts/build_rg28xx_kernel.sh").read_text()
        self.assertNotIn("0019-rg28xx-alpha13-tcon-div-13.patch", builder)
        self.assertNotIn("0020-rg28xx-alpha13-mainline-timings.patch", builder)
        div = (REPO_ROOT / "kernel/patches/0019-rg28xx-alpha13-tcon-div-13.patch").read_text()
        self.assertIn("-{LCD_IF_HV, 12, 1, 1, 0},", div.replace("\t", ""))
        self.assertIn("+{LCD_IF_HV, 13, 1, 1, 0},", div.replace("\t", ""))
        timings = (REPO_ROOT / "kernel/patches/0020-rg28xx-alpha13-mainline-timings.patch").read_text()
        flat = timings.replace("\t", "")
        for marker in ("+lcd_dclk_freq = <0x16>;", "+lcd_ht = <0x220>;",
                       "+lcd_hbp = <0x18>;", "+lcd_hspw = <0x04>;",
                       "+lcd_vt = <0x2ba>;", "+lcd_vbp = <0x38>;",
                       "+lcd_vspw = <0x28>;"):
            self.assertIn(marker, flat)
        asset = REPO_ROOT / "assets/boot/rg28xx-anberdroid-bootlogo.bmp"
        data = asset.read_bytes()
        self.assertEqual(len(data), 921654)
        width, height, planes, bits = struct.unpack_from("<iiHH", data, 18)
        compression = struct.unpack_from("<I", data, 30)[0]
        self.assertEqual((width, height, planes, bits, compression), (480, 640, 1, 24, 0))
        image_tool = (REPO_ROOT / "scripts/rg28xx_image.py").read_text()
        self.assertIn("validate_bmp(selected_bootlogo, 480, 640, 24)", image_tool)
        self.assertIn("validate_bmp(required[8], 480, 640, 24)", image_tool)
        self.assertIn('"bootlogo_rotation_degrees": 0', image_tool)
        doc = (REPO_ROOT / "ALPHA13.md").read_text()
        self.assertIn("BOOT_COMPLETED", doc)
        self.assertIn("rg28xx_mode", doc)
        self.assertIn("tcon_div(13)", doc)
        self.assertIn("dclk(22153846)", doc)
        self.assertIn("480x640", doc)

    def test_alpha14_true_stock_timings(self) -> None:
        # Alpha.14 (see ALPHA14.md). Run #37 rejected alpha.13's
        # mainline timings on hardware: the bootlogo tiled two
        # side-by-side, the boot animation tiled 2x2, and the
        # picture stayed wavy. The trigger for this round was the
        # user's observation that the FIRST (bootloader-stage)
        # logo renders clean while the later stages do not --
        # and parsing both DTBs inside the stock BaseOS image
        # proved why: the boot_package DTB (bootloader stage) and
        # the boot.img DTB (Anbernic's shipping kernel) BOTH carry
        # lcd_ht=606, lcd_hbp=66, lcd_frm=1, while our pinned DTS
        # source is Knulli's U-Boot DTS with 586/56/0 -- values no
        # stock stage ever used. Alpha.14 adopts the true stock
        # set via DTS patch 0021 (exactly three fields over the
        # re-derived alpha.12 chain, whose hash returns to
        # b8d6ebd8... before 0021 is applied), keeps tcon_div=12
        # (patch 0018) for a true 24 MHz pixel clock, and keeps
        # lcd_hv_clk_phase at the stock 0: the phase flip is the
        # documented next single-variable test, not this build.
        builder = (REPO_ROOT / "scripts/build_rg28xx_kernel.sh").read_text()
        self.assertIn("0018-rg28xx-alpha11-option-c-fallback-tcon-div.patch", builder)
        self.assertIn("0021-rg28xx-alpha14-stock-timings.patch", builder)
        self.assertIn(
            "EXPECTED_DTS_SHA256=b8d6ebd8e769dcd549185ae1dd9df7f6b282f20443896cb2dc2177d151d0bd93",
            builder,
        )
        timings = (REPO_ROOT / "kernel/patches/0021-rg28xx-alpha14-stock-timings.patch").read_text()
        flat = timings.replace("\t", "")
        for marker in ("-lcd_hbp = <0x38>;", "+lcd_hbp = <0x42>;",
                       "-lcd_ht = <0x24a>;", "+lcd_ht = <0x25e>;",
                       "-lcd_frm = <0x00>;", "+lcd_frm = <0x01>;"):
            self.assertIn(marker, flat)
        # Nothing else in the timing contract moves: dclk stays
        # 24, the vertical set stays stock, clk_phase stays 0.
        # (ht/hbp themselves are asserted at the CURRENT contract
        # below: alpha.17's patch 0024 reverted them to 586/56 as
        # a deliberate test -- see the alpha.17 test. Patch 0021
        # above still carries the true-stock values alpha.14
        # established.)
        for marker in ('"lcd_hbp": 0x38', '"lcd_ht": 0x24a',
                       '"lcd_frm": 0', '"lcd_dclk_freq": 0x18',
                       '"lcd_hspw": 0x06', '"lcd_vbp": 0x1a',
                       '"lcd_vt": 0x2ae', '"lcd_vspw": 0x06',
                       '"lcd_hv_clk_phase": 0',
                       '"lcd_hv_sync_polarity": 0'):
            self.assertIn(marker, builder)
        doc = (REPO_ROOT / "ALPHA14.md").read_text()
        self.assertIn("606", doc)
        self.assertIn("boot_package", doc)
        self.assertIn("b8d6ebd8", doc)
        self.assertIn("lcd_hv_clk_phase", doc)
        self.assertIn("BOOT_COMPLETED", doc)

    def test_alpha16_canonical_keylayout_and_frm_ab(self) -> None:
        # Alpha.16 (see ALPHA16.md). Run #39 proved alpha.15's
        # raw-name keylayout is never loaded: AOSP's
        # InputDeviceIdentifier::getCanonicalName() replaces every
        # character outside [0-9A-Za-z_-] with '_', so EventHub
        # probes soc_03000000_gpio_keys.kl for the gamepad named
        # "soc@03000000:gpio_keys" -- and fell back to Generic.kl
        # again. The canonical-name file now ships beside the raw
        # one, and both validators simulate the derivation.
        self.assertEqual(
            port.eventhub_canonical_name("soc@03000000:gpio_keys"),
            "soc_03000000_gpio_keys",
        )
        # Canonicalisation edge cases, per isValidNameChar():
        # digits/letters/'-'/'_' survive; '.', '@', ':', ' ' do not.
        self.assertEqual(port.eventhub_canonical_name("a.b@c:d e-f_g"), "a_b_c_d_e-f_g")
        self.assertEqual(port.eventhub_canonical_name("axp2202-pek"), "axp2202-pek")
        keylayout_dir = REPO_ROOT / "devices/rg28xx/vendor/usr/keylayout"
        canonical = keylayout_dir / "soc_03000000_gpio_keys.kl"
        raw = keylayout_dir / "soc@03000000:gpio_keys.kl"
        self.assertTrue(canonical.is_file())
        self.assertTrue(raw.is_file())
        canonical_maps = port.parse_keylayout_maps(canonical.read_text())
        raw_maps = port.parse_keylayout_maps(raw.read_text())
        self.assertEqual(canonical_maps, raw_maps)
        self.assertEqual(canonical_maps[0][304], "BUTTON_A")
        self.assertEqual(canonical_maps[1], {0x10: "HAT_X", 0x11: "HAT_Y"})
        image_tool = (REPO_ROOT / "scripts/rg28xx_image.py").read_text()
        verifier = (REPO_ROOT / "scripts/verify_rg28xx_image.py").read_text()
        for tool in (image_tool, verifier):
            self.assertIn("def eventhub_canonical_name", tool)
            self.assertIn("soc_03000000_gpio_keys", tool)
        # Display: the FRM audit found no panel FRM table exists
        # (panel_extend_para has no FRM field; the TCON pattern
        # table is a hard-coded constant in tcon0_frm(); the stock
        # cfg_panel_info writes only the gamma/cmap tables, both
        # byte-identical to ours). The one FRM variable left is
        # the DTS enable, shipped as patch 0023 -- a
        # single-variable A/B against run #39 (frm=1 duplicated
        # the Android frame at half height; run #36's frm=0 did
        # not). ht/hbp were at the alpha.14 true-stock values in
        # this round; alpha.17 (patch 0024) has since reverted
        # them as its own single variable, so the builder values
        # asserted here are the current contract.
        builder = (REPO_ROOT / "scripts/build_rg28xx_kernel.sh").read_text()
        self.assertIn("0023-rg28xx-alpha16-frm-bypass.patch", builder)
        self.assertIn(
            "EXPECTED_DTS_SHA256=b8d6ebd8e769dcd549185ae1dd9df7f6b282f20443896cb2dc2177d151d0bd93",
            builder,
        )
        self.assertIn('"lcd_frm": 0', builder)
        self.assertIn('"lcd_ht": 0x24a', builder)
        self.assertIn('"lcd_hbp": 0x38', builder)
        frm_patch = (REPO_ROOT / "kernel/patches/0023-rg28xx-alpha16-frm-bypass.patch").read_text()
        flat = frm_patch.replace("\t", "")
        self.assertIn("-lcd_frm = <0x01>;", flat)
        self.assertIn("+lcd_frm = <0x00>;", flat)
        doc = (REPO_ROOT / "ALPHA16.md").read_text()
        self.assertIn("BOOT_COMPLETED", doc)
        self.assertIn("getCanonicalName", doc)
        self.assertIn("a860e976", doc)

    def test_alpha17_porch_revert_single_variable(self) -> None:
        # Alpha.17 (see ALPHA17.md). The completed run table
        # separates cleanly on exactly two fields: run #36
        # (ht 586 / hbp 56 / frm 0) is the only build ever
        # observed with a single Android-stage image; runs
        # #38/#39 (606/66/frm 1) and #40 (606/66/frm 0, patch
        # 0023 -- frm exonerated) all duplicate the frame at
        # half height along the panel's native horizontal axis,
        # the axis ht/hbp govern. Alpha.14's finding STANDS:
        # 606/66 are the true stock values in both stock BaseOS
        # DTBs. But they are proven only in the stock chain and
        # in our bootloader reserved-FB stage, never under the
        # donor Android DE/HWC commit path. Patch 0024 therefore
        # reverts ht+hbp TOGETHER (one porch contract; splitting
        # them would create a never-observed hybrid) to the
        # exact run-#36 contract, frm staying 0 -- a deliberate
        # deviation test, not a claim that stock is wrong.
        builder = (REPO_ROOT / "scripts/build_rg28xx_kernel.sh").read_text()
        self.assertIn("0024-rg28xx-alpha17-porch-revert.patch", builder)
        # The chain lands byte-identical on the alpha.12 file:
        # 0024 exactly undoes 0021's ht/hbp, and frm was already
        # back at 0 via 0023.
        self.assertIn(
            "EXPECTED_DTS_SHA256=b8d6ebd8e769dcd549185ae1dd9df7f6b282f20443896cb2dc2177d151d0bd93",
            builder,
        )
        self.assertIn('"lcd_ht": 0x24a', builder)
        self.assertIn('"lcd_hbp": 0x38', builder)
        self.assertIn('"lcd_frm": 0', builder)
        # dclk/div untouched: a true 24 MHz via tcon_div 12.
        self.assertIn('"lcd_dclk_freq": 0x18', builder)
        self.assertIn("0018-rg28xx-alpha11-option-c-fallback-tcon-div.patch", builder)
        porch_patch = (REPO_ROOT / "kernel/patches/0024-rg28xx-alpha17-porch-revert.patch").read_text()
        flat = porch_patch.replace("\t", "")
        for marker in ("-lcd_hbp = <0x42>;", "+lcd_hbp = <0x38>;",
                       "-lcd_ht = <0x25e>;", "+lcd_ht = <0x24a>;"):
            self.assertIn(marker, flat)
        # Single variable: the patch CHANGES nothing else -- the
        # only +/- lines are the two porch fields (vertical
        # fields appear as context only; frm/dclk are absent).
        changed = [line[1:] for line in porch_patch.splitlines()
                   if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))]
        self.assertEqual(len(changed), 4)
        for line in changed:
            self.assertTrue("lcd_hbp" in line or "lcd_ht" in line, line)
        self.assertNotIn("lcd_frm", porch_patch)
        self.assertNotIn("lcd_dclk_freq", porch_patch)
        # Proven fixes stay wired: 0022 vsync arm, 0023 frm.
        self.assertIn("0022-rg28xx-alpha15-vsync-timestamp-arm.patch", builder)
        self.assertIn("0023-rg28xx-alpha16-frm-bypass.patch", builder)
        doc = (REPO_ROOT / "ALPHA17.md").read_text()
        self.assertIn("BOOT_COMPLETED", doc)
        self.assertIn("0024", doc)
        self.assertIn("b8d6ebd8", doc)
        self.assertIn("lcd_ht", doc)
        self.assertIn("lcd_hbp", doc)

    def test_keymint_fix_script_disables_donor_service(self) -> None:
        script = (REPO_ROOT / "scripts/apply_keymint_fix.py").read_text()
        self.assertIn("vendor.keymint-default", script)
        self.assertIn("disabled", script)

    def test_storage_idempotence_uses_superblock_not_stale_probe(self) -> None:
        script = (REPO_ROOT / "devices/rg28xx/vendor/bin/rg28xx-grow-storage.sh").read_text()
        self.assertIn("storage_matches_partition", script)
        self.assertIn("rg28xx_filesystem_blocks * rg28xx_filesystem_block_size", script)
        self.assertIn("rg28xx_partition_sectors * 512", script)
        self.assertNotIn('"$tool" --probe >> "$report"', script)
        self.assertNotRegex(script, r"if storage_matches_partition; then[\s\S]*?\$tool.*storage_matches_partition")

    def test_final_image_verifier_and_workflow(self) -> None:
        builder = (REPO_ROOT / "scripts/build_rg28xx_port.sh").read_text()
        verifier = (REPO_ROOT / "scripts/verify_rg28xx_image.py").read_text()
        workflow = (REPO_ROOT / ".github/workflows/build-rg28xx-image.yml").read_text()
        self.assertIn("verify_rg28xx_image.py", builder)
        self.assertIn("package.rg28xx_dtb() != source_dtb", verifier)
        self.assertIn("data != source_mali", verifier)
        self.assertIn("parse_debugfs_stat", verifier)
        self.assertIn('VERIFICATION_OUTPUT="${OUTPUT%.img.gz}.verification.json"', builder)
        self.assertIn('"dist/${OUTPUT_NAME}.verification.json"', workflow)
        self.assertNotIn('find "$RUNNER_TEMP"', workflow)

    def test_storage_guard_accepts_equal_geometry_only(self) -> None:
        script = REPO_ROOT / "devices/rg28xx/vendor/bin/rg28xx-grow-storage.sh"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "size").write_text("1024\n")
            (root / "dumpe2fs").write_text(
                "#!/bin/sh\nprintf 'Block count:128\\nBlock size:4096\\n'\n"
            )
            (root / "dumpe2fs").write_text(
                "#!/bin/sh\nprintf 'Block count:128\\nBlock size:4096\\n'\n"
            )
            (root / "dumpe2fs").chmod(0o755)
            (root / "grower").write_text("#!/bin/sh\necho GROWER_CALLED >&2\nexit 1\n")
            (root / "grower").chmod(0o755)
            sandbox = root / "sandbox"
            sandbox.mkdir()
            for name in ("size", "dumpe2fs", "grower"):
                (sandbox / name).symlink_to(root / name)
            for executable in ("mount", "umount", "mountpoint", "sync"):
                destination = sandbox / executable
                destination.write_text("#!/bin/sh\nexit 0\n")
                destination.chmod(0o755)
            helper = script.read_text().split('if storage_matches_partition; then', 1)[0]
            helper = helper.replace("/sys/class/block/mmcblk0p8/size", str(sandbox / "size"))
            helper = helper.replace("dumpe2fs -h /dev/block/mmcblk0p8", str(sandbox / "dumpe2fs") + " /dev/block/mmcblk0p8")
            environment = dict(os.environ, PATH=f"{sandbox}:{os.environ['PATH']}")
            result = subprocess.run(["/bin/bash", "-n", str(script)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            result = subprocess.run(
                ["/bin/bash", "-c", helper + "\nstorage_matches_partition"],
                env=environment,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("GROWER_CALLED", result.stderr)

            (sandbox / "size").write_text("256\n")
            result = subprocess.run(
                ["/bin/bash", "-c", helper + "\n! storage_matches_partition"],
                env=environment,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("GROWER_CALLED", result.stderr)


class CompactLayoutTests(unittest.TestCase):
    """Option 3: patch the native handoff userdata minimum for compact GPTs."""

    def make_init(self, threshold_word: int | None = None) -> bytes:
        words = [
            port.NATIVE_INIT_MOVN_WORD if word is None else word
            for word in port.NATIVE_INIT_MIN_USERDATA_ANCHOR
        ]
        if threshold_word is not None:
            words[port.NATIVE_INIT_MIN_USERDATA_ANCHOR.index(None)] = threshold_word
        return b"\0" * 64 + struct.pack(f"<{len(words)}I", *words) + b"\0" * 37

    def test_patch_native_init_changes_only_the_threshold_word(self) -> None:
        original = self.make_init()
        patched, report = port.patch_native_init(original, 2048 * 1024 * 1024)
        self.assertEqual(len(patched), len(original))
        word_offset = 64 + port.NATIVE_INIT_MIN_USERDATA_ANCHOR.index(None) * 4
        self.assertEqual(report["native_init_threshold_word_offset"], word_offset)
        self.assertEqual(report["native_init_threshold_old"], 0xFFFFFF)
        self.assertEqual(report["native_init_threshold_new"], 4194303)
        changed = [i for i, (a, b) in enumerate(zip(original, patched)) if a != b]
        self.assertTrue(changed)
        self.assertTrue(all(word_offset <= i < word_offset + 4 for i in changed))
        new_word = struct.unpack_from("<I", patched, word_offset)[0]
        self.assertEqual(port._decode_movn_threshold(new_word), 4194303)

    def test_patch_native_init_threshold_encoding_range(self) -> None:
        for mib, threshold in ((512, 0xFFFFF), (2048, 0x3FFFFF), (8192, 0xFFFFFF)):
            _, report = port.patch_native_init(self.make_init(), mib * 1024 * 1024)
            self.assertEqual(report["native_init_threshold_new"], threshold)

    def test_patch_native_init_refuses_missing_anchor(self) -> None:
        with self.assertRaises(port.PortError):
            port.patch_native_init(b"\0" * 4096, 2048 * 1024 * 1024)

    def test_patch_native_init_refuses_duplicate_anchor(self) -> None:
        anchor = self.make_init()[64 : 64 + 13 * 4]
        doubled = b"\0" * 64 + anchor + b"\0" * 64 + anchor + b"\0" * 16
        with self.assertRaises(port.PortError):
            port.patch_native_init(doubled, 2048 * 1024 * 1024)

    def test_patch_native_init_refuses_already_patched(self) -> None:
        patched, _ = port.patch_native_init(self.make_init(), 2048 * 1024 * 1024)
        with self.assertRaises(port.PortError):
            port.patch_native_init(patched, 1024 * 1024 * 1024)

    def test_patch_native_init_refuses_unencodable_sizes(self) -> None:
        with self.assertRaises(port.PortError):
            port.patch_native_init(self.make_init(), 1000 * 1024 * 1024)
        with self.assertRaises(port.PortError):
            port.patch_native_init(self.make_init(), 256 * 1024 * 1024)
        with self.assertRaises(port.PortError):
            port.patch_native_init(self.make_init(), 2048 * 1024 * 1024 + 512)

    def test_newc_round_trip_preserves_entries(self) -> None:
        entries = [
            {
                "name": "init", "ino": 1, "mode": 0o100755, "uid": 0, "gid": 0,
                "nlink": 1, "mtime": 0, "devmajor": 0, "devminor": 0,
                "rdevmajor": 0, "rdevminor": 0, "check": 0,
                "body": b"native-handoff" * 10,
            },
            {
                "name": "dev/console", "ino": 2, "mode": 0o20600, "uid": 0,
                "gid": 0, "nlink": 1, "mtime": 0, "devmajor": 0, "devminor": 0,
                "rdevmajor": 5, "rdevminor": 1, "check": 0, "body": b"",
            },
            {
                "name": "TRAILER!!!", "ino": 0, "mode": 0, "uid": 0, "gid": 0,
                "nlink": 1, "mtime": 0, "devmajor": 0, "devminor": 0,
                "rdevmajor": 0, "rdevminor": 0, "check": 0, "body": b"",
            },
        ]
        archive = port.build_newc(entries)
        self.assertEqual(port.parse_newc(archive), entries)
        self.assertEqual(port.build_newc(port.parse_newc(archive)), archive)

    def make_compact_boot_fixture(self) -> tuple[bytes, bytes]:
        init = self.make_init()
        entries = [
            {
                "name": "init", "ino": 1, "mode": 0o100755, "uid": 0, "gid": 0,
                "nlink": 1, "mtime": 0, "devmajor": 0, "devminor": 0,
                "rdevmajor": 0, "rdevminor": 0, "check": 0, "body": init,
            },
            {
                "name": "TRAILER!!!", "ino": 0, "mode": 0, "uid": 0, "gid": 0,
                "nlink": 1, "mtime": 0, "devmajor": 0, "devminor": 0,
                "rdevmajor": 0, "rdevminor": 0, "check": 0, "body": b"",
            },
        ]
        ramdisk = gzip.compress(port.build_newc(entries), compresslevel=9, mtime=0)
        ramdisk += bytes(4096 - len(ramdisk))
        page = 2048
        kernel = b"synthetic-kernel"
        dtb = b"synthetic-dtb"
        header = bytearray(page)
        header[:8] = b"ANDROID!"
        struct.pack_into("<I", header, 8, len(kernel))
        struct.pack_into("<I", header, 16, len(ramdisk))
        struct.pack_into("<I", header, 36, page)
        struct.pack_into("<I", header, 40, 2)
        struct.pack_into("<I", header, 1648, len(dtb))
        image = bytes(header) + b"".join(
            padded(item, page) for item in (kernel, ramdisk, dtb)
        )
        return image, init

    def test_patch_compact_boot_repacks_ramdisk(self) -> None:
        image, init = self.make_compact_boot_fixture()
        patched, report = port.patch_compact_boot(image, 2048 * 1024 * 1024)
        boot = port.BootImage(patched)
        original = port.BootImage(image)
        self.assertEqual(boot.kernel, original.kernel)
        self.assertEqual(boot.dtb, original.dtb)
        self.assertEqual(len(boot.ramdisk), len(original.ramdisk))
        self.assertEqual(report["native_init_min_userdata_bytes"], 2048 * 1024 * 1024)
        decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
        entries = port.parse_newc(decompressor.decompress(boot.ramdisk))
        new_init = entries[0]["body"]
        self.assertEqual(len(new_init), len(init))
        expected, _ = port.patch_native_init(init, 2048 * 1024 * 1024)
        self.assertEqual(new_init, expected)

    def test_patch_compact_boot_refuses_ramdisk_without_anchor(self) -> None:
        image, _ = self.make_compact_boot_fixture()
        boot = port.BootImage(image)
        entries = port.parse_newc(
            zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(boot.ramdisk)
        )
        entries[0]["body"] = b"\0" * 512
        boot.ramdisk = gzip.compress(port.build_newc(entries), mtime=0)
        with self.assertRaises(port.PortError):
            port.patch_compact_boot(boot.build(), 2048 * 1024 * 1024)

    def test_record_compact_layout_after_compaction(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            image_path = Path(directory) / "compact.img"
            LayoutAndPatchTests().write_gpt(image_path)
            superblock = bytearray(1024)
            struct.pack_into("<I", superblock, 0x04, (496 * 1024 * 1024) // 4096)
            struct.pack_into("<I", superblock, 0x18, 2)
            superblock[0x38:0x3A] = b"\x53\xef"
            with image_path.open("r+b") as image:
                image.seek(port.EXPECTED_PARTITIONS[-1][1] + 1024)
                image.write(superblock)
            port.compact_userdata(image_path, 512 * 1024 * 1024)
            result = port.record_compact_layout(image_path)
            self.assertTrue(result["compacted_userdata"])
            self.assertEqual(
                result["startup_layout"], "andr36oid-v43-native-compact-patched"
            )
            self.assertEqual(result["raw_image_bytes"], 4_047_504_896)
            self.assertEqual(
                result["backup_gpt_lba"], 4_047_504_896 // port.SECTOR_SIZE - 1
            )
            with self.assertRaises(port.PortError):
                port.record_full_layout(image_path)

    def test_builder_and_workflow_expose_compact_option(self) -> None:
        builder = (REPO_ROOT / "scripts/build_rg28xx_port.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn("--compact-userdata-mib", builder)
        self.assertIn("patch-compact-boot", builder)
        self.assertIn("--allow-compact-userdata", builder)
        workflow = (REPO_ROOT / ".github/workflows/build-rg28xx-image.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("compact_userdata_mib", workflow)
        self.assertIn("12101615616", workflow)


if __name__ == "__main__":
    unittest.main()

