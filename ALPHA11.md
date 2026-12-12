# Alpha.11 — display clock endgame, real Android 11 rotation, clean boot, ACIN closed

Branch `fix/alpha11-display-clock`, on top of `main` @ `9f860f2`
(alpha.10 / PR #7). Evidence base: run #33 boot report
(`RG34XXSP-ANDROID-BOOT-REPORT-31b5ce5f.txt`) and logcat
(`RG34XXSP-ANDROID-LOGCAT-52bb011a.txt`), the pinned kernel tree
(Orange Pi sun50iw9, commit `0cd0547e…`), the donor v43 image
partitions extracted and inspected directly (rootfs/appfs), both
donor DTBs, the ROCKNIX and muOS RG28XX device trees, and the
parallel research pass (`ALPHA11_RESEARCH.md`, seven angles,
cross-checked against the local sources — where the research and
the pinned tree disagreed in line numbers, the tree won).

## Acceptance criteria (user, 2026-12-12) — status

| # | Criterion | Alpha.11 change | Proof required from the next hardware test |
|---|---|---|---|
| 1 | Boots past the jumbled on-screen errors | Clock fix (§1) removes the garbling; boot-log overlay neutralised (§3) removes the text itself | Video: logo → animation → launcher, no striped text |
| 2 | Display AND rotation fixed | Option A timings (§1); first-ever *effective* rotation via the Android 11 SF sysprop (§2) | Photo of the launcher in landscape; `screencap` cross-check (§11) |
| 3 | Android launcher/menu visibly reached | Launcher-path audit (§6): nothing beyond display/rotation was blocking; rotation fix removes the last known blocker | Photo + `sys.boot_completed=1` in a ≥5 min capture |
| 4 | Errors kept OFF the screen | BootAnimation boot-log overlay disabled at the binary level (§3); fbcon proven absent and guarded off | Hands-off boot video with no text phase |

Regression baseline from run #33 that this round must not break
(all verified in the run #33 logs): compact layout
`STARTUP_LAYOUT_VALID=1 … DATA_LAST=11051007` on both boots, battery
gauge `bat_radio:18` / `bat_vol:3779` with healthd `l=18`, ALSA
`#0: audiocodec` present, charge contract unchanged
(4100 mV / 1500 mA / 3000 mAh, asserted in the build).

---

## 1. Display clock — the full code-path trace, and Option A

### 1.1 What run #33 proved

New log line, both boots:

```
[DISP] lcd_clk_config: disp 0, clk: pll(288000000), clk(144000000), dclk(24000000) dsi_rate(288000000)   clk real: pll(288000000), clk(288000000), dclk(48000000) dsi_rate(0)
```

Patch 0012 changed the *request* side exactly as designed
(PLL request 144→288 MHz, TCON target 144 MHz) and the real TCON
clock still came back 288 MHz, so `dclk = 288/6 = 48 MHz`,
~119 Hz refresh, identical stripes/blur on video.

### 1.2 The trace (pinned tree, file/line)

`lcd_clk_config()` — `drivers/video/fbdev/sunxi/disp2/disp/de/disp_lcd.c:580`:

1. `disp_al_lcd_get_clk_info()` fills `clk_info` from the `clk_tbl[]`
   row for the panel interface
   (`de/lowlevel_v33x/disp_al_tcon.c:55`, HV row at :77).
2. Non-DSI: `lcd_rate = dclk × tcon_div`, `pll_rate = lcd_rate × lcd_div`.
3. `clk_set_rate(clk_parent /* pll_video0x4 */, pll_rate)`, readback.
4. `lcd_rate_set = pll_rate_set / lcd_div` (pure arithmetic),
   `clk_set_rate(lcdp->clk, lcd_rate_set)`, then
   `lcd_rate_set = clk_get_rate(lcdp->clk)` — this readback is the
   printed "clk real".
5. `dclk_rate_set = lcd_rate_set / tcon_div`; the `DE_WRN` mismatch
   line prints only when request ≠ real.

`lcdp->clk` is CCU clock 18, `tcon_lcd`
(`drivers/clk/sunxi/clk-sun50iw9.c:580`). Decoding its
`SUNXI_CLK_PERIPH` row (macro field order in `clk-periph.h:187`):
mux (TCON_LCD_CFG bits 24–26) + gate only — **divider register,
shift and widths are all zero** (contrast `tcon_tv` at :582, which
has a real divider). Its init-table entry (:694) has flags **0** —
no `CLK_SET_RATE_PARENT`.

`drivers/clk/sunxi/clk-periph.c` then guarantees the observed
behaviour: `sunxi_clk_periph_recalc_rate` (:332) —
`if (!divider->reg) return parent_rate;`;
`__sunxi_clk_periph_set_rate` (:450) —
`if (!divider->reg) return 0;` (silent no-op success). So
`clk_set_rate(tcon_lcd, 144 MHz)` **cannot ever take**, at any
`lcd_div`: DISP's `lcd_div` models a CCU divider that does not exist
on sun50iw9. The only real divider in the chain is the TCON0_DCLK
hardware divider, programmed from the same `clk_tbl` row by
`tcon0_set_dclk_div()` (`de/lowlevel_v33x/tcon/de_lcd.c:1161`,
7-bit field), called from `disp_al_tcon.c:170` and `:628` with
`clk_info.tcon_div`. Nothing else re-sets the LCD clock rate
(HDMI/DE set only their own clocks; the smooth-display/Fb_copy path
touches no clocks). **Real pixel clock has been
pll_video0x4 / 6 = 288/6 = 48 MHz in every build.**

### 1.3 The shipped fix — Option A (DTS lie-and-compensate)

This is the original research "fallback 1b", promoted to primary on
the strength of the research pass: **muOS already ships this exact
trick on the RG28XX itself** (their DTS: `lcd_dclk_freq=48`,
`lcd_ht=1168`, `lcd_vt=685`, `lcd_hbp=66` ≈ 59.99 Hz), and
TheGammaSqueeze's RG34XX 60 Hz fix is the same family.

- Patch **0016** reverts 0012's `lcd_div`: `clk_tbl` HV row back to
  stock `{LCD_IF_HV, 6, 1, 1, 0}`.
- Patch **0017** (DTS): `lcd_dclk_freq` 24 → **48**,
  `lcd_ht` 586 → **1172** (2 × stock; every other timing stays
  exactly stock — hbp 56, vt 686, porches/polarities untouched).
  Request math becomes honest: 48 × 6 × 1 = 288 MHz, an exact
  pll_video0x4 table rate; the real pixel clock stays 48 MHz; the
  doubled line total restores the designed refresh:
  48 MHz / (1172 × 686) = **59.70 Hz**.
- Patch **0013** adds an unconditional `DE_WRN` self-report in
  `lcd_clk_config` (`DE_INF` never reaches the boot log):
  `rg28xx dclk check: disp 0, tcon_clk(288000000) / tcon_div(6) = dclk(48000000), target(48000000)`.

**Pass signature for the next test:** the `lcd_clk_config`
mismatch warning is *gone*, and the self-report shows
dclk == target == 48000000.

Trade-off, stated plainly: the panel is driven at a real 48 MHz
PCLK. A hard ST7701 max-DCLK figure could not be verified from a
datasheet (module specs found list typ 24 MHz, one variant
10–30 MHz), but muOS shipping 48 MHz on this exact device is strong
empirical evidence the panel tolerates it, and every RG28XX build
of this port has in fact run 48 MHz since alpha.4 with no panel
damage reported — the fault was the 119 Hz refresh, not the clock
itself.

### 1.4 Option C — prepared, not shipped (patch 0018)

`clk_tbl` HV row `{6,1,1,0}` → `{12,1,1,0}` (tcon_div 6→12) would
give a true 24 MHz pixel clock at stock totals: request
24 × 12 × 1 = 288 ✓, hardware dclk 288/12 = 24 MHz, 59.70 Hz.
The research pass flagged one unverified link — whether the BSP
programs the TCON DCLK register from `tcon_div`; **this round
verified it in the pinned tree** (`tcon0_set_dclk_div`,
`disp_al_tcon.c:170`/`:628`, `de_lcd.c:1161`), so Option C is
fully prepared as patch **0018**, present in `kernel/patches/` but
deliberately **not applied** by the builder (the host test asserts
its absence). If Option A's picture is wrong in a way that points
at the 48 MHz PCLK (research stripe hypothesis STR-1, sampling
phase), 0018 is a one-line builder change away. A and C are never
stacked.

Option B (giving `tcon_lcd` a real divider by editing its periph
row to mirror `tcon_tv`) was rejected: no surveyed tree ships it,
Allwinner's design intent is clearly "tcon_lcd = pass-through,
divide inside TCON", and it needs the most validation for the same
end state.

### 1.5 "Make your own driver" — evaluated, rejected with reasons

Per the user's suggestion, this was seriously assessed (research
angle 7, verified against the tree):

- DISP2 has **no panel-driver subsystem to write against** — no
  probe/modeset callback owned by the panel. Every realistic
  own-code change decomposes into the clock patch or the DTS
  timings above.
- Mainline's `panel-sitronix-st7701.c` (GPL-2.0+, has explicit
  RG28XX support: mode 22325 kHz, 544×698, NHSYNC|NVSYNC, MADCTL
  0x10) contains **no clock code at all** — it cannot address the
  48 MHz problem; its init stream is in substance already what our
  vendored `kernel/panel/rg28xx_panel.c` runs.
