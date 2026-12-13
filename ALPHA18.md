# Alpha.18 — Android-stage frame duplication: diagnose and sanitise the DE RTMX 3D-split trigger

Base: alpha.16 (merge `3437cd0`, run #40 image SHA256 `dddd08e2…`).
Trigger: run #40 hardware test, 2026-12-13 — user verdict (boots fine,
controls work, the two "NBERNIC" boot-animation logos and the doubled,
wavy Android-stage picture remain), boot report
`RG34XXSP-ANDROID-BOOT-REPORT-fa82b889.txt`, logcat
`RG34XXSP-ANDROID-LOGCAT-8a502c36.txt`; plus the alpha.17
investigation (`ALPHA17_INVESTIGATION.md`, evidence base for this
round, all runs #31–#40).

## Run #40 verdict (evidence)

| Item | Result | Evidence |
|---|---|---|
| Gamepad keylayout (alpha.16) | **Fixed, closed** — EventHub loads the canonical file; user confirms the controls work | logcat line 1888: `keyLayout='/vendor/usr/keylayout/soc_03000000_gpio_keys.kl'` |
| Vsync timestamps (patch 0022) | Still closed — zero `getDisplayVsyncTimestamp` failures | logcat, `grep -c` = 0 |
| Kernel dclk | On contract | boot report: `tcon_clk(288000000) / tcon_div(12) = dclk(24000000), target(24000000)` |
| Battery | Sane (the run #37 starved-capture problem did not recur) | `healthd: battery l=54 v=3723` |
| `lcd_frm` (patch 0023 A/B) | **Exonerated** — duplication persists at frm=0; the FRM variable is closed | user verdict on run #40 |
| Display | **Fault, unchanged** — Android stage only: frame duplicated at half height (boot animation and launcher), plus waviness. Bootloader stage clean | user verdict; consistent with runs #36–#39 |
| ABI fingerprint | **Recurs exactly as predicted** — two boots in the report, exactly one `copy_from_user fail` per boot (kernel time 17.88 s / 19.06 s, HWC start-up) | boot report lines 863 / 2545 |

## The mechanism (source-verified again this round)

Everything upstream of the display engine is proven: panel init
byte-identical to stock U-Boot's (alpha.15), the true-stock timing
contract in the compiled DTB (alpha.14), `lcd_frm` A/B-tested both
ways (alpha.16, run #40), vsync timestamps fixed (patch 0022), SF
buffer geometry correct (alpha.15 §A.4). The investigation's prime
suspect is the one in-tree mechanism that turns one frame into two
half-height presentations, re-read in the pinned source this round
(`de/lowlevel_v33x/de330/de_rtmx.c`, `de_rtmx_chn_layer_apply`,
line 1263ff):

- Any enabled layer with `config.info.fb.flags != 0` is treated as a
  stereo/3D source: `de_rtmx_get_3d_in_single_size()` rewrites the
  layer's **own crop in place** (TB/LI modes: `crop.height >>= 1`).
- If `config.info.b_trd_out` is also set, the driver **synthesises
  a second layer** in the next slot, sourced from the other half of
  the frame, with its output window offset by half the screen
  height (`de_rtmx_get_3d_out`, `frame1.y = frame0.y + scn_h/2`).

The trigger fields would be nonzero unintentionally, via the
investigation's C2/C3: the `disp_layer_config2` ABI drift between
the donor HWC (built against the donor kernel's 4.9.170 BSP
headers) and this kernel (`sizeof(struct disp_layer_config2) =
224`, measured host-side from the pinned header), fingerprinted by
the one `DISP_LAYER_GET_CONFIG2` `copy_from_user fail` per boot —
the HWC's read-back failing because `sizeof × count` overruns the
buffer it allocated at its own element size — or a device-level 3D
mode left on in the donor homlet stack, which would set
`b_trd_out` silently.

The refutation check required before shipping was performed: the
mechanism exists exactly as documented, on the only DE variant
compiled for sun50iw9 (`lowlevel_v33x/de330`), and no source reading
this round contradicts it. The fix below therefore ships as
designed; the logging it carries is what turns the next boot report
into the proof or the refutation.

## What this round changes — patch 0025 only

One kernel patch, `0025-rg28xx-alpha18-rtmx-3d-sanitise.patch`,
touching two files. No DTS, timing, panel, frm or userspace change;
the display contract stays exactly as on current `main`.

1. **Diagnostic dump** (`dev_disp.c`, `DISP_LAYER_SET_CONFIG2`):
   for the first 30 commits bound for the LCD output, log a header
   (`rg28xx disp2: set_config2 commit N disp D count C elem 224`)
   and, per enabled layer, the fields exactly as parsed from
   userspace — channel, layer_id, crop (pixel units, `>>32`, the
   same convention as the driver's own `disp_lyr_dump`), frame,
   `fb.flags`, `b_trd_out`, `out_trd_mode`. This is the parsed
   request **before** any sanitising.
2. **Sanitisation at the manager boundary** (same site, immediately
   before `mgr->set_layer_config2(...)` is called): for layers
   bound to an LCD output (`dispdev->type ==
   DISP_OUTPUT_TYPE_LCD`, the file's own idiom), force
   `info.fb.flags = DISP_BF_NORMAL` (0) and `info.b_trd_out =
   false`. A 2D panel can never legitimately use the stereo split,
   so this is safe by construction, and it kills the mechanism
   whether the nonzero fields came from ABI stride drift or a
   leftover 3D mode. Every change is logged
   (`rg28xx disp2: sanitised lyr … flags 0x…->0x0 trd …->0`),
   bounded to the first 30 changes.
3. **RTMX tripwire** (`de_rtmx.c`): a `DE_WRN`
   (`rg28xx: 3d-split branch on lcd output: …`) whenever the 3D
   branch is entered with `ctx->output.tcon_id == 0` — the LCD
   TCON (`disp_al_device_set_output_type` selects TCON 1 only for
   HDMI/TV) — bounded to the first 30 entries per boot. With the
   sanitiser active this is expected to stay silent; if it fires,
   a config path bypassed the manager boundary and the line names
   the trigger values.
4. **GET_CONFIG2 drift measurement** (`dev_disp.c`,
   `DISP_LAYER_GET_CONFIG2`): the failing `copy_from_user` now also
   logs `rg28xx disp2: get_config2 size drift: kernel elem 224
   count C want W user accessible A`, where `A = W − uncopied`
   (the return value the old code discarded) bounds the donor's
   element size. The ioctl still returns `-EFAULT` exactly as
   before — this round measures the drift, it does not translate
   it. Compat translation stays reserved for the case where the
   new dump shows shifted crop/frame values (investigation §4.3);
   if the parsed primary layer is coherent, no translation is
   needed and none is guessed at.

All three log windows are bounded at 30 per boot (the dump and the
tripwire count events, the sanitiser counts changes), so the HWC's
per-frame commit rate cannot spam the boot report; the trigger, if
real, is present from the first commits and lands inside the
window.

## What the next boot report must show

Grep targets, in order:

```
grep -n "rg28xx disp2" RG34XXSP-ANDROID-BOOT-REPORT-<next>.txt
grep -n "rg28xx: 3d-split" RG34XXSP-ANDROID-BOOT-REPORT-<next>.txt
grep -n "copy_from_user fail" RG34XXSP-ANDROID-BOOT-REPORT-<next>.txt
```

Reading the result:

| Observation | Conclusion |
|---|---|
| Dump shows primary layer `flags[0x…]` nonzero and/or `trd[1,…]`, followed by `sanitised` lines | **Mechanism confirmed and fix active.** The launcher photo decides the round: single frame = duplication closed. |
| Dump shows `crop[0,0,480,640] frame[0,0,480,640] flags[0x0] trd[0,0]` on the primary layer, no `sanitised` lines, picture still doubled | **C1 refuted as the cause.** The parsed request is clean; the fault is downstream of parsing (DE programming of a correct request) and the hunt reopens there with the dump as the baseline. |
| Dump shows crop/frame **shifted or garbled** (not merely flags) | **ABI drift proper (C2).** Read the donor element size off the `get_config2 size drift` line (`accessible / count`) and build the compat translation the investigation reserved — do not extend the sanitiser to guess at geometry. |
| `3d-split branch on lcd output` lines appear despite the sanitiser | A config path bypasses the `DISP_LAYER_SET_CONFIG2` boundary (restore/RTWB paths are the suspects); the line's flags/trd values name what it carries. |
| `get_config2 size drift` line | Expected once per boot, next to the surviving bare `copy_from_user fail`. `want` will be `224 × count`; `user accessible` is the new datum. |

Unchanged pass marks that must still hold: the `rg28xx dclk check`
self-report at 24000000/24000000, `STARTUP_LAYOUT_VALID=1`,
BOOT_COMPLETED, zero vsync-timestamp failures, EventHub loading
`soc_03000000_gpio_keys.kl`.

The waviness is **not** addressed by this round: the investigation
ranks DCLK phase (`lcd_hv_clk_phase` 0→1) as its likely cause and
explicitly forbids stacking it with the duplication fix. It is the
next single-variable build once duplication closes.

## Relation to PR #14 (alpha.17 porch A/B)

Independent and orthogonal. Patch 0024 (PR #14) touches only the
DTS porch fields; patch 0025 touches only `dev_disp.c` and
`de_rtmx.c`. 0025 applies on current `main` and equally on top of
#14, in either merge order; the two rounds share only
`build_rg28xx_kernel.sh` / `rg28xx_image.py`, where the additions
sit in separate blocks (kernel-patch wiring vs DTS wiring; the
patch-presence assertions are additive).

## Files changed in alpha.18

- `kernel/patches/0025-rg28xx-alpha18-rtmx-3d-sanitise.patch` (new)
- `scripts/build_rg28xx_kernel.sh` — apply 0025 after 0018, with
  the rationale comment block
- `scripts/rg28xx_image.py` — `validate_tree` asserts 0025 exists
  and is wired into the kernel build (the 0022/0023 pattern)
- `ALPHA18.md` — this file

Patch verification performed locally: the full kernel patch
sequence of current `main` (0008, 0009, 0001, 0003, 0007, 0022,
0005, 0006, 0012, 0013, 0016, 0018) was applied in build order to
the pinned sources, 0025 applied on top, and the results diffed
byte-identical to the hand-edited files the patch was generated
from.

## Test protocol (hardware, for the build that follows this PR)

1. **Charge the battery first** (run #37's capture starved at 0%).
2. Flash, external power, hands off ≥ 5 minutes.
3. Boot video (stages), launcher photo, **text close-up** — the
   duplication pass/fail and the sharpness surface.
4. Controls retest (must stay fixed): D-pad navigation, A opens,
   B back.
5. Boot report + logcat from the card — the `rg28xx disp2` lines
   above are the round's primary evidence.
6. If shell access is available, the investigation's decisive
   capture still applies and now cross-checks the in-kernel dump:
   ```
   echo disp0 > /sys/kernel/debug/dispdbg/name
   echo getinfo > /sys/kernel/debug/dispdbg/command
   cat /sys/kernel/debug/dispdbg/info
   ```
   plus a `screencap` vs photo pair of the same launcher screen
   (screencap clean + panel doubled = scanout side, final proof;
   screencap doubled = composition side).
