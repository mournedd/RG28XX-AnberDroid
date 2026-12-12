# Alpha.8 — AXP2202 PMIC driver (vendored)

Branch: `fix/alpha8-axp2202`. Status: **implemented, not built, not
hardware tested.** No claim is made until the GitHub Actions kernel build
passes and the checklist below passes on a real RG28XX.

## The problem (from alpha.7)

The stock RG28XX DTS carries a complete AXP2202 PMIC node (twi5 @0x34:
all regulators, battery + USB power supplies, PEK power key), but the
pinned Orange Pi H700 4.9.170 kernel tree contains no AXP2202 driver:

- `drivers/mfd/axp2101-i2c.c` has no `x-powers,axp2202` match, and the
  tree's axp2101 regulator description covers only the AXP2101 rail map.
- `drivers/power/supply/` in that tree has **no axp2101-family power
  supplies at all** (no battery/USB/charger entries in its Kconfig or
  Makefile) — the family power section was trimmed from that BSP line.

Result on alpha.6/alpha.7 hardware: zero PMIC lines in the boot log,
dummy regulators everywhere, no battery reporting, the device only runs
plugged in, and the audio codec cannot get its `avcc` supply
(`axp2202-cldo1`), so no soundcard registers.

## Chip identity — AXP2202 is the AXP717

Allwinner's BSP calls this chip **AXP2202**; the same silicon is sold
and mainlined as the X-Powers **AXP717**:

- Mainline support: Andre Przywara's series "regulator: Add X-Powers
  AXP717 PMIC support" (March 2024, lore.kernel.org) — *"Allwinner's BSP
  code often speaks of the AXP2202, this seems to be the same chip… a
  boot0 AXP2202 driver happily drove a chip labelled AXP717."* It added
  `x-powers,axp717` to `drivers/mfd/axp20x.c` and
  `drivers/regulator/axp20x-regulator.c`.
- Independent confirmation: the TrimUI Smart Pro S porting notes
  (github.com/MidG971/trimui_smart_pro_s) record a board silkscreened
  AXP717C whose PMIC is driven by the vendor as `axp2202` at 0x34.

Mainline targets 6.x DRM/regmap APIs and cannot be dropped into a 4.9
BSP tree, so mainline is used here as the **authoritative register
reference**, and the implementation is vendored from a 4.9 BSP tree
(below). Cross-check of the vendored tables against mainline AXP717
(`include/linux/mfd/axp20x.h`, `drivers/regulator/axp20x-regulator.c`):

| Item | Vendored BSP (AXP2202) | Mainline (AXP717) |
|---|---|---|
| DCDC1–4 voltage registers | 0x83–0x86 | 0x83–0x86 |
| DCDC enable register | 0x80 | 0x80 |
| LDO enable registers | 0x90 / 0x91 | 0x90 / 0x91 |
| ALDO1 / BLDO1 / CLDO1 / CPUSLDO regs | 0x93 / 0x97 / 0x9b / 0x9f | 0x93 / 0x97 / 0x9b / 0x9f |
| DCDC1 ranges | 500–1220 mV @10 mV, 1220–1560 mV @20 mV | identical |
| DCDC2 ranges | same + 1600 mV @100 mV segment | identical (top selector differs by one step; clamped by DTS max) |
| DCDC3 ranges | 500–1220 @10 mV, 1220–2220 @20 mV | identical |
| DCDC4 / LDO ranges | 1000–3700 @100 mV / 500–3500 @100 mV | identical |

## What was vendored, from where

Source: **YuzukiHD/TinyVision**, `kernel/linux-4.9` at commit
`356b94946a4887b721423f41711c7bc94fe74a18` — an Allwinner BSP Linux 4.9
tree shipping this exact driver family (the source ALPHA7.md named as
the candidate). Files are GPLv2 with original copyright headers
preserved, stored unmodified under `kernel/axp2202/` and installed over
the pinned tree by `scripts/build_rg28xx_kernel.sh`, the same pattern
as the RG28XX panel driver:

| Repo file | Installed as | Role |
|---|---|---|
| `axp2101.h` | `include/linux/mfd/axp2101.h` | Register map, `AXP2202_ID`, rail IDs |
| `axp2101.c` | `drivers/mfd/axp2101.c` | MFD core: AXP2202 regmap, IRQ chip, cells |
| `axp2101-i2c.c` | `drivers/mfd/axp2101-i2c.c` | Adds `{ "x-powers,axp2202", AXP2202_ID }` |
| `axp2101-regulator.c` | `drivers/regulator/axp2101-regulator.c` | AXP2202 rails: dcdc1–4, aldo1–4, bldo1–4, cldo1–4, rtcldo, cpusldo, drivevbus |
| `axp2101-pek.c` | `drivers/input/misc/axp2101-pek.c` | Power key (`x-powers,axp2101-pek`, AXP2202 IRQ map) |
| `axp2202_battery.c` + `axp2202_charger.h` | `drivers/power/supply/` | Fuel gauge + charger: registers `axp2202-battery`, programs charge voltage/current **from the DTS `pmu_*` properties**, loads the 128-byte battery model from the DTS `axp2202-parameter` node |
| `axp2202_usb_power.c` | `drivers/power/supply/` | USB power supply (`axp2202-usb-power-supply`) |
| `axp2202_gpio_power.c` | `drivers/power/supply/` | GPIO/ACIN virtual supply (`x-powers,gpio-supply`; that DTS node is `disabled` on RG28XX, so this is inert here) |

Plus patch `0008-rg28xx-axp2202-power-wiring.patch`: the Orange Pi
tree's `drivers/power/supply/Kconfig`/`Makefile` lack the family
entirely, so the patch adds `CONFIG_AXP2202_POWER` /
`CONFIG_AXP2202_GPIO_POWER` (TinyVision wording) and the three object
lines. It was dry-run verified against the pinned tree's actual files.

Plus patch `0009-rg28xx-axp2202-usb-type-4.9.patch`: the TinyVision
tree carries a backported `POWER_SUPPLY_PROP_USB_TYPE` (a power_supply
property added upstream after 4.9), and the pinned tree's
`include/linux/power_supply.h` does not have it — the first Actions
kernel build failed on exactly that symbol in
`axp2202_usb_power.c`, with the same use waiting in
`axp2202_gpio_power.c`. The vendored files stay unmodified in the
repo; at build time patch 0009 removes the property case from the USB
supply (the property was never in its `properties[]` array, so no
userspace-visible property is lost — status, online, present,
voltage, manufacturer and input-current-limit reporting are
unchanged) and keeps the SDP/DCP distinction — whose only consumer
is `axp2202_gpio_power.c`, picking the PC input-current limit — as an
internal exported helper, `axp2202_usb_is_sdp_type()`, declared in
`axp2202_charger.h`. The whole vendored family was audited against
the pinned tree's headers for the same class of problem
(power_supply property/function set, `power_supply_desc` fields,
regulator/regmap/gpio/devm APIs, Android `wake_lock`): the USB_TYPE
trio (`POWER_SUPPLY_PROP_USB_TYPE`, `POWER_SUPPLY_USB_TYPE_SDP`,
`POWER_SUPPLY_USB_TYPE_DCP` — the latter two are defined by
`axp2202_charger.h` itself) was the only post-4.9 dependency found.

The stock DTS is **not** modified: the vendored drivers parse exactly
the node the stock firmware ships (compatible strings, `pmu_*`
properties, regulator names). The H700 Android defconfig already builds
the family core (`CONFIG_MFD_AXP2101=y`, `CONFIG_MFD_AXP2101_I2C=y`,
`CONFIG_REGULATOR_AXP2101=y`, `CONFIG_INPUT_AXP2101_PEK=y`); the build
script additionally force-enables and requires `CONFIG_AXP2202_POWER=y`
and `CONFIG_AXP2202_GPIO_POWER=y` (built-in, not modules — regulators
are needed at boot), asserts the `axp2202-bat-power-supply` /
`axp2202-battery` strings in the built kernel image, and asserts the
PMIC node markers in the compiled DTB.

Not vendored: `axp2202_charger.c` from the same tree — an alternative
standalone charger driver that TinyVision itself does not wire into its
Makefile; charging is implemented inside `axp2202_battery.c`. The MFD
cell named `axp2202-gpio` has no separate GPIO driver in either tree;
it stays unbound, as on stock BSP builds.

## Safety contract

The battery driver takes every charge parameter from the DTS — there
are no driver-side charge defaults that can override it when the stock
node is present. The kernel build now asserts the stock values in the
compiled DTB and fails the build if they drift:

- Charge target voltage `pmu_init_chgvol` = 4100 mV
- Charge current `pmu_runtime_chgcur` / `pmu_suspend_chgcur` /
  `pmu_shutdown_chgcur` = 1500 mA
