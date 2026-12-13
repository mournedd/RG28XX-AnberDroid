# RG28XX Android 11 development state

_Last updated: 2026-12-07 — alpha.6 final-image verifier and artifact-report corrections_

## Status and evidence boundaries

- **Current phase:** alpha.6 verification and artifact-publishing corrections prepared on `main`; a fresh GitHub Actions build is pending. Physical RG28XX validation is still pending.
- **Repository:** `mournedd/RG28XX-AnberDroid`, branch `main`.
- **Supplied base:** `d57616f7a6fa1bee6ab84647251bc662352d5e15` (alpha.4 physical test).
- **Reconstructed source:** `a89fd412741c27309324f69dcec02c952ebdd0e4` (alpha.5); supplied source files match the checkout, excluding transient `__pycache__` files.
- **Bundle integrity:** all 97 entries in `SHA256SUMS` passed on 2026-12-07.
- **Build restriction:** no kernel or firmware is compiled locally. Kernel, DTB, launcher, Magisk patch and full image are built only by GitHub Actions.
- **Hardware restriction:** no RG28XX is attached. Nothing below is a claim that physical display, orientation, GPU, audio, controls, charging, suspend, TF2 or root is fixed.
- **Artifact evidence:** alpha.5's published stock-boot, Magisk boot, compressed image, manifests and checksums were downloaded and inspected. Both alpha.5 DTB copies matched its source DTB; its Magisk config contained the invalid `PREINITDEVICE=userdata` selection and `LEGACYSAR=false`.

## Proven physical/build findings

1. Alpha.4 reaches SystemServer with a native 480x640 framebuffer but has fuzzy/repeated lines and wrong physical orientation. Full launcher completion was not recorded.
2. Alpha.4 vendor HWC forces 720x480 while kernel/native LCD geometry is 480x640. Allwinner `DeviceConfig` consumes `OverrideFramebufferSize=0` as intended in alpha.6; it must remain disabled.
3. The stock/KNULLI normalized DTS comparison differs in only three panel fields relevant to the observed scanout issue: `lcd_hbp` 56->66, `lcd_ht` 586->606 and `lcd_frm` 0->1. GPIOs, pinctrl, PWM, polarity, clock phase, geometry and init settings match. Unrelated stock OPP, charger, Wi-Fi, TF0 and framebuffer changes are **not** imported.
4. The old display driver lacks command `0x18`, so its pointer argument is misread as a display index and logs an error storm. Its `dev_fb.c` already captures real IRQ timestamps and scanline position.
5. The pinned audio drivers implement `allwinner,sunxi-internal-codec`, `allwinner,sunxi-codec-machine` and `allwinner,sunxi-internal-cpudai`, not the newer `sunxi-snd-*` strings used by the RG28XX DTS. The kernel reports `No soundcards found` before Android's primary audio HAL fails. The fix is a binding translation, not a PMIC/register change.
6. The generic ION CMA heap has a real per-heap device from `ion_parse_dt()`, but `ion_cma_allocate()` returns `-1`, which `ion_heap_create()` converts to `ERR_PTR(-EINVAL)`. The Sunxi probe then returns success without registering that heap. This explains `-ENODEV`/gralloc failures despite successful Mali/EGL initialization.
7. Magisk v31.1 searches raw `DEVNAME`, `PARTNAME` or device-mapper names, not the GPT label `userdata`. The boot log proves `mmcblk0p8` is present. `PREINITDEVICE=mmcblk0p8` is therefore required; `PREINITDEVICE=userdata` is not.
8. The native handoff ramdisk is a small custom first-stage image, not Android two-stage `/init`. It has no `/system/bin/init` or split-policy marker. Magisk chooses `RootFS Init` and later rejects its sepolicy interception. `LEGACYSAR=false` must remain; forcing it would discard the working native handoff.
9. The supplied storage evidence shows `resize2fs` succeeded and the later ext4 mount is clean at 14,337,792 4K blocks. The inherited grower's subsequent probe reports the old partition size. Do not repeat destructive GPT growth merely because that probe is stale.
10. Alpha.4 starts an Android 12 KeyMint binary whose VNDK-v31 NDK library requires `AParcel_markSensitive`. Android 11 also starts the older keymaster HAL. Do not add a fake symbol or suppress the crash by editing the VNDK library; remove/disable the incompatible service and preserve the working older path after inspection.

