# Alpha.13 — panel/timing forensic round: mainline ST7701 timings + vendor-format bootlogo

## 0. Milestone first: the port works

Run #36 (GitHub Actions 49038265250, `main` @ `95f1f78`, image
SHA256 `849bd048ab49c25d56b3c697060a255bb25dc789be315221d00d403ef24fc3a8`)
is the first build that boots all the way to a working launcher on
real RG28XX hardware. From the user's own boot report, logcat,
photos and video of 2026-12-12/13:

- `BOOT_COMPLETED` is posted; there is exactly one `system_server`
  lifetime and **no** `ProfileManagerService` crash (alpha.12's fix
  holds on hardware).
- The alpha.11 clock self-report reads
  `rg28xx dclk check: tcon_clk(288000000) / tcon_div(12) = dclk(24000000), target(24000000)`
  — the true 24 MHz pixel clock, proven from the log.
- The launcher (RG28XXHome) runs: photos show the clock, app tiles
  and a working low-battery toast ("Battery 15%") that matches the
  healthd reading (`l=15`) in the same capture. Rotation is
  upright landscape, charging registers (`chg=u`), the boot-log
  overlay is gone, and the compact layout is proven again
  (`STARTUP_LAYOUT_VALID=1`).

So alpha.12's acceptance criteria 1, 3 and 4 are met. What remains
is criterion 2's second half: **picture quality**. The user reports
the Android picture is still wavy/blurry and does not fill the
screen fully, and the pre-Android Anbernic bootlogo renders
**doubled vertically** (two stacked logos in a single frame, per
the video). Alpha.13 is a picture-quality round only; nothing else
about the system changes.

## 1. The full HV contract comparison

Method: every display-relevant field was dumped from our compiled
DTB/DTS and tabulated against every known-good source for this
exact panel (Sitronix ST7701, `fog_fj035fhd05_v1`, 480x640 RGB).
One semantic fact drives the whole comparison, proven from the
pinned BSP source (`disp2/disp/de/lowlevel_v33x/disp_al_tcon.c`,
lines 610-613): **BSP porch fields include the sync width** —
`lcd_hbp = hor_sync_time + hor_back_porch`, `lcd_vbp =
ver_sync_time + ver_back_porch` — and the front porch is the
remainder (`ht - x - hbp`, `vt - y - vbp`). All values below are
shown as shipped (BSP form), with the DRM decomposition alongside.

| Field | Ours = stock BSP DTS = Knulli uboot DTS | Mainline `rg28xx_mode` (DRM) → BSP form | muOS RG28XX |
|---|---|---|---|
| pixel clock | 24 MHz | 22.325 MHz → `lcd_dclk_freq` 22 | 48 MHz |
| `lcd_ht` | 586 | 544 | 1168 |
| `lcd_hbp` (BSP) | 56 (= SW 6 + BP 50) | 24 (= SW 4 + BP 20) | 66 |
| `lcd_hspw` | 6 | 4 | 6 |
| horizontal front porch (remainder) | 50 | 40 | 616 |
| `lcd_vt` | 686 | 698 | 685 |
| `lcd_vbp` (BSP) | 26 (= SW 6 + BP 20) | 56 (= SW 40 + BP 16) | 26 |
| `lcd_vspw` | 6 | 40 | 6 |
| vertical front porch (remainder) | 20 | 2 | 19 |
| refresh at totals | 59.7 Hz | 58.79 Hz | 59.9 Hz |
| `lcd_frm` | 0 | n/a | **1** |
| `lcd_hv_clk_phase` | 0 | n/a (DCLK phase fixed in TCON) | 0 |
| `lcd_hv_sync_polarity` | 0 | NHSYNC\|NVSYNC → BSP 0 (see §2) | 0 |
| `lcd_hv_if` / `lcd_if` | 0 / 0 (RGB) | RGB DPI | 0 / 0 |
| `lcd_x` / `lcd_y` | 480 / 640 | 480 / 640 | 480 / 640 |
| `lcd_gamma_en` / `lcd_cmap_en` | 0 / 0 | n/a | 0 / 0 |
| physical size in DTS | 150x94 mm (wrong, harmless: Android uses density props) | 44x58 mm | 150x94 mm |

Sources: our DTS is byte-identical in its `lcd0` fields across the
stock BaseOS DTB, the shipped DTB and the pinned Knulli uboot DTS.
The mainline column is verified from the driver source itself
(§3). muOS ships an Option-A-style compensation (48 MHz against
doubled totals) with `lcd_frm=1`.

### Differences ranked by plausibility

For **blur/waviness** (a sampling/phase class of fault — the
panel's source drivers sample the RGB data stream against these
timings):

