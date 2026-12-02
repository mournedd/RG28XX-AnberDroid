# RG28XX Andr36oid Android 11 Port v2

> [!WARNING]
> This is a hardware-test prerelease. Alpha.1 failed its first physical-device
> test and must not be treated as usable firmware. Use a spare microSD card and
> keep a known-good stock card ready.

## Why alpha.2 exists

The first alpha.1 test flashed successfully but exposed three boot blockers:

- the low-battery artwork was wrongly rotated;
- the panel was initially dark and the later Android image was also rotated;
- the device froze before setup could continue.

Alpha.1 paired the RG34XX Android kernel with a KNULLI RG28XX DTB. Although
host checks passed, that was not a validated kernel/DTB pair. It also set
`ro.sf.hwrotation=270`, which the device result disproved.

Alpha.2 therefore:

- installs the matched RG28XX BaseOS 1.5.4 Linux 4.9.170 kernel and boot DTB;
- installs the matching RG28XX boot0 and U-Boot package;
- preserves Andr36oid's Android ramdisk and U-Boot environment;
- verifies Binder, ashmem, the RG28XX panel driver, and Android load addresses;
- changes Android hardware rotation from 270° to 90°; and
- rotates the 250×120 battery bitmap 180° before installation.

These changes directly address the observed failure, but they still need a
second physical-device test.

## Downloads

- `RG28XX-Andr36oid-Android11-port-v2.img.gz` — compressed flashable image
- `RG28XX-Andr36oid-Android11-port-v2.img.gz.sha256` — SHA-256 checksum
- `RG28XX-Andr36oid-Android11-port-v2.manifest.json` — build provenance
- `RG28XX-Andr36oid-Android11-port-v2.stock-boot.img` — validated boot image
- `RG28XX-Andr36oid-Android11-port-v2.stock-boot.img.sha256` — boot checksum

Verify the checksum before flashing. Flash the compressed image to a spare
16 GB or larger microSD card with a raw-image writer. Do not copy the archive
onto a formatted filesystem.

## Retest priorities

1. Confirm the low-battery artwork is upright.
2. Confirm the panel lights immediately after the early boot handoff.
3. Confirm the Android UI is upright 640×480 landscape.
4. Record whether startup advances past the point where alpha.1 froze.
5. Only after a stable boot, continue with buttons, audio, charging, TF2, USB,
   thermals, suspend/wake, HDMI, and long-run testing.

The image also contains RG28XX Home, controller-first recovery tools, the
stickless RetroArch profile, USB ADB controls, and guarded 1 GiB performance
tuning. None of those features supersedes the boot and charging safety gates.

See [PORTING_NOTES.md](PORTING_NOTES.md) for the full hardware record and
[CREDITS.md](CREDITS.md) for project lineage and attribution.