## Implemented alpha.6 changes (not hardware-proven)

- `0003`: implements HWC ioctl `0x18` using the latest actual display-IRQ timestamp and the existing scanline-to-start_delay correction. It returns `-ENODATA` before a valid sample and never substitutes ioctl-call time. Legacy framebuffer event-queue ownership is preserved.
- `0004`: adds only required DTS legacy audio properties: speaker GPIO PA5, active-high enable, 100 ms delay, ramp flag, CPU/codec phandles and alias.
- `0005`: accepts the three newer RG28XX audio compatible strings in the existing legacy Orange Pi audio drivers.
- `0006`: returns real `-ENOMEM` allocation errors and rejects failed Sunxi ION heap creation with `IS_ERR`, so an absent heap cannot be silently accepted.
- `patch_magisk_boot.sh`: selects `mmcblk0p8`, retains `LEGACYSAR=false`, and checks both values in the generated Magisk config. Root remains unverified; it does **not** fix the separate sepolicy abort.
- `rg28xx-grow-storage.sh`: independently compares ext4 block count/block size with current partition sectors. It skips growth when equal and marks success only when `resize2fs` succeeded and equality is verified.
- `verify_rg28xx_image.py`: read-only `debugfs` checks of finished image files, numeric UID/GID, modes and SELinux contexts, vendor geometry/properties, exact Mali bytes, both DTB consumers and the source-built kernel payload. It also validates the exact raw size/GPT. Runs before compression. The verified report is written as `dist/RG28XX-Andr36oid-Android11-port-v6.verification.json`.
- Version: `port-v6`, `v1.0.0-alpha.6`, vendor revision 6. Release metadata now says experimental Magisk patch, not working root.

## Build history and correction record

