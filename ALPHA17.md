# Alpha.17 — the porch revert: lcd_ht/lcd_hbp back to the run-#36 contract as one variable

Base: alpha.16 (merge `3437cd0`, PR #13). Trigger: run #40
hardware test, 2026-12-13 — alpha.16's `lcd_frm` 1→0 build
boots, the canonical keylayout works (controls live), and the
Android-stage picture is **still wavy and duplicated at half
height**. `lcd_frm` is therefore exonerated: the duplication
persists with FRM bypassed.

## 1. What run #40 completes: the correlation table

| Run | Build | lcd_ht / lcd_hbp / lcd_frm | Android-stage picture |
|---|---|---|---|
| #36 | alpha.12 | 586 / 56 / 0 | **single** launcher (wavy/blurry) |
| #37 | alpha.13 | mainline set (544 / 24 / 0, div 13) | tiled 2×2 — set rejected |
| #38 | alpha.14 | 606 / 66 / 1 | duplicated at half height |
| #39 | alpha.15 | 606 / 66 / 1 (+ patch 0022 vsync fix) | duplicated (animation **and** launcher) |
| #40 | alpha.16 | 606 / 66 / **0** | duplicated — frm cleared |

With frm cleared by run #40, `lcd_ht` 606 and `lcd_hbp` 66 are
the **only display-contract delta left** between the
single-image run #36 and the three duplicated runs. The
separation is perfect across four runs and three builds, and
the geometry points the same way: the panel scans out native
480×640 portrait while Android presents 640×480 landscape
rotated, so "stacked at half height" in landscape is
duplication along the panel's **native horizontal** axis —
two 240-wide copies of the 480-wide native frame. lcd_ht and
lcd_hbp are the native-horizontal timing fields. A vertical
fault (lcd_vt/lcd_vbp, unchanged in every run) would duplicate
along the landscape width instead.

There is also a bundled refresh confound, recorded rather than
hidden: at 24 MHz, the 606 total gives 57.72 Hz while the 586
total gives 59.71 Hz, and Android's display model is
60.000004 Hz in every run's logcat. The 586 set nearly matches
the HWC/SurfaceFlinger vsync model; the 606 set does not. If
the picture unifies *and* the waviness improves, that is
evidence about the refresh mismatch, to be separated
afterwards — this round tests the porch contract as one
variable and does not pretend the two effects are separable
in a single build.

## 2. The honest framing: this deviates from stock, deliberately

Alpha.14's finding **stands as fact about stock**: both DTBs
inside the stock BaseOS image — the boot_package DTB the
bootloader runs and the boot.img DTB Anbernic's shipping
kernel runs — carry lcd_ht 606 / lcd_hbp 66 (and lcd_frm 1),
parsed directly from the image. Nothing in this round
retracts that, and patch 0021 (which set those values) stays
in the applied chain.

What has never been proven is narrower: those values under
**the donor Android DE/HWC commit path**. Alpha.16 §B.1 set
ht/hbp aside because they "moved toward stock" and the
bootloader stage running them is clean. That dismissal no
longer holds, because the bootloader stage is a reserved-FB
scanout (boot reports: `disp_reserve=1228800,…`, `smooth
display screen:0 type:1 mode:0`) — a different path from the
donor compositor's first commit, which is exactly where the
duplication appears. Stock values are proven in stock U-Boot
+ stock kernel, and in our bootloader stage. They are not
proven in the stage that is broken.

So alpha.17 is a **deliberate deviation test against the
donor HWC path**, documented as such — not a claim that stock
is wrong, and not a quiet rewrite of the alpha.14 record.

## 3. The change: patch 0024, one variable

- **Patch 0024** (`kernel/patches/0024-rg28xx-alpha17-porch-revert.patch`),
  applied after 0023 in `scripts/build_rg28xx_kernel.sh`:
  `lcd_ht` 606 → **586** (`0x25e` → `0x24a`) and `lcd_hbp`
  66 → **56** (`0x42` → `0x38`) in the DTS `lcd0` node.
  `lcd_frm` stays **0** (patch 0023, unchanged).
- The two fields move **together** because they are one porch
  structure (horizontal front porch 60→50, total blanking
  126→106). Splitting them would create a never-observed
  hybrid and waste a hardware cycle.
- Chain re-derived locally before shipping: pristine pinned
  DTS (SHA256 `0f40677f…`) → 0004+0010+0011+0014+0015 →
  `b8d6ebd8…` → +0021 → `6edbbd20…` → +0023 → `a860e976…` →
  +0024 → **`b8d6ebd8e769dcd549185ae1dd9df7f6b282f20443896cb2dc2177d151d0bd93`**,
  now `EXPECTED_DTS_SHA256`. That the chain lands back on the
  alpha.12 hash is expected and is the point: patch 0024
  exactly undoes 0021's ht/hbp, frm was already back at 0 via
  0023, so the shipped DTS is byte-identical to the run-#36
  contract file. Patch 0024 was applied standalone to the
  post-0023 file to confirm it produces exactly this hash.
- The compiled-DTB assertions in `build_rg28xx_kernel.sh` now
  expect `lcd_ht: 0x24a`, `lcd_hbp: 0x38`, `lcd_frm: 0`,
  `lcd_dclk_freq: 0x18` — every other asserted field is
  unchanged.

## 4. What did not change

Everything else, explicitly: patch 0022 (vsync timestamp arm —
proven in run #39, failures stay at zero), patch 0023 (frm),
the canonical keylayout `soc_03000000_gpio_keys.kl` (proven
in run #40), the panel init stream and `rg28xx_panel.c`
(byte-identical to stock, ALPHA15 §A.2), lcd_vt/lcd_vbp/
lcd_vspw, dclk/div (24 MHz / tcon_div 12 via patch 0018),
lcd_hv_clk_phase and polarity (0), the dispconfig, the boot
animation and bootlogo assets, the compact layout, the
AXP2202 charge contract (4100 mV / 1500 mA / 3000 mAh), and
every prior fix in the regression baseline.

## 5. Pass / fail criteria — decided before the build

- **Pass:** the launcher and boot animation render as a
  **single** full-frame image (one clock, one logo), with the
  log signatures in §6. Then the follow-up question is *why*
  the stock totals fail under the donor stack (refresh-model
  mismatch vs porch structure), and whether the bootloader
  handoff re-timing needs its own fix: the bootlogo may double
  again at the bootloader stage, as it did in run #36 — that
  is an acceptable diagnostic cost of this A/B; **the Android
  stage is the verdict.**
- **Fail:** the Android stage still duplicates on the exact
  run-#36 contract. Then lcd_ht/lcd_hbp are exonerated
  outright, timings are closed as a line of investigation,
  and the next build adds **DE layer/commit logging** (dst
  rect, stride, scaler state at first commit) instead of
  another timing change — current logs contain zero layer
  lines, which is why the commit path has been unfalsifiable
  from evidence so far.

## 6. Test protocol for the next build

**Charge the battery first**; keep the device on external
power, supervised, hands off until the launcher settles.
Flash as usual (.img → .bin → Recovery Utility "Use local
image").

1. **A boot video** — logo stage, ANBERNIC animation, launcher.
2. **A photo of the launcher** — pass = one clock, one set of
   tiles, full frame.
3. **A close-up photo of on-screen text** — the sharpness
   evidence (waviness is a separate fault from duplication;
   note whether it changed, but judge this round on the
   duplication).
4. **Boot report + logcat** via the launcher's EXPORT
   DIAGNOSTICS.

Pass signatures in the logs:
`rg28xx dclk check: tcon_clk(288000000) / tcon_div(12) =
dclk(24000000), target(24000000)`; EventHub loads
`keyLayout='/vendor/usr/keylayout/soc_03000000_gpio_keys.kl'`;
`getDisplayVsyncTimestamp` failures = 0; `BOOT_COMPLETED`
posted; `STARTUP_LAYOUT_VALID=1`.

## Files changed in alpha.17

| File | Change |
|---|---|
| `kernel/patches/0024-rg28xx-alpha17-porch-revert.patch` | **New** — DTS lcd_ht 606→586, lcd_hbp 66→56 (§3) |
| `scripts/build_rg28xx_kernel.sh` | Apply 0024 after 0023; `EXPECTED_DTS_SHA256` → `b8d6ebd8…`; compiled-DTB contract lcd_ht `0x24a` / lcd_hbp `0x38` with the deviation reasoning recorded |
| `scripts/rg28xx_image.py` | validate_tree: patch-0024 wiring assertion; ALPHA17.md marker block |
| `tests/test_rg28xx_image.py` | Prior rounds' builder-hash / lcd_ht / lcd_hbp assertions moved to the alpha.17 contract; new `test_alpha17_porch_revert_single_variable` |
| `ALPHA17.md` | This file |
| `DEVELOPMENT_STATE.md` | Alpha.17 section |
| Panel driver, patches 0001–0023, keylayouts, dispconfig | Untouched |
