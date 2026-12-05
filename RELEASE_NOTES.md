# RG28XX Andr36oid Android 11 Port v3

> [!WARNING]
> Alpha.3 is a hardware-test prerelease. Alpha.1 froze after reaching a rotated
> display, and alpha.3 has not yet completed a physical-device boot. Use a spare
> microSD card and keep a known-good stock card ready.

## Source-built board stack

Alpha.3 no longer installs a donor kernel or donor DTB. The workflow:

- builds Linux 4.9.170 from Orange Pi's public H700 Android BSP at pinned commit
  `0cd0547ea405b84b5b60fbc92978ac1bc2b68055`;
- applies this repository's RG28XX `fog_fj035fhd05_v1` panel driver;
- compiles the pinned RG28XX DTS and installs it into both Android boot and the
  Allwinner U-Boot package;
- builds and installs `mali_kbase.ko` from the same source/configuration; and
- publishes the exact kernel config and source-build provenance.

The RG28XX BaseOS image is still used for boot0, U-Boot firmware and validated
battery artwork. Those are firmware boundaries, not the Android kernel/DTB.

## Root, performance, and image size

- Pre-rooted with official, checksum-pinned Magisk v31.1; both stock and patched
  boot images are included for recovery.
- Adds controller-accessible Game Boost using only advertised CPU/GPU governors.
  It preserves kernel thermal controls and refuses activation at 75°C or above.
- Compacts the raw flash layout to exactly 4,047,520,256 bytes (about 3.77 GiB).
  The 512 MiB userdata seed expands to fill the microSD on first boot.
- Keeps the alpha.2 rotation corrections: Android `ro.sf.hwrotation=90` and a
  180°-corrected low-battery bitmap.

## Downloads

- `RG28XX-Andr36oid-Android11-port-v3.img.gz` and checksum
- `RG28XX-Andr36oid-Android11-port-v3.manifest.json`
- stock and Magisk-patched boot images with checksums
- source-build manifest and exact kernel configuration

Verify the checksum before flashing. A 16 GB or larger spare card is recommended
even though the compact image itself fits in roughly 4.05 GB.

## First retest priorities

1. Confirm low-battery artwork and Android are upright.
2. Confirm the panel lights immediately and setup advances past the alpha.1
   freeze point.
3. Confirm the source-built Mali module loads and the UI remains stable.
4. Only then test controls, audio, charging, TF2, USB, thermals, suspend/wake,
   HDMI, Magisk, Game Boost, and first-boot storage expansion.

See [PORTING_NOTES.md](PORTING_NOTES.md) for the full hardware record and
[CREDITS.md](CREDITS.md) for provenance and attribution.
