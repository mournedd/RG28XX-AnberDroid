# Compact image variant (Option 3)

The standard RG28XX image is 12,101,615,616 bytes because the inherited
Andr36oid native handoff validates the SD card layout before Android starts
and rejects anything else (alpha.3's compact experiment stopped there). The
compact variant produces a genuinely smaller flashable image — 2 GiB userdata
gives a 5,658,117,632-byte (~5.3 GiB) image — by patching the one handoff
check a compact layout cannot pass. It is **opt-in**: the default build is
unchanged and still produces the full-layout alpha.7 image.

**Status: implemented and host-tested; NOT yet hardware-tested.** Until the
supervised device test below passes, treat compact images as experimental.

## Why the full layout was required

The first-stage ramdisk in the boot image contains a single static AArch64
program, `/init` (the Andr36oid "native handoff"). Before exec'ing Android's
init it probes the SD card (`/dev/mmcblk0`, then `mmcblk1`) and validates the
layout, printing to the boot report on the FAT partition:

```
STARTUP_LAYOUT_VALID=1 FAT_SECTORS=262144 GPT_ENTRIES=8 DATA_FIRST=6856704 DATA_LAST=23633919
```

Decoded from the v43 binary (static analysis only), the validator checks:

- card capacity (from `BLKGETSIZE64` on the whole-disk device — the physical
  card, not the image) is at least 12,000,000,000 bytes and 512-aligned;
- p1 is FAT32 with a 512-byte sector size and the expected total sectors, and
  the partition size matches the BPB;
- the GPT has a valid header and entry-array CRC, 8 entries of 128 bytes,
  entry table at LBA 2, and `last_usable == backup_lba - 3`;
- partitions 1–7 match one of two hardcoded stock layouts (the v43 layout is
  profile 1) exactly, LBA for LBA;
- userdata has the Android userdata type GUID, the name `userdata`, the
  profile's first LBA (6,856,704), a last LBA within the usable range — and a
  **span of at least 8 GiB**.

A compact image keeps partitions 1–7 byte-identical and writes the same GPT
dialect (`compact-userdata` already emits `last_usable == backup - 3` with
valid CRCs), so every check passes except the 8 GiB userdata minimum. The
12 GB capacity floor is about the *card*: compact images still require a
physical card of at least 12 GB (any nominal 16 GB card).

## The patch

The minimum is one instruction in `/init`:
`MOVN w11, #0xff00, lsl #16`, materialising the threshold 0xFFFFFF
(sectors − 1) for the range check `last >= first + threshold`.

`rg28xx_image.py patch-compact-boot BOOT_IMAGE OUTPUT --min-userdata-mib MIB`:

1. parses the boot image and its gzipped newc ramdisk;
2. finds the ramdisk's single `/init` entry;
3. locates the threshold instruction **by its surrounding 13-instruction
   anchor** (the range check's loads, compares and branches) — never by a
   bare file offset — and refuses unless the anchor matches exactly once and
   the stock 8 GiB threshold is present (so re-patching a patched image, or
   patching a different donor build, fails loudly);
4. rewrites only the instruction's imm16 field. Encodable minima are
   multiples of 32 MiB up to 8 GiB; for 2 GiB the patched `/init` differs
   from stock in exactly one byte;
5. rebuilds the cpio preserving every other entry and header field, re-gzips,
   and restores the ramdisk's original declared size (zero padding), then
   rebuilds the boot image (kernel and DTB are verified unchanged).

There is no signature, AVB or hash check over the ramdisk anywhere in this
boot chain: the build already rebuilds the boot image (source kernel + DTB)
on every run, and the boot image ID is the informational header-v2 SHA-1
that `BootImage.build()` regenerates.

## Building a compact image

Locally:

```sh
sudo scripts/build_rg28xx_port.sh --compact-userdata-mib 2048 \
  --launcher-apk APK --kernel-image KERNEL.gz --kernel-dtb DTB \
  --mali-module mali_kbase.ko BASE_IMAGE STOCK_IMAGE OUTPUT.img.gz
```

In GitHub Actions, run "Build RG28XX flashable image" with the
`compact_userdata_mib` input set (e.g. `2048`). The output is named
`RG28XX-Andr36oid-Android11-port-v7-compact2048` and the workflow asserts the
compact size instead of 12101615616.

The builder, in compact mode only:

- after prepare-board: `extract-boot` → `patch-compact-boot` → `replace-boot`;
- at verification: `resize2fs` shrinks the userdata filesystem to exactly
  the target, `compact-userdata` rewrites the GPT and truncates the image,
  `record-compact-layout` validates the result, and the independent verifier
  runs with `--allow-compact-userdata` (all kernel/DTB/Mali/file checks are
  identical to the full-layout path).

## Android-stage growth behaviour (known limitation)

The inherited `/vendor/bin/rg34xx-grow-storage` is left in place, but the
port's wrapper only invokes it when the userdata filesystem is *smaller*
than its partition. A compact image is built with filesystem == partition,
so the grower is skipped and `/data` stays at the compact size. A compact
image will **not** grow to fill a larger card in this version; choose the
userdata size you actually want (2048 MiB ≈ 5.3 GiB total image,
4096 MiB ≈ 7.3 GiB, 8192 MiB = the full layout).

## Supervised hardware test (required before trusting this variant)

Charging safety rules from the alpha.8 round still apply: spare card,
external power first, no unattended charging.

1. Flash the compact image to a spare ≥16 GB card; keep the known-good
   full-layout card untouched as the fallback.
2. First boot on external power. Photograph the screen through the boot.
3. Remove the card and read `RG34XXSP-ANDROID-BOOT-REPORT.txt` from the FAT
   partition. The line that matters:
   `STARTUP_LAYOUT_VALID=1 ... DATA_FIRST=6856704 DATA_LAST=11051007`
   (for 2048 MiB; `DATA_LAST` = 6856704 + size_in_sectors − 1). Also confirm
   the report shows no `NATIVE_HANDOFF_STOP`.
4. Confirm Android reaches the launcher, controls work, and `/data` reports
   the compact size.
5. Reboot once and confirm the second boot also passes (the validator runs
   on every boot).
6. Report the boot report file (or a photo of it) plus the `DATA_LAST`
   value back before using the compact image as a daily driver.

If the device halts before Android with the patched image, the full-layout
image remains the supported path; swap cards and report the boot report
contents.

## What is proven and what is not

Proven on the host (this branch's tests plus a full pipeline run over the
real v43 donor image): the patch is one byte for 2 GiB; the compact GPT,
filesystem and boot image validate with the repo's own tooling; a host
re-implementation of the decoded validator passes the compact image with
the patched threshold and fails it with the stock threshold (the alpha.3
mechanism), and passes the full image either way.

Not proven until the device test above: that the RG28XX boot0/U-Boot chain
accepts the rebuilt ramdisk in practice, that the patched threshold behaves
on hardware exactly as decoded, and general Android behaviour on a compact
`/data`.
