# RG28XX Porting Notes

For complete project lineage and contributor acknowledgements, see
`CREDITS.md`. The technical provenance below supplements rather than replaces
those credits.

## Status

Alpha.1 failed its first physical RG28XX test on 2 December 2026. Alpha.3 was
tested on 6 December 2026. Its source-built kernel reached PID 1, exposed
`mmcblk0p1` through `mmcblk0p8`, and initialized a 480×640 framebuffer, but its
compact GPT failed the inherited native validator. Alpha.4 restored the full
layout and the new physical report records:

```
STARTUP_LAYOUT_VALID=1 FAT_SECTORS=262144 GPT_ENTRIES=8
DATA_FIRST=6856704 DATA_LAST=23633919
```

Alpha.4 mounts and expands userdata, loads the source-built Mali module, and
reaches SystemServer. Its display is severely line-corrupted and remains
rotated. Logs isolate an inherited 720×480 HWC override on the 480×640 panel,
non-stock source-DTS timing, and a missing Allwinner vsync-timestamp ioctl.
Alpha.6 additionally replaces the request-time vsync timestamp with an actual
IRQ-derived timestamp, adds legacy audio bindings, repairs CMA allocation failure
handling, and corrects Magisk preinit block discovery. This is testable, not a
usable-display or working-root claim.

## Hardware delta

| Area | RG28XX target | Port behavior |
|---|---|---|
| SoC | Allwinner H700 | Builds the Android H700 4.9 kernel from pinned source |
| RAM | 1 GiB | Installs the bounded `1gb-rg28xx` ART heap profile |
| Panel | 480×640 framebuffer, landscape 640×480 UI; `fog_fj035fhd05_v1` | Adds the BSP panel driver, compiles both DTB copies with stock timing, disables the 720×480 HWC override, sets `ro.sf.hwrotation=270`, and flips early artwork 180° |
| Controller | Digital D-pad, A/B/X/Y, L1/R1/L2/R2, Start/Select/Menu | Installs GPIO key layouts; removes stick/L3/R3 mappings |
| Wireless | No built-in Wi-Fi or Bluetooth | Removes startup, VINTF, and advertised features |
| Lid sensor | None | Removes the RG34XX SP Hall/lid service |
| Touch/camera | None | Advertises both as unavailable; removes camera VINTF |
| Battery | 3000 mAh, AXP2202-family PMIC | Retains the Android PMIC path; needs physical safety tests |

## Image boundaries

The builder accepts only this GPT geometry:

| Partition | Offset | Size | Android role |
|---|---:|---:|---|
| Roms | 37,748,736 | 134,217,728 | Boot log/backup FAT partition |
| boot-resource | 171,966,464 | 33,554,432 | FAT16 logo and battery assets |
| env | 205,520,896 | 16,777,216 | Android U-Boot environment |
| boot | 222,298,112 | 67,108,864 | Android boot v2 image |
| rootfs | 289,406,976 | 2,147,483,648 | `/system` |
| appfs | 2,436,890,624 | 536,870,912 | `/vendor` |
| UDISK | 2,973,761,536 | 536,870,912 | `/product` |
| userdata | 3,510,632,448 | 8,589,934,592 | `/data`; original native-startup geometry |

The board firmware lives outside those partitions:

- boot0: offset `262,144`, length `65,536`
- Allwinner sunxi-package: offset `16,793,600`, length `1,310,720`

The RG28XX DTB exists inside the U-Boot package and separately in the Android
boot v2 image. Both locations matter: changing only the Android DTB can leave
the display unavailable during the early boot stages.

The raw image is exactly `12,101,615,616` bytes and retains the original backup
GPT at LBA `23,635,967`. Alpha.3's compact `4,047,504,896`-byte experiment is
retired because the native handoff rejects it before starting Android.

## Source and firmware provenance

Source-built kernel inputs:

- Kernel: `orangepi-xunlong/linux-orangepi`, commit
  `0cd0547ea405b84b5b60fbc92978ac1bc2b68055`
