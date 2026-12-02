# Andr36oid for Anbernic RG28XX

This repository ports the RG34XX SP Andr36oid Android 11 image tooling to the
Anbernic RG28XX. The software-side port is implemented: it replaces every
board-specific boot component, applies an RG28XX Android hardware overlay,
removes services for hardware the RG28XX does not have, and emits a complete
flashable image with a checksum and provenance manifest.

Real-device acceptance testing is still required before this should be called
a stable firmware release. Build and flash it only to a spare microSD card; do
not overwrite a known-working card.

## What the port changes

- Replaces boot0 and the Allwinner U-Boot package with RG28XX versions.
- Extracts the RG28XX DTB from that package and rebuilds the Android boot v2
  image around it.
- Preserves the Android-tuned H700 kernel and Android U-Boot environment by
  default. A donor-kernel mode exists, but is experimental.
- Replaces the rotated 640×480 boot logo and 250×120 battery bitmap, safely
  growing their FAT16 cluster chains for the larger RG28XX 32-bit images.
- Installs RG28XX init, storage, memory, key-layout, feature, and identity
  configuration into Android's `system`, `vendor`, and `product` partitions.
- Removes RG34XX SP lid, analog-stick, RTL8821CS Wi-Fi, and Bluetooth startup.
- Removes Bluetooth and camera VINTF declarations and marks Wi-Fi, Bluetooth,
  camera, and touchscreen features unavailable.
- Adds RG28XX RetroArch mappings for the digital D-pad, face buttons, four
  shoulders, Menu, Start, and Select. R2 toggles fast-forward.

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
- An RG28XX donor tree. The reference used for this port is
  [`knulli-cfw/knulli-linux`](https://github.com/knulli-cfw/knulli-linux) at
  commit `57afa662009641d181f57241bcc480119b131530`.
- Enough temporary space for a sparse 12.1 GB logical image and its compressed
  output.

Prepare the donor and run the builder:

```bash
git clone --filter=blob:none https://github.com/knulli-cfw/knulli-linux.git
git -C knulli-linux checkout 57afa662009641d181f57241bcc480119b131530

sudo scripts/build_rg28xx_port.sh \
  RG34XXSP-Andr36oid-Android11-v43-complete.img.gz \
  knulli-linux \
  RG28XX-Andr36oid-Android11-port-v1.img.gz
```

The builder refuses an unexpected GPT layout or malformed donor, modifies a
temporary image rather than the input, runs `e2fsck` on every changed ext4
partition, and refuses to overwrite an existing output. It creates:

- `RG28XX-Andr36oid-Android11-port-v1.img.gz`
- `RG28XX-Andr36oid-Android11-port-v1.img.gz.sha256`
- `RG28XX-Andr36oid-Android11-port-v1.manifest.json`

The Android kernel is retained deliberately because it already includes the
RG28XX panel driver plus Android Binder, ashmem, and SELinux support. To test
the KNULLI donor kernel instead, add `--use-donor-kernel` before the three
paths. That mode is not the recommended first boot path.

## Build with GitHub Actions

The manual `Build RG28XX flashable image` workflow performs the same build on
an Ubuntu GitHub-hosted runner and uploads the image, checksum, and manifest as
a 14-day workflow artifact. It hardcodes the public V43 complete-image URL and
its verified SHA-256, so no repository secrets are required.

1. Open **Actions → Build RG28XX flashable image → Run workflow**.
2. Leave donor-kernel mode disabled for the recommended Android-kernel build.
3. Download the artifact from the completed workflow run.

The build is manual only: it never mounts an image supplied by an untrusted
pull request. The downloaded V43 image must match
`67681fd18292427b829063b1fcc93f3c4b8fbe6948eed65a69ea6e9f30979e31`
before the workflow proceeds.

## Verify the source tree

```bash
python3 -m unittest discover -s tests -v
python3 scripts/rg28xx_image.py validate-tree
bash -n scripts/build_rg28xx_port.sh
```

The test suite covers Android boot v2 rebuilding and image IDs, exact GPT
layout validation, RG28XX sunxi-package/DTB checks, FAT16 allocation and file
growth, sparse gzip inflation, Android property patching, VINTF cleanup, and
repository hardware invariants. The same checks run in GitHub Actions.

## Flash and first boot

1. Verify the generated SHA-256 file.
2. Flash the `.img.gz` to a spare 16 GB or larger microSD with balenaEtcher,
   Rufus, Raspberry Pi Imager, or `dd`/`gzip` on Linux.
3. Insert it in TF1 and keep external power connected for the first boot.
4. Allow the first-boot storage expansion to finish before powering off.
5. Work through the hardware checklist in `PORTING_NOTES.md` before trusting
   charging, thermals, suspend, or long sessions.

If the unit shows no image, behaves thermally abnormally, or does not charge
as expected, power it off and return to the untouched stock card. The RG28XX
boots from removable storage, so a failed experimental image should be
recoverable by swapping cards.

## Controls

- Menu: Android Home / Andr36oid function key.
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
- `configs/retroarch/` — RG28XX RetroArch autoconfiguration and defaults.
- `scripts/rg28xx_image.py` — verified GPT, boot image, sunxi-package, FAT16,
  property, and VINTF tooling.
- `scripts/build_rg28xx_port.sh` — complete image builder.
- `.github/workflows/build-rg28xx-image.yml` — manual flashable-image build and
  artifact upload.
- `tests/` — host-side regression tests.
- `PORTING_NOTES.md` — hardware evidence, design decisions, donor hashes, and
  real-device acceptance checklist.
- `CREDITS.md` — complete project lineage, contributor acknowledgements, and
  third-party ownership statement.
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
