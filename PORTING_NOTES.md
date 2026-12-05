# RG28XX Porting Notes

For complete project lineage and contributor acknowledgements, see
`CREDITS.md`. The technical provenance below supplements rather than replaces
those credits.

## Status

Alpha.1 failed its first physical RG28XX test on 2 December 2026. The complete
13+ GB image flashed successfully, the low-battery screen appeared with the
wrong rotation, the panel was initially dark, and the later Android image was
also rotated incorrectly before freezing. The tester could not progress.

That build combined the RG34XX Android kernel with a KNULLI RG28XX DTB and used
`ro.sf.hwrotation=270`. Alpha.3 removes donor kernel/DTB use: it builds the H700
Android kernel from pinned public source, adds the missing RG28XX panel driver,
compiles the RG28XX DTS, and builds the matching Mali module. It preserves the
alpha.2 rotation corrections. This is testable, not a successful-boot claim.

## Hardware delta

| Area | RG28XX target | Port behavior |
|---|---|---|
| SoC | Allwinner H700 | Builds the Android H700 4.9 kernel from pinned source |
| RAM | 1 GiB | Installs the bounded `1gb-rg28xx` ART heap profile |
| Panel | 480×640 framebuffer, landscape 640×480 UI; `fog_fj035fhd05_v1` | Adds the BSP panel driver, compiles both DTB copies, sets `ro.sf.hwrotation=90`, and flips battery artwork 180° |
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
| userdata | 3,510,632,448 | 536,870,912 in release seed | `/data`, expanded to the card on first boot |

The board firmware lives outside those partitions:

- boot0: offset `262,144`, length `65,536`
- Allwinner sunxi-package: offset `16,793,600`, length `1,310,720`

The RG28XX DTB exists inside the U-Boot package and separately in the Android
boot v2 image. Both locations matter: changing only the Android DTB can leave
the display unavailable during the early boot stages.

The compact image ends after its relocated backup GPT at byte `4,047,520,256`.

## Source and firmware provenance

Source-built kernel inputs:

- Kernel: `orangepi-xunlong/linux-orangepi`, commit
  `0cd0547ea405b84b5b60fbc92978ac1bc2b68055`
- Defconfig: `sun50iw9p1smp_h700_android_defconfig`
- Toolchain: Linaro GCC 5.3.1-2016.05, archive SHA-256
  `1941dcf6229d6706bcb89b7976d5d43d170efdd17c27d5fe1738e7ecf22adc37`
- RG28XX DTS source: `knulli-cfw/knulli-linux`, commit
  `57afa662009641d181f57241bcc480119b131530`, source SHA-256
  `0f40677ff8a4440af8e105b2be433b1aec0e04258cbc0c53c4f05f7c458698dd`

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
| Installed 640×480 boot logo | `21258bd8e65e9086f4ebdea43e2170f80e6ad65fce8d1f0b2de5d458f4d7d11f` |
| Stock 250×120 battery bitmap | `ad6cf8475773544e1c17607bc112d8e4792fff0e8287d9cbd71b05d6403882aa` |
| Installed 180°-rotated battery bitmap | `d8e015016621d75aa457467dca42f5d02b52a6983c69f11fb67cd0b1a45d8aea` |

The tool accepts structurally valid RG28XX donors from later commits but marks
whether the known reference hashes matched in the generated manifest.

## Kernel and environment decisions

The alpha.1 assumption that the RG34XX kernel could safely consume an RG28XX
DTB is retired. Alpha.3 builds Linux 4.9.170 from the public H700 Android BSP
and applies the repository panel patch. The gzip-wrapped kernel is validated
for Android Binder, ashmem and the `fog_fj035fhd05_v1` driver name. The RG28XX
DTB is compiled from source and installed into both boot consumers. The
Mali-G31 module is built in the same tree so MODVERSIONS CRCs match.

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
- `ro.sf.hwrotation=90` and a 180° battery-artwork correction reflect the first
  real-device result. Both still require confirmation on the alpha.3 retest.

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
- Compact primary/backup GPT regeneration and 512 MiB userdata bounds.

## Physical-device acceptance checklist

Use a spare card and record cold-boot and warm-reboot results.

1. Early boot logo is visible, correctly oriented, and not color-swapped.
2. Android UI is landscape, fills 640×480, and touch overlays remain absent.
3. A/B/X/Y, D-pad, all four shoulders, Start, Select, Menu, volume, and power
   each emit the intended Android code with no duplicates.
4. RetroArch detects `Anbernic RG28XX Controller` or `ANBERNIC-keys`, has no
   analog axes, and R2 fast-forward works.
5. Speaker and headphone output work across cold boot and resume.
6. TF1 boots reliably; TF2 mounts and survives repeated read/write cycles.
7. First-boot `/data` expansion finishes once and later boots do not repeat it.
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
- Alpha.3 source-built kernel/panel/DTB path and rotation fixes need physical
  confirmation.
- Audio, charging/cutoff, thermal policy, USB resume, TF2, HDMI, and long-run
  stability need hardware validation.
- Built-in networking is unavailable by hardware design. USB networking is
  outside the current support claim.

Do not publish a “stable” image until the checklist is completed. A failed
experimental image should be recoverable by powering off and reinserting an
untouched stock microSD card.
