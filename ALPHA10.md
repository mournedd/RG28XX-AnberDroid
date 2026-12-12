# Alpha.10 — acin GPIO cell count, and the real display clock fault

Alpha.10 responds to the first hardware test of the alpha.9 build
(Actions run #32, 2026-12-12; boot report
`RG34XXSP-ANDROID-BOOT-REPORT-d3af1734.txt`, logcat
`RG34XXSP-ANDROID-LOGCAT-4f09d2e4.txt`). It fixes the two remaining
proven faults — the still-dead AXP2202 acin/vbus-det chain and the
display pixel clock — and deliberately does **not** change the Android
rotation value, for reasons given in §3.

## What run #32 proved (regression baseline — do not break)

- Compact layout: `STARTUP_LAYOUT_VALID=1 … DATA_LAST=11051007` on both
  boots, no `NATIVE_HANDOFF_STOP`. The one-byte native-init patch is
  settled.
- Fuel gauge: fixed in practice. Kernel init now logs the pair
  `bat_radio:20` / `bat_vol:3768` (boot report lines 305–306); healthd
  reads `l=20 v=3783`; logcat `battery_level` rose 20 → 21 with voltage
  3788 → 3798 mV while plugged in. Charge current evidently flows.
- Audio: the codec now probes and binds
  (`sun50iw9-codec <-> 5096000.codec_plat mapping ok`) and the ALSA
  device list shows `#0: audiocodec` (boot report lines 671–672),
  replacing alpha.9's "No soundcards found". A listening test is still
  outstanding only because the display cut the test short.

## 1. ACIN chain: the GPIO specifiers are three cells short

### Symptom (new in run #32, caused by alpha.9's enable)

Boot report lines 302–312, repeated at every probe retry:

```
OF: /soc@03000000/twi@0x07081400/pmu/usb_power_supply: arguments longer than property
axp2202_usb_power: get axp_vbus_det_gpio is fail
axp2202_usb_power: failed to register axp2202-acin function
axp2202_gpio_power: get pmu_acin_det_gpio is fail
axp2202_gpio_power: axp acin init failed
```

Alpha.9 (patch 0010) set `gpio_power_supply` to `status = "okay"`. That
made `axp2202_usb_power`'s probe take the vbus-det path for the first
time: it resolves `det_acin_supply`, sees the node is now available, and
calls `axp2202_acin_vbus_det_init()`. That is where it dies — and
`axp2202_gpio_power`'s own probe dies the same way.

### Root cause

Both drivers obtain their detect pins with the standard
`of_get_named_gpio()`:

- `axp2202_usb_power.c`: `"pmu_vbus_det_gpio"` and
  `"pmu_acin_usbid_drv"` on the `usb_power_supply` node;
- `axp2202_gpio_power.c`: `"pmu_acin_det_gpio"` on the
  `gpio_power_supply` node.

In the pinned stock DTS those three properties are:

```
pmu_acin_usbid_drv = <0x4b 0x07 0x0c 0x01>;
pmu_vbus_det_gpio  = <0x4b 0x07 0x0d 0x01>;
pmu_acin_det_gpio  = <0x4b 0x07 0x0e 0x01>;
```

i.e. a phandle plus **three** argument cells. But the referenced
controller, `pinctrl@0300b000`, declares `#gpio-cells = <0x06>`, and its
xlate (`sunxi_pinctrl_gpio_of_xlate` in the pinned kernel) consumes six
arguments: port, pin, mul_sel, pull, drv_level, data. The OF phandle
parser in the pinned tree (`drivers/of/base.c`) therefore rejects each
specifier with `arguments longer than property` and
`of_get_named_gpio()` returns `-EINVAL`. In `axp2202_usb_power` that
becomes `-EPROBE_DEFER` (probe retries forever, re-logging the same
lines); in `axp2202_gpio_power` probe fails outright after registering
its supply. The acin supply can never report, which is why healthd
still shows an empty `chg=` even though charging current flows.

These three properties are the **only** short GPIO specifiers in the
tree: every other reference to the same controller in the same DTS
(gpio_keys, lcd_gpio_*, hp-det-gpio, the codec's gpio-spk, and even the
neighbouring `allen_usb_id_det`) carries the phandle plus all six
argument cells, using `0xffffffff` as the sunxi "no change" filler for
the trailing fields. The defect was inert on stock Linux because
Knulli/mainline never build these Android-BSP power drivers, so nothing
ever parsed the properties; it only became visible once alpha.8
vendored the drivers and alpha.9 enabled the node.

### Fix (patch 0011)

Pad the three specifiers to the full six-cell form, preserving stock's
port/pin/mul_sel values exactly (PG12 = usbid_drv, PG13 = vbus_det,
PG14 = acin_det) and filling pull/drv_level/data with `0xffffffff`,
the same convention the rest of the DTS uses:

