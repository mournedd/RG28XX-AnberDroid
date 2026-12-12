# Alpha.7 — display/power bring-up

Branch: `fix/alpha7-display-power`. Status: **implemented, not hardware
tested.** No bootability claim is made until the checklist below passes on
a real RG28XX.

## What changed and why

1. **Stock panel timings restored.** Patch 0002 (lcd_hbp 66, lcd_ht 606,
   lcd_frm 1) is deleted. The alpha.6 hardware log's vsync period
   (17.33 ms = 57.7 Hz) matches 24 MHz / (606 x 686) exactly, proving the
   non-stock totals were live. The build now compiles the pinned
   Knulli/stock DTS unchanged for the panel (hbp 56, ht 586, vbp 26,
   vt 686, hspw/vspw 6, dclk 24 MHz, ~59.7 Hz) and asserts those values,
   plus the AXP2202 PMIC nodes, in the compiled DTB.
   Panel identity: the RG28XX panel is a Sitronix ST7701 variant driven
   over RGB parallel (lcd_if=0) with 9-bit SPI configuration — mainline
   carries it as `anbernic,rg28xx-panel` / `sitronix,st7701`. The BSP
   driver name `fog_fj035fhd05_v1` is the stock name for the same panel
   (stock U-Boot calls `lcd_panel_uboot_fj035fhd05_v1_init`), and the
   repo's init stream matches mainline's `rg28xx_gip_sequence`
   register-for-register (FF 77 01 00 00 13 unlock, EF 08, C3 02 10 02,
   EE 42, ED pattern, MADCTL 36 10). The `dsi_rate` field in the DISP
   clock log line is a generic print field, not evidence of DSI use.
2. **VSync ABI fixed** (kernel patch 0007): `DISP_GET_VSYNC_TIMESTAMP`
   now consumes one entry from the real IRQ ring buffer per call
   (waiting up to ~50 ms), instead of returning a re-readable snapshot.
   Alpha.6 logcat had 835 "Ignoring duplicate VSYNC event" lines and 203
   ComposerHal FAILED_TRANSACTION lines from the snapshot semantics.
3. **KeyMint crash-loop disabled**: `scripts/apply_keymint_fix.py`
   (adapted from upstream icameronrb/RG34XXSP-AnberDroid commit c96763cd)
   adds `disabled` to the donor vendor's Android 12 keymint-service rc
   during image build. It cannot link on Android 11 and was restarting
   every 5 s; keymaster-3-0 covers Android 11 keystore duties.
4. **Magisk removed** (user decision): no download, pin, patch step, APK
   or patched boot artifact. Stock boot only. Launcher ROOT pill, Magisk
   quick action and all root-gated actions removed (RNDIS toggle, Game
   Boost persistence, shell reboot/poweroff, System UI restart);
   diagnostics export reimplemented with normal Android APIs.
   `rg28xx-recovery.sh` and `rg28xx-usb-network.sh` are deleted; the
   performance script keeps only the boot-time balanced profile.
5. **Workflow**: alpha.7 names/tags; the step that force-retagged and
   clobber-replaced a fixed release in place is removed — the workflow
   uploads a 14-day run artifact only.
6. **Own kernel/DTB audit**: the kernel is built from the pinned Orange
   Pi H700 4.9 source with the H700 Android defconfig plus the repo's
   RG28XX config forcing, the repo-authored RG28XX panel driver, and a
   DTB compiled from the RG28XX DTS (Knulli's decompiled stock
   boot_package DTS + repo patches 0004). The same DTB goes into the
   Android boot image and the U-Boot sunxi package, and the build asserts
   board identity, panel values and PMIC nodes in the compiled DTB.
   Still donor-derived: the Android userspace (system/vendor/product
   from RG34XX SP V43) and the GPT layout; boot0/U-Boot/battery artwork
   come from the RG28XX stock image (board-native).

## Known gap: AXP2202 power