1. **The whole porch/total structure.** Ours and mainline differ
   in every timing field, most extremely in the vertical sync
   width (6 vs 40) and the vertical front porch (20 vs 2). These
   are not rounding differences; they describe two different
   waveforms for the same panel.
2. **Pixel clock 24.0 vs 22.325 MHz** (+7.5%). At the stock totals
   both give ~59 Hz, so this is not a refresh problem — but the
   panel's internal timing expectations are anchored to its
   designed clock (see §2's PORCTRL evidence).
3. `lcd_hv_clk_phase` — 0 in ours, stock and muOS. Mainline gives
   no alternative value for this panel. Kept at 0 deliberately
   (§4); it is the documented next single-variable test.
4. `lcd_frm` — muOS uses 1, stock/ours use 0. FRM dithers colour
   depth; it does not explain geometric softness, and stock ships
   0 on hardware that is reported sharp. Not adopted.

For **offset / not filling the screen**:

- The TCON has no offset registers in play, and SurfaceFlinger
  already reports the full 640x480 landscape surface on run #36.
  A porch-structure mismatch shifts where the panel's own gate/
  source drivers place the active window relative to the data
  stream, which presents exactly as margins/offset. No separate
  "offset" field exists to fix; the timing set is the fix.
- The panel-side window was ruled out as a cause (§2): neither
  init stream programs CASET/RASET, so the panel scans its full
  480x640 area in both stacks.

An honest counter-consideration: the stock/Knulli BSP stacks are
reported sharp with the stock values above. But those values were
tuned for Anbernic's lichee kernel build; our Orange Pi 4.9 tree
has already produced two display surprises the stock values could
not explain (the clk_tbl divider semantics of alpha.10/11/12 and
the `lcd_div` no-op). "Stock values" are therefore not
self-validating in our tree, and §2 provides positive evidence —
from the panel itself — for the mainline structure.

## 2. Panel init stream: window, PORCTRL, and the byte diff

Our shipped stream (`kernel/panel/rg28xx_panel.c`, the
`fog_fj035fhd05_v1` sequence) was decoded word-by-word and compared
against the stream mainline's driver computes for this panel
(`panel-sitronix-st7701.c`: `rg28xx_desc` + `rg28xx_gip_sequence` +
the generic init path).

- **No CASET (0x2A) / RASET (0x2B) in either stream.** The panel's
  column/page window is its full native 480x640 in both stacks, so
  the init stream cannot explain the not-filling symptom.
- **PORCTRL (0xB2) agrees with mainline, not with our TCON.** Our
  stream sends {0x10, 0x02} = VBP 16, VFP 2 — exactly mainline's
  vertical structure. The BSP TCON values we ship encode VBP 20 /
  VFP 20 (BSP vbp 26 incl. sync 6). In other words, the
  panel-vendor capture burned into our own init stream already
  assumes the mainline porch structure, while our TCON is
  programmed with a different one. This is the single strongest
  piece of evidence in this round.
- Everything else matches: LNESET from vdisplay, both gamma
  tables byte-exact, VRHS 0x65 (4.8 V), VCOM 0x71 (1.5125 V),
  VGLS, PWCTLR2, SPD1/SPD2, MIPISET1, and the full GIP E0-EF
  block.
- Three byte-level deviations, none of them window/timing fields,
  recorded for completeness and **not** changed in this round
  (changing them would stack a second experiment): C2 byte0 ours
  0x07 vs computed 0x37 (RTNI agrees; the "ones" bits [5:4] are
  unset), BK1 B2 ours 0x87 vs computed 0x07, BK1 B7 ours 0x85 vs
  computed 0x40 (op-bias decode differs). We also send a trailing
  TEON (0x35) that mainline does not; harmless.
- BaseOS's panel survey corroborates the shape of the stock
  system: stock firmware initialises this panel from U-Boot
  (driver name `fog_fj035fhd05_v1`), with no kernel panel driver
  involved on the stock Linux image.

## 3. What the authoritative sources say (user pointers)

Three sources the user pointed at during this round, and what each
actually yielded:

1. **ROCKNIX distribution `next` branch, H700 DTS directory**
   (user pointer). The RG28XX leaf DTS
   (`sun50i-h700-anbernic-rg28xx.dts`) contains no timings at all:
   it includes the RG35XX-Plus base and only sets the panel
   compatible `anbernic,rg28xx-panel` and `rotation = <270>`
   (which agrees with our SurfaceFlinger orientation). The
   timings live in ROCKNIX's downstream kernel panel driver.
   Caveat, stated plainly: ROCKNIX's H700 line now builds on
   kernel 7.3.5 with a mainline-style DRM stack; its values do
   not transfer 1:1 to our 4.9 BSP `lcd_*` fields. What transfers
   is the corroboration that the panel is the mainline ST7701
   RG28XX panel and that 270 is the ecosystem's rotation for it.
2. **LKDDb entry for `DRM_PANEL_SITRONIX_ST7701`** (user pointer).
   Used as an index into the authoritative source, which was then
   read directly: torvalds/linux `drivers/gpu/drm/panel/panel-sitronix-st7701.c`.
   LKDDb independently indexes `anbernic,rg28xx-panel` as an OF
   compatible of this driver. From the source itself:
   `rg28xx_mode` = clock 22325 kHz, 480 + FP40 + SW4 + BP20 = 544
   horizontal, 640 + FP2 + SW40 + BP16 = 698 vertical, flags
   NHSYNC|NVSYNC, 44x58 mm; `rg28xx_desc` carries the init
   parameters compared in §2. On polarity: mainline's RGB path
   sets TCON0_IO_POL bit 24/25 only for positive-sync modes, so
   NHSYNC|NVSYNC programs the same register value as BSP
   `lcd_hv_sync_polarity = 0` — **polarity already agrees** and is
   not a difference, despite appearing as one in DRM flag form.
3. **LPF970915/H700Android ("ROC OS")** (user pointer). An
   Android 10 H700 effort (Allwinner "softwinner"/cupid BSP,
   DE30 + HWC2) with real hardware testing on the RG SP and
   RG35XX H; its RG28XX support is listed but, by its own docs,
   not display-verified (its boot-selector spec says the 28XX
   "still needs an independent rotation path"). It contains no
   RG28XX panel timings or ST7701 stream. Its value here is
   Android-side corroboration: its Allwinner display-config JSON
   uses the same defaults our donor config inherited
   (DpiX/Y 160, BandwidthLimited 338800), confirming those are
   generic Allwinner defaults rather than donor-panel tuning —
   and our shipped config already overrides them correctly
   (480x640 framebuffer, override off, density 280). Its README
   also records a display build rejected after a physical
   regression — a useful reminder, heeded in §5, that display
   changes are only proven on hardware. Provenance: unknown
   author; treated as leads/corroboration only, never as ground
   truth, and nothing in the chosen set comes from it.

## 4. The chosen set (one coherent change)

Adopt the mainline timing set wholesale, expressed in BSP fields,
because it is the only other complete known-good set for this
exact panel and because the panel's own PORCTRL (§2) already
encodes its vertical structure. Two patches:

- **DTS patch 0020** (`lcd0` node):
  `lcd_dclk_freq` 24 → **22**, `lcd_ht` 586 → **544**,
  `lcd_hbp` 56 → **24**, `lcd_hspw` 6 → **4**,
  `lcd_vt` 686 → **698**, `lcd_vbp` 26 → **56**,
  `lcd_vspw` 6 → **40**. (Front porches become the remainders:
  HFP 40, VFP 2, matching mainline exactly.)
  New patched-DTS SHA256:
  `7b92fe811ecd9a86dd9b5adb61df14499c499c0099b5f1a8556627a0acb3c99b`
  (chain 0004 + 0010 + 0011 + 0014 + 0015 + 0020 over the pinned
  Knulli source, whose own hash is unchanged).
- **Kernel patch 0019**: clk_tbl HV row `tcon_div` 12 → **13**
  (applied after 0018). Arithmetic: the request is
  22 x 13 = 286 MHz, which the PLL table rounds to its 288 MHz
  floor, so the real pixel clock is 288/13 = **22.154 MHz** — the
  closest this clock tree can produce to mainline's 22.325 MHz
  (div 12 would give 24.0 MHz, +7.5%). Refresh becomes
  22.154 MHz / (544 x 698) = **58.34 Hz** (mainline: 58.79 Hz).
  The 0013 self-report stays honest and will print
  `tcon_clk(288000000) / tcon_div(13) = dclk(22153846), target(22000000)`;
  that 0.7% quantisation gap is expected — it is the PLL table's
  floor, not a misconfiguration.

The compiled-DTB assertions in `build_rg28xx_kernel.sh` are
updated to the new contract (all seven changed fields; the rest
of the display contract is unchanged and still asserted).

### Deliberately NOT changed

- **`lcd_hv_clk_phase` stays 0.** No working source gives a
  different value for this panel, and flipping it blind would
  stack a second experiment on top of the timing set. If the
  picture is still soft with the mainline timings proven in the
  log, clk_phase is the next single-variable test.
- **Sync polarity stays 0** — it already equals mainline's
  NHSYNC|NVSYNC (§3.2).
- **The panel init stream is untouched**, including the three
  byte deviations in §2 (none is a window/timing field).
- **`lcd_frm` stays 0** (stock; muOS's 1 is a colour-depth dither
  choice, not a geometry fix).
- Everything hardware-proven stays put: the compact layout and
  native-init patch, the battery gauge fix, the audiocodec
  binding, the AXP2202 charge contract, the profiles fix,
  ORIENTATION_270, the 640x480 boot animation, and the stock
  battery artwork.

## 5. Bootlogo doubling (pre-Android stage)

The video shows two complete, identical Anbernic logos stacked in
a single frame for ~20 s, with the text clipped at the left
("NBERNIC"). ALPHA12 §5's reading (charger pre-boot + real boot,
sequentially) cannot explain two copies in one frame.

