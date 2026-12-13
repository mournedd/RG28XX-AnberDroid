# Alpha.14 — the true stock timing set: alpha.13 rejected, the bootloader's own values adopted

## 0. Run #37 verdict: alpha.13 is rejected on hardware evidence

Run #37 (GitHub Actions 49045406538, `main` @ `9a427c0`, image
SHA256 `7ee74ab49987e44ab7c083d128e6431fbf96b657a029dadf333ca14f43a418eb`)
did exactly what alpha.13 designed: the boot report's self-report
reads `rg28xx dclk check: tcon_clk(288000000) / tcon_div(13) =
dclk(22153846), target(22000000)`. The picture nevertheless got
**worse**, per the user's video and photo of 2026-12-13:

- The bootlogo renders as **two side-by-side copies** (run #36,
  with the old file, it was two stacked copies).
- The Android boot animation tiles **2x2**.
- The final photo shows a mostly-dark screen with two bright
  blobs — the doubled logo's bright elements and nothing else.
- The picture remains wavy/blurry wherever it can be judged.

The run #37 logcat is short (2115 lines; the battery was at 0% —
`healthd: battery l=0 v=3416 chg=u` — and the user kept the
device plugged in while it charged), so Android-stage evidence is
thin: the capture ends at the boot animation and never reaches
`BOOT_COMPLETED`. But the logo-stage regression is unambiguous
from the video frames, and it is enough: **the mainline timing
set is rejected.** This panel, in this BSP chain, does not want
mainline's porch structure, whatever its init stream encodes.
ALPHA13's PORCTRL inference is retired with it: the init stream
was captured on a different (mainline) stack, and on this chain
the production evidence in §2 outranks it.

## 1. The trigger: the user's observation

Rewatching the run #37 video, the user reported: *"the first boot
logo wasn't wavy or blurred — the Anbernic one was."* Identifying
the two logos from the assets and the video frames:

