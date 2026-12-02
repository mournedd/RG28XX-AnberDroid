from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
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
        self.assertEqual(port.SunxiPackage(bytes(package)).rg28xx_dtb(), bytes(dtb))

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
        fat.replace_same_size("/BOOTLOGO.BMP", b"new01")
        fat.replace_same_size("/BAT/BATTERY.BMP", b"new02")
        self.assertEqual(fat.data[1536:1541], b"new01")
        self.assertEqual(fat.data[2560:2565], b"new02")
        with self.assertRaises(port.PortError):
            fat.replace_same_size("/BOOTLOGO.BMP", b"wrong-size")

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
        entries = bytearray(128 * 128)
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
        struct.pack_into("<Q", header, 32, 23_632_895)
        struct.pack_into("<Q", header, 40, 34)
        struct.pack_into("<Q", header, 48, 23_632_862)
        header[56:72] = b"rg28xx-test-guid"
        struct.pack_into("<QIII", header, 72, 2, 128, 128, zlib.crc32(entries) & 0xFFFFFFFF)
        crc_header = bytearray(header)
        struct.pack_into("<I", crc_header, 16, 0)
        struct.pack_into("<I", header, 16, zlib.crc32(crc_header) & 0xFFFFFFFF)

        with path.open("wb") as image:
            image.truncate(port.EXPECTED_PARTITIONS[-1][1] + port.EXPECTED_PARTITIONS[-1][2])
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
            final = root / "result.manifest.json"
            board.write_text(
                json.dumps({"target": "Anbernic RG28XX", "image": "/tmp/transient.img"}),
                encoding="utf-8",
            )
            source.write_bytes(b"base")
            output.write_bytes(b"result-image")
            args = type(
                "Args",
                (),
                {
                    "board_manifest": board,
                    "source_image": source,
                    "output_image": output,
                    "manifest": final,
                },
            )()
            port.command_finalize_manifest(args)
            data = json.loads(final.read_text(encoding="utf-8"))
            self.assertNotIn("image", data)
            self.assertEqual(data["source_image"], source.name)
            self.assertEqual(data["output_image"], output.name)
            self.assertEqual(data["output_sha256"], hashlib.sha256(b"result-image").hexdigest())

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
        self.assertNotIn(
            'sha256sum --check "dist/${OUTPUT_NAME}.img.gz.sha256"',
            workflow,
        )

    def test_workflow_publishes_overwritable_prerelease(self) -> None:
        workflow = (REPO_ROOT / ".github/workflows/build-rg28xx-image.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("contents: write", workflow)
        self.assertIn("RELEASE_TAG: v1.0.0-alpha.1", workflow)
        self.assertIn('git push --force origin "refs/tags/${RELEASE_TAG}"', workflow)
        self.assertIn('gh release upload "$RELEASE_TAG" "${assets[@]}"', workflow)
        self.assertIn("--clobber", workflow)
        self.assertIn("--prerelease", workflow)


if __name__ == "__main__":
    unittest.main()
