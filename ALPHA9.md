# Alpha.9 — power/gauge and audio fixes from the first hardware test

Date: 2026-12-12. Evidence: the first supervised hardware test of the
alpha.7 + compact image (Actions run #31), files
`RG34XXSP-ANDROID-BOOT-REPORT-d3c97635.txt` (three boots) and
`RG34XXSP-ANDROID-LOGCAT-98d76832.txt`, plus the user's test video.
Line numbers below refer to the boot report unless stated otherwise.

## Proven good — do not regress

* `STARTUP_LAYOUT_VALID=1 FAT_SECTORS=262144 GPT_ENTRIES=8 DATA_FIRST=6856704 DATA_LAST=11051007`
  on all three boots (lines 38, 868, and the third boot), no
  `NATIVE_HANDOFF_STOP` anywhere. The one-byte native-init threshold
  patch (Option 3 / COMPACT.md) works on hardware.
* Android reaches SystemServer; `/data` mounts on the 2 GiB compact
  userdata (mmcblk0p8, 2097152 blocks).

## 1. Battery gauge and charging

### What the user established

The battery was **not** flat and the device did **not** die of power.
The 0% screen in the video is a deliberate cable-free reboot into the
off-mode charging screen. The failure is in reporting/state, not in
stored energy — corroborated by the kernel's own voltage readings
(3710 mV resting is a charged cell, not an empty one).

### Evidence

* Every boot: `axp2202_battery: bat_radio:4` (lines 341, 1169, 2045).
  `bat_radio` is a direct read of the PMIC's `AXP2202_GAUGE_SOC`
  register in `axp2202_init_chip()` — i.e. the gauge MCU itself
  believes the cell is at 4%, and Android faithfully reports it:
  `healthd: battery l=4 v=3700/3710 …` (lines 824, 1688) and logcat
  `battery_level: [4,3721,300]`. The off-mode screen showing 0% is the
  same register read by the bootloader path. Two independent readers
  agree, so this is a gauge-state problem, not an Android problem.
* 4% is inconsistent with the measured voltage. The stock OCV table in
  the DTS (`pmu_bat_para1..32`, `pmu_battery_rdc = <0xaa>`) puts
  3710 mV far above the near-empty knee; the vendored driver's only
  sanity guard covers the *opposite* mismatch (SOC > 60% with
  VBAT < 3500 mV → gauge reset). The SOC ≪ voltage case was unhandled.
* Every boot: `axp2202_usb_power: axp2202-acin device is not configed,
  not use vbus-det` (line 340) and `axp2202_gpio_power: axp2202-acin
  device is not configed` (line 345).
* Boot 1 healthd sequence (lines 824–828): `l=4 v=3700 st=2 chg=u`
  (charging, USB present) at ~10.4 s, then `st=3 chg=` (discharging,
  no charger) at ~12 s with VBUS still physically attached, then
  `v=3452` under load at ~14 s. Both fields come straight from PMIC
  registers: battery STATUS from `AXP2202_COMM_STAT1` chg_stat bits,
  USB ONLINE from `AXP2202_COMM_STAT0` VBUS bit.
* The input-current-limit FSM *does* run: boot 2 line 1705
  `axp2202_usb_power: current limit not set: usb adapter type` is the
  FSM setting the adapter limit (`pmu_usbad_cur` = 2500 mA) at ~20 s.
  So "no current limit was ever programmed" is **not** the story.

### Root cause A (proven): the acin/vbus-det chain is dead by DTS

The stock RG28XX DTS marks the PMIC's `gpio_power_supply` node
(`compatible = "x-powers,gpio-supply"`, phandle 0x4a)
`status = "disabled"`, while the rest of the stock PMU subtree is
wired as if it were live:

* `usb_power_supply.det_acin_supply = <0x4a>` points at it;
* the gpio node points back with `det_usb_supply = <0x4c>`;
* the usb node carries the PMIC-GPIO definitions the vbus-det path
  needs (`pmu_acin_usbid_drv`, `pmu_vbus_det_gpio`).

In the vendored drivers this is fatal to that whole path, by design:

* `axp2202_gpio_power.c` probe: `if (!of_device_is_available(node))
  return -ENODEV;` → the log's "axp2202-acin device is not configed".
  The `axp2202-acin` power supply is never registered, so Android has
  no AC supply object at all (healthd `chg=` can only ever show `u`).
* `axp2202_usb_power.c` probe: `of_parse_phandle(..., "det_acin_supply")`
  + `of_device_is_available()` fails → "not use vbus-det": the GPIO
  VBUS-detect monitor (`axp2202_usb_det_monitor`) and the acin-side
  adapter/PC discrimination never run. Adapter type detection is left
  to the 20-second fallback FSM alone.

The compiled DTB is byte-faithful to the stock DTS here (the build
asserts the stock charge contract in the DTB: `pmu_init_chgvol`
0x1004 = 4100 mV, `pmu_runtime_chgcur`/`pmu_suspend_chgcur`/
`pmu_shutdown_chgcur` 0x5dc = 1500 mA, `pmu_battery_cap` 0xbb8 =
3000 mAh — all unchanged by this alpha). The defect is inherited
from stock: Knulli's Linux does not build these Android-BSP power
drivers, so the disabled node costs stock nothing; with the vendored
AXP2202 family bound (alpha.8) it disables a designed subsystem.

**Fix (patch 0010):** `gpio_power_supply` → `status = "okay"`, plus a
build-time assertion that the compiled DTB keeps it that way.

### Root cause B (gauge SOC): handled defensively, mechanism not fully provable

`CAPACITY` is the gauge MCU's SOC (via `AXP2202_GAUGE_SOC` /
`CURVE_CHECK`), computed from the battery model in the
`axp2202-parameter` node's `battery-model` table. At init the driver
downloads that model **only if** `AXP2202_CFG_UPDATE_MARK` is clear
(`axp2202_model_update_check()`); if the bootloader already set the
mark, the kernel trusts whatever model the gauge is already running.
The logs contain no model-update error and no record of which model
was live, so the logs cannot prove whether the gauge ran the stock
model, a stale model, or an uncalibrated estimate. What is proven is
the inconsistency itself: SOC 4% at 3710 mV, identical on three boots.

