# Adaptive Boot for RG28XX-AnberDroid (opt-in build variant)

> **CLOSED — hardware-tested 14 Dec 2026, abandoned by owner decision.**
> Run #43 (Actions 49125162128, compact 2048, adaptive on) was flashed
> and tested on real RG28XX hardware. The device showed the RG28XX
> boot logo and hung there. It never handed off to Android. The
> Mini-OS never exec'd `/init.android`. No debugging, no arming, no
> Stage 2. The `adaptive_boot` flag stays OFF permanently. Every
> build is a plain build. This document stays as the record of the
> experiment. The wiring code (PR #16) stays dormant and inert.

Adaptive Boot is the integration of the standalone
[H700-Adaptive-Boot](https://github.com/mournedd/H700-Adaptive-Boot)
project into this repo. It gives a build a headless Mini-OS first
stage that reads the previous boot's report/logcat from the Roms
partition and, on an *armed* card only, trials RG28XX display/timing
configuration variants until one reaches `BOOT_COMPLETED`, then locks
it in. Scope is the RG28XX only.

**It is off by default.** A build without `--adaptive-boot` is
unchanged in every byte: no bundle, no ramdisk change, no env change,
no new vendor files. Everything adaptive lives under `adaptive-boot/`
in this repo (outside `devices/`, which the builder copies wholesale)
and is staged only by the flagged build path.

## Building

GitHub Actions: dispatch *Build RG28XX flashable image* with the
`adaptive_boot` input set to `true`. The workflow compiles the
Mini-OS/helper from `adaptive-boot/src/adaptive_boot_env.c` with the
same pinned Linaro toolchain as the kernel job, and passes
`--adaptive-boot --adaptive-boot-env <binary>` to
`scripts/build_rg28xx_port.sh`. The output image is named
`...-adaptive.img.gz` and its manifest carries the bundle manifest
under `adaptive_boot`.

Locally:

```bash
bash adaptive-boot/src/build.sh aarch64 work/adaptive-boot-env
sudo scripts/build_rg28xx_port.sh --adaptive-boot \
    --adaptive-boot-env work/adaptive-boot-env \
    --launcher-apk ... --kernel-image ... --kernel-dtb ... \
    --mali-module ... BASE_IMAGE STOCK_IMAGE OUT.img.gz
```

## What a flagged build changes

1. **DTB normalised to the safe variant.** The shipped DTB (both
   locations) is patched to the profile's safe variant —
   `rg28xx-stock-timing` (`lcd_ht 606, lcd_hbp 66, lcd_frm 1,
   lcd_hv_clk_phase 0`, the true-stock BaseOS contract) — whatever
   A/B experiment the source DTB carries. The kernel binary and Mali
   module are untouched. The other variants live in the bundle.
2. **Profile bundle** in `/vendor/etc/adaptive-boot/`: the RG28XX
   profile, and for each variant a matched pair
   (`variants/<id>/sunxi-package.bin`, `variants/<id>/boot-dtb.bin`)
   derived from the build's own DTB/sunxi-package by
   `scripts/adaptive_boot.py`, plus `bundle-manifest.json` with
   SHA-256 hashes. A pair is always applied both-or-neither.
3. **Mini-OS first stage.** The boot ramdisk's native `/init` is
   renamed `/init.android`; the compiled Mini-OS binary becomes
   `/init` and execs it when done. (The ramdisk contains no shell or
   toybox — only the native ELF — which is why the Mini-OS is a
   freestanding static C binary, not the shell reference scripts in
   `adaptive-boot/minios/`; those are kept for design reference. The
   same binary is installed as `/vendor/bin/adaptive-boot-env` for
   the Android-side `adaptive-boot-lockin.sh`.)
4. **Android-side pieces**: `/vendor/bin/adaptive-boot-probe.sh`,
   `/vendor/bin/adaptive-boot-lockin.sh`,
   `/vendor/etc/init/adaptive-boot.rc` (disabled, property-triggered
   services, existing style).
5. **Env seeded disarmed.** The env partition's 128 KiB data area is
   read-modify-written (every pre-existing key preserved) with
   `adaptive_boot.status=locked`,
   `adaptive_boot.current=adaptive_boot.locked_profile=rg28xx-stock-timing`,
   attempts 0. A flagged build therefore behaves exactly like a
   normal build on device: the Mini-OS sees `locked` and fast-exits
   with no mounts and no writes.

## Arming a test card (deliberate, host-side)

Arming is a separate step on a finished image, never a build default:

```bash
python3 scripts/adaptive_boot.py arm IMAGE.img \
    --profile adaptive-boot/profiles/rg28xx.json
python3 scripts/adaptive_boot.py env-dump IMAGE.img   # confirm: trialing
# ... flash, boot supervised, let it converge ...
python3 scripts/adaptive_boot.py disarm IMAGE.img \
    --profile adaptive-boot/profiles/rg28xx.json     # back to locked-safe
```

On an armed card the Mini-OS, per boot: re-applies any interrupted
variant write (the `adaptive_boot.applying` marker), reads the newest
boot report/logcat on Roms, and decides — `BOOT_COMPLETED` locks in;
the vsync-failure signature retries the declared
`lcd_hv_clk_phase` edit variant once, then advances; panic or early
death advances; after the bootlimit (3) per variant it advances, and
on exhaustion it applies the safe variant and stops. Every decision
is appended to `ADAPTIVE-BOOT-DECISIONS.jsonl` on Roms with the
evidence filenames. The charge contract (4100 mV / 1500 mA /
3000 mAh) and regulator values are never trial variables.

## Verification

`scripts/verify_rg28xx_image.py --adaptive-boot` (the builder runs it
for flagged builds) asserts, on top of all existing checks: bundle
present with matching hashes, each variant's package DTB equals its
boot DTB and its fields match the manifest, the image's active DTB is
the safe variant, the env state is the disarmed locked default, the
ramdisk holds the Mini-OS `/init` (byte-identical to the vendor
helper) plus the preserved native `/init.android`, and the helper /
manifest carry the expected modes and SELinux contexts.

Host tests: `python3 -m unittest discover -s tests` includes
`tests/test_adaptive_boot.py` (env format — including the real
images' leading-NUL, 128 KiB data area — state machine, FDT patcher,
bundle build/verify, Mini-OS ramdisk patch, and the compiled C helper
exercised against the Python reference, including a full
apply-decision run and a Mini-OS lock-in run).

## Hardware protocol

Do not treat any of this as hardware-proven. The first on-device run
follows the protocol in the standalone project's INTEGRATION.md:
spare card, battery charged first, external power, supervised boots,
stock card untouched aside; confirm from the Roms logs (not the
screen) that the Mini-OS ran and wrote a decision line, force the
Knulli-timing variant, watch it converge, confirm lock-in with both
DTB locations hashing to the locked variant, reboot twice and
confirm fast-exit with no further writes, then replay the decision
log on the host.

## Known gaps (fail-safe, documented)

- **No on-device FDT byte editing.** Declared field edits are
  realised as prebuilt variant pairs in the bundle (the
  `lcd_hv_clk_phase=1` edit *is* the
  `rg28xx-stock-timing-clkphase-alt` variant). Equivalent for every
  declared field; a field without a prebuilt variant cannot be
  trialled.
- **The Mini-OS cannot rescue a boot that never reaches it.** It
  runs after boot0 and the sunxi-package, and under the boot image's
  own DTB; variants may therefore only differ in the declared LCD
  field sets, and the safe fallback is the true-stock contract.
- **Env data area is the measured 128 KiB.** The standalone
  reference tool originally assumed the CRC covered the whole 16 MiB
  partition; on real images it covers 128 KiB and the body starts
  with a leading NUL. `scripts/adaptive_boot.py` implements the
  measured format and the tests pin it.