What we control, and what was wrong with it — every property of
the installed file disagreed with the vendor convention for this
device:

| Property | Ours (through alpha.12) | Vendor convention (BaseOS) |
|---|---|---|
| Dimensions | 640x480 (landscape) | **480x640** (panel scanout) |
| Bit depth | 32 bpp | 24 bpp |
| Compression | 3 (BI_BITFIELDS) | 0 (BI_RGB, uncompressed) |
| Orientation handling | install-time 180-degree rotation in `rg28xx_image.py` | artwork pre-turned in the file; no install transform |
| File size | 1,228,938 bytes | 921,654 bytes |

The vendor convention is triple-sourced from pvaibhav/BaseOS,
which runs on this exact device and boot chain: `devices.json`
gives the RG28XX profile as `bootlogo_width: 480`,
`bootlogo_height: 640`, `panel_rotation_ccw: 90`;
`tools/make-bootlogo.sh` states the generated BMP is "native
dimensions, 24bpp, uncompressed BMP, pre-turned" and "the same
convention as the vendor's own bootlogo"; `docs/04-boot-splash.md`
confirms the bootloader shows the file from the boot partition
before the kernel starts. A 640-wide, bitfield-compressed file in
a bootloader whose framebuffer is 480 wide is precisely the kind
of input that produces wrapped/repeated, clipped output; the
exact raster pathology inside the closed bootloader cannot be
derived from outside, and this document does not pretend
otherwise.

