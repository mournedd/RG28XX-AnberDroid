# Alpha.15 — panel-init forensic (closed: sequence is stock-identical), DISP vsync fix, gamepad keylayout fix

Base: alpha.14 (merge `1ced4de`, run #38 image SHA256 `87b990c5…`).
Trigger: run #38 hardware test, 2026-12-13 — user video
`730ec427…mp4`, boot report `RG34XXSP-ANDROID-BOOT-REPORT-e8589a96.txt`,
logcat `RG34XXSP-ANDROID-LOGCAT-dedb7eb6.txt`.

## Run #38 verdict (evidence)

| Stage | Result | Evidence |
|---|---|---|
| Bootloader logo | **Fixed** — single, clean, fills the screen | video frame ~5 s; alpha.14 timing-identical handoff |
| Kernel dclk | On contract | boot report: `rg28xx dclk check: … tcon_clk(288000000) / tcon_div(12) = dclk(24000000), target(24000000)` |
| Boot animation | **Fault** — two stacked, vertically squashed partial "NBERNIC" logos, left-clipped | video frames ~20 s / ~60 s |
| Launcher | Reached (BOOT_COMPLETED, RG28XXHome running) but picture wavy; gamepad unresponsive; only long-press Power (PMIC pek) acts | user report + logcat |
| HWC vsync | **Fault** — `sunxihwc: getDisplayVsyncTimestamp: get display vsync timestamp failed, ret=-1` every ~3.15 s for the whole session (logcat lines 495, 516, 602, 949, 1325, 1535, 1862, 2089, …) | logcat |
| Input registration | gpio_keys adopted as gamepad/joystick (`classes=0x141`, sources `0x01000511`) but with `keyLayout='/system/usr/keylayout/Generic.kl'` and "No input device configuration file found for device 'soc@03000000:gpio_keys'" | logcat lines 1952–1964 |

Two workstreams were commissioned. Their outcomes are asymmetric:
workstream A's prime suspect is **exonerated by byte-level proof**,
and workstream B's root cause is **proven and fixed**. The display
fault that remains after A is localised to the DISP/HWC presentation
path; one concrete, logged DISP defect (vsync timestamps) is fixed
in this round, and the tiling question is left with a precise
on-device capture protocol (§A.4) instead of a speculative change.

---

## Workstream A — panel init forensic

### A.1 Method

The stock panel definition was extracted from the **stock BaseOS
U-Boot** (`stock-uboot.bin`, ARM32, load base `0x4a000000`), which is
the stage that produces the clean first logo:

- The `__lcd_panel` record for `fog_fj035fhd05_v1` sits at file
  offset `0xa4c48` (name) with its `disp_lcd_panel_fun` pointers at
  `0xa4c68`: `cfg_panel_info=0x4a026d69`, `cfg_open_flow=0x4a026b69`,
  `cfg_close_flow=0x4a026a39`, `lcd_user_defined=0x4a0269c5`.
- The open flow is four `LCD_OPEN_FUNC` steps — power_on (30 ms),
  the fog init function at file `0x262e4` (50 ms), tcon enable
  (100 ms), backlight open (0 ms).
- The init function was disassembled (capstone, Thumb). Its two SPI
  helpers are unambiguous: `0x26df0` = write-command,
  `0x26f80` = write-data, argument in `r0`; `0x2621c` = delay (ms).
  The reset preamble toggles the reset GPIO with **15 / 50 / 100 ms**
  delays — the same values our driver's reset path uses
  (`rg28xx_panel.c`: 1→15 ms→0→50 ms→1→100 ms).
- Cross-check on the kernel side: the stock BaseOS boot image's
  DTB selects `lcd_driver_name = "fog_fj035fhd05_v1"`, exactly what
  our DTS selects (stock DTS dump, `lcd0` node), and our shipped
  DTS `lcd0` node is field-identical to stock (alpha.14).

The stock kernel's own copy of the fog driver could not be located
as a callable symbol (its panel records in the stock `Image` are a
zeroed registry; the U-Boot copy is the same vendor driver — same
name, same open-flow structure, same reset pattern — and is the
copy that demonstrably produces a clean picture on this hardware).

### A.2 The diff: stock vs ours — byte-identical

All **48 commands** of the stock sequence were compared
programmatically against our shipped `rg28xx_init_sequence`
(`kernel/panel/rg28xx_panel.c`), including both in-table delays
(120 ms after SLPOUT, 10 ms in the BK3 E8 dance). **Zero
mismatches.** The full stock sequence (= ours) is:

```
FF 77 01 00 00 13   EF 08
FF 77 01 00 00 10   C0 4F 00        C1 10 02        C2 07 02
                    C3 02 10 02     C7 04           CC 10
                    B0 00 10 17 0D 11 06 05 08 07 1F 04 11 0E 29 30 1F
                    B1 00 0D 14 0E 11 06 04 08 08 20 05 13 13 26 30 1F
FF 77 01 00 00 11   B0 65  B1 71  B2 87  B3 80  B5 4D  B7 85  B8 20
                    C1 78  C2 78  D0 88
                    EE 42
                    E0 00 00 02
                    E1 04 A0 06 A0 05 A0 07 A0 00 44 44
                    E2 00 00 00 00 00 00 00 00 00 00 00 00
                    E3 00 00 22 22   E4 44 44
                    E5 0C 90 A0 A0 0E 92 A0 A0 08 8C A0 A0 0A 8E A0 A0
                    E6 00 00 22 22   E7 44 44
                    E8 0D 91 A0 A0 0F 93 A0 A0 09 8D A0 A0 0B 8F A0 A0
                    EB 00 00 E4 E4 44 00 40
                    ED FF F5 47 6F 0B A1 BA FF FF AB 1A B0 F6 74 5F FF
                    EF 08 08 08 45 3F 54
FF 77 01 00 00 00
FF 77 01 00 00 13   E6 16           E8 00 0E
FF 77 01 00 00 00   36 10           11 (delay 120)
FF 77 01 00 00 13   E8 00 0C (delay 10)   E8 00 00
FF 77 01 00 00 00   29              35 00
```

**Consequence:** `rg28xx_panel.c` is **not changed** in alpha.15.
The kernel-stage display fault is not caused by the panel init
sequence, the panel selection, or the timings (alpha.14). Any
future "fix the init bytes" proposal must first explain away this
table.

### A.3 Three-way note: where mainline differs from stock (do not "fix" toward mainline)

ALPHA13 recorded three byte deviations of our sequence vs the
mainline `st7701` driver's computed stream and dismissed them.
With the stock bytes now extracted, the direction of the deviation
is reversed: **mainline deviates from the vendor table**, in
exactly three places, and the vendor table is authoritative for
this glass:

| Register | Stock = ours | Mainline computed | Note |
|---|---|---|---|
| BK0 C2 INVSEL byte 0 | `0x07` | `0x37` (adds ONES bits [5:4]) | NLINV=7 and RTNI byte `0x02` agree in all three |
| BK1 B2 VGHSS | `0x87` | `0x07` (field mask GENMASK(3,0)) | stock sets bit 7; the following B3 TESTCMD is `0x80` in all three |
| Trailing TEON `35 {00}` | sent | not sent | stock and ours send it after DISPON |
| Entry flow | register writes first, SLPOUT late | SWRESET + SLPOUT before register writes | vendor order (stock/ours) is what the clean bootloader stage runs |

A specific trap was avoided here: mainline's formulas make PORCTRL
and INVSEL/RTNI *mode-derived* (PORCTRL from its 544×698 mode's
porches; RTNI from htotal). Recomputing them for the stock
606×686 timing set would have suggested PORCTRL `{14 14}` and
RTNI `0x05` — but the stock table writes PORCTRL `{10 02}` and
RTNI `0x02` *with those same stock timings*, and the bootloader
stage is clean. The panel does not consume those registers the way
the mainline formula assumes in DE mode. **PORCTRL, INVSEL and
VGHSS stay at the stock bytes.**

### A.4 DISP-side hunt (the hunt the brief assigns once the sequence is exonerated)

What is proven:

1. The Android-side presentation path is the only stage that
   faults. Bootloader stage (stock U-Boot disp + stock init +
   stock timings + reserved FB) is clean; the kernel adopts it via
   "smooth display" (`[DISP] disp_init: smooth display screen:0
   type:1 mode:0`, boot report line 87) with
   `disp_reserve=1228800,0x7bf23800` (exactly one 480×640×4 frame).
2. SurfaceFlinger/gralloc geometry is correct: buffers are
   480×640, stride 480, 1,228,800 bytes (logcat line 375 et al.);
   `FramebufferSurface: framebuffer size has been limited to
   [480x640]`. The HWC reports the display to Android as
   640×480 @ 60.000004 Hz while the real frame rate is
   57.72 Hz (17.33 ms) — donor behaviour, noted, not changed here.
3. **The vsync timestamp path is broken in our kernel, in code we
   added.** Chain of proof:
   - The DE records vsync timestamps (`drv_disp_vsync_event`,
     dev_fb.c) only while `gdisp.screen[disp].vsync_event_en` is
     set (disp_display.c:797/817). That flag is set only by the
     `DISP_VSYNC_EVENT_EN` ioctl (dev_disp.c case, ubuffer[0..1]).
   - The framebuffer uevent consumer model arms it; the Android
     HWC never sends it — it only polls the
     `DISP_GET_VSYNC_TIMESTAMP` ioctl that our patch 0003 added
     and patch 0007 reworked into a consuming read.
   - With the producer never armed, no sample is ever recorded:
     patch 0007's consumer waits 50 ms and returns `-ENODATA` on
     every call — matching the logcat's `ret=-1` every ~3.15 s for
     the entire run #38 session. Patch 0003's producer-side
     "latest sample" snapshot (`vsync_latest_*`) likewise stays
     invalid forever.
   - Effect: the HWC/SurfaceFlinger vsync model has no real
     timestamps at all and free-runs against the panel — a
     standing source of presentation shimmer ("waviness"). It
     does **not** by itself explain the vertical tiling; see
     "still open" below.

Fix shipped in this round — **patch 0022**
(`kernel/patches/0022-rg28xx-alpha15-vsync-timestamp-arm.patch`,
applied after 0007 in `scripts/build_rg28xx_kernel.sh`; the
0003→0007→0022 chain was dry-run-verified against the pinned
tree's files):

- `bsp_disp_get_vsync_timestamp()` now arms the vsync event
  itself (`bsp_disp_vsync_event_enable(disp, true)`) the first
  time it is called before any sample exists — the consumer that
  actually exists arms the producer.
- If the consuming read still finds no fresh ring entry, it falls
  back to patch 0003's latest-IRQ snapshot instead of failing;
  `-ENODATA` now means only "no vsync has ever been recorded".

Still open (not changed, by design):

- **The vertical tiling / squashed double image.** With panel
  init, timings, DTS and SF geometry all proven correct, the
  remaining suspects are in the DE/HWC layer programming at the
  first Android commit (donor HWC + our `homlet-default.json`
  dispconfig) and in the boot-animation's own GPU path (the
  donor's CRT-effect boot animation rendering a 640×480 animation
  onto the 480×640 portrait surface). These cannot be separated
  from host-side evidence. The alpha.15 hardware test (§Test
  protocol) therefore includes a launcher-stage close-up: if the
  launcher is sharp and single while only the animation doubles,
  the fault is the animation path, not the scanout. One unexplained
  log line is recorded for the same test: a single
  `[DISP] disp_ioctl … copy_from_user fail` at 18.6 s in the boot
  report.
- The HWC's fixed 60.000004 Hz mode report vs the real
  57.72 Hz frame period. Left alone in this round; it becomes
  the next single variable if shimmer persists after the vsync
  fix lands.

---

## Workstream B — gamepad input

### B.1 What the hardware emits (our DTS = stock DTS, verbatim)

The `gpio_keys` node (compatible `gpio-keys-polled`, poll 20 ms)
is byte-identical to the stock BaseOS DTS node. It emits:

| Control | Linux event | Code | Value |
|---|---|---|---|
| D-pad Up | EV_ABS ABS_HAT0Y | 0x11 (17) | −1 |
| D-pad Down | EV_ABS ABS_HAT0Y | 0x11 (17) | +1 |
| D-pad Left | EV_ABS ABS_HAT0X | 0x10 (16) | −1 |
| D-pad Right | EV_ABS ABS_HAT0X | 0x10 (16) | +1 |
| A | EV_KEY BTN_SOUTH | 0x130 (304) | |
| B | EV_KEY BTN_EAST | 0x131 (305) | |
| X | EV_KEY BTN_NORTH | 0x132 (306) | |
| Y | EV_KEY BTN_WEST | 0x133 (307) | |
| L1 | EV_KEY BTN_TL | 0x134 (308) | |
| R1 | EV_KEY BTN_TR | 0x135 (309) | |
| Select | EV_KEY BTN_SELECT | 0x136 (310) | |
| Start | EV_KEY BTN_START | 0x137 (311) | |
| Menu | EV_KEY BTN_MODE | 0x138 (312) | |
| L2 | EV_KEY BTN_TL2 | 0x13a (314) | |
| R2 | EV_KEY BTN_TR2 | 0x13b (315) | |
| Vol+ | EV_KEY KEY_VOLUMEUP | 0x73 (115) | |
| Vol− | EV_KEY KEY_VOLUMEDOWN | 0x72 (114) | |

### B.2 Root cause: the keylayout that matches is never loaded

EventHub selects a keylayout by the input device's **evdev
name**. Our device is named `soc@03000000:gpio_keys` (logcat:
`New device: id=2 … name='soc@03000000:gpio_keys'`). The repo
shipped `Anbernic_RG28XX_Controller.kl` — named after the DT
*label* ("Anbernic RG28XX Controller"), which is not the evdev
name — and `ANBERNIC-keys.kl`. Neither matches, so EventHub fell
back to `/system/usr/keylayout/Generic.kl`.

The donor's Generic.kl is the **legacy** AOSP gamepad layout, so
even the buttons that produced events landed on wrong keycodes:

| Physical | Code | Generic.kl gives | Launcher expects |
|---|---|---|---|
| A | 304 | BUTTON_A | BUTTON_A ✓ |
| B | 305 | BUTTON_B | BUTTON_B ✓ |
| X | 306 | BUTTON_C | BUTTON_X ✗ |
| Y | 307 | BUTTON_X | BUTTON_Y ✗ |
| L1 | 308 | BUTTON_Y | BUTTON_L1 ✗ |
| R1 | 309 | BUTTON_Z | BUTTON_R1 ✗ |
| Select | 310 | BUTTON_L1 | BUTTON_SELECT ✗ |
| Start | 311 | BUTTON_R1 | BUTTON_START ✗ |
| Menu | 312 | BUTTON_L2 | HOME ✗ |
| L2 | 314 | BUTTON_SELECT | BUTTON_L2 ✗ |
| R2 | 315 | BUTTON_START | BUTTON_R2 ✗ |
| D-pad | hat axes | HAT_X/HAT_Y (present in Generic.kl) | DPAD_* via hat |

(`RG28XXHome`'s `ConsoleHomeView.onKeyDown` consumes DPAD_*,
BUTTON_A/B, BUTTON_L1/R1, BUTTON_START/MENU — so under Generic.kl
most of the pad was dead or wrong even where events flowed.)

### B.3 Fix shipped

- **New file** `devices/rg28xx/vendor/usr/keylayout/soc@03000000:gpio_keys.kl`
  — the same mapping as `Anbernic_RG28XX_Controller.kl` (which was
  always correct in content), under the filename EventHub
  actually looks up. It is copied into `/vendor/usr/keylayout/`
  by the existing `cp -a devices/rg28xx/vendor/.` step in
  `scripts/build_rg28xx_port.sh`. The two older files stay for
  RetroArch/compat naming.
- **Tree assertions** (`scripts/rg28xx_image.py::validate_tree`):
  the device-named file must exist and its parsed key/axis maps
  must equal the DTS table in §B.1 exactly; patch 0022 must exist
  and be referenced by the kernel build script.
- **Image assertions** (`scripts/verify_rg28xx_image.py`): the
  finished vendor image must contain
  `/usr/keylayout/soc@03000000:gpio_keys.kl` with the same parsed
  maps.
- **RetroArch, same root cause:** `configs/retroarch/Anbernic_RG28XX_Controller.cfg`
  matched on `input_device = "Anbernic RG28XX Controller"` — the
  DT label again. It now matches the real evdev name
  `soc@03000000:gpio_keys` (validator assertion updated; README /
  PORTING_NOTES corrected). The `ANBERNIC-keys` compat profile is
  unchanged.

### B.4 R19 (/dev/input/js0) — assessed, no action needed

The logcat's `EventHub: Could not get device name for
/dev/input/js0: Invalid argument` (and the matching driver-version
line) is EventHub probing every `/dev/input/*` node; `js0` is the
joydev node for the same gpio_keys device, not an evdev node, so
the ioctls fail. Android's input stack — including RG28XXHome,
which consumes `KeyEvent`s only — never reads `js*`. This is
benign probe noise, not the cause of the dead launcher controls;
the cause was §B.2. No kernel change is made for R19. (Emulators
that open the joystick device directly would still see js0; that
is a separate, unrequested surface.)

The "No input device configuration file found" log line refers to
the optional `.idc`; the donor ships no gamepad `.idc` and
`axp2202-pek` works without one, so none is added.

---

## Files changed in alpha.15

| File | Change |
|---|---|
| `kernel/patches/0022-rg28xx-alpha15-vsync-timestamp-arm.patch` | **New** — arm vsync event at the timestamp consumer; latest-snapshot fallback (§A.4) |
| `scripts/build_rg28xx_kernel.sh` | Apply patch 0022 after 0007 |
| `devices/rg28xx/vendor/usr/keylayout/soc@03000000:gpio_keys.kl` | **New** — device-named gamepad keylayout (§B.3) |
| `scripts/rg28xx_image.py` | validate_tree: device-keylayout map assertions; patch-0022 presence/wiring assertions; RetroArch name assertion |
| `scripts/verify_rg28xx_image.py` | Finished-image assertion for the device-named keylayout and its maps |
| `configs/retroarch/Anbernic_RG28XX_Controller.cfg` | `input_device` → real evdev name |
| `README.md`, `PORTING_NOTES.md` | Correct the input-name statements |
| `ALPHA15.md` | This file |
| `kernel/panel/rg28xx_panel.c` | **Unchanged — proven stock-identical (§A.2)** |
| DTS / timings / all prior fixes | Untouched; the kernel build's compiled-DTB assertions (stock timing contract, charge contract, codec, gpio) are unmodified |

Host verification: `python3 -m unittest discover -s tests` —
**67/67 pass**, including `validate_tree` against the real tree;
patch chain 0003→0007→0022 applies cleanly to the pinned tree's
files. No merge and no image build are part of this round.

---

## Test protocol (hardware, for the build that follows this PR)

Charge first (the run #37 capture was battery-starved; run #38's
was not, and the difference matters for panel behaviour). Flash
the alpha.15 image to the spare card as usual (.img → .bin →
Recovery Utility "Use local image").

1. **Boot video, full length** (do not stop at the animation):
   - Stage 1 logo: expect single, clean, full-frame (unchanged).
   - Boot animation: record whether the doubled/squashed
     "NBERNIC" persists.
   - Launcher: keep filming 10 s after it appears.
2. **Launcher photo** (straight-on, full screen).
3. **Text close-up**: open any screen with small text (e.g.
   Settings list) and photograph it close — this is the sharpness
   evidence, and it separates the two remaining display suspects:
   launcher sharp + animation doubled ⇒ animation-path fault;
   launcher also tiled ⇒ DE/HWC scanout fault.
4. **Controls test** (new in alpha.15):
   - In the launcher: D-pad Left/Right moves the tile focus;
     Up/Down moves between rows.
   - A (right-most face button) opens the focused app;
     B returns.
   - Start opens the menu (BUTTON_START path); Menu button goes
     Home; L1/R1 page; Vol+/Vol− change volume.
   - Pass = every control above acts as labelled, on first press.
5. **Log capture** (the usual boot-report + logcat drop):
   - `getDisplayVsyncTimestamp` failures must be **gone** (patch
     0022's pass mark; at most one occurrence before the first
     vsync is recorded).
   - EventHub must log the gamepad with
     `keyLayout='/vendor/usr/keylayout/soc@03000000:gpio_keys.kl'`
     (not Generic.kl).
   - The dclk self-report must still read
     `dclk(24000000), target(24000000)`.