- **Stage 1 — the RG28XX logo** is `/BOOTLOGO.BMP` from the
  boot-resource partition (this port's own artwork). U-Boot
  displays it under the **boot_package DTB's** display config,
  and the kernel's smooth-display handoff (boot report: `smooth
  display screen:0 type:1 mode:0`; cmdline
  `disp_reserve=1228800,0x7bf23800`, a 480x640x4 reserved FB)
  keeps it on screen until Android takes over. In the run #37
  frames its copies are individually **sharp**; its defect is
  tiling, not blur.
- **Stage 2 — the ANBERNIC logo** is not a bootloader asset at
  all: it is frame 0 of the Android **boot animation** (the
  donor's animation, in our 640x480 crop), composited by Android
  under the **kernel DTB** timings. In run #37 it is wavy and
  tiles 2x2.

So the clean stage is the one configured by the bootloader's own
data, and the degraded stages are the ones configured by our
kernel DTB. That pointed at the one display configuration this
project had never actually read: the bootloader's.

## 2. What the stock image actually carries

Method: the pinned stock BaseOS 1.5.4 image was downloaded and
hash-verified against the workflow's `STOCK_IMAGE_SHA256`
(`da3cb430…`), its GPT parsed, the boot_package (a sunxi-package:
`u-boot`, `monitor`, `dtbo`, `dtb`) and the stock boot partition
extracted, and the `lcd0` nodes of **both** stock DTBs parsed
directly. Result:

| Field | Stock boot_package DTB | Stock boot.img DTB | Our pinned DTS (Knulli) = alpha.12 | Mainline (alpha.13) | muOS |
|---|---|---|---|---|---|
| `lcd_dclk_freq` | 24 | 24 | 24 | 22 | 48 |
| `lcd_ht` | **606** | **606** | 586 | 544 | 1168 |
| `lcd_hbp` | **66** | **66** | 56 | 24 | 66 |
| `lcd_hspw` | 6 | 6 | 6 | 4 | 6 |
| `lcd_vbp` | 26 | 26 | 26 | 56 | 26 |
| `lcd_vt` | 686 | 686 | 686 | 698 | 685 |
| `lcd_vspw` | 6 | 6 | 6 | 40 | 6 |
| `lcd_frm` | **1** | **1** | 0 | n/a | 1 |
| `lcd_hv_clk_phase` | 0 | 0 | 0 | n/a | 0 |
| `lcd_hv_sync_polarity` | 0 | 0 | 0 | 0 | 0 |
| refresh at 24 MHz | 57.72 Hz | 57.72 Hz | 59.71 Hz | 58.34 Hz (22.15 MHz) | 59.9 Hz |

Three facts follow:

1. **Both stock stages agree with each other on every `lcd0`
   field.** The bootloader config and Anbernic's shipping-kernel
   config are the same contract: ht 606, hbp 66, frm 1, and the
   vertical set we already ship. In the stock product the
   bootloader→kernel handoff re-times *nothing*.
2. **Our "stock" DTS was never Anbernic's.** The workflow pins
   `knulli-cfw/knulli-linux`'s **U-Boot** DTS
   (`package/boot/uboot-h700/rg28xx/boot_package/rg28xx.dts`,
   SHA256 `0f40677f…`) — a DTS written for Knulli's U-Boot in a
   different project. Its ht 586 / hbp 56 / frm 0 differ from
   both real stock DTBs. ALPHA13 §1's claim that our lcd0 fields
   were "byte-identical across the stock BaseOS DTB" was wrong:
   no stock DTB had ever been parsed; the claim rested on the
   Knulli file's reputation. This round parsed them.
3. **The values are not new to this project — they were removed
   once already.** The alpha.6-era patch 0002 carried exactly
   ht 606 / hbp 66 / frm 1. Alpha.7 removed it on two grounds:
   that the values were "not the stock RG28XX timings" (the same
   unparsed-stock assumption, inverted) and that the alpha.6
   log's 17.33 ms vsync period proved the 606 total produced the
   unstable picture. 17.33 ms is 57.7 Hz — precisely the stock
   set's designed refresh. The period was a *consequence* of the
   stock timings, not a symptom, and it is recorded here so the
   loop does not close a third time. muOS independently
   corroborates hbp 66 / frm 1.

## 3. The alpha.14 build: one coherent contract

- **DTS patch 0021** (`lcd0` node): `lcd_hbp` 56 → **66**
  (`0x38` → `0x42`), `lcd_ht` 586 → **606** (`0x24a` → `0x25e`),
  `lcd_frm` 0 → **1**. Nothing else in `lcd0` moves — the
  vertical set, sync widths, polarity and `lcd_hv_clk_phase`
  already match both stock DTBs field for field.
- **Kernel patches 0019/0020 are no longer applied** (they stay
  in `kernel/patches/` as the record of the rejected
  experiment). Patch 0018 stays: `tcon_div` 12, so at
  `lcd_dclk_freq` 24 the pixel clock is a true 24 MHz
  (24 x 12 = 288, an exact PLL table rate) and the 0013
  self-report returns to run #36's line:
  `tcon_clk(288000000) / tcon_div(12) = dclk(24000000), target(24000000)`.
  Refresh is the stock 57.72 Hz.
- The kernel timing contract is now **identical, field for
  field, to the one the stock product uses in both of its
  stages** — including at the reserved-FB handoff, which
  re-times nothing, exactly as on the stock firmware.

Chain verification, re-derived locally from the pinned source
(SHA256 `0f40677f…`): applying 0004 + 0010 + 0011 + 0014 + 0015
reproduces the alpha.12 contract exactly,
`b8d6ebd8e769dcd549185ae1dd9df7f6b282f20443896cb2dc2177d151d0bd93`;
applying 0021 on top gives the alpha.14 contract,
`6edbbd20735cf651b86d9a6dbe4263701e5c8b5eed406dc566cb591bd3bf994f`,
which is now `EXPECTED_DTS_SHA256`. The compiled-DTB assertions
in `build_rg28xx_kernel.sh` are updated to match (hbp `0x42`,
ht `0x25e`, frm 1, dclk `0x18`, the rest stock).

## 4. The alternative not shipped, and why

The original design for this round was: revert to the alpha.12
contract verbatim and flip `lcd_hv_clk_phase` 0 → 1 as a
single-variable A/B against run #36. It is **not** the shipped
build, for three reasons:

1. The phase hypothesis has no supporting source. Every
   known-good configuration for this panel — both stock DTBs,
   the Knulli DTS, muOS — uses `lcd_hv_clk_phase` 0. The basis
   for flipping it was generic (wrong-edge sampling is a *class*
   of fault that can soften a picture), never evidence about
   this panel.
2. The stock set has production evidence on this exact panel in
   both boot stages and in the shipping kernel, and has never
   been tried in ours. It outranks a speculative single-bit
   flip.
3. Adopting it also removes the bootloader↔kernel timing
   discontinuity at the reserved-FB handoff, which §5
   identifies as the tiling mechanism. The phase flip cannot
   touch that.

The flip is deferred, not discarded: if the picture is still
soft on the stock set, `lcd_hv_clk_phase` 0 → 1 becomes the next
build's only change, A/B against *this* build's stock baseline
— a cleaner baseline than run #36's non-stock one.

## 5. Bootlogo / reserved-FB tiling: root cause

**The file is exonerated.** The stock `/BOOTLOGO.BMP`, extracted
from the BaseOS image's boot-resource in this round, is 480x640,
24-bit, BI_RGB, 921,654 bytes — geometry-identical to the
alpha.13 asset we already install (same size to the byte; the
FAT listings of the stock and shipped boot-resources match file
for file). No asset change is made or needed. The battery set is
likewise untouched: `/BAT/BATTERY.BMP` stays stock-identical,
proven upright in run #36's charger screen.

**The tiling tracks the kernel timing set, not the file or the
bootloader.** Across the two runs that bracket it:

- Run #36 — kernel totals 586/686 (div 12), bootlogo file
  640x480/32-bit: bootlogo doubled **vertically**; the Android
  stage was geometrically **correct** (single full-frame
  launcher, `BOOT_COMPLETED` posted).
- Run #37 — kernel totals 544/698 (div 13), bootlogo file
  480x640/24-bit (stock format): bootlogo doubled
  **horizontally**; the boot animation tiled **2x2**.

Boot0, U-Boot, the boot_package and the boot-resource (apart
from the BMP itself) are byte-identical across both runs, and
the animation asset is the same file in both. The only display
variable that changed is the kernel DTB timing set — so both
tilings are properties of the kernel stage: **(a)** U-Boot's own
display is not implicated (it is stock and unmodified, and per
the user's observation its stage is the clean one); **(b)** the
doubling lives in the reserved-FB smooth handoff, which re-times
the TCON under a framebuffer the bootloader wrote, and in the
Android FB path that inherits the same re-timed scanout. In the
stock product this cannot happen, because both stages carry
identical `lcd0` values and the handoff re-times nothing.

**Fix delivered:** the timing adoption in §3, which makes our
handoff stock-identical. Expected result on the next test: the
logo renders exactly once, as it does on the stock product; the
boot animation and launcher return to run #36's correct single
full frame — now on the stock porch structure and refresh.

## 6. What did not change

The regression baseline is untouched and still asserted: the
compact layout and native-init patch, the battery gauge fix,
the alpha.12 profiles fix (no `ProfileManagerService` crash),
ORIENTATION_270 and the density props, the boot-log overlay
patch, the ACIN revert and driver hardening, the codec
bindings, the AXP2202 charge contract (4100 mV / 1500 mA /
3000 mAh), the 640x480 boot animation, the stock battery
artwork, and the bootlogo asset itself. `lcd_hv_clk_phase`
stays 0 (§4), sync polarity stays 0, the panel init stream is
untouched.

## 7. Test protocol for the next build

**Charge the battery first.** Run #37's capture was starved at
0% and its logcat ends at the boot animation; this test needs a
charged battery to produce a full capture. Keep the device on
external power, hands off for at least 5 minutes, and capture:

1. **A boot video** — the logo stage should show a **single**
   centred RG28XX logo, followed by the ANBERNIC boot animation
   full-frame, then the launcher.
2. **A photo of the launcher.**
3. **A close-up photo of on-screen text** — the sharpness
   evidence; a whole-screen photo cannot settle it.
4. **Boot report + logcat** via the launcher's EXPORT
   DIAGNOSTICS, as before.

Pass signatures in the logs:
`rg28xx dclk check: tcon_clk(288000000) / tcon_div(12) =
dclk(24000000), target(24000000)`; `BOOT_COMPLETED` posted with
a single `system_server` lifetime; `STARTUP_LAYOUT_VALID=1`;
`chg=u` while plugged in. Pass on the screen: single logo,
full-frame launcher, sharp text edges in the close-up. If the
geometry is right but softness remains, the follow-up is the
`lcd_hv_clk_phase` flip alone (§4), not another wholesale
change.