```
pmu_acin_usbid_drv = <0x4b 0x07 0x0c 0x01 0xffffffff 0xffffffff 0xffffffff>;
pmu_vbus_det_gpio  = <0x4b 0x07 0x0d 0x01 0xffffffff 0xffffffff 0xffffffff>;
pmu_acin_det_gpio  = <0x4b 0x07 0x0e 0x01 0xffffffff 0xffffffff 0xffffffff>;
```

The build now asserts all three full-length specifiers in the compiled
DTB (see `scripts/build_rg28xx_kernel.sh`), and the patched-DTS hash
moves to `3ab4996f…` (stock + 0004 + 0010 + 0011, reproduced locally).

Expected observables in the next boot report: **none** of the five
error lines above; `axp2202_gpio_probe finish` from the gpio driver;
and healthd reporting a real charger type (`chg=u` or `chg=a`) while
plugged in instead of `chg=`.

Honest limit: whether PG13/PG14 are the electrically correct detect
pins is stock's own claim, preserved verbatim — this fix only makes
the specifiers parseable, which is the fault the logs prove. If the
lines vanish but `chg=` stays empty, the next suspect is the pin
assignment itself, and that will be visible precisely because the
parse errors are gone.

## 2. Display: the pixel clock has been doubled all along

### Symptom

Every build so far (alpha.4, alpha.6 with wrong timings, alpha.7/9
with exact stock timings) shows the same soft, wavy, interleaved
picture, from the kernel console through the Android boot animation
(run #32 logcat: `SurfaceFlinger: Enter boot animation` over the same
corrupt scanout). The user cut the run #32 test short because of it.
Porch/timing changes never altered the fault — because timings were
never the primary fault.

### Root cause (high confidence)

The run #32 boot report, like every log before it, contains:

```
[DISP] lcd_clk_config,line:665:
disp 0, clk: pll(144000000),clk(144000000),dclk(24000000) dsi_rate(144000000)
     clk real:pll(288000000),clk(288000000),dclk(48000000) dsi_rate(0)
```

Mechanism, verified against the pinned kernel source
(Orange Pi tree @ `0cd0547e`):

1. For `CONFIG_ARCH_SUN50IW9=y` the DE low-level directory compiled is
   `lowlevel_v33x`, and its `disp_al_lcd_get_clk_info()`
   (`disp_al_tcon.c`) has a fixed clock table whose RGB row is
   `{LCD_IF_HV, tcon_div=6, lcd_div=1, dsi_div=1, dsi_rate=0}`.
2. `lcd_clk_config()` (`de/disp_lcd.c`) therefore requests
   PLL = dclk × tcon_div × lcd_div = 24 MHz × 6 × 1 = **144 MHz**.
3. The `pll_video0x4` factor table starts at **288 MHz** (a documented
   PLL stability floor; the table is not to be extended below it), so
   the clock framework silently rounds the request up to 288 MHz.
4. DISP divides what it actually got by the same fixed 6, so the TCON
   runs at a **real dclk of 48 MHz** — exactly what the log's
   `clk real` line has been honestly reporting all along.

With the stock totals (ht 586 × vt 686) that is a refresh of
48 MHz / (586 × 686) = **119.4 Hz**, against a design point of
24 MHz / (586 × 686) = 59.7 Hz. The ST7701 has no framebuffer RAM — it
displays the RGB stream in real time — and panels of its class are
rated for PCLK up to roughly 30 MHz. Driven at double rate, its line
sampling slips against the stream: soft, wavy, interleaved, rather
than cleanly shifted. The identical fault is documented on the
sibling RG34XX-H (same H700/sun50iw9 BSP), where the refresh was
measured on-device at ~106.5 Hz with `pll_video0x4: 288000000` read
back from `/sys` (muOS community investigation; full sourcing in the
alpha.10 research notes).

This supersedes ALPHA7.md's reading of the same log line as a "known
BSP print quirk": the sibling-device measurements (an on-device
refresh measurement plus clock readbacks) show the doubled values
are real, and the arithmetic matches our log and DTS exactly. It also
explains the project history — alpha.6's porch values and alpha.7's
stock values were both still clocked at 48 MHz real, so the dominant
fault masked the difference between them.

Checked and ruled out (do not re-litigate): the panel init stream in
`kernel/panel/rg28xx_panel.c` matches mainline's logic-analyser-captured
RG28XX ST7701 sequence in MADCTL, both gammas and the full GIP bank;
the panel is native portrait 480×640 and our framebuffer geometry
(480×640, stride 1920, virtual 480×1280) is correct; `lcd_hv_if = 0`
(parallel, no serial even/odd-line sequencing); the U-Boot framebuffer
handoff is not implicated (a boot with `Fb_copy_boot_fb: no boot_fb0`
was equally corrupt).

### Fix (patch 0012, research fix 1a)

Set `lcd_div = 2` for the `LCD_IF_HV` row of the clk_tbl in
`drivers/video/fbdev/sunxi/disp2/disp/de/lowlevel_v33x/disp_al_tcon.c`
(the non-FPGA table; the FPGA-platform table in the same function is a
different platform and is untouched):

