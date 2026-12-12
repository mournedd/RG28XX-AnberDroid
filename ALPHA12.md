# Alpha.12 — the launcher crash loop, a true 24 MHz pixel clock, animation geometry, battery artwork

Branch `fix/alpha12-launcher-clock`, on top of `main` @ `0589e80`
(alpha.11 / PR #8). Evidence base: run #34 boot report
(`RG34XXSP-ANDROID-BOOT-REPORT-090a32ec.txt`) and logcat
(`RG34XXSP-ANDROID-LOGCAT-53c86979.txt`), the run #34 teaser
video (frames extracted and inspected), the donor v43 rootfs/appfs
extracted and inspected directly (including a dex-level audit of
`org.lineageos.platform.jar` with androguard), both earlier
research passes, the pinned kernel tree, and the run #34 image's
boot-resource partition (FAT contents extracted and rendered).

## Acceptance criteria (user, 2026-12-12) — status after run #34

| # | Criterion | Run #34 verdict | Alpha.12 change |
|---|---|---|---|
| 1 | Boots past the jumbled on-screen errors | ✅ Boot-log overlay gone (`boot log: no input device with a Select key`); no on-screen text | — (held) |
| 2 | Display AND rotation fixed | ⚠️ Rotation ✅ (upright landscape on hardware); refresh ✅ 59.7 Hz; picture **still wavy/blurry** at a 48 MHz pixel clock | Option C: true 24 MHz pixel clock (§2) |
| 3 | Android launcher/menu visibly reached | ❌ **Never reached — system_server crash-loops at boot phase 550** (§1) | Profiles feature undeclared; service never starts (§1) |
| 4 | Errors kept OFF the screen | ✅ (as #1) | — (held) |

Regression baseline from run #34 that this round must not break
(all verified in the run #34 logs): compact layout
`STARTUP_LAYOUT_VALID=1 … DATA_LAST=11051007` on both boots,
battery gauge `bat_radio:15/17` with healthd `chg=u`, ALSA
`#0: audiocodec` present, ACIN in its healthy stock state
(benign `axp2202-acin device is not configed, not use vbus-det`),
charge contract unchanged (4100 mV / 1500 mA / 3000 mAh, asserted
in the build), boot-log overlay dead, rotation props as alpha.11.

---

## 1. The launcher blocker — ProfileManagerService crash loop

### 1.1 Post-mortem: this bug predates alpha.11 — it predates every round

Run #34's logcat contains the same death three times
(system_server PIDs 3617, 5204, 2158, every ~55–75 s):

```
I LineageSystemServer: Attempting to start service org.lineageos.platform.internal.ProfileManagerService
I SystemServiceManager: Starting org.lineageos.platform.internal.ProfileManagerService
...
I SystemServerTiming: OnBootPhase_550_org.lineageos.platform.internal.ProfileManagerService
E SystemServiceRegistry: No service published for: wifi
E SystemServiceRegistry: android.os.ServiceManager$ServiceNotFoundException: No service published for: wifi
E SystemServiceRegistry: 	at org.lineageos.platform.internal.ProfileTriggerHelper.<init>(ProfileTriggerHelper.java:71)
E System : java.lang.RuntimeException: Failed to boot service org.lineageos.platform.internal.ProfileManagerService: onBootPhase threw an exception during phase 550
E System : 	at org.lineageos.platform.internal.ProfileTriggerHelper.getActiveSSID(ProfileTriggerHelper.java:192)
E Zygote : System zygote died with exception
```

The chain, verified against the donor binaries (not inferred):

1. The donor userspace is LineageOS-based. `LineageSystemServer`
   (in `/system/framework/org.lineageos.platform.jar`) starts the
   services listed in the string-array resource
   `config_externalLineageServices` (in
   `/system/framework/org.lineageos.platform-res.apk`): Lineage
   Audio, GlobalActions, Hardware, Settings, Performance,
   **Profiles**, Trust, LiveDisplay.
2. The RG28XX has no Wi-Fi hardware and no Wi-Fi HAL (the kernel
   log's HWINFO line reads `wifi hal name: (null)`), so the
   `com.android.wifi` APEX service never publishes a `wifi`
   binder service.
3. At boot phase 550, `ProfileManagerService.initialize()`
   constructs `ProfileTriggerHelper`, whose constructor calls
   `getSystemService(WIFI_SERVICE)` (logs the
   ServiceNotFoundException, returns null) and immediately calls
   `getActiveSSID()`, which dereferences the null `WifiManager`
   (`getConnectionInfo()`) → NullPointerException.
4. `SystemServiceManager` treats an `onBootPhase` exception as
   fatal by design: system_server dies, the zygote restarts it,
   and the loop repeats forever. The device sits at the boot
   animation — which is exactly what the user filmed for 2+
   minutes.

**This was never an alpha.11 regression and never a display
problem.** The service list, the feature files and the platform
jar are the donor's, unchanged in every build of this port; the
crash is deterministic on any boot that reaches phase 550.
Run #32's "unexplained system_server restart" (research item
R23) is the same bug: its first system_server (PID 2162) died
inside the logger's uncaptured gap at the same ~55–75 s mark,
and its second lifetime (PID 3551) is seen starting
ProfileManagerService identically before that capture ends.
Runs #31/#33 simply never captured long enough to record a
death. The display fault masked this bug for six rounds: while
the picture was garbled, nobody could see that Android itself
never finished booting.

### 1.2 The fix — use LineageSystemServer's own feature gate

Decompiling `LineageSystemServer.startServices()` from the donor
dex shows the start path is feature-gated:

```java
LineageSystemService svc = helper.getServiceFor(name);
if (pm.hasSystemFeature(svc.getFeatureDeclaration()))
    ssm.startService(svc.getClass());
else
    Slog.i(TAG, "Not starting service " + name
           + " due to feature not declared on device");
```

(per-service failures are caught and only `reportWtf`'d; the
fatal step is the later `onBootPhase`, which never happens for a
service that was never started.)

`ProfileManagerService.getFeatureDeclaration()` returns
`"org.lineageos.profiles"` (read from the dex). That feature is
declared by exactly one file in the whole image —
`/system/etc/permissions/org.lineageos.profiles.xml` (verified:
no other partition declares it) — and the file's own comment
documents this exact switch: *"If this xml isn't present on the
device, the service will not be published as a binder service!"*

Alpha.12 therefore removes that one declaration at system
staging time (`scripts/apply_profiles_fix.py`, wired into
`build_rg28xx_port.sh` next to the keymint/bootlog fixes; the
original is kept as `org.lineageos.profiles.xml.orig`, a suffix
PackageManager's permissions scan does not read). Nothing else
is touched: the service class, the platform jar and the other
seven Lineage services are byte-identical to the donor's.

Why this route, over the alternatives:

- **Dex null-check patch** (the fallback): would have to patch
  `ProfileTriggerHelper` bytecode in the jar *and* its preopted
  `.odex`/`.vdex` (the odex carries the compiled original code),
  and would fix only this one dereference — the same service
  also dereferences Bluetooth state in
  `maybeApplyActiveProfile`/`onReceive` (found in the audit
  below), a second latent crash on this BT-less device.
  Removing the service removes the whole fault class.
- **Stub Wi-Fi service**: publishing a fake `wifi` binder
  service to keep a cosmetic feature alive on hardware that
  will never have Wi-Fi is strictly more machinery, with its
  own failure modes, for zero user value.
- System Profiles are cosmetic (trigger-based bundles of
  settings). On a Wi-Fi-less handheld the feature's own
  designers provided the off switch; we used it.

**Build-time assertion:** `verify_rg28xx_image.py` now fails
any finished image whose `/system/etc/permissions` still lists
`org.lineageos.profiles.xml`, and records
`profile_manager_feature_undeclared: true` in the verification
report.

**Pass signature for the next test:**

```
I LineageSystemServer: Not starting service org.lineageos.platform.internal.ProfileManagerService due to feature not declared on device
```

…a single system_server lifetime for the whole capture, boot
phases advancing through 550 → 1000, `sys.boot_completed=1`,
and the HOME intent starting RG28XXHome.

### 1.3 Sibling audit — the other seven Lineage services

Every other service in `config_externalLineageServices` was
audited at dex level for the same fault shape (dereferencing a
manager for hardware this device does not have, during
construction/`onStart`/`onBootPhase`):

| Service | Feature gate | Boot-path findings | Verdict |
|---|---|---|---|
| LineageAudioService | `org.lineageos.audio` | No `getSystemService`/`ServiceManager`/`LocalServices` calls in any boot-path method | Safe |
| LineageGlobalActionsService | `org.lineageos.globalactions` | None | Safe |
| LineageHardwareService | `org.lineageos.hardware` | None | Safe |
| LineageSettingsService | `org.lineageos.settings` | None | Safe |
| PerformanceManagerService | `org.lineageos.performance` | None | Safe |
| TrustInterfaceService | `org.lineageos.trust` | Phase 1000: `NotificationManager` (always published — safe); `IUsbRestrict.getService()` HIDL lookup sits inside a try/catch in the dex | Guarded — watch item (§6) |
| LiveDisplayService | `org.lineageos.livedisplay` | Phase 1000: `DisplayManager` + `PowerManagerInternal` (both always present); sub-features self-remove when `getCapabilities()` reports no support — designed degradation. Its `TwilightTracker` uses `LocationManager`, which SystemServer always publishes | Safe by design — watch item (§6) |
| **ProfileManagerService** | `org.lineageos.profiles` | Wi-Fi dereference at phase 550 (fatal), Bluetooth dereference in trigger paths | **Disabled (§1.2)** |

A whole-jar scan for Wi-Fi/Bluetooth/NFC/telephony/fingerprint
type references across all `org.lineageos.platform.internal`
classes found the risky references **only** in the
ProfileManagerService family (`ProfileManagerService`,
`ProfileTriggerHelper`). The only other hits were
`AmbientLuxObserver` → SensorManager and `TwilightTracker` →
LocationManager, both unconditionally published by
SystemServer.

Honest residual: because system_server has *always* died at
phase 550, **boot phases 600–1000 have never executed on this
hardware in any build**. The audit above is static (dex-level);
the two watch items in §6 are how the next capture closes the
question empirically.

---

## 2. Display — Option C: a true 24 MHz pixel clock

Run #34 proved alpha.11's Option A landed exactly as designed:

```
[DISP] rg28xx dclk check: disp 0, tcon_clk(288000000) / tcon_div(6) = dclk(48000000), target(48000000)
```

The `lcd_clk_config` mismatch warning is gone, SurfaceFlinger
reports 60.000004 fps, and the refresh is an honest 59.7 Hz —
**yet the user's video shows the picture still wavy/blurry.**
With refresh eliminated as a variable, the remaining suspect is
the pixel clock itself: the panel is still being driven at
48 MHz, twice the ~24 MHz class the ST7701 is designed around
(alpha.11 §1.3 records the datasheet situation: module specs
list typ 24 MHz, one variant's range tops out at 30 MHz; 48 MHz
was tolerated without damage but never produced a clean
picture).

Alpha.12 activates the prepared Option C:

- Patch **0018** is now applied by the kernel builder (after
  0013/0016): the `clk_tbl` HV row becomes
  `{LCD_IF_HV, 12, 1, 1, 0}` — `tcon_div` 6 → 12. This is the
  divider the BSP really programs into the TCON0 DCLK register
  (`disp_al_tcon.c:170/:628` → `tcon0_set_dclk_div`,
  `de_lcd.c:1161`; verified in the pinned tree in alpha.11, and
  the patch chain 0012→0016→0018 was re-verified against the
  pinned tree's file this round).
- The alpha.11 DTS timing patch (0017) is **no longer
  applied**: Option A's compensation is removed cleanly, so the
  DTS returns to the stock totals — `lcd_dclk_freq=24`,
  `lcd_ht=586`, everything else stock. Request math:
  24 × 12 × 1 = 288 MHz, still an exact pll_video0x4 table rate;
  the pass-through TCON clock stays 288 MHz; the hardware
  divider produces a **real 24 MHz pixel clock** at the designed
  59.70 Hz (24 MHz / (586 × 686)).
- `EXPECTED_DTS_SHA256` updated to the re-derived chain value
  `b8d6ebd8…` (stock + 0004 + 0010 + 0011 + 0014 + 0015; the
  chain was re-applied locally from the pinned Knulli DTS source
  and the hash reproduced byte-for-byte), and the compiled-DTB
  assertions again pin `lcd_ht=0x24a` / `lcd_dclk_freq=0x18`
  alongside the rest of the (unchanged, stock) display contract.
- Patch 0013's self-report is unchanged and now proves the new
  state from the log itself. **Pass signature:**

```
[DISP] rg28xx dclk check: disp 0, tcon_clk(288000000) / tcon_div(12) = dclk(24000000), target(24000000)
```

with **no** `lcd_clk_config` mismatch line (request == real:
pll(288000000), clk(288000000), dclk(24000000)).

**`lcd_hv_clk_phase` — evaluated, deliberately not changed.**
The DCLK sampling edge was the other named suspect (research
STR-1). The stock DTS ships `lcd_hv_clk_phase=0`, the compiled
DTB assertion already pins 0, the vendored panel init stream
contains no phase override, and no source surveyed this round
(mainline's RG28XX ST7701 mode included) supports a *specific*
different value for this panel. Shipping a guessed phase flip
stacked on the clock change would burn the next hardware test's
discriminating power: if the picture is still wavy at a true
24 MHz, `lcd_hv_clk_phase` 0→1 is the documented next
single-variable test (§7). One variable per test is what got
the clock solved; it stays the rule.

---

## 3. Boot animation cropped at the right edge — asset geometry

The donor's `/system/media/bootanimation.zip` is authored for
the donor panel: `desc.txt` reads `720 480 24` and all 24 frames
are 720×480 PNGs (extracted and measured). The RG28XX landscape
surface is 640×480, so the animation renders oversized and is
cropped at the right edge — the run #34 video's ANDR36OID arc
running off the panel. The same logcat's `DisplayDeviceInfo` is
a correct `640 x 480 … density 280`, so this is an
asset-geometry fault, **not** a SurfaceFlinger/display
configuration fault; no SF/display config was changed for it,
and there is no evidence the Android UI itself is cropped (the
UI has never been visible yet — §1 saw to that; the §7 protocol
re-checks with a `screencap` once the launcher renders).

Fix: the animation was re-authored at the panel's real
geometry and is installed at staging time
(`scripts/apply_bootanimation_fix.py`, asset
`assets/boot/rg28xx-bootanimation.zip`, donor original kept as
`bootanimation.zip.orig`). Method: **center crop**, not rescale
— the content bounding box measured across all 24 frames is
x 209..511, y 163..375, well inside the 720→640 center-crop
window (x 40..679), so no content is lost and the aspect ratio
is preserved exactly (a squeeze would distort the arc by
12.5%). The verifier asserts the finished image's animation:
`desc.txt` first line `640 480 24` and first frame 640×480.

Not changed: the donor's user-selectable alternate themes
(`bootanimation-{retro,orbit,signal,cartridge,xp}.zip`, chosen
via `persist.andr36oid.bootanimation`) are still 720×480 donor
assets and would show the same crop if selected; the default
animation is the one every boot shows. Re-authoring the themes
is the same mechanical crop if the user wants it later.

---

## 4. Off-mode battery graphic rotation

Where it is controlled: the charger-mode battery art is part of
the Allwinner bootloader charge-display asset set in the
boot-resource FAT partition (`/BAT/`: `battery.bmp`,
`bat0..bat10.bmp` frames, `bat_empty.bmp`, `low_pwr.bmp`, …),
shown by the pre-Android bootloader chain (the stock boot0 /
U-Boot this build keeps unchanged) during the charger-mode
pre-boot. Our image tooling modifies exactly one file in that
set: `/BAT/BATTERY.BMP`, the 250×120 battery icon taken from the
stock RG28XX image.

The fault: since the stock-image donor path was introduced,
`stock_donor()` installed that file through
`rotate_bmp_180()` — by analogy with the bootlogo. The analogy
was wrong. The bootlogo asset is **this port's own artwork**,
authored for this build, and its 180° rotation is part of its
validated on-screen result. `battery.bmp` is **Anbernic's
production artwork**, authored upright for the stock charge
display (both files were rendered this round: the stock source
reads upright exactly as authored — battery body, nub left,
bolt up; the rotated file we have been installing reads
upside-down). Installing Anbernic's file pre-rotated by 180° is
what the user filmed as the wrongly-rotated battery art.

Fix: the stock battery artwork is now installed
**byte-identical** (`"battery": battery_source` in
`rg28xx_image.py`); the build manifest records
`battery_rotation_degrees: 0`. The bootlogo rotation is
unchanged (180°, our own asset).

Stated precisely, the limit of this fix: every other file in
the /BAT set is inherited untouched from the donor base image,
and the charge display itself is stock bootloader code we do
not modify. If the battery screen still renders wrongly after
this change, the cause is in the bootloader's charge-display
composition — which shares the pre-Android unrotated
framebuffer chain discussed in §5 — and not in any file this
build controls; the de-rotation is nonetheless strictly a
return to the stock-validated state of the one file we touch.

---

## 5. Cosmetic note — the doubled Anbernic logo (not a fix item)

The user observed **two Anbernic logos in one power-on
sequence** in run #34 (the teaser video shows the logo rendered
doubled/wrapped on screen during the pre-Android stage). Two
mechanisms, both pre-Android and both expected for this
bootloader chain:

1. **A charger-mode pre-boot is a separate boot.** Run #34's
   boot report contains three kernel boots from one power-on
   session: boot 1 with `androidboot.mode=charger,
   bootreason=charger` (the device was plugged into USB), then
   normal boots. Each boot is preceded by its own bootloader
   logo display — stock Allwinner behaviour whenever USB power
   is attached at power-on.
2. **The pre-Android logo is drawn through the unrotated
   reserved framebuffer** (480×640, `virtual=480x1280`,
   `disp_reserve=1228800,0x7bf23800`) with no rotation stage,
   and the smooth-display handoff that would carry one clean
   image into the kernel is known-broken in this chain
   (`Fb_copy_boot_fb` → `no boot_fb0` on every normal boot,
   research item R5), so the logo is re-drawn rather than handed
   off, and renders wrapped/doubled in the portrait buffer.

Verdict: cosmetic, confined to the pre-Android stages, and not
abnormal for this bootloader chain. It does not affect the
Android picture (SurfaceFlinger rotation is proven working,
run #34). On a plain power-button boot with no USB attached,
boots are single and the logo presents once. Not treated as a
fix item; it resolves as a side effect of boots becoming single
and stays on the watch list only.

---

## 6. Watch items for the next capture

- **Phases 600–1000 run for the first time ever** (§1.3).
  Signatures to check: TrustInterfaceService phase 1000 (any
  `IUsbRestrict` failure must appear as a *caught* error, not a
  system_server death) and LiveDisplayService phase 1000
  (feature removals are expected; a death is not).
- Run #32/#34's other known noise remains documented in
  ALPHA11.md §9 (vsync timestamp fallback, binder ioctl spam,
  idmap2d, SELinux denials under permissive) — unchanged, none
  of it blocks the launcher.
- Audio: the kernel-side codec defaults were fixed in
  alpha.11 (patch 0015); the donor HAL's `audio_route` name
  mismatch remains the known residual for the first listening
  test, which only becomes possible once the launcher runs.

## 7. Next hardware test protocol

1. Flash, then **hands-off for ≥5 minutes** on external power —
   no buttons — one continuous capture (boot report + logcat).
2. Photograph the panel at: logo stage, ~30 s, and the launcher.
3. Display the test card (1-px vertical lines, solid R/G/B/
   white, mid-grey, gradient) and photograph it.
4. From a shell (or the report): `getprop sys.boot_completed`,
   `getprop ro.surface_flinger.primary_display_orientation`,
   `dumpsys SurfaceFlinger`, one `screencap`.

**Reading the results:**

- `Not starting service …ProfileManagerService due to feature
  not declared on device` + **one** system_server lifetime +
  phases reaching 1000 + `sys.boot_completed=1` + RG28XXHome
  started ⇒ the crash loop is dead and the launcher criterion
  is met. Any new system_server death ⇒ its stack is in the
  logcat; §6 names the two suspects to check first.
- `rg28xx dclk check … tcon_div(12) = dclk(24000000),
  target(24000000)` and no `lcd_clk_config` mismatch line ⇒
  Option C landed. Test card sharp ⇒ the display criterion is
  fully met. Still wavy ⇒ the next single variable is
  `lcd_hv_clk_phase` 0→1 (STR-1); do not stack anything else
  onto that test.
- Boot animation fills the width exactly, arc fully on screen
  ⇒ geometry fix landed. If the *launcher UI* (not the
  animation) looks cropped, compare `screencap` against the
  photo: screencap correct + photo cropped ⇒ panel/HWC path;
  screencap cropped too ⇒ SF configuration — a new fault, not
  §3's.
- Charger-mode battery icon upright (plug in while off) ⇒ §4
  landed.
- `STARTUP_LAYOUT_VALID=1`, gauge sane, `chg=u`, `#0:
  audiocodec`, `boot log: no input device with a Select key`
  ⇒ regression baseline intact.

## 8. What was NOT changed

Compact layout + native-init byte patch, alpha.9 gauge fix,
alpha.9/alpha.11 audiocodec bindings, alpha.11 ACIN revert and
usb_power hardening, alpha.11 rotation props and boot-log
overlay patch, charge contract, Magisk-free design, the other
seven Lineage services, the donor platform jar, and the stock
boot0/U-Boot — all untouched.
