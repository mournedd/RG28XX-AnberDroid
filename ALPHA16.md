# Alpha.16 — keylayout: the filename EventHub actually probes (canonical name); display: lcd_frm A/B

Base: alpha.15 (merge `d50b963`, run #39 image SHA256 `adf5acd5…`).
Trigger: run #39 hardware test, 2026-12-13 — user video
`2b7614ec…mp4`, boot report `RG34XXSP-ANDROID-BOOT-REPORT-5a5691ce.txt`,
logcat `RG34XXSP-ANDROID-LOGCAT-1cb139c2.txt`.

## Run #39 verdict (evidence)

| Item | Result | Evidence |
|---|---|---|
| Vsync timestamps (patch 0022) | **Fixed, closed** — zero `getDisplayVsyncTimestamp` failures in the whole logcat (run #38: one every ~3.15 s) | logcat, `grep -c` = 0 |
| Kernel dclk | On contract | boot report: `rg28xx dclk check: … tcon_clk(288000000) / tcon_div(12) = dclk(24000000), target(24000000)` |
| Boot | Completes; capture reaches PRE_BOOT_COMPLETED with LauncherAppsService unlocking user 0; user video shows the launcher in use (BOOT_COMPLETED behaviour as proven in run #38) | logcat lines 2804–2861; video |
| Gamepad keylayout | **Still not loaded** — EventHub logs `keyLayout='/system/usr/keylayout/Generic.kl'` for `soc@03000000:gpio_keys`, preceded by "No input device configuration file found for device 'soc@03000000:gpio_keys'"; user confirms all gamepad keys dead, only PMIC power (whose `axp2202-pek.kl` loads) acts | logcat lines 1962–1966 |
| Display | **Fault** — the Android-stage frame is duplicated at half height: boot animation renders as two stacked, vertically squashed "NBERNIC" logos; the launcher is likewise duplicated (two clocks in the user's video). Bootloader stage remains clean | video frames |

Workstream A closes the keylayout miss — its cause is a second,
subtler name mismatch of the same family as alpha.15's, this time
inside AOSP's own lookup code. Workstream B audits the FRM path
the duplication correlation points at, disproves the panel-table
theory of it, and ships the one FRM variable that remains as a
clean A/B.

---

## Workstream A — keylayout, finished

### A.1 The lookup, from the AOSP source

Alpha.15's model — "EventHub probes the evdev name verbatim" —
is wrong in one step. The Android 11 source (AOSP tag
`android-11.0.0_r1`, `frameworks/native/libs/input/InputDevice.cpp`;
LineageOS 18.1's input stack carries the same code) shows the
real chain:

1. `EventHub::openDeviceLocked` calls
   `getInputDeviceConfigurationFilePathByDeviceIdentifier(identifier,
   INPUT_DEVICE_CONFIGURATION_FILE_TYPE_KEY_LAYOUT)`.
2. That tries `Vendor_%04x_Product_%04x[_Version_%04x]` first —
   only when vendor and product are both non-zero. The
   gpio-keys-polled platform device reports vendor/product 0, so
   this branch is skipped and the device-name branch decides.
3. The device-name branch passes the name through
   `InputDeviceIdentifier::getCanonicalName()`:

   ```cpp
   static bool isValidNameChar(char ch) {
       return isascii(ch) && (isdigit(ch) || isalpha(ch) ||
                             ch == '-' || ch == '_');
   }
   // getCanonicalName(): every char failing isValidNameChar -> '_'
   ```

   Note what is **not** valid: `.` is replaced too.
4. `getInputDeviceConfigurationFilePathByName()` then probes, in
   order, `/odm/usr/keylayout/<canonical>.kl`,
   `/vendor/usr/keylayout/<canonical>.kl`,
   `$ANDROID_ROOT/usr/keylayout/<canonical>.kl` (i.e. `/system`),
   with `access(path, R_OK)`; then `$ANDROID_DATA/system/devices/…`.

For our device:

```
evdev name   soc@03000000:gpio_keys
canonical    soc_03000000_gpio_keys      ('@' ':' '.' -> '_')
probed file  /vendor/usr/keylayout/soc_03000000_gpio_keys.kl
```

Run #39's image contains `soc@03000000:gpio_keys.kl` — a filename
the probe never constructs. The fallback to Generic.kl, the dead
pad, and the working `axp2202-pek.kl` (a name with no invalid
characters, canonical = itself) all follow from this one step.
Alpha.15 fixed the *label-vs-name* mismatch and stopped one
transformation short of the real lookup.

### A.2 Label/permission audit (ruled out)

The run #39 finished image's `/usr/keylayout` directory was
inspected directly (debugfs on the built appfs):

| File | Mode | UID:GID | Loads? |
|---|---|---|---|
| `axp2202-pek.kl` | 0644 | 1001:1001 | yes |
| `soc@03000000:gpio_keys.kl` | 0644 | 1001:1001 | no (never probed) |

Same directory, same mode, same owner, same `cp -a` packing path
for every keylayout the port ships; EventHub demonstrably opens
and parses `axp2202-pek.kl` from that directory in the same boot.
An `access(R_OK)` or SELinux distinction between the two files
cannot produce the observed behaviour; the filename derivation
in §A.1 both can and does. (The build script's `etc`-scoped
chown/context find patterns never matched any `.kl` — keylayouts
live under `usr/` — for any of the four files, pek included, so
labelling treatment is uniform across the set.)

### A.3 Fix shipped

- **New file**
  `devices/rg28xx/vendor/usr/keylayout/soc_03000000_gpio_keys.kl`
  — identical key/axis maps to the alpha.15 file, under the
  canonical name EventHub probes. It reaches
  `/vendor/usr/keylayout/` via the existing
  `cp -a devices/rg28xx/vendor/.` step.
- The raw-name file stays, with its header comment corrected
  (it previously taught the wrong lookup rule). Shipping both
  covers the probe order completely: `/odm` does not exist in
  this image, so `/vendor` is the first root that can answer,
  and the expected pass line is the `/vendor` path.
- **Assertions simulate the lookup** instead of restating it:
  both `scripts/rg28xx_image.py` (`validate_tree`) and
  `scripts/verify_rg28xx_image.py` now carry
  `eventhub_canonical_name()` — a line-for-line simulation of
  `getCanonicalName()` — self-checked against the known device
  name, and require the *derived* filename to exist (tree /
  finished image) with the exact DTS maps, alongside the
  raw-name copy. A future AOSP canonicalisation change, or a
  device rename, now fails the build instead of the hardware
  test.
- RetroArch is unaffected: it matches on the raw evdev name
  (`input_device = "soc@03000000:gpio_keys"`), which is its own
  lookup and was correct in alpha.15.
- No `.idc` is added: the "No input device configuration file
  found" line is the IDC probe (same canonicalisation); pek
  works without one and the donor ships none for the pad.

**Pass signature for the next test:** EventHub logs the gamepad
with
`keyLayout='/vendor/usr/keylayout/soc_03000000_gpio_keys.kl'`.

---

## Workstream B — display duplication: the FRM audit

### B.1 The correlation

| Run | lcd contract | Android-stage picture (user media) |
|---|---|---|
| #36 (alpha.12) | ht 586, hbp 56, **frm 0**, div 12 | single launcher UI (wavy, cropped animation since fixed) |
| #37 (alpha.13) | mainline set, frm 0 | tiled (different geometry fault — timings rejected) |
| #38 (alpha.14) | ht 606, hbp 66, **frm 1**, div 12 | duplicated at half height |
| #39 (alpha.15) | ht 606, hbp 66, **frm 1**, div 12 (+ vsync fix) | duplicated at half height (animation and launcher) |

The bootloader stage is clean in every run. Within the
alpha.14/15 contract the only display variable that separates
the single-image run #36 from the duplicated runs #38/#39 is
`lcd_frm` (ht/hbp also moved, but they moved *toward* the values
both stock DTBs and muOS carry, and the bootloader stage —
running those same values — is clean). Correlation is not
mechanism; §B.2 audits the mechanism the correlation suggests,
and §B.3 ships the resulting A/B.

### B.2 Audit: there is no panel FRM table to fix

The working theory was that with `lcd_frm=1` the TCON dithers
using a pattern table supplied by the panel definition, and that
ours might be missing or non-stock. The pinned tree and the
stock binaries disprove every step of that:

1. **The struct has no FRM field.** In the pinned tree,
   `struct panel_extend_para`
   (`drivers/video/fbdev/sunxi/disp2/disp/de/include.h:177`) is
   exactly `{ lcd_gamma_en, lcd_gamma_tbl[256], lcd_cmap_en,
   lcd_cmap_tbl[2][3][4], lcd_bright_curve_tbl[256] }`. There is
   no `lcd_frm_table` anywhere in the disp2 driver (grep of the
   full tree: `lcd_frm` exists only as the DTS field and the
   `enum disp_lcd_frm { BYPASS=0, RGB666=1, RGB565=2 }`).
2. **`lcd_frm` is a DTS field, not panel data.**
   `disp_lcd.c:210` reads it from the device tree
   (`disp_sys_script_get_item(..., "lcd_frm", ...)`) into
   `lcd_para`; `tcon0_frm(sel, panel->lcd_frm)` consumes it in
   `lowlevel_v33x/tcon/de_lcd.c:891`.
3. **The pattern table is a hard-coded constant** inside
   `tcon0_frm()` (de_lcd.c:996–1025): seeds 1/3/5/7/11/13 and
   table words `0x01010000, 0x15151111, 0x57575555, 0x7f7f7777`,
   the same for every panel on this DE — there is nothing
   per-panel to supply, and nothing in our build patches it.
4. **The stock panel's `cfg_panel_info` writes no FRM data —
   and what it does write is byte-identical to ours.** The stock
   U-Boot panel record's `cfg_panel_info` (file `0x26d68`,
   disassembled this round) does exactly three things: builds
   the gamma table by interpolation from a 36-byte segment table
   whose endpoints all satisfy in == out (an **identity** curve —
   the same table our `rg28xx_cfg_panel_info` writes directly),
   stores `0x00FFFFFF` at `gamma_tbl[255]`, and copies a 96-byte
   cmap table to `lcd_cmap_tbl`. Decoded with
   `enum disp_lcd_cmap_color` (B0=0, G0=1, R0=2, B1=4, G1=5,
   R1=6, B2=8, G2=9, R2=10, B3=12, G3=13, R3=14), the stock cmap
   is `{G0,B1,G2,B3},{B0,R1,B2,R3},{R0,G1,R2,G3}` /
   `{B3,G2,B1,G0},{R3,B2,R1,B0},{G3,R2,G1,R0}` — **exactly** the
   `cmap` array in our `rg28xx_panel.c`. Neither implementation
   touches an FRM field, because there is none to touch.

So the panel-definition side of FRM is **identical/irrelevant**:
proven, not assumed. What `lcd_frm=1` changes is purely in the
TCON: `tcon0_frm` enables the FRC block in RGB666 mode
(`tcon0_frm_en=1`, mode bits 0) — the TCON drops to an 18-bit
dithered output pattern on a panel path every other stage runs
with FRM bypassed in practice (the clean bootloader stage runs
the stock boot_package contract; our kernel is the only stage
whose behaviour changed when 0021 landed).

### B.3 The one display delta: patch 0023, lcd_frm 1 → 0

Per the audit, the only FRM variable left is the enable itself,
so this build ships exactly that as the single-variable A/B
against run #39:

- **Patch 0023** (`kernel/patches/0023-rg28xx-alpha16-frm-bypass.patch`)
  flips `lcd_frm = <0x01>` back to `<0x00>` in the DTS, applied
  after 0021 in `scripts/build_rg28xx_kernel.sh`. Everything
  else in the timing contract stays at the alpha.14 true-stock
  values (ht 606, hbp 66, dclk 24/div 12, phase 0, polarity 0) —
  this is an experiment against stock on one field, documented
  as such, not a claim that stock is wrong: stock ships frm=1
  in both its DTBs, and if the A/B clears frm as the cause the
  field returns to 1 and the hunt moves to the DE/HWC commit
  path with frm exonerated.
- Chain re-derived locally before shipping: pristine
  `0f40677f…` → 0004+0010+0011+0014+0015 → `b8d6ebd8…` →
  +0021 → `6edbbd20…` → +0023 →
  **`a860e9762b8b3cf7e357aacb66e3ff54b2ecce6f343c77373096e69a2b573d8b`**,
  now `EXPECTED_DTS_SHA256`; the compiled-DTB assertion block
  expects `"lcd_frm": 0` with the reasoning recorded beside it.
  Patch 0023 was also applied to the post-0021 file standalone
  to confirm it produces exactly the hashed result.
- Not stacked: the vsync fix (0022), the true-stock fields, the
  phase/polarity, the panel driver and every prior assertion
  are untouched. `rg28xx_panel.c` is unchanged — §B.2 is the
  second round in a row to exonerate it with extracted evidence.

**Pass signature for the next test:** launcher and boot
animation render as a **single** image (one clock, one logo),
with the dclk self-report unchanged at
`dclk(24000000), target(24000000)`.

---

## Files changed in alpha.16

| File | Change |
|---|---|
| `devices/rg28xx/vendor/usr/keylayout/soc_03000000_gpio_keys.kl` | **New** — the canonical-name keylayout EventHub actually probes (§A.3) |
| `devices/rg28xx/vendor/usr/keylayout/soc@03000000:gpio_keys.kl` | Header comment corrected (the lookup rule it taught was wrong); maps unchanged |
| `kernel/patches/0023-rg28xx-alpha16-frm-bypass.patch` | **New** — DTS `lcd_frm` 1 → 0, the single display delta (§B.3) |
| `scripts/build_rg28xx_kernel.sh` | Apply 0023 after 0021; `EXPECTED_DTS_SHA256` → `a860e976…`; compiled-DTB contract `lcd_frm: 0` with the A/B reasoning; chain comments updated |
| `scripts/rg28xx_image.py` | `eventhub_canonical_name()` + `parse_keylayout_maps()` helpers; validate_tree asserts both keylayout files via the simulated derivation; patch-0023 wiring assertion; ALPHA16.md marker block |
| `scripts/verify_rg28xx_image.py` | Same canonicalisation simulation; finished-image assertion now requires the derived filename (and the raw-name copy) with the exact maps |
| `tests/test_rg28xx_image.py` | Prior rounds' builder-hash / `lcd_frm` assertions moved to the alpha.16 contract; new `test_alpha16_…` (§Test) |
| `ALPHA16.md` | This file |
| DTS timings (other than frm), panel driver, patches 0003–0022 | Untouched |

Host verification: `python3 -m unittest discover -s tests` —
**68/68 pass** (67 prior + the new alpha.16 test);
`validate_tree` PASS on the real tree; the DTS chain derivation
above was reproduced locally file-for-file. Teeth checks: with
the canonical keylayout removed from a scratch copy of the tree,
`validate_tree` fails with "gamepad keylayout
soc_03000000_gpio_keys.kl is missing"; the new finished-image
verifier, run against the run #39 image, fails with "finished
vendor image gamepad keylayout soc_03000000_gpio_keys.kl is
missing or drifted" — the exact defect run #39 shipped. No merge
and no image build are part of this round.

---

## Test protocol (hardware, for the build that follows this PR)

Charge first, flash as usual (.img → .bin → Recovery Utility
"Use local image"), hands off until the launcher settles.

1. **Controls retest (workstream A)** — the decisive artefact is
   the logcat EventHub line for the gamepad, which must read
   `keyLayout='/vendor/usr/keylayout/soc_03000000_gpio_keys.kl'`
   (not Generic.kl). Then the alpha.15 controls protocol:
   D-pad moves tile focus, A opens, B returns, Start/Menu,
   L1/R1, Vol+/Vol− — pass = every control acts as labelled.
2. **Display (workstream B)** — boot video full length, then a
   **launcher close-up**: pass = a single image (one clock, one
   set of tiles). If the duplication persists with frm bypassed,
   frm is exonerated on hardware and the fault is in the DE/HWC
   first-commit path (the alpha.15 §A.4 suspect) — the close-up
   plus the unchanged log signatures below are what the next
   round will be built on.
3. **Log capture** (boot report + logcat):
   - EventHub pass line as in (1).
   - `getDisplayVsyncTimestamp` failures stay at **zero**
     (patch 0022 regression check).
   - The dclk self-report still reads
     `dclk(24000000), target(24000000)`, `STARTUP_LAYOUT_VALID=1`,
     and the boot reaches BOOT_COMPLETED.
