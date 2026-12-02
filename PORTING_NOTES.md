# RG28XX Porting Notes

For complete project lineage and contributor acknowledgements, see
`CREDITS.md`. The technical provenance below supplements rather than replaces
those credits.

## Status

The host-side port and reproducible image builder are complete. The binary
board patch was exercised against the real Andr36oid V43 boot/resource data
and the pinned KNULLI RG28XX donor. All donor reference hashes matched, the
Android boot image rebuilt successfully, and the preserved kernel/ramdisk
hashes remained unchanged.

The remaining work is physical RG28XX acceptance testing. No repository-only
test can establish panel rotation, audio routing, charging safety, thermals,
or button semantics on a real unit.

## Hardware delta

| Area | RG28XX target | Port behavior |
|---|---|---|
| SoC | Allwinner H700 | Reuses the Android H700 kernel and userspace |
| RAM | 1 GiB | Installs the bounded `1gb-rg28xx` ART heap profile |
| Panel | 480×640 framebuffer, landscape 640×480 UI; `fog_fj035fhd05_v1` | Replaces both boot DTBs and sets `ro.sf.hwrotation=270` |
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
| userdata | 3,510,632,448 | 8,589,934,592 | `/data` before first-boot growth |

The board firmware lives outside those partitions:

- boot0: offset `262,144`, length `65,536`
- Allwinner sunxi-package: offset `16,793,600`, length `1,310,720`

The RG28XX DTB exists inside the U-Boot package and separately in the Android
boot v2 image. Both locations matter: changing only the Android DTB can leave
the display unavailable during the early boot stages.

## Donor provenance

Reference tree:

- Repository: `https://github.com/knulli-cfw/knulli-linux.git`
- Commit: `57afa662009641d181f57241bcc480119b131530`

Validated SHA-256 values:

| Item | SHA-256 |
|---|---|
| RG28XX boot0 | `5defacaa2840dd31271c02138357465a41cf412b8b6ccf88bc616296c8834d05` |
| RG28XX sunxi-package | `afc87289b6b913fb95cc431657cb8c5496f13f0cf69b91e37f1f8d890de5735f` |
| Extracted RG28XX DTB | `48bfb0879862e43c4c610eb8e523bd1e3e5b962e78b445d6ab20dd9aed6beae9` |
| Optional donor kernel | `b94efb27b3252f0915a650aa7db8a0337f24b506be4882730961fc9633c1a884` |
| 640×480 boot logo | `7907c80fa857a4c5ac05312f58e53ff094a37e038a99286decbf71e322eadd1d` |
| 250×120 battery bitmap | `ad6cf8475773544e1c17607bc112d8e4792fff0e8287d9cbd71b05d6403882aa` |

The tool accepts structurally valid RG28XX donors from later commits but marks
whether the known reference hashes matched in the generated manifest.

## Kernel and environment decisions

The default build keeps the Andr36oid kernel. The verified V43 kernel is Linux
4.9.170, contains the RG28XX panel driver string, and includes Android Binder,
ashmem, SELinux, GPIO input, and the expected Allwinner display/GPU support.
Its SHA-256 is
`1332da28ef5dd078963c98cc4e11de816b8fddc7c7b75dab93b79eda68d01bf0`.

The default build replaces only its separate DTB. It also preserves the
Android U-Boot environment, because that environment selects Android's
partition 5 root and `/init`. Importing the Linux donor environment would
change the boot contract unnecessarily.

The optional donor-kernel mode verifies Binder/ashmem evidence before writing
the kernel, but it remains a fallback experiment rather than the first choice.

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
- `ro.sf.hwrotation=270` is the evidence-based initial rotation. If the real
  panel appears upside-down, change this to `90` and rebuild; do not rotate the
  boot bitmaps, which already come from the RG28XX donor.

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
- Real Andr36oid board-layer test: preserved kernel and ramdisk, replaced DTB,
  and matched all pinned RG28XX donor hashes.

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

- No physical RG28XX boot report yet.
- Display rotation direction needs confirmation on the real panel.
- Audio, charging/cutoff, thermal policy, USB resume, TF2, HDMI, and long-run
  stability need hardware validation.
- Built-in networking is unavailable by hardware design. USB networking is
  outside the current support claim.

Do not publish a “stable” image until the checklist is completed. A failed
experimental image should be recoverable by powering off and reinserting an
untouched stock microSD card.