- Defconfig: `sun50iw9p1smp_h700_android_defconfig`
- Toolchain: Linaro GCC 5.3.1-2016.05, archive SHA-256
  `1941dcf6229d6706bcb89b7976d5d43d170efdd17c27d5fe1738e7ecf22adc37`
- RG28XX DTS source: `knulli-cfw/knulli-linux`, commit
  `57afa662009641d181f57241bcc480119b131530`, source SHA-256
  `0f40677ff8a4440af8e105b2be433b1aec0e04258cbc0c53c4f05f7c458698dd`;
  alpha.5 applies the known-stock RG28XX LCD timing patch and verifies patched
  source SHA-256
  `1747df3b731769423169f2eadb11ede7c9d2882386a7fd5639e55bf25f13a122`.
The source-built DTB is also checked for the legacy audio bindings.

Boot0, U-Boot and battery-artwork firmware source:

Matched stock source:

- Release: `https://github.com/pvaibhav/BaseOS/releases/tag/v1.5.4`
- Asset: `baseos-rg28xx-1.5.4.img.zip`
- Archive SHA-256: `da3cb4309ac77278dcda9978d713c9d239c0bb94b13cb2b4d4c325861a7a4aea`

Validated SHA-256 values:

| Item | SHA-256 |
|---|---|
| RG28XX boot0 | `8d66e173337cb56efee600c0f840fd59832f2a359c287c7f12b4743d8035888b` |
| RG28XX sunxi-package | `5e786f05147e1550927a4ba87cd3add5a88eba71ee07ac60256a50ad4cf5ecf3` |
| RG28XX stock DTB | `6660f087c3989d24a9df1a6cf5674f88d9855c573f7eea6c3812fde33c83717b` |
| RG28XX stock kernel | `6443a34f0ab563b0d91b3bf1e4865b1852ae139916294404c2aa50489a3eb958` |
| Source 640×480 boot logo | `21258bd8e65e9086f4ebdea43e2170f80e6ad65fce8d1f0b2de5d458f4d7d11f` |
| Installed 180°-rotated boot logo | `a0c0b68ce1e98c7ac3f2f7d48316e8fa6b4a52269ba28e5c54b9bd1d4cac1256` |
| Stock 250×120 battery bitmap | `ad6cf8475773544e1c17607bc112d8e4792fff0e8287d9cbd71b05d6403882aa` |
| Installed 180°-rotated battery bitmap | `d8e015016621d75aa457467dca42f5d02b52a6983c69f11fb67cd0b1a45d8aea` |

The tool accepts structurally valid RG28XX donors from later commits but marks
whether the known reference hashes matched in the generated manifest.

## Kernel and environment decisions

The alpha.1 assumption that the RG34XX kernel could safely consume an RG28XX
DTB is retired. Alpha.5 builds Linux 4.9.170 from the public H700 Android BSP
and applies the repository panel and display-ABI patches. The gzip-wrapped kernel is validated
for Android Binder, ashmem and the `fog_fj035fhd05_v1` driver name. The RG28XX
DTB is compiled from source and installed into both boot consumers. The
Mali-G31 module is built in the same tree so MODVERSIONS CRCs match.

Alpha.5 also aligns the public defconfig with Android-compatible settings found
in the known kernel: 100 Hz timing, Android cgroups/file handles, input polling,
forced module loading, and disabled initcall debug. The
public tree still lacks the stock config's `AXP2202_POWER` implementation. The
legacy audio driver is bound to the board's newer node names; audio output and
charging status therefore remain explicit hardware-test gaps rather than
claimed-working features.

The `fog_fj035fhd05_v1` text is not a commercial panel-part identification. It
is the driver string present in the known-working RG28XX stock DTB, while the
RG28XX timing and initialization sequence are 480×640. Replacing it solely
because the same label appears in unrelated products would discard the direct
board evidence.

The Android U-Boot environment and Andr36oid ramdisk remain unchanged, so the
Android partition/root and `/init` contracts are preserved.

## Android userspace decisions

- `init.sun50iw9p1.rc` contains no RTL8821CS, Bluetooth UART, lid, or JoyMouse
  service. It retains the Allwinner video allocator and H700 storage/VM tuning.