**Fix (this round):** `assets/boot/rg28xx-anberdroid-bootlogo.bmp`
is re-authored from the port's own PNG artwork, rotated 90
degrees counter-clockwise (the BaseOS pre-turn for this panel)
into a 480x640, 24-bit, uncompressed, bottom-up BMP — 921,654
bytes, byte-for-byte the vendor file size. `rg28xx_image.py` now
validates 480x640/24-bit and installs the file **as-is**;
`bootlogo_rotation_degrees` becomes 0. If the hardware test shows
the new logo upside-down (the one property no document can settle
for our artwork), the fallback is a one-line change: author the
asset with the clockwise pre-turn instead.

What is **not** ours to change: the bootloader itself (stock
boot0/U-Boot from the BaseOS image) and its two-stage logo
behaviour (charger pre-boot + real boot). With a conforming file
each stage should show one centred logo; two sequential showings
remain stock behaviour, two simultaneous copies should not
survive.

## 6. Test protocol for the next build

Flash the alpha.13 image to the spare card (Recovery Utility,
`.bin` rename as before) and capture:

1. **Boot report + logcat** via the launcher's EXPORT DIAGNOSTICS,
   as before. Expected new clock line:
   `rg28xx dclk check: tcon_clk(288000000) / tcon_div(13) = dclk(22153846), target(22000000)`.
   `BOOT_COMPLETED` must post with a single `system_server`
   lifetime (no regression of the alpha.12 fix).
2. **A photo of the launcher**, device in landscape, screen
   filling the frame.
3. **A close-up photo of on-screen text** (e.g. the clock digits
   or a settings list) — this is the sharpness evidence; a
   whole-screen photo cannot settle it.
4. **A short video or photo of the bootlogo stage.**

Pass criteria: text edges sharp in the close-up (no shimmer/ghost
columns), the launcher image fills the panel edge-to-edge with no
offset margins, and the bootlogo appears as a **single** centred
logo. If the picture is still soft but the geometry is right,
the follow-up is the single-variable `lcd_hv_clk_phase` test
noted in §4 — not another wholesale change. A screencap
(`screencap` via diagnostics, if available) alongside the photo
would further separate scanout problems from composition
problems: a clean screencap with a soft photo means the panel
path; a soft screencap means Android composition.