**Fix (vendored `axp2202_battery.c`):** mirror the driver's existing
sanity guard. VBAT is now always read and logged (`bat_vol:`) at init,
and if SOC ≤ 5% while VBAT ≥ 3600 mV — impossible for a genuinely
empty cell on the stock OCV curve — the gauge MCU is reset and
`CURVE_CHECK` set to 0x81, exactly the vendor's own recovery for the
opposite mismatch, so it re-derives SOC from the battery model. The
charge contract is untouched: target voltage, charge currents and
capacity still come only from the DTS values asserted at build time.

### What the logs cannot prove

* Whether charge current actually flowed at any point. There is no
  `AXP2202_ICHG` (charge-current ADC) reading in either log; the
  3701 → 3452 mV sag on boot 1 shows the cell supplying the load at
  that moment, but the FSM only programs the 2500 mA adapter limit at
  ~20 s and boot 1's capture ends before any equivalent line.
* Why `COMM_STAT0`'s VBUS bit read as absent at boot 1's second
  healthd poll (~12 s) despite the attached cable. With the acin
  chain dead there was no second, GPIO-based VBUS witness to
  cross-check the PMIC's own bit; alpha.9's retest (below) is designed
  to separate "PMIC VBUS detection" from "cable/port" causes.

### Retest (supervised, external power, spare card)

1. Boot with a known-good wall adapter (not a PC port). In the new
   boot report expect **no** "axp2202-acin device is not configed"
   lines, and `bat_vol:` printed next to every `bat_radio:`.
2. If the gauge guard fires, expect
   `adapt reset gauge: soc <= 5% , bat_vol >= 3600` once, followed by
   a `bat_radio:`/healthd level consistent with the voltage on the
   *next* boot.
3. Watch healthd over ≥ 5 minutes: `chg=` should stay populated and
   `st=2` while attached; note whether `v=` rises.
4. No unattended charging until a full supervised charge cycle
   terminates properly (standing rule from alpha.8).

## 2. Audio: no soundcard

### Evidence

* `5096000.codec supply vcc33_audio not found, using dummy regulator`
  (line 555), `audiocodec: moduleclk not exist or invaild` (line 556),
  `sunxi-internal-codec: probe of 5096000.codec failed with error -2`
  (line 557, -ENOENT).
* `sunxi-internal-cpudai soc@03000000:codec_plat: Can't parse device
  node resource` (line 552).
* `sunxi-codec-machine sndcodec: snd_soc_register_card failed -517`
  repeatedly (-EPROBE_DEFER waiting for the codec/CPU DAIs), then
  `ALSA device list: No soundcards found.` (lines 700–703).
* `axp2202-cldo1: disabling` (line 700): the rail the stock codec node
  names as its amp power (`allen_amp_power = "axp2202-cldo1"`) had no
  consumer and was turned off at late init. (`axp2202-dcdc4` and
  `axp2202-cldo4` disabling are unused rails and are fine.)

### Root causes (all in the DTS binding, proven from the pinned sources)

The pinned kernel is the Orange Pi tree at commit
`0cd0547ea405b84b5b60fbc92978ac1bc2b68055`; patches 0004/0005 adapt
the stock (newer-BSP-style) audio nodes to its drivers. Three
mismatches remained:

