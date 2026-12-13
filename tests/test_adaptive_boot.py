"""Tests for the Adaptive Boot integration (scripts/adaptive_boot.py,
the on-device helper in adaptive-boot/src/, and the builder wiring).

Everything here runs host-side. The C helper is compiled for the host
when a compiler is available and exercised against the Python
reference implementation, including a full apply-decision run against
synthetic device files.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import adaptive_boot as ab
import rg28xx_image as port

REPO_ROOT = Path(__file__).resolve().parents[1]
PROFILE_PATH = REPO_ROOT / "adaptive-boot" / "profiles" / "rg28xx.json"
C_SOURCE = REPO_ROOT / "adaptive-boot" / "src" / "adaptive_boot_env.c"
BUILD_SH = REPO_ROOT / "adaptive-boot" / "src" / "build.sh"


def padded(data: bytes, page: int) -> bytes:
    return data + bytes(port.align(len(data), page) - len(data))


# -----------------------------------------------------------------------
# FDT fixture: root -> soc -> lcd0 with the four LCD timing properties
# -----------------------------------------------------------------------

def make_fdt(fields: dict[str, int]) -> bytes:
    strings = b"\0model\0compatible\0lcd_ht\0lcd_hbp\0lcd_frm\0lcd_hv_clk_phase\0"
    name_offsets = {}
    cursor = 0
    for chunk in strings.split(b"\0"):
        if chunk:
            name_offsets[chunk.decode()] = cursor
        cursor += len(chunk) + 1

    def begin(name: str) -> bytes:
        raw = name.encode() + b"\0"
        return struct.pack(">I", 1) + raw + bytes(port.align(len(raw), 4) - len(raw))

    def prop(name: str, value: bytes) -> bytes:
        return (
            struct.pack(">III", 3, len(value), name_offsets[name])
            + value
            + bytes(port.align(len(value), 4) - len(value))
        )

    def u32(value: int) -> bytes:
        return struct.pack(">I", value)

    body = b""
    body += begin("")
    body += begin("soc")
    body += begin("lcd0")
    body += prop("model", b"Anbernic RG28XX\0")
    body += prop("compatible", b"fog_fj035fhd05_v1\0")
    for name in ("lcd_ht", "lcd_hbp", "lcd_frm", "lcd_hv_clk_phase"):
        body += prop(name, u32(fields[name]))
    body += struct.pack(">I", 2)  # END_NODE lcd0
    body += struct.pack(">I", 2)  # END_NODE soc
    body += struct.pack(">I", 2)  # END_NODE root
    body += struct.pack(">I", 9)  # END

    header_size = 40
    rsvmap_size = 16
    off_struct = header_size + rsvmap_size
    off_strings = off_struct + len(body)
    total = off_strings + len(strings)
    header = struct.pack(
        ">10I",
        0xD00DFEED,
        total,
        off_struct,
        off_strings,
        header_size,
        17,
        16,
        0,
        len(strings),
        len(body),
    )
    return header + bytes(rsvmap_size) + body + strings


SAFE_FIELDS = {"lcd_ht": 606, "lcd_hbp": 66, "lcd_frm": 1, "lcd_hv_clk_phase": 0}


def finalize_package(package: bytearray, item_count: int) -> None:
    struct.pack_into("<II", package, 0x20, item_count, len(package))
    struct.pack_into("<I", package, 0x14, port.SunxiPackage.CHECKSUM_STAMP)
    checksum = sum(
        struct.unpack_from("<I", package, offset)[0]
        for offset in range(0, len(package), 4)
    ) & 0xFFFFFFFF
    struct.pack_into("<I", package, 0x14, checksum)


def make_package(dtb: bytes, size: int = port.BOOT_PACKAGE_SIZE) -> bytes:
    package = bytearray(size)
    package[:13] = b"sunxi-package"
    package[0x40:0x43] = b"dtb"
    struct.pack_into("<II", package, 0x80, 4096, len(dtb))
    package[0x40 + 0x170 : 0x45 + 0x170] = b"uboot"
    struct.pack_into("<II", package, 0x80 + 0x170, 8192, 16)
    package[4096 : 4096 + len(dtb)] = dtb
    package[8192:8208] = b"firmware-remains"
    finalize_package(package, 2)
    return bytes(package)


def make_boot_image(dtb: bytes, ramdisk: bytes = b"ramdisk", page: int = 2048) -> bytes:
    kernel = b"synthetic-kernel"
    header = bytearray(page)
    header[:8] = b"ANDROID!"
    struct.pack_into("<I", header, 8, len(kernel))
    struct.pack_into("<I", header, 16, len(ramdisk))
    struct.pack_into("<I", header, 36, page)
    struct.pack_into("<I", header, 40, 2)
    struct.pack_into("<I", header, 1648, len(dtb))
    return bytes(header) + b"".join(
        padded(item, page) for item in (kernel, ramdisk, dtb)
    )


def make_image(path: Path, dtb: bytes) -> None:
    """Sparse synthetic image carrying a package + boot image whose
    DTB locations agree, at the real offsets."""
    with path.open("wb") as fh:
        fh.truncate(ab.BOOT_OFFSET + ab.BOOT_SIZE)
        fh.seek(port.BOOT_PACKAGE_OFFSET)
        fh.write(make_package(dtb))
        fh.seek(ab.BOOT_OFFSET)
        fh.write(make_boot_image(dtb))


class EnvFormatTests(unittest.TestCase):
    def test_round_trip_preserves_all_keys_in_order(self) -> None:
        env = {
            "earlyprintk": "sunxi-uart,0x05000000",
            "bootcmd": "run mmc_boot",
            "mac": "",
            "adaptive_boot.status": "locked",
        }
        parsed = ab.parse_env_blob(ab.build_env_blob(env))
        self.assertEqual(parsed, env)
        self.assertEqual(list(parsed), list(env))

    def test_leading_nul_real_format(self) -> None:
        # The alpha.16 image's env starts with a NUL byte; a parser
        # that stops at the first empty chunk would read zero keys
        # (and a read-modify-write on it would delete every bootarg).
        blob = ab.build_env_blob({"a": "1", "b": "2"})
        self.assertEqual(blob[4], 0)
        self.assertEqual(ab.parse_env_blob(blob), {"a": "1", "b": "2"})

    def test_crc_corruption_is_detected(self) -> None:
        blob = bytearray(ab.build_env_blob({"a": "1"}))
        blob[100] ^= 0xFF
        with self.assertRaises(ab.AdaptiveError):
            ab.parse_env_blob(bytes(blob))

    def test_write_env_image_touches_only_the_data_area(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "fake.img"
            with image.open("wb") as fh:
                fh.truncate(ab.ENV_OFFSET + ab.ENV_SIZE)
                fh.seek(ab.ENV_OFFSET)
                fh.write(ab.build_env_blob({"earlyprintk": "x", "bootcmd": "y"}))
                fh.seek(ab.ENV_OFFSET + ab.ENV_DATA_SIZE)
                fh.write(b"SENTINEL-TAIL")
            before_tail = image.read_bytes()[
                ab.ENV_OFFSET + ab.ENV_DATA_SIZE : ab.ENV_OFFSET + ab.ENV_DATA_SIZE + 13
            ]
            ab.update_env_image(image, {"adaptive_boot.status": "locked"})
            data = image.read_bytes()
            self.assertEqual(
                data[ab.ENV_OFFSET + ab.ENV_DATA_SIZE : ab.ENV_OFFSET + ab.ENV_DATA_SIZE + 13],
                before_tail,
            )
            env = ab.read_env_image(image)
            self.assertEqual(env["bootcmd"], "y")
            self.assertEqual(env["adaptive_boot.status"], "locked")
            # Everything before the env partition is still zeros.
            self.assertEqual(data[: ab.ENV_OFFSET], bytes(ab.ENV_OFFSET))


class StateMachineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.profile = json.loads(PROFILE_PATH.read_text())
        self.safe, self.trial = ab.profile_variants(self.profile)

    def test_profile_variants_match_design(self) -> None:
        self.assertEqual(self.safe, "rg28xx-stock-timing")
        self.assertEqual(
            self.trial,
            ["rg28xx-knulli-timing", "rg28xx-stock-timing-clkphase-alt"],
        )

    def test_advance_after_bootlimit_then_lock(self) -> None:
        state = ab.new_trial(self.trial, self.safe, bootlimit=3)
        for _ in range(2):
            state = ab.record_attempt(state)
            self.assertEqual(state["current"], "rg28xx-knulli-timing")
        state = ab.record_attempt(state)
        self.assertEqual(state["current"], "rg28xx-stock-timing-clkphase-alt")
        state = ab.record_success(state)
        self.assertEqual(state["status"], "locked")
        self.assertEqual(state["locked_profile"], "rg28xx-stock-timing-clkphase-alt")
        self.assertEqual(state["attempts"], 0)

    def test_exhaustion_falls_back_and_stops(self) -> None:
        state = ab.new_trial(self.trial, self.safe, bootlimit=1)
        state = ab.record_attempt(state)
        state = ab.record_attempt(state)
        self.assertEqual(state["status"], "fallback")
        self.assertEqual(state["current"], self.safe)
        again = ab.record_attempt(state)
        self.assertEqual(again, state)  # finite: further attempts change nothing

    def test_env_round_trip(self) -> None:
        state = ab.new_trial(self.trial, self.safe, bootlimit=3)
        restored = ab.state_from_env(ab.state_to_env(state))
        self.assertEqual(restored["status"], "trialing")
        self.assertEqual(restored["candidates"], self.trial)
        self.assertEqual(restored["current"], self.trial[0])

    def test_seed_is_locked_and_disarmed_arm_is_trialing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "fake.img"
            make_image(image, make_fdt(SAFE_FIELDS))
            # seed/arm need a valid pre-existing env to preserve
            ab.write_env_image(image, {"bootcmd": "run mmc_boot"})
            state = ab.seed_image(image, self.profile)
            self.assertEqual(state["status"], "locked")
            env = ab.read_env_image(image)
            self.assertEqual(env["bootcmd"], "run mmc_boot")
            self.assertEqual(env["adaptive_boot.locked_profile"], self.safe)
            state = ab.arm_image(image, self.profile)
            self.assertEqual(state["status"], "trialing")
            self.assertEqual(state["current"], self.trial[0])
            state = ab.disarm_image(image, self.profile)
            self.assertEqual(state["status"], "locked")


class FdtTests(unittest.TestCase):
    def test_read_and_patch_fields(self) -> None:
        dtb = make_fdt(SAFE_FIELDS)
        self.assertEqual(ab.read_lcd_fields(dtb), SAFE_FIELDS)
        patched = ab.patch_dtb_fields(
            dtb, {"lcd_ht": 586, "lcd_hbp": 56, "lcd_frm": 0}
        )
        self.assertEqual(
            ab.read_lcd_fields(patched),
            {"lcd_ht": 586, "lcd_hbp": 56, "lcd_frm": 0, "lcd_hv_clk_phase": 0},
        )
        self.assertEqual(len(patched), len(dtb))

    def test_patch_rejects_non_lcd_fields(self) -> None:
        with self.assertRaises(ab.AdaptiveError):
            ab.patch_dtb_fields(make_fdt(SAFE_FIELDS), {"charge_mv": 4200})


class BundleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.profile = json.loads(PROFILE_PATH.read_text())

    def test_bundle_build_and_verify(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image = root / "fake.img"
            make_image(image, make_fdt(SAFE_FIELDS))
            out = root / "bundle"
            manifest = ab.build_bundle(image, self.profile, out)
            verified = ab.verify_bundle_tree(out, self.profile)
            self.assertEqual(verified["safe_variant"], "rg28xx-stock-timing")
            knulli = manifest["variants"]["rg28xx-knulli-timing"]
            self.assertEqual(
                knulli["fields"],
                {"lcd_ht": 586, "lcd_hbp": 56, "lcd_frm": 0, "lcd_hv_clk_phase": 0},
            )
            dtb = (out / "variants" / "rg28xx-knulli-timing" / "boot-dtb.bin").read_bytes()
            self.assertEqual(ab.read_lcd_fields(dtb), knulli["fields"])

    def test_bundle_refuses_desynced_image(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image = root / "fake.img"
            make_image(image, make_fdt(SAFE_FIELDS))
            # Corrupt the boot-image DTB location only (two-DTB desync).
            other = make_fdt({**SAFE_FIELDS, "lcd_ht": 600})
            with image.open("r+b") as fh:
                fh.seek(ab.BOOT_OFFSET)
                fh.write(make_boot_image(other))
            with self.assertRaises(ab.AdaptiveError):
                ab.build_bundle(image, self.profile, root / "bundle")

    def test_bundle_rejects_never_editable_variant(self) -> None:
        profile = json.loads(PROFILE_PATH.read_text())
        profile["config_variants"][1]["fields"] = {"charge_mv": 4200}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image = root / "fake.img"
            make_image(image, make_fdt(SAFE_FIELDS))
            with self.assertRaises(ab.AdaptiveError):
                ab.build_bundle(image, profile, root / "bundle")


class MiniosPatchTests(unittest.TestCase):
    def test_patch_minios_boot(self) -> None:
        native_init = b"\x7fELF-native-handoff" + bytes(1024)
        entries = [
            {
                "name": "init", "ino": 1, "mode": 0o100755, "uid": 0, "gid": 0,
                "nlink": 1, "mtime": 0, "devmajor": 0, "devminor": 0,
                "rdevmajor": 0, "rdevminor": 0, "check": 0, "body": native_init,
            },
            {
                "name": "TRAILER!!!", "ino": 0, "mode": 0, "uid": 0, "gid": 0,
                "nlink": 1, "mtime": 0, "devmajor": 0, "devminor": 0,
                "rdevmajor": 0, "rdevminor": 0, "check": 0, "body": b"",
            },
        ]
        ramdisk = gzip.compress(port.build_newc(entries), compresslevel=9, mtime=0)
        dtb = make_fdt(SAFE_FIELDS)
        boot = make_boot_image(dtb, ramdisk=ramdisk)
        minios = b"\x7fELF-minios" + bytes(2048)
        patched, report = ab.patch_minios_boot(boot, minios)
        parsed = port.BootImage(patched)
        self.assertEqual(parsed.dtb, dtb)
        out_entries = {
            e["name"]: e
            for e in port.parse_newc(
                zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(parsed.ramdisk)
            )
        }
        self.assertEqual(bytes(out_entries["init"]["body"]), minios)
        self.assertEqual(bytes(out_entries["init.android"]["body"]), native_init)
        self.assertEqual(report["minios_sha256"], hashlib.sha256(minios).hexdigest())


class CHelperTests(unittest.TestCase):
    """Compile the device helper for the host and run it against the
    Python reference implementation."""

    @classmethod
    def setUpClass(cls) -> None:
        if not (shutil.which("cc") or shutil.which("clang")):
            raise unittest.SkipTest("no C compiler available")
        cls.tmp = tempfile.mkdtemp(prefix="abenv-")
        cls.binary = str(Path(cls.tmp) / "adaptive-boot-env")
        result = subprocess.run(
            ["bash", str(BUILD_SH), "host", cls.binary],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            raise unittest.SkipTest(f"host build failed: {result.stderr}")

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_helper(self, *args: str, env_extra: dict | None = None) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [self.binary, *args], capture_output=True, text=True, env=env
        )

    def test_selftest(self) -> None:
        result = self.run_helper("selftest")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("selftest PASS", result.stdout)

    def test_env_interop_with_python(self) -> None:
        path = str(Path(self.tmp) / "env.bin")
        Path(path).write_bytes(
            ab.build_env_blob({"earlyprintk": "sunxi-uart,0x05000000", "bootcmd": "run x"})
        )
        dump = self.run_helper("env-dump", "--device", path)
        self.assertEqual(dump.returncode, 0, dump.stderr)
        self.assertIn("bootcmd=run x", dump.stdout)
        result = self.run_helper(
            "env-set", "--device", path, "adaptive_boot.status=trialing"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        env = ab.parse_env_blob(Path(path).read_bytes())
        self.assertEqual(env["adaptive_boot.status"], "trialing")
        self.assertEqual(env["bootcmd"], "run x")

    def test_lockin_via_helper(self) -> None:
        profile = json.loads(PROFILE_PATH.read_text())
        safe, trial = ab.profile_variants(profile)
        state = ab.new_trial(trial, safe, bootlimit=3)
        path = str(Path(self.tmp) / "env-lockin.bin")
        Path(path).write_bytes(
            ab.build_env_blob({"bootcmd": "y", **ab.state_to_env(state)})
        )
        result = self.run_helper("lockin", "--device", path)
        self.assertEqual(result.returncode, 0, result.stderr)
        env = ab.parse_env_blob(Path(path).read_bytes())
        restored = ab.state_from_env(env)
        self.assertEqual(restored["status"], "locked")
        self.assertEqual(restored["locked_profile"], trial[0])
        self.assertEqual(env["bootcmd"], "y")

    def test_apply_decision_advances_and_writes_both_locations(self) -> None:
        profile = json.loads(PROFILE_PATH.read_text())
        safe, trial = ab.profile_variants(profile)
        root = Path(self.tmp) / "apply"
        root.mkdir()
        # Bundle with both trial variants.
        bundle = root / "bundle"
        base_dtb = make_fdt(SAFE_FIELDS)
        variants = {v["id"]: v for v in profile["config_variants"]}
        for variant_id in trial:
            vdir = bundle / "variants" / variant_id
            vdir.mkdir(parents=True)
            dtb = ab.patch_dtb_fields(base_dtb, variants[variant_id]["fields"])
            (vdir / "boot-dtb.bin").write_bytes(dtb)
            (vdir / "sunxi-package.bin").write_bytes(make_package(dtb))
        # Env: trialing, current = first trial variant, one attempt
        # away from the bootlimit so this advance must apply the next.
        state = ab.new_trial(trial, safe, bootlimit=3)
        state["attempts"] = 2
        env_path = root / "env.bin"
        env_path.write_bytes(ab.build_env_blob(ab.state_to_env(state)))
        # Devices: sunxi = a raw file we address at offset 0; boot = a
        # boot-image file carrying the CURRENT variant's DTB.
        current_dtb = ab.patch_dtb_fields(base_dtb, variants[trial[0]]["fields"])
        sunxi_path = root / "sunxi.bin"
        sunxi_path.write_bytes(bytes(port.BOOT_PACKAGE_SIZE))
        boot_path = root / "boot.bin"
        boot_path.write_bytes(make_boot_image(current_dtb))
        result = self.run_helper(
            "apply-decision",
            "--device", str(env_path),
            "--sunxi-dev", str(sunxi_path), "--sunxi-offset", "0",
            "--boot-dev", str(boot_path),
            "--bundle", str(bundle),
            "--verdict", "advance-candidate",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # Both locations now carry the next variant.
        expected_dtb = ab.patch_dtb_fields(base_dtb, variants[trial[1]]["fields"])
        self.assertEqual(
            port.SunxiPackage(sunxi_path.read_bytes()).rg28xx_dtb(), expected_dtb
        )
        new_boot = port.BootImage(boot_path.read_bytes())
        self.assertEqual(new_boot.dtb, expected_dtb)
        env = ab.parse_env_blob(env_path.read_bytes())
        restored = ab.state_from_env(env)
        self.assertEqual(restored["current"], trial[1])
        self.assertEqual(restored["attempts"], 0)
        self.assertNotIn("adaptive_boot.applying", env)

    def test_minios_locks_in_on_boot_completed(self) -> None:
        if not shutil.which("unshare"):
            self.skipTest("unshare not available to isolate mounts")
        probe = subprocess.run(
            ["unshare", "-rm", "true"], capture_output=True, text=True
        )
        if probe.returncode != 0:
            # The Mini-OS mounts filesystems; without a user+mount
            # namespace it must not run on the host (CI sandboxes
            # commonly forbid unshare even where it exists).
            self.skipTest(f"unshare -rm not permitted here: {probe.stderr.strip()}")
        profile = json.loads(PROFILE_PATH.read_text())
        safe, trial = ab.profile_variants(profile)
        root = Path(self.tmp) / "minios"
        roms = root / "roms"
        roms.mkdir(parents=True)
        (roms / "RG28XX-LOGCAT-1.txt").write_text(
            "01-01 00:00:01 I ActivityManager: Posting BOOT_COMPLETED\n"
        )
        (roms / "RG28XX-BOOT-REPORT-1.txt").write_text("boot report\n")
        state = ab.new_trial(trial, safe, bootlimit=3)
        env_path = root / "env.bin"
        env_path.write_bytes(ab.build_env_blob(ab.state_to_env(state)))
        env_extra = {
            "AB_ENV_DEV": str(env_path),
            "AB_ROMS_MNT": str(roms),
            "AB_BUNDLE": str(root / "no-bundle"),
            "AB_NO_EXEC": "1",
        }
        result = subprocess.run(
            ["unshare", "-rm", self.binary, "minios"],
            capture_output=True, text=True,
            env={**os.environ, **env_extra},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("HANDOFF", result.stdout)
        env = ab.parse_env_blob(env_path.read_bytes())
        restored = ab.state_from_env(env)
        self.assertEqual(restored["status"], "locked")
        log_lines = (roms / "ADAPTIVE-BOOT-DECISIONS.jsonl").read_text().splitlines()
        self.assertEqual(len(log_lines), 1)
        record = json.loads(log_lines[0])
        self.assertEqual(record["verdict"], "locked-success")


class ConsistencyTests(unittest.TestCase):
    def test_c_variant_table_matches_profile(self) -> None:
        profile = json.loads(PROFILE_PATH.read_text())
        safe, trial = ab.profile_variants(profile)
        source = C_SOURCE.read_text()
        self.assertIn(f'"{safe}"', source)
        for variant in trial:
            self.assertIn(f'"{variant}"', source)
        self.assertIn('"lcd_hv_clk_phase"', source)
        self.assertIn('"rg28xx-stock-timing-clkphase-alt"', source)

    def test_builder_and_workflow_default_to_flag_off(self) -> None:
        builder = (REPO_ROOT / "scripts" / "build_rg28xx_port.sh").read_text()
        self.assertIn("ADAPTIVE_BOOT=0", builder)
        workflow = (
            REPO_ROOT / ".github" / "workflows" / "build-rg28xx-image.yml"
        ).read_text()
        self.assertIn("adaptive_boot:", workflow)
        self.assertIn("inputs.adaptive_boot == 'true'", workflow)


if __name__ == "__main__":
    unittest.main()
