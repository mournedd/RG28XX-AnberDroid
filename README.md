# Andr36oid for Anbernic RG28XX

This repository ports the RG34XX SP Andr36oid Android 11 image tooling to the
Anbernic RG28XX. The software-side port is implemented: it replaces every
board-specific boot component, applies an RG28XX Android hardware overlay,
removes services for hardware the RG28XX does not have, and emits a complete
flashable image with a checksum and provenance manifest.

Alpha.4 passes native-layout validation, mounts and expands `/data`, loads the
source-built Mali-G31 module, and starts Android's SystemServer. Its physical
test also exposed three display faults: an inherited 720×480 HWC override on a
480×640 panel, non-stock LCD timing, and a missing vsync-timestamp kernel ABI.
Alpha.6 retains those changes and corrects vsync, audio binding, GPU CMA
allocation, Magisk preinit discovery and storage idempotence. It remains a
hardware-test image, not a usable-display or working-root claim. Use a spare card.

The storage/audit branch adds a 512 MiB userdata seed with an early GPT restore
before native handoff. It produces a roughly 4.05 GB raw image and still requires
a 16 GB or larger card. See [storage design and port audit](STORAGE_AND_PORT_AUDIT.md)
for implementation, verified fixes and hardware acceptance requirements. Actions
can build either layout; publishing a prerelease is now an explicit option.

## What the port changes

- Replaces boot0 and the Allwinner U-Boot package with RG28XX versions.
- Builds the H700 Android kernel from source with the RG28XX 480×640 panel
  driver, compiles the RG28XX DTB, and rebuilds Android boot v2 around
  Andr36oid's Android ramdisk.
- Installs the source-compiled DTB into both Android boot and the U-Boot package,
  plus the matching source-built `mali_kbase.ko`.
- Uses the stock RG28XX panel timing in the compiled source DTB, exposes native
  480×640 scanout to HWC, and implements its expected vsync-timestamp ioctl.
- Preserves the Android U-Boot environment and verified load addresses.
- Installs 180°-corrected 640×480 boot-logo and 250×120 battery bitmaps, safely
  growing their FAT16 cluster chains for the larger RG28XX 32-bit images.
- Installs RG28XX init, storage, memory, key-layout, feature, and identity
  configuration into Android's `system`, `vendor`, and `product` partitions.
- Removes RG34XX SP lid, analog-stick, RTL8821CS Wi-Fi, and Bluetooth startup.
- Removes Bluetooth and camera VINTF declarations and marks Wi-Fi, Bluetooth,
  camera, and touchscreen features unavailable.
- Adds RG28XX RetroArch mappings for the digital D-pad, face buttons, four
  shoulders, Menu, Start, and Select. R2 toggles fast-forward.
- Installs **RG28XX Home**, a dark 640×480 D-pad-first launcher with smooth
  focus animation, paging, quick actions and an integrated Recovery Center.
- Adds opt-in RNDIS + ADB USB networking controlled from the launcher when
  Magisk root is available. ADB-only mode remains the safe default.
- Uses a custom retro-dark RG28XX boot splash that visually hands off to the
  launcher instead of showing donor artwork.
- Reproducibly patches Android boot with official, checksum-pinned Magisk v31.1,
  installs the Magisk app, and publishes both stock and patched boot images.
- Preserves the exact 12,101,615,616-byte V43 raw layout and original 8 GiB
  userdata partition required by the inherited native startup validator.
- Applies a fully guarded H700 performance profile: balanced ZRAM/LMK/KSM,
  microSD scheduling and trim, advertised CPU/GPU governors, low-cost graphics,
  offline-service cleanup and untouched thermal shutdown protections. See
  `PERFORMANCE.md`.
- Adds a persistent controller-accessible Game Boost mode. It only selects
  governors advertised by the kernel and refuses to engage at 75°C or above.

The RG28XX has no built-in Wi-Fi or Bluetooth, no Hall/lid sensor, no
touchscreen, and no analog sticks. The port does not pretend those devices are
present.

