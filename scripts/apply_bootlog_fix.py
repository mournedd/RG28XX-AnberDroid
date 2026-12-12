#!/usr/bin/env python3
"""Disable the donor boot animation's on-screen boot-log overlay.

The donor's libbootanimation.so carries a LiveBoot-style feature
(BootLogScreen.cpp, documented by the donor's own
/system/etc/init/andr36oid-bootanim.rc): if a marker file exists on
/cache (persist.andr36oid.bootdetails=1) OR an input device with a
Select key reports Select held at boot, it replays the whole boot
log as text over the animation ("BootAnimation: boot log: on
(Select held)" / "boot log: 67 x 41 characters" in every RG28XX
logcat so far). On the RG28XX the overlay renders through the
portrait panel path and is the "jumbled errors on screen" seen in
every hardware test; it must not be able to appear in a shipping
build regardless of key state.

The Select trigger works by scanning /dev/input for a device with a
Select key. This script performs a same-length string patch on the
staged library: the scan directory "/dev/input" (and its
"/dev/input/" prefix form) becomes "/dev/inpux", a path that does
not exist, so the scan always finds no device ("boot log: no input
device with a Select key") and the overlay can never engage. The
marker-file trigger is pinned off separately via
persist.andr36oid.bootdetails=0 in the port's property sets. The
animation itself, and the independent file-based boot report /
logcat logging, are untouched.

Applied at system staging time (like apply_keymint_fix.py is for
vendor) because the library is a donor binary we do not rebuild.
"""

import shutil
import sys
from pathlib import Path

LIB_REL = Path("lib64/libbootanimation.so")
SANITY_MARKER = b"boot log: on (Select held)"
PATCHES = (
    (b"/dev/input\x00", b"/dev/inpux\x00"),
    (b"/dev/input/", b"/dev/inpux/"),
)


def patch_library(system_root: Path) -> int:
    lib_path = system_root / LIB_REL
    if not lib_path.is_file():
        print(f"ERROR: Not found: {lib_path}", file=sys.stderr)
        return 1

    data = lib_path.read_bytes()

    if all(new in data for _, new in PATCHES) and not any(
        old in data for old, _ in PATCHES
    ):
        print(f"OK: Already patched: {lib_path}")
        return 0

    if SANITY_MARKER not in data:
        print(
            f"ERROR: {lib_path} does not look like the donor "
            "BootLogScreen build (sanity marker missing); refusing to patch",
            file=sys.stderr,
        )
        return 1

    patched = data
    total = 0
    for old, new in PATCHES:
        count = patched.count(old)
        if count:
            patched = patched.replace(old, new)
            total += count
    if total == 0:
        print(f"ERROR: No /dev/input strings found in {lib_path}", file=sys.stderr)
        return 1
    if len(patched) != len(data):
        print(f"ERROR: Patch changed the size of {lib_path}", file=sys.stderr)
        return 1

    backup = lib_path.with_suffix(".so.orig")
    if not backup.exists():
        shutil.copy2(lib_path, backup)
        print(f"Backed up original to: {backup}")

    st = lib_path.stat()
    lib_path.write_bytes(patched)
    lib_path.chmod(st.st_mode & 0o7777)
    print(f"Patched: {lib_path} ({total} input-path string(s) redirected)")
    return 0


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: apply_bootlog_fix.py <system_root_dir>", file=sys.stderr)
        return 2
    return patch_library(Path(sys.argv[1]))


if __name__ == "__main__":
    raise SystemExit(main())