- Battery capacity `pmu_battery_cap` = 3000 mAh (the DTS value stock
  ships; Anbernic's retail spec says 3100 mAh — the stock value is
  kept, deliberately)
- Battery model: the 128-byte OCV/curve table from the stock DTS
  `axp2202-parameter` node; capacity reporting comes from the chip's
  fuel-gauge registers (no fake percentages).

Residual risk, stated plainly: this is the first time this kernel will
drive the charger. **First hardware tests must be supervised, on a
spare card, with the device attended: watch temperature by touch/IR
during the first charge, compare against stock firmware behaviour, and
do not leave the device charging unattended until a full charge cycle
has been observed to terminate correctly.**

## If it works, this revives

- Battery percentage, charging state and USB power reporting
  (`/sys/class/power_supply/axp2202-battery`, `axp2202-usb`)
- Unplugged operation (the alpha.6 device only ran on external power)
- The full regulator tree — including `axp2202-cldo1`, the audio
  codec's `avcc` supply, so the internal codec can finally probe and
  the "No soundcards found" failure should clear
- The PMIC power key (PEK) with the stock key layout
  (`axp2202-pek.kl` already ships in the vendor overlay)

## Build (GitHub Actions, user dispatches)

Actions → **Build RG28XX flashable image** → Run workflow → branch
**`fix/alpha8-axp2202`**. (The workflow file on this branch is still the
alpha.7 one — it builds whatever branch is selected; the image will
still be named/tagged alpha.7 by the workflow, which is cosmetic only.
Do not rename it inside this PR.)

## Hardware validation checklist (strict order, supervised)

1. **Kernel log identity**: dmesg shows the AXP2202 binding — expect
   lines from `axp2101` MFD probe, `axp2202-bat-power-supply` and
   regulator registrations; **no** "dummy regulator" for codec avcc,
   mmc or twi supplies that the PMIC provides.
2. **Regulator summary**: `cat /sys/kernel/debug/regulator/regulator_summary`
   (or dmesg) lists `axp2202-dcdc1..4`, `axp2202-aldo1..4`,
   `axp2202-bldo1..4`, `axp2202-cldo1..4`, `axp2202-cpusldo`,
   `axp2202-rtcldo` with voltages inside the DTS min/max ranges.
3. **Power supplies**: `/sys/class/power_supply/` contains
   `axp2202-battery` and `axp2202-usb`; battery `status`,
   `voltage_now`, `capacity` return plausible live values (not a
   constant 100%).
4. **Audio**: dmesg shows the internal codec probing without the
   `vcc33_audio`/`avcc` failure; `tinymix`/RetroArch produces sound —
   the "No soundcards found" line should be gone.
5. **Supervised unplug test**: with the system idle at the launcher,
   unplug external power. Device must stay up on battery. Reconnect
   after a short interval; note any glitch/reset.
6. **Charge observation (attended)**: from a partial charge, plug in
   and observe `status` = Charging, capacity rising, device/PMIC area
   not hot to the touch; leave plugged until `status` = Full / charge
   termination and confirm current tapers (battery `current_now`).
   **Stop and unplug if the device becomes hot.**
7. **Power key**: short/long power press behaves per stock (screen
   off / power menu / long-press off per `pmu_powkey_*`).
8. **Second boot**: reboot on battery alone; storage and launcher
   still intact.

Report back: full dmesg + logcat, the power_supply dumps from step 3,
and the results of steps 5–6.

## Known limitations / unproven

- The first Actions kernel build of alpha.8 failed compiling
  `axp2202_usb_power.c` (`POWER_SUPPLY_PROP_USB_TYPE` undeclared);
  patch 0009 above is the fix and is itself unproven until the next
  Actions run. The build stops at the first error file, so further
  errors in later-compiled files remain possible despite the audit.
- Nothing here is compiled until the Actions kernel job runs; the
  vendored files are from a sibling 4.9 BSP (different SoC targets:
  TinyVision is V853/T113-class), so a compile break in the kernel job
  is possible and will be visible there first. The wiring patch (0008)
  is dry-run verified; the C files cannot be compile-tested locally.
- AXP2202 temperature/TS reporting: the DTS sets
  `pmu_bat_temp_enable = 0`, so battery temperature reporting stays off,
  exactly as stock.
- Suspend/resume current and charge behaviour across a full cycle are
  hardware questions; see the safety contract above.
