# RG28XX Andr36oid Android 11 Port v4

> [!WARNING]
> Alpha.4 is a hardware-test prerelease. Alpha.3 reached the source-built
> kernel's PID 1 but stopped at native layout validation before Android. Use a
> spare microSD card and keep a known-good stock card ready.

## Native handoff fix

The alpha.3 boot report showed all eight partitions and a 480×640 framebuffer,
then `NATIVE_HANDOFF_STOP=boot-layout-validation`. Alpha.4 therefore restores
the exact V43 raw layout: 12,101,615,616 bytes, the original 8 GiB userdata
partition, and backup GPT at LBA 23,635,967. The rejected compact layout is no
longer used for release images.

## Source-built board stack

Alpha.4 does not install a donor kernel or donor DTB. The workflow:

- builds Linux 4.9.170 from Orange Pi's public H700 Android BSP at pinned commit
  `0cd0547ea405b84b5b60fbc92978ac1bc2b68055`;
- applies this repository's RG28XX `fog_fj035fhd05_v1` panel driver;
- compiles the pinned RG28XX DTS and installs it into both Android boot and the
  Allwinner U-Boot package;
- builds and installs `mali_kbase.ko` from the same source/configuration; and
- publishes the exact kernel config and source-build provenance.

It also aligns available source options with the known Android kernel: 100 Hz,
Android cgroups/file handles, input polling, framebuffer helpers, and disabled
initcall debugging. The missing AXP2202 power and newer sunxi-v2 audio drivers
remain declared test gaps in `PORTING_NOTES.md`.

The RG28XX BaseOS image is still used for boot0, U-Boot firmware and validated
battery artwork. Those are firmware boundaries, not the Android kernel/DTB.

## Root, performance, and image size

- Pre-rooted with official, checksum-pinned Magisk v31.1; both stock and patched
  boot images are included for recovery.
- Adds controller-accessible Game Boost using only advertised CPU/GPU governors.
  It preserves kernel thermal controls and refuses activation at 75°C or above.
- Preserves the full 12,101,615,616-byte raw layout required by native startup.
- Keeps Android `ro.sf.hwrotation=90` and applies 180° corrections to both the
  early boot logo and low-battery bitmap.

## Downloads

- `RG28XX-Andr36oid-Android11-port-v4.img.gz` and checksum
- `RG28XX-Andr36oid-Android11-port-v4.manifest.json`
- stock and Magisk-patched boot images with checksums
- source-build manifest and exact kernel configuration

Verify the checksum before flashing. A 16 GB or larger spare card is required;
the compressed download is smaller, but flashing writes about 12.1 GB.

## First retest priorities

1. Confirm startup advances past `boot-layout-validation` into Android init.
2. Confirm the early boot artwork and Android UI are upright.
3. Confirm the source-built Mali module loads and the UI remains stable.
4. Only then test controls, audio, charging, TF2, USB, thermals, suspend/wake,
   HDMI, Magisk, Game Boost, and first-boot storage expansion.

See [PORTING_NOTES.md](PORTING_NOTES.md) for the full hardware record and
[CREDITS.md](CREDITS.md) for provenance and attribution.