- Mainline sun4i's dotclock (`sun4i_tcon_dclk.c`) is the *same
  hardware mechanism* the BSP calls `tcon_div`; backporting its
  divider search buys nothing inside DISP2's rate model.
- A register-poking module bypassing DISP2 would fight it for the
  same hardware on every modeset/suspend/resume, with no surveyed
  precedent, to produce a register end state identical to what
  patches 0016/0017 (or 0018) already produce.
- Working public stacks converge on the same answer: Knulli =
  stock BSP + userspace rotation; ROCKNIX = generic panel driver +
  data file; muOS = stock BSP boot package + DTS timings.

**Verdict: patch the BSP. Do not author a bespoke driver.** The
full-rewrite authority granted for this project remains available
if a future fault genuinely requires it; the display fault does
not.

---

## 2. Rotation — the property was inert; now set the Android 11 one

The log audit (research angle 1/3) found the real fault:
**`ro.sf.hwrotation` is not consumed by Android 11 at all** — AOSP
removed it; every run composited portrait 480×640 with rotation 0.
Our 270 was never wrong as a *value*; it was written to a property
nothing reads. The Android 10+ mechanism is the vendor sysprop
**`ro.surface_flinger.primary_display_orientation`**.

Alpha.11 changes (`scripts/rg28xx_image.py`, verifier):