- The old compiled storage grower is retained as a board-neutral backend; an
  RG28XX wrapper supplies RG28XX report names and refuses unexpected layouts.
- Old RG34XX-specific init and helper scripts are removed from the generated
  vendor partition. The inherited USB helper keeps its legacy filename because
  that is an on-image interface, not a claim about hardware identity.
- Bluetooth and camera HAL declarations are removed from the VINTF manifest.
- Wi-Fi, Bluetooth, camera, touchscreen, and multitouch permission features
  are removed and explicitly marked unavailable.
- The inherited `/vendor/etc/dispconfigs/homlet-default.json` forced 720×480
  scanout. Alpha.5 replaces it with native 480×640 and disables the override.
- `ro.sf.hwrotation=270` is the inverse of alpha.4's physically wrong 90°
  setting. Boot-logo and battery-artwork corrections remain separate at 180°.
- The alpha.4 normal boot reaches SystemServer, but Magisk aborts on missing
  preinit userdata and unknown sepolicy; root is not yet claimed working.

## Automated validation completed

- Android boot header v2 parsing, section preservation, DTB replacement, page
  alignment, partition bounds, and SHA-1 boot ID regeneration.
- Allwinner package parsing plus RG28XX model and panel-string validation.
- Primary GPT header/table CRCs and exact eight-partition geometry.
- FAT16 directory traversal, multi-FAT updates, free-cluster allocation, and
  RG28XX bitmap growth.
- Android property patch idempotence and VINTF removal idempotence.
- Sparse gzip input handling.
- Shell syntax, Python compilation, XML parsing, and RG28XX repository
  invariants in CI.
- Kernel patch applicability, pinned source/toolchain/DTS checks, source artifact
  marker validation, Mali architecture validation and source-build provenance.
- Full native-layout validation plus compact GPT regression coverage. Compact
  images remain a tooling experiment and are no longer published.

## Physical-device acceptance checklist

Use a spare card and record cold-boot and warm-reboot results.

1. Early boot logo is visible, correctly oriented, and not color-swapped.
2. Android UI is landscape, fills 640×480, and touch overlays remain absent.
3. A/B/X/Y, D-pad, all four shoulders, Start, Select, Menu, volume, and power
   each emit the intended Android code with no duplicates.
4. RetroArch detects `soc@03000000:gpio_keys` (the real evdev name;
   alpha.15) or `ANBERNIC-keys`, has no analog axes, and R2
   fast-forward works.
5. Speaker and headphone output work across cold boot and resume.
6. TF1 boots reliably; TF2 mounts and survives repeated read/write cycles.
7. If `/data` expands beyond its original 8 GiB, it finishes once and later
   boots do not repeat it.
8. USB charging, ADB, and MTP behave across disconnect/reconnect and reboot.
9. Charge from low state while monitoring case temperature; verify charge
   indication and cutoff before any unattended charging.
10. Run a sustained emulator load while monitoring throttling and thermal
    behavior.
11. Screen-off and power-button wake work. The port intentionally holds a
    wake lock instead of entering the H700's unreliable deep `mem` suspend.
12. HDMI, if required, must be tested explicitly; it is not validated by the
    host-side work.

## Known gaps before release

- Alpha.1 froze after reaching a rotated display; do not treat it as usable.
- Alpha.4 reaches Android but has severe display corruption and wrong rotation;
  alpha.6's native geometry, panel timing, genuine vsync ABI, CMA allocation,
  legacy audio bindings and 270° rotation need physical confirmation.
- Alpha.4 repeatedly crashes the KeyMint service on missing
  `AParcel_markSensitive`, and its primary audio HAL returns `EINVAL`.
- Audio, charging/cutoff, thermal policy, USB resume, TF2, HDMI, and long-run
  stability need hardware validation.
- Built-in networking is unavailable by hardware design. USB networking is
  outside the current support claim.

Do not publish a “stable” image until the checklist is completed. A failed
experimental image should be recoverable by powering off and reinserting an
untouched stock microSD card.
