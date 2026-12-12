#!/usr/bin/env python3
"""Stop LineageOS ProfileManagerService from starting on the RG28XX.

The donor userspace is LineageOS-based. Its LineageSystemServer
(org.lineageos.platform.jar) starts every service named in the
string-array resource `config_externalLineageServices`
(org.lineageos.platform-res.apk), but only after a feature gate,
traced in the donor dex:

    LineageSystemService svc = helper.getServiceFor(name);
    if (pm.hasSystemFeature(svc.getFeatureDeclaration()))
        ssm.startService(svc.getClass());
    else
        Slog.i(TAG, "Not starting service " + name
               + " due to feature not declared on device");

ProfileManagerService.getFeatureDeclaration() returns
"org.lineageos.profiles", and that feature is declared by exactly
one file: /system/etc/permissions/org.lineageos.profiles.xml --
whose own comment documents this switch ("If this xml isn't present
on the device, the service will not be published as a binder
service!").

The service must not start on the RG28XX: the device has no Wi-Fi
hardware or HAL, so the com.android.wifi APEX never publishes a
"wifi" binder service, and at boot phase 550
ProfileManagerService.initialize() constructs ProfileTriggerHelper,
whose getActiveSSID() dereferences the null WifiManager
(NullPointerException). SystemServiceManager treats an onBootPhase
exception as fatal, so system_server dies and restarts -- forever.
Run #34's logcat shows three identical deaths (PIDs 3617, 5204,
2158); the device sat at the boot animation and never reached the
launcher. The same loop is run #32's "unexplained system_server
restart". System Profiles are a cosmetic feature (trigger-based
setting bundles); the RG28XX has no Wi-Fi by design, so the
feature-gated off switch is the correct, donor-designed fix.

This script removes the feature declaration from the staged
system (keeping a .orig backup beside it, outside the scanned
filename pattern), so LineageSystemServer skips the service via
its own designed path. Applied at system staging time like
apply_bootlog_fix.py, because the donor files are not rebuilt.
"""

import shutil
import sys
from pathlib import Path

XML_REL = Path("etc/permissions/org.lineageos.profiles.xml")
FEATURE_MARKER = '<feature name="org.lineageos.profiles"'


def disable_profiles(system_root: Path) -> int:
    xml_path = system_root / XML_REL
    backup = xml_path.with_suffix(".xml.orig")

    if not xml_path.is_file():
        if backup.is_file():
            print(f"OK: Already disabled: {xml_path} (backup at {backup})")
            return 0
        print(
            f"ERROR: Not found: {xml_path} (and no backup); "
            "the donor system layout is unexpected",
            file=sys.stderr,
        )
        return 1

    text = xml_path.read_text(encoding="utf-8")
    if FEATURE_MARKER not in text:
        print(
            f"ERROR: {xml_path} does not declare the org.lineageos.profiles "
            "feature; refusing to remove an unrecognised file",
            file=sys.stderr,
        )
        return 1

    if not backup.exists():
        shutil.copy2(xml_path, backup)
        print(f"Backed up original to: {backup}")
    xml_path.unlink()
    print(
        f"Removed: {xml_path} (org.lineageos.profiles feature undeclared; "
        "ProfileManagerService will not start)"
    )
    return 0


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: apply_profiles_fix.py <system_root_dir>", file=sys.stderr)
        return 2
    return disable_profiles(Path(sys.argv[1]))


if __name__ == "__main__":
    raise SystemExit(main())
