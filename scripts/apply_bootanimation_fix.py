#!/usr/bin/env python3
"""Install the RG28XX-geometry boot animation over the donor's.

The donor's /system/media/bootanimation.zip is authored for the
donor panel: desc.txt reads "720 480 24" and every frame is a
720x480 PNG. The RG28XX display surface in landscape is 640x480
(480x640 portrait panel, ORIENTATION_270), so the animation renders
oversized and is cropped at the right edge -- exactly what the
run #34 hardware video shows (the ANDR36OID arc running off the
panel). DisplayDeviceInfo in the same logcat is a correct
640x480 @ density 280, so this is an asset-geometry fault, not a
SurfaceFlinger/display configuration fault.

The replacement asset (assets/boot/rg28xx-bootanimation.zip) is
the donor animation re-authored at the panel's real geometry:
desc.txt "640 480 24" and each frame center-cropped 720x480 ->
640x480. A center crop was chosen over a rescale because the
animation's content bounding box (measured across all 24 frames:
x 209..511, y 163..375) sits well inside the crop window
(x 40..679), so no content is lost and the aspect ratio is
preserved exactly -- a 720->640 squeeze would have distorted the
arc by 12.5%.

Applied at system staging time like apply_bootlog_fix.py. The
donor's user-selectable alternate themes (bootanimation-*.zip,
chosen via persist.andr36oid.bootanimation) are still 720x480
donor assets; only the default animation is replaced.
"""

import shutil
import sys
import zipfile
from pathlib import Path

ZIP_REL = Path("media/bootanimation.zip")
DONOR_GEOMETRY = "720 480"
TARGET_GEOMETRY = "640 480"


def _desc_first_line(zip_path: Path) -> str:
    with zipfile.ZipFile(zip_path) as archive:
        desc = archive.read("desc.txt").decode("utf-8", "replace")
    lines = desc.strip().splitlines()
    return lines[0].strip() if lines else ""


def install_bootanimation(system_root: Path, asset_path: Path) -> int:
    staged = system_root / ZIP_REL
    if not staged.is_file():
        print(f"ERROR: Not found: {staged}", file=sys.stderr)
        return 1
    if not asset_path.is_file():
        print(f"ERROR: Not found: {asset_path}", file=sys.stderr)
        return 1

    asset_desc = _desc_first_line(asset_path)
    if not asset_desc.startswith(TARGET_GEOMETRY):
        print(
            f"ERROR: replacement asset {asset_path} is not {TARGET_GEOMETRY} "
            f"(desc.txt: {asset_desc!r}); refusing to install",
            file=sys.stderr,
        )
        return 1

    staged_desc = _desc_first_line(staged)
    backup = staged.with_suffix(".zip.orig")
    if staged_desc.startswith(TARGET_GEOMETRY):
        if staged.read_bytes() == asset_path.read_bytes():
            print(f"OK: Already installed: {staged}")
            return 0
        print(
            f"ERROR: {staged} already claims {TARGET_GEOMETRY} geometry "
            "but differs from the repository asset; refusing to overwrite",
            file=sys.stderr,
        )
        return 1
    if not staged_desc.startswith(DONOR_GEOMETRY):
        print(
            f"ERROR: staged bootanimation.zip has unexpected geometry "
            f"(desc.txt: {staged_desc!r}); expected the donor's "
            f"{DONOR_GEOMETRY} build, refusing to replace",
            file=sys.stderr,
        )
        return 1

    if not backup.exists():
        shutil.copy2(staged, backup)
        print(f"Backed up original to: {backup}")
    st = staged.stat()
    staged.write_bytes(asset_path.read_bytes())
    staged.chmod(st.st_mode & 0o7777)
    print(f"Installed: {asset_path} -> {staged} (desc.txt: {asset_desc})")
    return 0


def main() -> int:
    if len(sys.argv) != 3:
        print(
            "Usage: apply_bootanimation_fix.py <system_root_dir> <asset_zip>",
            file=sys.stderr,
        )
        return 2
    return install_bootanimation(Path(sys.argv[1]), Path(sys.argv[2]))


if __name__ == "__main__":
    raise SystemExit(main())