## Build a flashable image

You need:

- A Linux machine or VM with root access, loop devices, ext4 tools, Python 3,
  and gzip. WSL2 works when loop mounting is enabled.
- An Andr36oid complete `.img` or `.img.gz` using the expected eight-partition
  layout. The original V43 complete image and images produced by this
  repository's RG34XX tooling use that layout.
- The RG28XX BaseOS 1.5.4 stock image from
  [`pvaibhav/BaseOS`](https://github.com/pvaibhav/BaseOS/releases/tag/v1.5.4),
  SHA-256 `da3cb4309ac77278dcda9978d713c9d239c0bb94b13cb2b4d4c325861a7a4aea`.
- The pinned Orange Pi H700 4.9 source, Linaro GCC 5.3.1 toolchain and RG28XX
  DTS listed in `PORTING_NOTES.md`; Actions fetches and verifies these.
- Enough temporary space for a sparse 12.1 GB working image. The published
  compressed download is smaller, but flashing writes the full 12.1 GB layout.
- Java 17, Gradle 8.10.2 and Android SDK 35 to build RG28XX Home. GitHub Actions
  configures these automatically.

The safest build path is the manual GitHub Actions workflow. For a local build,
first run `scripts/build_rg28xx_kernel.sh` with the pinned source, toolchain and
DTS, build RG28XX Home, then pass all source-built outputs to the image builder:

```bash
unzip -p baseos-rg28xx-1.5.4.img.zip > baseos-rg28xx.img

gradle -p launcher --no-daemon :app:assembleDebug :app:lintDebug

sudo scripts/build_rg28xx_port.sh \
  --launcher-apk launcher/app/build/outputs/apk/debug/app-debug.apk \
  --magisk-apk Magisk-v31.1.apk --magisk-version v31.1 \
  --kernel-image dist-kernel/rg28xx-kernel.img.gz \
  --kernel-dtb dist-kernel/rg28xx.dtb \
  --mali-module dist-kernel/mali_kbase.ko \
  RG34XXSP-Andr36oid-Android11-v43-complete.img.gz \
  baseos-rg28xx.img \
  RG28XX-Andr36oid-Android11-port-v6.img.gz
```

The builder refuses an unexpected GPT layout or malformed donor, modifies a
temporary image rather than the input, runs `e2fsck` on every changed ext4
partition, and refuses to overwrite an existing output. It creates:

- `RG28XX-Andr36oid-Android11-port-v6.img.gz` and checksum
- `RG28XX-Andr36oid-Android11-port-v6.manifest.json`
- `RG28XX-Andr36oid-Android11-port-v6.stock-boot.img` and checksum
- `RG28XX-Andr36oid-Android11-port-v6.magisk-boot.img` and checksum
- source-build provenance and the exact kernel configuration

The source-built kernel is Linux 4.9.170 and contains Android Binder, ashmem and
the repository's `fog_fj035fhd05_v1` panel driver. The builder rejects a kernel
or DTB that does not satisfy those checks.

## Build with GitHub Actions

The manual `Build RG28XX flashable image` workflow builds and lints RG28XX Home,
performs the complete image build on an Ubuntu GitHub-hosted runner, uploads a
14-day workflow artifact, and creates or replaces the experimental prerelease.
It hardcodes the public V43 complete-image URL and its verified SHA-256, so no
repository secrets are required.

1. Open **Actions → Build RG28XX flashable image → Run workflow**.
2. Start the workflow on `main`.
3. Download the alpha.6 artifact and verification report from the completed workflow run.

The build is manual only: it never mounts an image supplied by an untrusted
pull request. The downloaded V43 image must match
`67681fd18292427b829063b1fcc93f3c4b8fbe6948eed65a69ea6e9f30979e31`
before the workflow proceeds.

## Verify the source tree

```bash
python3 -m unittest discover -s tests -v
python3 scripts/rg28xx_image.py validate-tree
bash -n scripts/build_rg28xx_port.sh scripts/build_rg28xx_kernel.sh scripts/patch_magisk_boot.sh
```

The test suite covers Android boot v2 rebuilding and image IDs, exact GPT
layout validation, RG28XX sunxi-package/DTB checks, FAT16 allocation and file
growth, sparse gzip inflation, Android property patching, VINTF cleanup, and
repository hardware invariants. The same checks run in GitHub Actions.

## Flash and first boot

1. Verify the generated SHA-256 file.
2. Flash the `.img.gz` to a spare 16 GB or larger microSD with balenaEtcher,
   Rufus, Raspberry Pi Imager, or `dd`/`gzip` on Linux.
3. Confirm the artifact is alpha.6 or newer; alpha.4 reaches Android but has a
   corrupted and incorrectly rotated display.
4. Insert it in TF1 and keep external power connected for the first boot.
5. Allow any first-boot storage expansion to finish before powering off.
6. Work through the hardware checklist in `PORTING_NOTES.md` before trusting
   charging, thermals, suspend, or long sessions.

If the unit shows no image, behaves thermally abnormally, or does not charge
as expected, power it off and return to the untouched stock card. The RG28XX
boots from removable storage, so a failed experimental image should be
recoverable by swapping cards.

## Controls

- Menu: Android Home / Andr36oid function key.
- RG28XX Home: D-pad moves, A launches, B returns, L1/R1 changes page, and
  Start/Menu opens the controller-first quick panel.
- Recovery Center: **Start/Menu → Recovery Center** for diagnostics, USB repair,
  original-launcher fallback, reboot and shutdown. See `RECOVERY.md`.
- Power: Android power/global-actions behavior.
- RetroArch hotkey: hold Select, then use Start to quit, X for the menu,
  R1/L1 to save/load state, Up/Down to change slot, and R2 for fast-forward.
- The controller profile intentionally has no L3/R3 or analog axes.

The two RetroArch profiles cover both observed input names:
`Anbernic RG28XX Controller` and the older Andr36oid compatibility name
`ANBERNIC-keys`. The builder also stores clean copies in
`/vendor/etc/rg28xx/retroarch/` inside the generated image.

## Repository layout

- `devices/rg28xx/` — files overlaid onto the Android vendor partition.
- `launcher/` — dependency-light native RG28XX Home Android application.
- `assets/boot/` — source preview and 640×480 32-bit custom boot bitmap.
- `configs/retroarch/` — RG28XX RetroArch autoconfiguration and defaults.
- `scripts/rg28xx_image.py` — verified GPT, boot image, sunxi-package, FAT16,
  property, and VINTF tooling.
- `scripts/build_rg28xx_port.sh` — complete image builder.
- `scripts/build_rg28xx_kernel.sh` and `kernel/` — pinned source build and
  RG28XX panel-driver patch.
- `.github/workflows/build-rg28xx-image.yml` — manual flashable-image build and
  artifact upload.
- `tests/` — host-side regression tests.
- `PORTING_NOTES.md` — hardware evidence, design decisions, donor hashes, and
  real-device acceptance checklist.
- `CREDITS.md` — complete project lineage, contributor acknowledgements, and
  third-party ownership statement.
- `MAGISK.md` and `RECOVERY.md` — opt-in root, stock-boot restoration and
  controller recovery instructions.
- `PERFORMANCE.md` — guarded H700, Mali-G31, 1 GiB RAM and microSD tuning.
- `patches/` and older RG34XX-named scripts — upstream source history. Do not
  run the old in-place RG34XX card updaters against an RG28XX card.

## Credits and license boundaries

This port exists because of substantial work by many upstream developers and
communities. See `CREDITS.md` for the full project lineage and acknowledgements.
Credit and ownership remain with each upstream project; inclusion does not
imply endorsement. Donor binaries and the Andr36oid base image are not
redistributed in this source repository and retain their respective licenses.

This is unofficial experimental firmware, provided without warranty. Back up
your data and use a spare card.