1. **Codec clocks.** `sun50iw9-codec.c` `sunxi_internal_codec_probe()`
   fetches three clocks *by index*: `of_clk_get(np, 0)` pllclk,
   `(np, 1)` pllclkx4, `(np, 2)` moduleclk, then
   `clk_set_parent(moduleclk, pllclkx4)`. The stock node had only two
   entries, `clocks = <0x07 0x74>` (pll_audiox4, codec_1x), so index 2
   returned -ENOENT → "moduleclk not exist or invaild" → probe -2.
   The first two fetches "succeeded" positionally with the wrong
   clocks, which is why no pllclk error appears.
   **Fix (0010):** `clocks = <0x78 0x07 0x102>` = pll_audio (the
   fixed-factor 1× PLL), pll_audiox4 (the 98.304 MHz PLL the driver
   rates in `hw_params`), codec_4x (the module clock whose parent is
   pll_audiox4; the driver runs it at pllclkx4/2 = 49.152 MHz, which
   codec_1x — parented to the 24.576 MHz pll_audio — cannot supply).
2. **cpudai resource.** `sunxi-cpudai.c` requires
   `of_address_to_resource(np, 0, &res)` and derives the DAC/ADC FIFO
   addresses as `res.start + 0x20/0x40`. The stock `codec_plat` node
   has no `reg` (it carries absolute `dac-txdata`/`adc-txdata`
   properties for the other driver generation; 0x5096000 + 0x20 =
   0x5096020 ✓ consistent).
   **Fix (0010):** `codec_plat` gains
   `reg = <0x00 0x5096000 0x00 0x31c>`, the codec register window.
3. **cpvdd supply.** The driver does `regulator_get(dev, "vcc33_audio")`
   for the codec charge-pump supply; the stock node expresses the same
   rail in the other generation's idiom, `allen_amp_power =
   "axp2202-cldo1"` (a regulator *name string* this driver never
   reads). Result: dummy regulator in the log and CLDO1 left
   consumerless (hence "disabling").
   **Fix (0010):** `vcc33_audio-supply = <0x5c>` (axp2202-cldo1's
   phandle) on the codec node. Note the driver only enables/disables
   cpvdd — it never programs its voltage — so CLDO1's voltage remains
   whatever the regulator's existing constraints/defaults provide,
   the same position as the stock name-based path. `avcc` was already
   correct: stock `avcc-supply = <0x57>` (aldo4) bound successfully
   (no "get audio avcc failed" in the log).

Non-fatal noise, documented so it is not re-chased: the codec driver's
missing `adcdrc_cfg`/`adchpf_cfg`/`dacdrc_cfg`/`dachpf_cfg` reads only
log errors (the -EINVAL is overwritten before probe returns); the
`ahub_dam_mach`/`ahub0_mach`/`ahub1_mach` machine nodes fail with -22
("Property 'sunxi,cpudai-controller' missing") because the AHUB audio
paths are not wired in this port — they are not part of the
`sndcodec` card and are left as-is.

Build-time guards added: the compiled DTB must contain
`vcc33_audio-supply`, the three-clock codec list, and the codec
register window at least twice (codec + codec_plat).

## 3. Early display: FB console garbling — documented, not fixed

The boot report's native-handoff header says
`FB=480x640 virtual=480x1280 bpp=32 stride=1920` — the panel's native
portrait geometry with a double-height virtual framebuffer. The
user's video shows the *kernel FB console* phase as rotated,
interleaved vertical stripes, while Android itself comes up: logcat
shows the HWC hotplug sequence completing (`onHotplugReceived:
display(0) connect`), the early `HWComposer: isConnected failed` /
`getDisplayAttribute … BadConfig` / "Ignoring VSYNC request while
display is disconnected" lines (logcat lines 21–27) all occur in the
first milliseconds before that connect, and SurfaceFlinger proceeds
into the boot animation. So on current evidence the garbling is
confined to the pre-Android bootloader/FB-console surface (the
bootloader-reserved FB at `disp_reserve=1228800,0x7bf23800` handed to
fbcon, whose rotation/stride expectations differ from the portrait
panel), and the Android compositor path — the alpha.7 stock-timing
fix's actual target — is unaffected.

No change is made here: the logs cannot distinguish a fbcon rotation
setting from a bootloader-FB layout mismatch, and a wrong guess risks
regressing the working Android display path. Next hardware test: note
whether the stripes appear (a) only before the boot animation, or
(b) also in Android UI; (b) would reopen this with much stronger
evidence.

## Changes in this alpha

* `kernel/patches/0010-rg28xx-alpha9-dts-fixes.patch` (new; applied
  to the DTS by `scripts/build_rg28xx_kernel.sh` after patch 0004;
  `EXPECTED_DTS_SHA256` updated to the 0004+0010 result):
  gpio_power_supply enabled; codec clocks
  `<pll_audio pll_audiox4 codec_4x>`; codec `vcc33_audio-supply`
  bound to axp2202-cldo1; codec_plat `reg` window.
* `kernel/axp2202/axp2202_battery.c`: gauge init always logs
  `bat_vol:` and resets the gauge MCU when SOC ≤ 5% contradicts
  VBAT ≥ 3600 mV (mirror of the vendor's existing guard).
* `scripts/build_rg28xx_kernel.sh`: patch 0010 wired in; compiled-DTB
  assertions for all of the above; stock charge contract assertions
  unchanged.
* `scripts/rg28xx_image.py` `validate-tree`: patch 0010 and this
  document are required files with content markers.