- Vendor **and** system property sets pin
  `ro.surface_flinger.primary_display_orientation=ORIENTATION_270`
  (ro.* is first-loaded-wins and system loads before vendor, so
  both are pinned; donor values can never win).
- `ro.sf.hwrotation` is **removed** from the sets and added to
  `PROPERTY_REMOVALS` for all three partitions.
- `ro.sf.lcd_density` pinned to **280** in both sets (panel is
  480×640 on ≈44×58 mm ⇒ ≈277 dpi horizontal / ≈280 vertical; the
  donor's 160 was wrong for this panel), and the HWC's
  `dispconfigs` DpiX/DpiY aligned to 280 (was 160).
- The build manifest now records
  `android_primary_display_orientation: ORIENTATION_270`.
- The final-image verifier requires the new props and fails if
  `ro.sf.hwrotation` survives.

**Why ORIENTATION_270 (committed, not deferred):** ROCKNIX's
shipping RG28XX device tree sets `rotation = <270>` on the panel
node (`rocknix-rg28xx.dts:17`). DT panel rotation is measured
counter-clockwise; DRM maps 270 → panel orientation `LEFT_UP`
(the panel's left edge is the device's top edge), for which the
compositor must rotate content 270° in SurfaceFlinger's clockwise
convention — i.e. `ORIENTATION_270`. Two independent convention
chains land on the same value.

**Residual risk, honestly:** if the derivation's sign is flipped
somewhere, the launcher will appear landscape but upside-down.
That is a one-line change to `ORIENTATION_90`, and the next test
decides it with a single photo plus the discriminator in §11
(`screencap` correct + photo wrong ⇒ HWC transform problem, a
different fault — research ROT-2; `screencap` also wrong ⇒ the
property isn't being applied). Panel-side rotation is *not* an
alternative: the ST7701 cannot do a quarter-turn in MADCTL
(MV unusable on ST7701S; X-flip is SDIR/C7, already in the init
stream) — software rotation is the proven shape on every working
RG28XX stack.

---

## 3. Errors on screen — it was never the kernel

The shipped kernel config has **no VT and no fbcon at all**
(`# CONFIG_VT is not set`, no `CONFIG_FRAMEBUFFER_CONSOLE`,
`# CONFIG_FB_CONSOLE_SUNXI is not set` — run #33 config artifact).
Kernel text cannot reach the panel. The scrolling text is the
**donor BootAnimation binary's boot-log overlay** (LiveBoot-style,
`BootLogScreen.cpp`): all three logcats contain
`BootAnimation: boot log: on (Select held)` and
`boot log: 67 x 41 characters` (run #33 logcat lines 347/362).
The donor's own `andr36oid-bootanim.rc` (extracted from the v43
rootfs) documents the triggers: a `/cache/andr36oid/bootdetails`
marker (created when `persist.andr36oid.bootdetails=1`) **or**
Select held on an input device at boot.

Whether run #33's trigger was the user actually holding Select or
the RG28XX keypad falsely reading it is **still open** — the
hands-off next test answers it — but alpha.11 makes the overlay
unable to appear either way:

- `scripts/apply_bootlog_fix.py` (new, wired into
  `build_rg28xx_port.sh` at system staging, modelled on the
  keymint fix) performs a same-length string patch on the staged
  `libbootanimation.so`: the Select-scan directory `/dev/input`
  (both string forms) becomes `/dev/inpux`, which does not exist,
  so the scan always reports "no input device with a Select key"
  and the overlay can never engage. Verified against the real
  extracted donor library: exactly 2 strings redirected, size
  unchanged, idempotent, sanity-checked against the
  `boot log: on (Select held)` marker before patching.
- `persist.andr36oid.bootdetails=0` is pinned in the vendor
  property set, so the marker trigger is off by default (the
  donor Settings toggle can still enable it deliberately).
- Hygiene only (not the fix, and not claimed as one): the kernel
  builder now explicitly `--disable FRAMEBUFFER_CONSOLE` and fails
  the build if it ever ends up `=y`.

The file-based boot report and persistent logcat are produced by
the native handoff/logger, independent of the boot animation, and
keep working unchanged — the next test's evidence is not reduced.

---

## 4. ACIN — closed: revert to stock, PMIC-internal detection

Patch 0011 did its job (the OF "arguments longer than property"
error is gone), and run #33 showed the next layer:

```
axp2202_gpio_power: Requested pmu_acin_det_gpio IRQ -22 failed, err -22 → axp acin init failed
axp2202-usb-power-supply: probe of axp2202-usb-power-supply.0 failed with error -22
```

Root cause, traced in the pinned tree + vendored drivers:

- The three specifiers decode through the sunxi pinctrl xlate
  (`pinctrl-sunxi.c`: pin = args[0]×32 + args[1]) to **PH12/PH13/PH14**
  (an earlier PG reading of this round was wrong; the research pass
  confirmed PH from source-form DTS in sibling trees).
- **The PH bank on sun50iw9p1 has only pins 0–10**
  (`pinctrl-sun50iw9p1.c`). PH12/13/14 do not exist, so
  `sunxi_pinctrl_gpio_to_irq()` finds no `irq` function for the pin
  and returns **-EINVAL** — the logged -22 in both drivers.
- Donor evidence is decisive: **both donor DTBs carry the identical
  specifiers with `gpio_power_supply` `status="disabled"`** — on
  shipping donor firmware the pins are never consumed. The research
  pass found the node disabled in *every* shipping AXP2202 product
  (stock RG28XX, all H700 Anbernics, Trimui, MagicX, Radxa Cubie
  A5E); the values are vestigial Allwinner reference values.
- The regression mechanism: `axp2202_usb_power.c` probe (:709)
  calls `axp2202_acin_vbus_det_init()` when the `det_acin_supply`
  target is available and **returned its error**, unregistering the
  whole USB supply — which is why healthd `chg=` went empty in
  runs #32/#33 while it was `chg=u` in run #31.

Alpha.11 fix:

- Patch **0014** (DTS): `gpio_power_supply` back to stock
  `status="disabled"` (exact inverse of 0010's status hunk; 0011's
  six-cell padding is kept — the specifiers stay well-formed).
- The vendored `kernel/axp2202/axp2202_usb_power.c` is hardened:
  a vbus-det GPIO failure now logs
  `axp2202-acin vbus-det gpio unavailable (-22), using PMIC-internal vbus detection`
  and the probe **continues** with `vbus_det_used = 0`. The USB
  supply can never be unregistered by this path again.
- VBUS state then comes from the PMIC itself, as designed:
  `axp2202_get_vbus_state()` reads `AXP2202_COMM_STAT0`'s VBUS bit
  (`axp2202_usb_power.c:111`), and plug events arrive via the PMIC
  regmap IRQs (`vbus_insert`/`vbus_remove`, :446). This path
  demonstrably worked in run #31 (`chg=u`, charge current FSM
  active).

"Fixing the pin" (e.g. renumbering to PG12/13/14, which do exist)
was rejected: there is no sourced evidence any ACIN-detect net
exists on this board, PH14 doesn't exist, and picking a pin would
be guessing a schematic — with PG12's alt functions being
audio-related, a wrong guess could drive a live net.

**Pass signature for the next test:** benign
`axp2202-acin device is not configed, not use vbus-det` (the
donor-identical line), **no** `probe of axp2202-usb-power-supply
failed`, **no** `axp acin init failed`, and healthd `chg=u` while
plugged in. (Honest caveat from alpha.9: `chg=` was still empty in
some alpha.9 polls; if it stays empty with the supply registered
and COMM_STAT0 reading VBUS present, the remaining suspect is the
health HAL's supply enumeration, to be diagnosed from the next
capture — the kernel-side causes are now eliminated.)

---

## 5. Audio — the codec's own cell-count bug (patch 0015)

Run #33's boot report shows, twice per boot:
`OF: /soc@03000000/codec@0x05096000: arguments longer than property`.
The codec node's `gpio-spk` (speaker-amp enable) was the **last
short GPIO specifier in the tree**: `<0x4b 0x08 0x05 0x01>` — three
argument cells against `#gpio-cells = 6` (its neighbours
`pa-pin-0` and `hp-det-gpio` are correctly formed). The codec
driver's fallback dump consequently read `gpio-spk:0` (and the
volume/gain defaults failed to parse: `lineout_vol:0 …`), so even
with the card registered since alpha.9, the amp could never
enable and silence was the predetermined outcome of any listening
test. Patch **0015** pads `gpio-spk` to the full six-cell form,
and the builder now asserts it in the compiled DTB.