The DTS carries the complete AXP2202 node (twi5 @0x34, all regulators,
battery + USB power supplies, PEK), but the pinned public kernel tree
contains no AXP2202 driver: `drivers/mfd/axp2101-i2c.c` has no
`x-powers,axp2202` match, its regulator description covers the AXP2101
rail/register map (dcdc5/dldo, no CLDO) which differs from the AXP2202,
and there is no axp2202 battery/USB power-supply driver in the tree.
Force-matching the 2101 map onto the 2202 was rejected as unsafe for a
power chip. Consequences for alpha.7: battery percentage/charging state
will still not report, codec avcc (`axp2202-cldo1`) and other PMIC
regulator supplies remain dummy, and unplugged operation is unproven.
Path to native: vendor the AXP2202 driver family (MFD + regulator +
battery) from a public Allwinner BSP that ships it (e.g. the
YuzukiHD/TinyVision bsp tree's `axp2202_battery.c` family) as a new
kernel patch series, verifying register maps against the stock kernel's
behaviour first. That is alpha.8 work, deliberately not rushed here.
**Update (alpha.8): done on branch `fix/alpha8-axp2202` — see
ALPHA8.md.**

## Build (GitHub Actions, user dispatches)

1. GitHub → repo **Actions** tab → **Build RG28XX flashable image**.
2. **Run workflow** → "Use workflow from" → select branch
   **`fix/alpha7-display-power`** → Run.
   (The workflow is `workflow_dispatch` and checks out the selected ref,
   so it builds this branch's code; it does not hardcode `main`.)
3. Wait for both jobs (kernel, then image). Download the
   `RG28XX-Andr36oid-Android11-port-v7-<run>` artifact from the run page.
4. The artifact contains the `.img.gz`, its SHA-256, the stock boot
   image + checksum, the manifest and the verification report.

## Flash

- Spare microSD card, 16 GB or larger. Verify the `.img.gz` SHA-256
  against the artifact's `.sha256` file before flashing.
- Flash the decompressed image (or `.img.gz` directly with a tool that
  supports it), insert in TF1, connect external power, and test
  **supervised** — do not leave the device charging unattended on this
  build; the PMIC/charging path is still unmanaged by the kernel.

## Hardware test checklist (strict order)

1. **Boot logo**: RG28XX logo upright, landscape, fills the panel.
2. **Kernel text**: fbcon text landscape (not vertical columns), sharp,
   no wavy/blurred/smeared lines, full panel width used.
3. **Panel log identity** (serial/ADB once up): dmesg shows
   `fog_fj035fhd05_v1` selected; `[DISP] lcd_clk_config` requested
   pll 144 MHz / dclk 24 MHz (the "clk real" line printing double is a
   known BSP print quirk — judge by the vsync period instead: expect
   ~16.7 ms steps, ~59.7 Hz, in the HWC vsync stream).
4. **Android reaches launcher**: boot animation plays smoothly, then
   RG28XX Home appears; `getprop sys.boot_completed` returns 1.
5. **Logcat sanity**: no flood of "Ignoring duplicate VSYNC event"
   (a handful during mode changes is acceptable; thousands is the old
   bug), no keymint-service restart loop, no ComposerHal
   FAILED_TRANSACTION spam.
6. **Input**: D-pad moves focus in RG28XX Home; A launches; Start opens
   the quick panel; holding a button does not auto-repeat actions.
7. **Audio**: play a sound in RetroArch/a game — speaker works
   (still at risk: codec avcc depends on the missing PMIC regulator;
   if silent, capture dmesg lines around `sunxi_internal_codec_probe`).
8. **Battery (expected still broken)**: with power connected the device
   runs; check `dumpsys battery` — if it reports no battery, that is
   the documented AXP2202 driver gap, not a new fault. Briefly unplug
   under supervision and note behaviour; reconnect immediately if the
   device dies or glitches.
9. **Second boot**: power off, boot again; storage report shows the
   expanded userdata intact and the launcher still defaults correctly.

Report back: photos of steps 1–4, the new boot report + logcat, and the
results of steps 7–8.