```c
{LCD_IF_HV, 6, 2, 1, 0},
```

The PLL request becomes 24 × 6 × 2 = **288 MHz — exactly the table
minimum, so no rounding**; the TCON clock lands at 288 / 2 = 144 MHz
and the pixel clock at 144 / 6 = **24 MHz, as designed**. DTS totals
are untouched, the PLL table is not extended, and the change is
scoped to the HV row: the CPU, LVDS and DSI rows keep their own
dividers, and HDMI uses a separate clock path.

Expected observable in the next boot: the `lcd_clk_config` warning
either disappears entirely (requested == real, so there is nothing to
warn about) or prints the success signature
`clk real: pll(288000000), clk(144000000), dclk(24000000)` — and the
picture is sharp and stable at ~59.7 Hz from console through launcher.

Fallback, documented but **not** implemented (only for use if 1a ever
proves inapplicable): embrace the doubled clock and restore the frame
rate in blanking — `lcd_dclk_freq = 48`, `lcd_ht = 1172` — the pattern
used on the RG34XX-H. It leaves the panel receiving 48 MHz PCLK during
active video, above its class rating, so 1a is strictly preferred.

Deferred, deliberately: DCLK phase (`lcd_hv_clk_phase`) can cause
horizontal softness/colour fringing, but at 48 MHz the pixel period is
halved (41.7 ns → 20.8 ns), so phase cannot be judged until the clock
is correct. `lcd_frm` affects only colour depth dithering (grain/
banding), never geometry. Neither is changed here.

## 3. Rotation: unchanged at 270 — one photo decides

`ro.sf.hwrotation=270` is this project's own choice in
`scripts/rg28xx_image.py`; it was never read from the donor (the
donor's panel is landscape-native 720×480 and needs no quarter-turn at
all), and no log can prove whether 90 or 270 is the upright value for
this panel's scan direction. Changing it now, blind, would be a coin
flip stacked on top of the clock fix — and a 119 Hz picture is hard to
judge for orientation anyway. So this build keeps 270, the clock fix
lands alone, and the next test decides rotation with **one photo of
the Android launcher**:

- **Launcher is landscape but upside-down** → flip
  `ro.sf.hwrotation` 270 → 90 in `scripts/rg28xx_image.py` (and the
  matching assertion in `scripts/verify_rg28xx_image.py`). One value.
- **Launcher is sideways (portrait content while held landscape)** →
  the quarter-turn is not being consumed at all. On-device, check
  `getprop ro.sf.hwrotation` and
  `getprop ro.surface_flinger.primary_display_orientation` plus
  `dumpsys SurfaceFlinger`; set whichever property this HWC stack
  actually reads.
- **Console or boot logo orientation is not evidence either way**:
  rotation on this device is per-stage software, the kernel console
  is portrait on stock Linux too, and the bootlogo/battery artwork
  rotations (180°) are pre-rotated assets for their own stages.

## 4. Retest checklist (next build)

1. Boot report contains `STARTUP_LAYOUT_VALID=1` and no
   `NATIVE_HANDOFF_STOP` (compact regression check).
2. Boot report contains **none** of: `arguments longer than property`,
   `get axp_vbus_det_gpio is fail`, `failed to register
   axp2202-acin function`, `axp acin init failed`; healthd shows a
   non-empty `chg=` while plugged in.
3. The `lcd_clk_config` line is absent, or shows real
   `dclk(24000000)` with `clk(144000000)`.
4. Photograph console, boot animation and launcher: picture sharp and
   stable at every stage; launcher photo decides §3.
5. First listening test: any audio output (alpha.9's codec fix has
   still never been heard).
6. Gauge sanity re-check: `bat_radio:`/`bat_vol:` pair and a sane
   percentage in Android.

## 5. Changes in this round

- `kernel/patches/0011-rg28xx-alpha10-acin-gpio-cells.patch` (new):
  six-cell PMU GPIO specifiers in the RG28XX DTS.
- `kernel/patches/0012-rg28xx-alpha10-disp-hv-lcd-div.patch` (new):
  `lcd_div = 2` for `LCD_IF_HV` in the v33x DISP clock table.
- `scripts/build_rg28xx_kernel.sh`: applies 0011/0012, updated
  patched-DTS hash, compiled-DTB assertions for the three specifiers.
- `scripts/rg28xx_image.py`: validate-tree coverage for both patches
  and this document.
- Host verification: patch series reproduced locally from the pinned
  stock DTS (SHA `0f40677f…`): stock + 0004 + 0010 + 0011 →
  `3ab4996f…`; patch 0012 dry-runs clean against the pinned kernel
  file; the build script's compiled-DTB assertion block passes
  against the patched DTS; full host test suite green.

Nothing here is merged and no Actions build has been dispatched for
alpha.10; display, acin reporting and rotation all remain unproven
until the next hardware test.
