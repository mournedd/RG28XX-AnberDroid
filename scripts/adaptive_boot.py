#!/usr/bin/env python3
"""Adaptive Boot tooling for the RG28XX port (host side, stdlib only).

This is the RG28XX-AnberDroid integration of the standalone
H700-Adaptive-Boot project (https://github.com/mournedd/H700-Adaptive-Boot,
see ADAPTIVE_BOOT.md). It is used ONLY by builds made with
``build_rg28xx_port.sh --adaptive-boot``; a normal build never imports
it and is byte-for-byte unchanged.

Responsibilities:

  * read/write the Android U-Boot environment partition's data area
    inside a full image (read-modify-write, preserving every existing
    key and every byte outside the data area);
  * the Tier B trial state machine (ported from the standalone
    project's tools/adaptive_boot.py, which remains the reference);
  * build the on-device profile bundle (per-variant DTB + sunxi-package
    pairs) from the build's own source-built DTB and the image's
    sunxi-package, by patching the declared LCD fields in the FDT;
  * install the Mini-OS first stage into a boot image's ramdisk
    (rename /init -> /init.android, install the compiled Mini-OS
    binary as /init);
  * seed / arm / disarm the trial state in a finished image.

Empirical format notes (from the verified alpha.16 image, run the
tests in tests/test_adaptive_boot.py for the fixtures):

  * The env partition is 16 MiB, but the U-Boot environment data area
    is 128 KiB (0x20000): the CRC32 in the header validates over
    exactly that many bytes, and the rest of the partition is zeros.
    The standalone reference tool originally assumed the CRC covered
    the whole partition and cannot parse a real image's env; this
    implementation uses the measured 128 KiB.
  * The data area starts with a single leading NUL byte before the
    first "key=value" entry (an Allwinner quirk). A parser that stops
    at the first empty chunk reads ZERO keys from a real env -- and a
    read-modify-write built on it would silently delete every
    existing boot argument. The parser here skips the leading NUL and
    stops at the first empty entry AFTER at least one real entry.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rg28xx_image import (  # noqa: E402
    BOOT_OFFSET,
    BOOT_PACKAGE_OFFSET,
    BOOT_PACKAGE_SIZE,
    BOOT_SIZE,
    BootImage,
    PortError,
    SunxiPackage,
    build_newc,
    parse_newc,
    sha256_bytes,
    validate_rg28xx_dtb,
)


class AdaptiveError(RuntimeError):
    pass


# Env partition geometry (rg28xx_image.py names only the partitions it
# itself rewrites; the env partition is entry 3 of EXPECTED_PARTITIONS).
ENV_OFFSET = 205_520_896
ENV_SIZE = 16_777_216


# =======================================================================
# (a) U-Boot raw environment (Allwinner variant, measured on real
#     images): the data area is ENV_DATA_SIZE bytes laid out as
#     [CRC32 LE][0x00][key=value\\0]...[\\0][zero padding], and the
#     CRC32 covers bytes 4..ENV_DATA_SIZE-1 of the data area.
# =======================================================================

ENV_DATA_SIZE = 0x20000  # 128 KiB, measured: CRC validates at this size


def env_crc(data_after_header: bytes) -> int:
    return zlib.crc32(data_after_header) & 0xFFFFFFFF


def parse_env_blob(blob: bytes) -> dict:
    """Parse an env data area of exactly ENV_DATA_SIZE bytes.

    Preserves key order. Tolerates the Allwinner leading NUL.
    """
    if len(blob) != ENV_DATA_SIZE:
        raise AdaptiveError(
            f"env data area must be {ENV_DATA_SIZE} bytes, got {len(blob)}"
        )
    stored_crc = struct.unpack_from("<I", blob, 0)[0]
    body = blob[4:]
    if env_crc(body) != stored_crc:
        raise AdaptiveError(
            f"env CRC mismatch: stored {stored_crc:#010x}, "
            f"computed {env_crc(body):#010x}"
        )
    env: dict[str, str] = {}
    offset = 0
    if body[:1] == b"\0":
        offset = 1  # Allwinner leading NUL
    while offset < len(body):
        end = body.find(b"\0", offset)
        if end == -1:
            raise AdaptiveError("env entry is not NUL-terminated")
        chunk = body[offset:end]
        if not chunk:
            break  # empty entry = terminator
        if b"=" not in chunk:
            raise AdaptiveError(f"malformed env entry: {chunk!r}")
        key, _, value = chunk.partition(b"=")
        env[key.decode("utf-8", "strict")] = value.decode("utf-8", "strict")
        offset = end + 1
    return env


def build_env_blob(env: dict, size: int = ENV_DATA_SIZE) -> bytes:
    """Serialise `env` (insertion-ordered) into a full data area."""
    body = bytearray(b"\0")  # Allwinner leading NUL, as on real images
    for key, value in env.items():
        value = str(value)
        if "=" in key or "\0" in key or "\0" in value:
            raise AdaptiveError(f"invalid env key/value: {key!r}")
        body.extend(f"{key}={value}".encode("utf-8"))
        body.append(0)
    body.append(0)  # terminator (empty entry)
    if len(body) + 4 > size:
        raise AdaptiveError(
            f"env needs {len(body) + 4} bytes, data area is {size}"
        )
    body.extend(bytes(size - 4 - len(body)))
    return struct.pack("<I", env_crc(bytes(body))) + bytes(body)


def read_env_image(image_path: Path) -> dict:
    with image_path.open("rb") as fh:
        fh.seek(ENV_OFFSET)
        blob = fh.read(ENV_DATA_SIZE)
    if len(blob) != ENV_DATA_SIZE:
        raise AdaptiveError("image is truncated inside the env data area")
    return parse_env_blob(blob)


def write_env_image(image_path: Path, env: dict) -> None:
    """Write ONLY the env data area; every other byte is untouched."""
    blob = build_env_blob(env, ENV_DATA_SIZE)
    with image_path.open("r+b") as fh:
        fh.seek(ENV_OFFSET)
        fh.write(blob)
        fh.flush()


def update_env_image(image_path: Path, updates: dict) -> dict:
    env = read_env_image(image_path)
    for key, value in updates.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = str(value)
    write_env_image(image_path, env)
    return env


# =======================================================================
# (b) Tier B trial state machine (ported from the reference tool;
#     candidates are RG28XX configuration-variant ids)
# =======================================================================

ENV_PREFIX = "adaptive_boot."


def new_trial(candidates, safe_profile, bootlimit=3):
    if bootlimit < 1:
        raise AdaptiveError("bootlimit must be >= 1")
    if not candidates:
        raise AdaptiveError("trial needs at least one candidate")
    if safe_profile in candidates:
        candidates = [c for c in candidates if c != safe_profile]
        if not candidates:
            raise AdaptiveError("candidate list contains only the safe profile")
    return {
        "status": "trialing",
        "candidates": list(candidates),
        "current": candidates[0],
        "attempts": 0,
        "bootlimit": int(bootlimit),
        "safe_profile": safe_profile,
        "locked_profile": None,
        "edits_tried": {},
        "history": [],
    }


def get_next_candidate(state):
    if state["status"] in ("locked", "fallback", "stopped"):
        return None
    return state.get("current")


def record_attempt(state):
    """One failed boot of `current`; advance / fall back per bootlimit."""
    if state["status"] != "trialing":
        return dict(state)
    s = json.loads(json.dumps(state))
    s["attempts"] += 1
    if s["attempts"] < s["bootlimit"]:
        return s
    s["history"].append(
        {"profile": s["current"], "result": "failed", "attempts": s["attempts"]}
    )
    remaining = s["candidates"][1:]
    if remaining:
        s["candidates"] = remaining
        s["current"] = remaining[0]
        s["attempts"] = 0
        return s
    s["candidates"] = []
    s["current"] = s["safe_profile"]
    s["attempts"] = 0
    s["status"] = "fallback"
    return s


def record_success(state):
    """Lock in `current` (a boot reached sys.boot_completed with it)."""
    if state["status"] != "trialing":
        return dict(state)
    s = json.loads(json.dumps(state))
    s["history"].append(
        {"profile": s["current"], "result": "locked", "attempts": s["attempts"]}
    )
    s["locked_profile"] = s["current"]
    s["attempts"] = 0
    s["candidates"] = []
    s["status"] = "locked"
    return s


def locked_state(safe_profile: str, bootlimit: int = 3) -> dict:
    """The default state seeded by the builder: safe variant locked,
    trial disarmed. Nothing trials until a card is deliberately armed
    (see `arm_image`)."""
    return {
        "status": "locked",
        "candidates": [],
        "current": safe_profile,
        "attempts": 0,
        "bootlimit": int(bootlimit),
        "safe_profile": safe_profile,
        "locked_profile": safe_profile,
        "edits_tried": {},
        "history": [],
    }


def state_to_env(state) -> dict:
    env = {
        ENV_PREFIX + "status": state["status"],
        ENV_PREFIX + "candidates": ",".join(state["candidates"]),
        ENV_PREFIX + "current": state.get("current") or "",
        ENV_PREFIX + "attempts": str(state["attempts"]),
        ENV_PREFIX + "bootlimit": str(state["bootlimit"]),
        ENV_PREFIX + "safe_profile": state["safe_profile"],
        ENV_PREFIX + "locked_profile": state.get("locked_profile") or "",
        ENV_PREFIX + "history": json.dumps(state["history"], separators=(",", ":")),
    }
    edits = state.get("edits_tried") or {}
    if edits:
        # Same CSV the on-device helper maintains (field=value pairs).
        env[ENV_PREFIX + "edits_tried"] = ",".join(
            f"{field}={value}" for field, value in sorted(edits.items())
        )
    return env


def state_from_env(env: dict):
    if ENV_PREFIX + "status" not in env:
        return None
    candidates = [c for c in env.get(ENV_PREFIX + "candidates", "").split(",") if c]
    return {
        "status": env[ENV_PREFIX + "status"],
        "candidates": candidates,
        "current": env.get(ENV_PREFIX + "current") or None,
        "attempts": int(env.get(ENV_PREFIX + "attempts", "0")),
        "bootlimit": int(env.get(ENV_PREFIX + "bootlimit", "3")),
        "safe_profile": env.get(ENV_PREFIX + "safe_profile", ""),
        "locked_profile": env.get(ENV_PREFIX + "locked_profile") or None,
        "edits_tried": dict(
            pair.partition("=")[::2]
            for pair in env.get(ENV_PREFIX + "edits_tried", "").split(",")
            if "=" in pair
        ),
        "history": json.loads(env.get(ENV_PREFIX + "history") or "[]"),
    }


def profile_variants(profile: dict) -> tuple[str, list[str]]:
    """(safe variant id, ordered trial-eligible variant ids)."""
    variants = profile.get("config_variants", [])
    safe = [v["id"] for v in variants if v.get("is_safe_fallback")]
    trial = [v["id"] for v in variants if v.get("trial_eligible")]
    if len(safe) != 1:
        raise AdaptiveError("profile must declare exactly one safe variant")
    return safe[0], trial


def seed_image(image_path: Path, profile: dict) -> dict:
    """Seed the builder default: safe variant locked, trial disarmed."""
    safe, _ = profile_variants(profile)
    state = locked_state(safe, bootlimit=3)
    update_env_image(image_path, state_to_env(state))
    return state


def arm_image(image_path: Path, profile: dict) -> dict:
    """Deliberately arm a test card: trial the eligible variants."""
    safe, trial = profile_variants(profile)
    state = new_trial(trial, safe, bootlimit=3)
    update_env_image(image_path, state_to_env(state))
    return state


def disarm_image(image_path: Path, profile: dict) -> dict:
    return seed_image(image_path, profile)


# =======================================================================
# (c) FDT (device tree blob) single-node u32 property patcher.
#     In-place: property values keep their size, so only the value
#     bytes change. Used to derive each variant's DTB from the build's
#     one source-built DTB by applying the variant's declared fields.
# =======================================================================

FDT_MAGIC = 0xD00DFEED
FDT_BEGIN_NODE = 1
FDT_END_NODE = 2
FDT_PROP = 3
FDT_NOP = 4
FDT_END = 9

LCD_FIELD_NAMES = ("lcd_ht", "lcd_hbp", "lcd_frm", "lcd_hv_clk_phase")


def _fdt_strings(blob: bytes, header) -> bytes:
    # header: magic, totalsize, off_dt_struct, off_dt_strings,
    # off_mem_rsvmap, version, last_comp_version, boot_cpuid,
    # size_dt_strings, size_dt_struct
    off_dt_strings, size_dt_strings = header[3], header[8]
    return blob[off_dt_strings : off_dt_strings + size_dt_strings]


def _fdt_header(blob: bytes):
    if len(blob) < 40 or struct.unpack_from(">I", blob, 0)[0] != FDT_MAGIC:
        raise AdaptiveError("not a flattened device tree blob")
    fields = struct.unpack_from(">10I", blob, 0)
    totalsize = fields[1]
    if totalsize > len(blob):
        raise AdaptiveError("FDT totalsize exceeds the blob")
    return fields  # magic, totalsize, off_dt_struct, off_dt_strings,
    # off_mem_rsvmap, version, last_comp_version, boot_cpuid,
    # size_dt_strings, size_dt_struct


def find_lcd_property_offsets(blob: bytes) -> dict[str, int]:
    """Absolute offsets of the u32 values of the LCD timing properties
    in the (single) node that carries all of them."""
    header = _fdt_header(blob)
    off_struct, size_struct = header[2], header[9]
    strings = _fdt_strings(blob, header)
    pos = off_struct
    end = off_struct + size_struct
    depth = 0
    node_props: dict[str, int] = {}
    found: dict[str, int] = {}

    def flush_node():
        if all(name in node_props for name in LCD_FIELD_NAMES):
            if found:
                raise AdaptiveError("more than one node carries the LCD fields")
            found.update(node_props)

    while pos < end:
        token = struct.unpack_from(">I", blob, pos)[0]
        pos += 4
        if token == FDT_BEGIN_NODE:
            if depth >= 1:
                pass
            name_end = blob.find(b"\0", pos)
            pos = (name_end + 4) & ~3
            depth += 1
            node_props = {}
        elif token == FDT_END_NODE:
            flush_node()
            depth -= 1
            node_props = {}
        elif token == FDT_PROP:
            length, nameoff = struct.unpack_from(">II", blob, pos)
            pos += 8
            name_end = strings.find(b"\0", nameoff)
            name = strings[nameoff:name_end].decode("ascii", "replace")
            if name in LCD_FIELD_NAMES:
                if length != 4:
                    raise AdaptiveError(
                        f"LCD property {name} is {length} bytes, expected one u32"
                    )
                node_props[name] = pos
            pos += (length + 3) & ~3
        elif token == FDT_NOP:
            continue
        elif token == FDT_END:
            break
        else:
            raise AdaptiveError(f"unknown FDT token {token} at {pos - 4:#x}")
    flush_node()
    if not found:
        raise AdaptiveError("no node carries all four LCD timing fields")
    return found


def read_lcd_fields(blob: bytes) -> dict[str, int]:
    offsets = find_lcd_property_offsets(blob)
    return {
        name: struct.unpack_from(">I", blob, offset)[0]
        for name, offset in offsets.items()
    }


def patch_dtb_fields(blob: bytes, fields: dict) -> bytes:
    """Return a copy of the DTB with the given LCD fields set."""
    unknown = set(fields) - set(LCD_FIELD_NAMES)
    if unknown:
        raise AdaptiveError(f"not LCD timing fields: {sorted(unknown)}")
    offsets = find_lcd_property_offsets(blob)
    output = bytearray(blob)
    for name, value in fields.items():
        struct.pack_into(">I", output, offsets[name], int(value))
    result = bytes(output)
    check = read_lcd_fields(result)
    for name, value in fields.items():
        if check[name] != int(value):
            raise AdaptiveError(f"FDT patch of {name} did not take")
    return result


# =======================================================================
# (d) Profile bundle construction (builder side)
# =======================================================================

def load_profile(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def build_bundle(image_path: Path, profile: dict, out_dir: Path) -> dict:
    """Emit the bundle tree (BUNDLE.md layout) into `out_dir`.

    The base DTB and sunxi-package are taken from the image itself
    (prepare-board has already installed the source-built DTB into
    both), so every variant pair derives from the exact artefacts the
    build ships. The image's active configuration must be the safe
    variant's field set -- that is what a default build boots.
    """
    never = set(profile.get("never_editable", []))
    safe_id, _ = profile_variants(profile)
    variants = {v["id"]: v for v in profile["config_variants"]}
    safe_fields = variants[safe_id]["fields"]

    with image_path.open("rb") as fh:
        fh.seek(BOOT_PACKAGE_OFFSET)
        package_data = fh.read(BOOT_PACKAGE_SIZE)
        fh.seek(BOOT_OFFSET)
        boot = BootImage(fh.read(BOOT_SIZE))
    base_dtb = validate_rg28xx_dtb(boot.dtb, require_model_name=True)
    package = SunxiPackage(package_data)
    if package.rg28xx_dtb() != base_dtb:
        raise AdaptiveError(
            "image's two DTB locations disagree before bundling; "
            "refusing to derive variants from a desynced image"
        )
    active_fields = read_lcd_fields(base_dtb)
    for name, value in safe_fields.items():
        if active_fields.get(name) != value:
            raise AdaptiveError(
                f"image's active DTB has {name}={active_fields.get(name)}, "
                f"safe variant {safe_id} declares {value}; a flagged build "
                "must boot the safe variant by default"
            )

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "profiles").mkdir(exist_ok=True)
    profile_bytes = json.dumps(profile, indent=2, sort_keys=True).encode() + b"\n"
    (out_dir / "profiles" / "rg28xx.json").write_bytes(profile_bytes)

    manifest: dict[str, object] = {
        "profile": profile["id"],
        "profile_sha256": sha256_bytes(profile_bytes),
        "safe_variant": safe_id,
        "bootlimit": 3,
        "env_helper_present": True,
        "default_state": "locked",
        "default_locked_variant": safe_id,
        "variants": {},
    }
    for variant in profile["config_variants"]:
        fields = variant["fields"]
        illegal = set(fields) & never
        if illegal:
            raise AdaptiveError(
                f"variant {variant['id']} sets never-editable fields: "
                f"{sorted(illegal)}"
            )
        variant_dtb = patch_dtb_fields(base_dtb, fields)
        variant_package = package.replace_dtb(variant_dtb)
        vdir = out_dir / "variants" / variant["id"]
        vdir.mkdir(parents=True, exist_ok=True)
        (vdir / "boot-dtb.bin").write_bytes(variant_dtb)
        (vdir / "sunxi-package.bin").write_bytes(variant_package)
        manifest["variants"][variant["id"]] = {
            "fields": fields,
            "trial_eligible": bool(variant.get("trial_eligible")),
            "sunxi_package_sha256": sha256_bytes(variant_package),
            "boot_dtb_sha256": sha256_bytes(variant_dtb),
        }
    (out_dir / "bundle-manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def verify_bundle_tree(bundle_dir: Path, profile: dict) -> dict:
    """Host-side bundle verification (also used by the image verifier
    against files read out of the vendor partition)."""
    manifest = json.loads((bundle_dir / "bundle-manifest.json").read_text())
    safe_id, trial = profile_variants(profile)
    if manifest["profile"] != profile["id"] or manifest["safe_variant"] != safe_id:
        raise AdaptiveError("bundle manifest profile/safe variant mismatch")
    if manifest.get("default_state") != "locked" or (
        manifest.get("default_locked_variant") != safe_id
    ):
        raise AdaptiveError("bundle does not default to the locked safe variant")
    seen = set()
    for variant_id, entry in manifest["variants"].items():
        vdir = bundle_dir / "variants" / variant_id
        dtb = (vdir / "boot-dtb.bin").read_bytes()
        pkg = (vdir / "sunxi-package.bin").read_bytes()
        if sha256_bytes(dtb) != entry["boot_dtb_sha256"]:
            raise AdaptiveError(f"variant {variant_id}: boot-dtb hash mismatch")
        if sha256_bytes(pkg) != entry["sunxi_package_sha256"]:
            raise AdaptiveError(f"variant {variant_id}: sunxi-package hash mismatch")
        if SunxiPackage(pkg).rg28xx_dtb() != validate_rg28xx_dtb(dtb):
            raise AdaptiveError(
                f"variant {variant_id}: package DTB != boot DTB (two-DTB desync)"
            )
        if read_lcd_fields(dtb) != entry["fields"]:
            raise AdaptiveError(f"variant {variant_id}: DTB fields != manifest")
        seen.add(variant_id)
    for variant_id in [safe_id, *trial]:
        if variant_id not in seen:
            raise AdaptiveError(f"variant {variant_id} missing from bundle")
    return manifest


# =======================================================================
# (e) Mini-OS ramdisk installation
# =======================================================================

def patch_minios_boot(boot_data: bytes, minios_binary: bytes) -> tuple[bytes, dict]:
    """Install the Mini-OS as the ramdisk's first-stage /init.

    The stock ramdisk contains exactly one entry of interest: the
    native handoff ELF /init (there is no shell or toybox in this
    ramdisk, which is why the Mini-OS is a compiled static binary).
    It is renamed to /init.android; the Mini-OS binary becomes /init
    and execs it when its work is done. BootImage.build() re-lays the
    sections and regenerates the image ID.
    """
    if not minios_binary.startswith(b"\x7fELF"):
        raise AdaptiveError("Mini-OS binary is not an ELF executable")
    boot = BootImage(boot_data)
    decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
    cpio_data = decompressor.decompress(boot.ramdisk)
    if not decompressor.eof:
        raise PortError("ramdisk gzip member is truncated")
    entries = parse_newc(cpio_data)
    init_entries = [e for e in entries if e["name"] == "init"]
    if len(init_entries) != 1:
        raise PortError(
            f"ramdisk must contain exactly one /init entry, found {len(init_entries)}"
        )
    if any(e["name"] == "init.android" for e in entries):
        raise PortError("ramdisk already has /init.android (already patched?)")
    init_entry = init_entries[0]
    init_entry["name"] = "init.android"
    trailer_index = next(
        i for i, e in enumerate(entries) if e["name"] == "TRAILER!!!"
    )
    new_ino = max(int(e["ino"]) for e in entries) + 1
    minios_entry = {
        "name": "init",
        "ino": new_ino,
        "mode": 0o100755,
        "uid": 0,
        "gid": 0,
        "nlink": 1,
        "mtime": 0,
        "devmajor": 0,
        "devminor": 0,
        "rdevmajor": 0,
        "rdevminor": 0,
        "check": 0,
        "body": bytes(minios_binary),
    }
    entries.insert(trailer_index, minios_entry)
    new_cpio = build_newc(entries)
    reparsed = parse_newc(new_cpio)
    names = [e["name"] for e in reparsed]
    if names.count("init") != 1 or names.count("init.android") != 1:
        raise PortError("rebuilt ramdisk does not have the expected init pair")
    bodies = {e["name"]: bytes(e["body"]) for e in reparsed}
    if bodies["init"] != bytes(minios_binary):
        raise PortError("Mini-OS body did not survive the cpio rebuild")
    if bodies["init.android"] != bytes(
        [e for e in parse_newc(cpio_data) if e["name"] == "init"][0]["body"]
    ):
        raise PortError("native /init body changed during the rename")
    boot.ramdisk = gzip.compress(new_cpio, compresslevel=9, mtime=0)
    new_boot = boot.build()
    check = BootImage(new_boot)
    if check.kernel != boot.kernel or check.dtb != boot.dtb:
        raise PortError("Mini-OS patch changed the boot image kernel or DTB")
    return new_boot, {
        "ramdisk_bytes_before": len(boot_data),
        "minios_sha256": sha256_bytes(minios_binary),
        "minios_bytes": len(minios_binary),
        "boot_sha256_after": sha256_bytes(new_boot),
    }


# =======================================================================
# CLI
# =======================================================================

def _load_profile_arg(args) -> dict:
    return load_profile(args.profile)


def command_env_dump(args) -> dict:
    env = read_env_image(args.image)
    state = state_from_env(env)
    return {"keys": len(env), "env": env, "adaptive_state": state}


def command_seed_env(args) -> dict:
    state = seed_image(args.image, _load_profile_arg(args))
    return {"seeded_state": state_to_env(state)}


def command_arm(args) -> dict:
    state = arm_image(args.image, _load_profile_arg(args))
    return {"armed_state": state_to_env(state)}


def command_disarm(args) -> dict:
    state = disarm_image(args.image, _load_profile_arg(args))
    return {"disarmed_state": state_to_env(state)}


def command_build_bundle(args) -> dict:
    return build_bundle(args.image, _load_profile_arg(args), args.out_dir)


def command_verify_bundle(args) -> dict:
    manifest = verify_bundle_tree(args.bundle_dir, _load_profile_arg(args))
    return {"bundle_ok": True, "safe_variant": manifest["safe_variant"],
            "variants": sorted(manifest["variants"])}


def command_patch_minios(args) -> dict:
    boot_data = args.boot.read_bytes() if hasattr(args.boot, "read_bytes") else Path(args.boot).read_bytes()
    new_boot, report = patch_minios_boot(boot_data, Path(args.minios).read_bytes())
    Path(args.output).write_bytes(new_boot)
    return report


def command_safe_dtb(args) -> dict:
    """Write a copy of the build DTB normalised to the safe variant.

    A flagged build boots the safe (true-stock timing) variant by
    default whatever A/B experiment the source DTB currently carries;
    the trial system explores the other variants from there. The
    kernel binary and Mali module are unaffected (the DTB is a
    separate boot-image section)."""
    profile = _load_profile_arg(args)
    safe_id, _ = profile_variants(profile)
    safe = next(v for v in profile["config_variants"] if v["id"] == safe_id)
    blob = Path(args.dtb).read_bytes()
    result = patch_dtb_fields(blob, safe["fields"])
    Path(args.output).write_bytes(result)
    return {
        "safe_variant": safe_id,
        "fields": read_lcd_fields(result),
        "sha256": sha256_bytes(result),
    }


def command_patch_dtb(args) -> dict:
    blob = Path(args.dtb).read_bytes()
    fields = {}
    for pair in args.set:
        name, _, value = pair.partition("=")
        fields[name] = int(value, 0)
    result = patch_dtb_fields(blob, fields)
    Path(args.output).write_bytes(result)
    return {"fields": read_lcd_fields(result), "sha256": sha256_bytes(result)}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("env-dump", help="dump an image's env + adaptive state")
    p.add_argument("image", type=Path)
    p.set_defaults(func=command_env_dump)

    for name, func, helptext in (
        ("seed-env", command_seed_env, "seed the disarmed locked default state"),
        ("arm", command_arm, "deliberately arm the trial on an image"),
        ("disarm", command_disarm, "return an image to the locked default state"),
    ):
        p = sub.add_parser(name, help=helptext)
        p.add_argument("image", type=Path)
        p.add_argument("--profile", type=Path, required=True)
        p.set_defaults(func=func)

    p = sub.add_parser("build-bundle", help="emit the profile bundle from an image")
    p.add_argument("image", type=Path)
    p.add_argument("--profile", type=Path, required=True)
    p.add_argument("--out-dir", type=Path, required=True)
    p.set_defaults(func=command_build_bundle)

    p = sub.add_parser("verify-bundle", help="verify an emitted bundle tree")
    p.add_argument("bundle_dir", type=Path)
    p.add_argument("--profile", type=Path, required=True)
    p.set_defaults(func=command_verify_bundle)

    p = sub.add_parser("patch-minios", help="install the Mini-OS into a boot image")
    p.add_argument("boot", type=Path)
    p.add_argument("--minios", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.set_defaults(func=command_patch_minios)

    p = sub.add_parser("safe-dtb", help="normalise a DTB to the safe variant")
    p.add_argument("dtb", type=Path)
    p.add_argument("--profile", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.set_defaults(func=command_safe_dtb)

    p = sub.add_parser("patch-dtb", help="set LCD fields in a DTB")
    p.add_argument("dtb", type=Path)
    p.add_argument("--set", action="append", default=[], metavar="NAME=VALUE")
    p.add_argument("--output", type=Path, required=True)
    p.set_defaults(func=command_patch_dtb)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = args.func(args)
    except (AdaptiveError, PortError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