Known residual (documented, not fixed this round): the donor audio
HAL's `audio_route` names don't all match the sunxi codec's
control names (167 missing-control lines in run #32's capture) and
the HAL references an AC107 input device this board doesn't have.
That is a donor-HAL reconciliation task of its own; the
kernel-side blocker that zeroed the defaults is fixed here, so the
next test's listening result will at least be meaningful.

---

## 6. Launcher-path audit (run #33 logcat)

Nothing beyond the panel/rotation blocks the launcher:

- HWC's early `display disconnected / BadConfig` errors **resolve**:
  20:04:37 SurfaceFlinger sets power mode 2 and sunxihwc unblanks
  lcd0; boot animation is entered every run.
- Zygote preload completes, SystemServer progresses,
  PackageManager scans `/system/product/app/RG28XXHome` and
  `/system/app/Andr36oidLauncher`; lights HAL and SensorService
  start; Mali/gralloc/EGL are healthy in every run.
- No `BOOT_COMPLETED` in any capture yet — but every capture ends
  ~26 s into Android because the logger window ends / power was
  cut, not because boot stalls (run #32's longer capture reached
  SystemServer OnBootPhase_500 with no service crashes). First-boot
  dexopt on 1 GB RAM takes minutes; the next test must sit
  hands-off ≥5 minutes (§11).
- **Watch item (research R23):** run #32 contains one unexplained
  mid-boot zygote/system_server restart (PID 2162 → 3551, SF/HWC
  unchanged, cause in an uncaptured gap). Not reproduced in #33's
  shorter window. If it ever loops, the launcher is unreachable —
  the long continuous capture in §11 is how we judge it.

---

## 7. Build assertions added (research P6)

- Compiled-DTB: the full display contract is now asserted —
  `lcd_ht=0x494`, `lcd_dclk_freq=0x30` (Option A), plus stock
  `lcd_hbp`, `lcd_vbp`, `lcd_vt`, `lcd_hspw`, `lcd_vspw`,
  `lcd_hv_if=0`, `lcd_hv_clk_phase=0`, `lcd_hv_sync_polarity=0`,
  `lcd_frm`, `lcd_gamma_en`, `lcd_cmap_en`, `lcd_x/y`; and
  `lcd_hv_smode` must stay **absent** (a serial-RGB value would
  produce a period-3 column interleave on this parallel panel —
  stripe hypothesis STR-2, now excluded by assertion).
- `gpio_power_supply` assertion flipped to require
  `status="disabled"`; `gpio-spk` six-cell assertion added.
- `EXPECTED_DTS_SHA256` updated to the reproduced
  stock+0004+0010+0011+0014+0015+0017 value
  `d0f5fb86…` (the full patch chain was re-applied locally and the
  intermediate hashes match the previously shipped ones at every
  step).
- Final-image verifier: requires the SF orientation + density
  props, rejects surviving `ro.sf.hwrotation`.
- Kernel config: fbcon forbidden (see §3).

## 8. HDMI-CEC spam (research P8)

The RG28XX has no HDMI port, yet every logcat carries ~2
`hdmi-cec: Could not open '/sys/class/extcon/extcon0/state'`
errors/second (≈54 per capture), burying real errors. The donor
vendor partition already ships the CEC HAL's rc as
`.rc.disabled`, but its **vintf manifest still declares
`android.hardware.tv.cec`**, keeping the framework's CEC machinery
alive. `patch_vintf` now removes that declaration alongside the
existing bluetooth/camera removals. Caveat: the spamming process
(PID 1680 in run #33) could not be conclusively identified from
the captures; if the spam persists in the next logcat with the
declaration gone, the source is a standalone donor process and
will be named from that capture.

## 9. Known residuals (not blockers; from the cross-run register)

- `sunxihwc: getDisplayVsyncTimestamp … ret=-1` every ~3.1 s —
  SF falls back to modelled vsync (smoothness, not correctness).
  Patch 0007's vsync work is adjacent; a dedicated look is queued
  behind a working picture.
- Binder `ioctl 40046210 … returned -22` spam (one counterparty
  died in run #32, PID 1766, unidentified).
- `idmap2d: failed to parse idmap header` ×16–36/boot — overlays
  silently not applying.
- SELinux denials for the port's own scripts (permissive today;
  would bite if enforcing is ever enabled).
- `/dev/input/js0` unusable via evdev — worth one check on a
  gamepad-first device once the launcher is up.
- Donor wireless leftovers (Wi-Fi/BT error lines; no such silicon).

## 10. What was NOT changed

Compact layout + native-init byte patch (hardware-proven),
alpha.9 gauge fix, alpha.9 audiocodec bindings, charge contract,
Magisk-free design, donor userspace — all untouched, per the
project's standing constraints.

## 11. Next hardware test protocol

1. Flash, then **hands-off for ≥5 minutes** on external power —
   no buttons (this also settles the Select question), one
   continuous capture (boot report + logcat).
2. Photograph the panel at: boot logo, ~30 s, launcher.
3. Display one test card (1-px vertical lines, solid R/G/B/white,
   mid-grey, gradient) and photograph it.
4. From a shell (or the report): `getprop
   ro.surface_flinger.primary_display_orientation`,
   `getprop ro.sf.lcd_density`, `dumpsys SurfaceFlinger`,
   `screencap` one frame.

**Reading the results:**

- No `lcd_clk_config` mismatch line + `rg28xx dclk check …
  dclk(48000000), target(48000000)` ⇒ clock fix landed.
  Stripes gone ⇒ the fault was the 119 Hz refresh/timing margin.
  Stripes identical ⇒ flip `lcd_hv_clk_phase` as the single next
  variable (STR-1); period exactly 3 + RGB fringing ⇒ STR-2
  (already assertion-excluded); flat-field-only striping ⇒ STR-5.
- Launcher landscape & upright ⇒ done. Landscape but upside-down
  ⇒ change `ORIENTATION_270` → `ORIENTATION_90` (one line).
  `screencap` landscape-correct but photo wrong ⇒ HWC transform
  (ROT-2): force CLIENT composition as the next experiment.
- `boot log:` absent from logcat (or "no input device") ⇒ overlay
  dead. Any on-screen text ⇒ photograph it; it is no longer the
  overlay and needs a fresh identification.
- `chg=u` while plugged ⇒ ACIN closed. Benign `not configed`
  line expected; any `probe … failed` line is a regression.
- `STARTUP_LAYOUT_VALID=1`, gauge ≈ run #33 levels, `#0:
  audiocodec` ⇒ regression baseline intact.