- [Run 47806175845](https://github.com/mournedd/RG28XX-AnberDroid/actions/runs/47806175845) failed before image assembly because `0004` was generated against the pre-stock-timing DTS. The patch order is now correct.
- Commit `06d5b1e` briefly removed `0004` during regeneration; commit `4cdd243158fde0c4405fbeae6022e0e687351404` restored the intended non-empty patch. Do not use the empty-patch commit for testing.
- [Run 47806778963](https://github.com/mournedd/RG28XX-AnberDroid/actions/runs/47806778963) used the empty-patch commit and must not be used for hardware validation even if it completes.
- Duplicate run `47806829302` was canceled. Retained corrected build: [run 47806875365](https://github.com/mournedd/RG28XX-AnberDroid/actions/runs/47806875365), commit `4cdd243`.
- The final DTS was regenerated after stock timing and independently verified at `1747df3b731769423169f2eadb11ede7c9d2882386a7fd5639e55bf25f13a122`.
- [Run 47806875365](https://github.com/mournedd/RG28XX-AnberDroid/actions/runs/47806875365) compiled the kernel and Mali module but failed only at the final DTS assertion: `dtc` prints single-digit hex as `<0x1>`, not `<0x01>`. The checker now compares parsed numeric property values instead of literal formatting.
- [Run 47809129255](https://github.com/mournedd/RG28XX-AnberDroid/actions/runs/47809129255) passed the source-kernel job. Image assembly stopped at the added Magisk assertion: v31.1's `LEGACYSAR` is a shell default and is not serialized into `.magisk`. Verification now checks `mmcblk0p8` and `RECOVERYMODE=false` without inventing a `LEGACYSAR` entry.
- [Run 47811028547](https://github.com/mournedd/RG28XX-AnberDroid/actions/runs/47811028547), commit `efe112f2c02a7bd4289137aa823374b09a816fc6`, compiled the source kernel and assembled the image but failed final verification on `/etc/dispconfigs/homlet-default.json`. `mounted_stat()` incorrectly looked for `Uid: 0/` and `Gid: 0/`; actual e2fsprogs `debugfs stat` output uses `User:     0   Group:     0`. The parser now extracts both decimal IDs and independently requires UID 0 and GID 0, plus a regular file, exact mode and exact quoted `security.selinux` context. A root-owned ext4 fixture generated with e2fsprogs 1.47.2 confirms this format and passes the new parser. No ownership, mode or SELinux check was relaxed.
- A second confirmed publishing blocker was found in the same scripts: the completed report was `$WORK/verification.json`, which the cleanup trap deleted, while the publish step searched `$RUNNER_TEMP`. The build now validates a temporary report before moving it to `dist/RG28XX-Andr36oid-Android11-port-v6.verification.json`. Both build-product verification and prerelease publication validate that durable report with `scripts/validate_verification_report.py`; the temporary search is removed. Cleanup retains the durable report only after a complete build and always removes partial reports. Existing `dist/` artifact and release uploads include the JSON.
- As a narrow additional check, final boot verification compares the supplied source-built kernel gzip byte-for-byte with `BootImage.kernel`, while separately requiring a valid, nonempty decompressed payload. A mismatch now fails verification. DTB and Mali comparisons remain mandatory.
- [Run 47814386420](https://github.com/mournedd/RG28XX-AnberDroid/actions/runs/47814386420), commit `78de45c`, passed the kernel build and advanced past the former ownership error, but the new kernel comparison initially failed. The source artifact is a 6,593,853-byte gzip (16,287,752 bytes unpacked), and the boot log reports `KERNEL_SZ [6593853]`. `prepare_board()` and `magiskboot` preserve the compressed representation; the verifier had incorrectly compared it with decompressed bytes. It now compares the embedded gzip with the exact source gzip, without weakening payload validation. The regression test constructs a compressed boot payload and rejects both raw and different-gzip substitutions.
- [Run 47815738425](https://github.com/mournedd/RG28XX-AnberDroid/actions/runs/47815738425) advanced to SELinux parsing. [Run 47817138858](https://github.com/mournedd/RG28XX-AnberDroid/actions/runs/47817138858), commit `9f6c95b`, supplied the exact metadata: UID/GID 0, mode `0644`, and `security.selinux (34) = "u:object_r:vendor_configs_file:s0\\000"`. The required xattr is correct and NUL-terminated; the parser had accepted only a value without the escaped NUL. It now accepts either the escaped-NUL or unterminated representation and still requires the exact expected context. This CI form was reproduced locally with `debugfs ea_set` and has a positive regression test; missing or incorrect contexts still fail.
- [Run 47818796068](https://github.com/mournedd/RG28XX-AnberDroid/actions/runs/47818796068), commit `15b0d50`, accepted the NUL-terminated context but rejected its comparison with a short expected type. The verifier table had supplied `vendor_configs_file` for the old substring search; exact validation requires `u:object_r:vendor_configs_file:s0`. All four checks now specify complete expected contexts matching the build script, with per-file regression tests. No label or check was weakened.
- [Run 47820353514](https://github.com/mournedd/RG28XX-AnberDroid/actions/runs/47820353514), commit `f65bd65`, advanced past the vendor config and rejected the next checked file with mode `0600`. The remaining checked file was `vendor/build.prop`: the build relabeled it but never explicitly set root ownership or mode. The build now assigns `0:0` and `0644`, as already required by the verifier. This is an image metadata correction, not a verifier bypass. Mode errors now include the path and expected value.

## Local validation completed

- 47 Python unit tests pass, including positive/negative real-format `debugfs` metadata, independent UID/GID rejection, exact full mode/context checks for every verified file including the CI NUL-terminated xattr representation, valid/invalid report handling, report cleanup and durable publication-path checks, source-kernel payload comparison, and the existing storage/display/audio/ION/Magisk checks.
- A small local ext4 fixture (no mount or firmware build) exercised the real `debugfs` command with UID/GID 0, mode `0644`, and `security.selinux (33) = "u:object_r:vendor_configs_file:s0"`; `mounted_stat()` passed.
- `python3 scripts/rg28xx_image.py validate-tree`: PASS (26 files).
- All vendor shell scripts and the three main build scripts pass `bash -n`.
- Python compilation passes for image tooling and tests.
- Exact kernel/DTS patch dry-runs pass for `0001`, `0003`, `0005` and `0006`; `0002` and `0004` apply to the pinned DTS.
- Final DTS source SHA-256: `1747df3b731769423169f2eadb11ede7c9d2882386a7fd5639e55bf25f13a122`.
- Non-patch-file `git diff --check` passes. Inherited patch context contains a space-tab style warning from upstream; applicability is verified with the actual `patch -p1` command used by the build.
- No local kernel or firmware build was run.

## Outstanding work and blockers

1. Build alpha.6 in GitHub Actions; inspect logs and generated `dist/RG28XX-Andr36oid-Android11-port-v6.verification.json`, checksums, boot images, manifests, workflow artifact and prerelease assets. A successful image build is not evidence of physical hardware functionality.
2. Physical test must cover native 480x640 scanout, upright 640x480 UI, panel timing, both early/Android stages, TF1 reliability, full `sys.boot_completed`, GPU allocation/composition, audio card/output, controls, and root.
3. Magisk still needs sepolicy support for this legacy handoff. `su` remains unverified. Do not force the incompatible two-stage boot route.
4. The incompatible Android 12 KeyMint service and remaining platform/framework stalls must be inspected from the generated vendor image and runtime logs; they are not fixed by this milestone.
5. Production SELinux enforcing is not ready. Many inherited files are unlabeled and current board scripts use broad shell domains. Do not turn on enforcing prematurely.
6. CPU/RAM tuning remains guarded and bounded, but its actual thermal/memory behavior is unproven. No OPP table or thermal protection was changed.
7. TF2, USB, charging/cutoff, suspend/wake, long-run stability and a complete physical checklist remain pending.

## Next physical evidence to collect

- Photo of early logo and Android UI (do not judge orientation from host rendering).
- `/proc/partitions`, `/proc/cmdline`, `fbset -i`, `/sys/fs/selinux/enforce`, `getprop ro.sf.hwrotation`, `getprop sys.boot_completed`.
- HWC/display logs showing 480x640 with `override=0`, absence of repeated `cmd=0x18` errors, and real vsync timestamps.
- `/proc/asound/cards`, primary HAL open result, `dmesg` audio probe output, GPU/gralloc/ION errors and rendering test result.
- Input event identities including Select and all buttons, repeated TF1 cold/warm boots, Magisk boot log and actual `su id` result.
- Later storage probe/superblock equality, thermal readings and long-run boot/stability results.


## Alpha.7 (2026-12-12, branch fix/alpha7-display-power)

Diagnosis from the user's alpha.6 boot logs and panel photo:

- Display timings: alpha.6 applied patch 0002 (lcd_hbp 66, lcd_ht 606,
  lcd_frm 1), which are NOT the stock values. The measured 17.33 ms vsync
  period (57.7 Hz) equals 24 MHz / (606 x 686) exactly, proving those
  totals were live on hardware. Alpha.7 deletes patch 0002 and asserts the
  stock/Knulli values (hbp 56, ht 586, frm 0, dclk 24 MHz, ~59.7 Hz) in
  the compiled DTB. The panel is a Sitronix ST7701 variant on RGB parallel
  + SPI config (mainline: anbernic,rg28xx-panel); the repo's
  fog_fj035fhd05_v1 driver is the stock BSP incarnation of the same panel
  and its init stream matches mainline's rg28xx sequence.
- VSync: patch 0003 returned a non-consuming snapshot, so HWC re-dispatched
  the same timestamp ~5-10x per frame (835 duplicate VSYNC lines, 203
  ComposerHal FAILED_TRANSACTION). New patch 0007 consumes one ring-buffer
  entry per DISP_GET_VSYNC_TIMESTAMP call, waiting up to ~50 ms.
- KeyMint: the donor's Android 12 keymint-service crash-loops on Android
  11. Alpha.7 applies upstream's fix (icameronrb commit c96763cd) at
  vendor staging: scripts/apply_keymint_fix.py adds `disabled` to its rc.
- Power: the DTS AXP2202 node is complete, but the pinned Orange Pi 4.9
  tree contains NO AXP2202 driver (no MFD match, no regulator description,
  no battery/USB power-supply driver; its axp2101 family uses a different
  register map and must not be force-matched). This is why the alpha.6 log
  has zero PMIC lines and dummy regulators everywhere. Alpha.7 asserts
  the PMIC nodes in the compiled DTB and documents the gap; battery
  reporting/charging management remains NOT fixed until an AXP2202 driver
  is vendored (candidate source: YuzukiHD/TinyVision bsp
  axp2202_battery.c family). Test alpha.7 plugged in, supervised.
- Magisk removed entirely at the user's request: no download/pin/patch,
  stock boot only, ROOT pill and root-gated launcher actions (RNDIS
  toggle, Game Boost, shell reboot/poweroff, System UI restart) removed.
  The workflow no longer force-replaces a fixed release; it uploads a
  run artifact only.
- SELinux note: the alpha.6 log shows SELinux switching to enforcing at
  ~6 s despite the permissive cmdline token; not changed in alpha.7.

Status: implemented on the branch, NOT hardware tested. A fresh green
Actions build of this branch and a physical test per ALPHA7.md's
checklist are still required before any bootability claim.

## Alpha.8 (2026-12-12, branch fix/alpha8-axp2202)

- AXP2202 driver vendored: the alpha.7 power gap is addressed by
  importing the Allwinner BSP 4.9 axp2101-family driver set from
  YuzukiHD/TinyVision (kernel/linux-4.9 @ 356b9494) under
  `kernel/axp2202/`, installed over the pinned tree by the kernel build
  (MFD core, I2C match for `x-powers,axp2202`, regulator with the full
  AXP2202 rail map incl. CLDO1–4/CPUSLDO, PEK, battery + USB power
  supplies), plus patch 0008 adding the power-supply Kconfig/Makefile
  wiring the Orange Pi tree lacks. Chip identity verified: AXP2202 is
  the BSP name for the X-Powers AXP717; the vendored register map and
  DCDC ranges match mainline's AXP717 support exactly. Full detail,
  provenance and safety contract: ALPHA8.md.
- Safety: charge parameters come only from the stock DTS (4100 mV,
  1500 mA, 3000 mAh); the kernel build now asserts those values in the
  compiled DTB. First hardware charge tests must be supervised; no
  unattended charging until a full cycle is observed terminating
  correctly.
- Host verification: validate-tree passes (34 files) and the unit suite
  passes (50 tests, incl. new
  `test_alpha8_axp2202_driver_is_vendored_and_enabled`) against the
  assembled tree; patch 0008 dry-run verified against the pinned tree's
  Kconfig/Makefile. The vendored C files are NOT compile-tested until
  the Actions kernel job runs, and nothing is hardware tested. If the
  driver binds and regulates, this revives battery/charging reporting,
  unplugged operation, the regulator tree and codec avcc (audio).

## Alpha.17 (2026-12-13, branch fix/alpha17-porch-revert)

- Run #40 (alpha.16) verdict: canonical keylayout works
  (controls live), boot completes, but the Android-stage
  picture is still duplicated at half height with
  `lcd_frm=0` — frm is exonerated.
- With frm cleared, lcd_ht 606 / lcd_hbp 66 are the only
  display-contract delta left between single-image run #36
  (586/56/0) and duplicated runs #38/#39/#40. Alpha.14's
  true-stock finding stands (both stock BaseOS DTBs carry
  606/66), but those values are proven only in the stock
  chain and the bootloader reserved-FB stage — never under
  the donor Android DE/HWC commit path where the fault
  appears.
- Alpha.17 ships patch 0024 as a deliberate single-variable
  deviation test: lcd_ht 606→586 and lcd_hbp 66→56 together
  (one porch contract), lcd_frm stays 0, restoring the exact
  run-#36 lcd contract (patched-DTS hash returns to
  b8d6ebd8…, byte-identical to the alpha.12 chain). Patch
  0022 vsync fix, patch 0023, the canonical keylayout and
  all prior fixes are untouched. Full reasoning: ALPHA17.md.
- Pass = single full-frame launcher/animation. Fail =
  timings exonerated outright; the next round adds DE
  layer/commit logging rather than another timing change.
- Status: implemented on the branch, host-verified (full
  unit suite + validate-tree), NOT built in Actions and NOT
  hardware tested.
