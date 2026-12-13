#!/usr/bin/env bash
# Build the RG28XX Android kernel, matching Mali module, and DTB from source.
set -euo pipefail

usage() {
    echo "usage: $0 KERNEL_SOURCE TOOLCHAIN_PREFIX RG28XX_DTS OUTPUT_DIR" >&2
    exit 2
}

[ "$#" -eq 4 ] || usage
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
KERNEL_SOURCE="$(realpath "$1")"
TOOLCHAIN_PREFIX="$(realpath "$2")"
DTS_SOURCE="$(realpath "$3")"
OUTPUT_DIR="$(realpath -m "$4")"
EXPECTED_COMMIT=0cd0547ea405b84b5b60fbc92978ac1bc2b68055
EXPECTED_DTS_SOURCE_SHA256=0f40677ff8a4440af8e105b2be433b1aec0e04258cbc0c53c4f05f7c458698dd
EXPECTED_DTS_SHA256=b8d6ebd8e769dcd549185ae1dd9df7f6b282f20443896cb2dc2177d151d0bd93

[ -d "$KERNEL_SOURCE/.git" ] || { echo "ERROR: kernel source is not a Git checkout" >&2; exit 2; }
[ -x "${TOOLCHAIN_PREFIX}gcc" ] || { echo "ERROR: cross compiler not found: ${TOOLCHAIN_PREFIX}gcc" >&2; exit 2; }
[ -f "$DTS_SOURCE" ] || { echo "ERROR: RG28XX DTS not found: $DTS_SOURCE" >&2; exit 2; }
[ "$(git -C "$KERNEL_SOURCE" rev-parse HEAD)" = "$EXPECTED_COMMIT" ] || {
    echo "ERROR: kernel checkout is not the reviewed H700 source commit" >&2
    exit 2
}
printf '%s  %s\n' "$EXPECTED_DTS_SOURCE_SHA256" "$DTS_SOURCE" | sha256sum --check --strict
case "$("${TOOLCHAIN_PREFIX}gcc" -dumpversion)" in
    5.3.1) ;;
    *) echo "ERROR: RG28XX kernel requires the pinned Linaro GCC 5.3.1 toolchain" >&2; exit 2 ;;
esac

PANEL_DIR="$KERNEL_SOURCE/drivers/video/fbdev/sunxi/disp2/disp/lcd"
install -m 0644 "$REPO_ROOT/kernel/panel/rg28xx_panel.c" "$PANEL_DIR/rg28xx_panel.c"
install -m 0644 "$REPO_ROOT/kernel/panel/rg28xx_panel.h" "$PANEL_DIR/rg28xx_panel.h"
# Alpha.8: vendor the AXP2202 PMIC driver family. The pinned Orange Pi tree
# ships the axp2101 family core/regulator/PEK but with no AXP2202 variant
# (no "x-powers,axp2202" match, no AXP2202 regulator description) and its
# power/supply directory has no axp2101-family power supplies at all, so
# the complete stock DTS PMIC node was inert. The files under
# kernel/axp2202/ are the Allwinner BSP 4.9 driver family from
# YuzukiHD/TinyVision (kernel/linux-4.9 @
# 356b94946a4887b721423f41711c7bc94fe74a18, GPLv2, headers preserved),
# whose register map was cross-checked against mainline's AXP717 support
# (AXP2202 is the BSP name for the same chip): DCDC1-4 control registers
# 0x83-0x86, LDO enables 0x90/0x91, ALDO1 0x93, BLDO1 0x97, CLDO1 0x9b,
# CPUSLDO 0x9f and the DCDC voltage ranges all match. They are installed
# over the tree's family files, the same pattern as the panel driver
# above; patch 0008 adds the power-supply Kconfig/Makefile wiring the
# Orange Pi tree lacks, and patch 0009 adapts the vendored USB power
# driver to the pinned tree's 4.9 power_supply API (that tree has no
# POWER_SUPPLY_PROP_USB_TYPE). See ALPHA8.md.
AXP_DIR="$REPO_ROOT/kernel/axp2202"
install -m 0644 "$AXP_DIR/axp2101.h" "$KERNEL_SOURCE/include/linux/mfd/axp2101.h"
install -m 0644 "$AXP_DIR/axp2101.c" "$KERNEL_SOURCE/drivers/mfd/axp2101.c"
install -m 0644 "$AXP_DIR/axp2101-i2c.c" "$KERNEL_SOURCE/drivers/mfd/axp2101-i2c.c"
install -m 0644 "$AXP_DIR/axp2101-regulator.c" "$KERNEL_SOURCE/drivers/regulator/axp2101-regulator.c"
install -m 0644 "$AXP_DIR/axp2101-pek.c" "$KERNEL_SOURCE/drivers/input/misc/axp2101-pek.c"
install -m 0644 "$AXP_DIR/axp2202_battery.c" "$KERNEL_SOURCE/drivers/power/supply/axp2202_battery.c"
install -m 0644 "$AXP_DIR/axp2202_charger.h" "$KERNEL_SOURCE/drivers/power/supply/axp2202_charger.h"
install -m 0644 "$AXP_DIR/axp2202_usb_power.c" "$KERNEL_SOURCE/drivers/power/supply/axp2202_usb_power.c"
install -m 0644 "$AXP_DIR/axp2202_gpio_power.c" "$KERNEL_SOURCE/drivers/power/supply/axp2202_gpio_power.c"
patch -d "$KERNEL_SOURCE" -p1 --forward < "$REPO_ROOT/kernel/patches/0008-rg28xx-axp2202-power-wiring.patch"
patch -d "$KERNEL_SOURCE" -p1 --forward < "$REPO_ROOT/kernel/patches/0009-rg28xx-axp2202-usb-type-4.9.patch"
patch -d "$KERNEL_SOURCE" -p1 --forward < "$REPO_ROOT/kernel/patches/0001-rg28xx-panel.patch"
patch -d "$KERNEL_SOURCE" -p1 --forward < "$REPO_ROOT/kernel/patches/0003-allwinner-vsync-timestamp-compat.patch"
patch -d "$KERNEL_SOURCE" -p1 --forward < "$REPO_ROOT/kernel/patches/0007-allwinner-vsync-queue-consume.patch"
patch -d "$KERNEL_SOURCE" -p1 --forward < "$REPO_ROOT/kernel/patches/0022-rg28xx-alpha15-vsync-timestamp-arm.patch"
patch -d "$KERNEL_SOURCE" -p1 --forward < "$REPO_ROOT/kernel/patches/0005-rg28xx-legacy-audio-drivers.patch"
patch -d "$KERNEL_SOURCE" -p1 --forward < "$REPO_ROOT/kernel/patches/0006-sunxi-ion-cma-failure.patch"
# Alpha.10: patch 0012 sets lcd_div=2 for the LCD_IF_HV row of the
# lowlevel_v33x clk_tbl (the only low-level DE directory compiled for
# CONFIG_ARCH_SUN50IW9). DISP fixes the RGB TCON divider at 6, so with
# lcd_div=1 it requests pll_video0x4 = 24 MHz x 6 = 144 MHz — below that
# PLL's 288 MHz table floor — and the clock framework silently rounds
# the PLL up to 288 MHz, doubling the real pixel clock to 48 MHz
# (~119 Hz refresh, the soft/wavy/interleaved picture seen on hardware
# in every build so far). With lcd_div=2 the request is exactly the
# legal 288 MHz, the TCON clock lands at 144 MHz and dclk at the
# designed 24 MHz. See ALPHA10.md.
patch -d "$KERNEL_SOURCE" -p1 --forward < "$REPO_ROOT/kernel/patches/0012-rg28xx-alpha10-disp-hv-lcd-div.patch"
# Alpha.11: run #33 proved 0012 fixed only the REQUEST side (log:
# pll(288000000), clk(144000000) requested, clk real(288000000),
# dclk(48000000)). Root cause, traced in the pinned source:
# sun50iw9's tcon_lcd CCU clock is mux+gate only -- its periph entry
# in clk-sun50iw9.c (line 580) has the divider register/shift/width
# all zero, and clk-periph.c's set_rate is a silent no-op when the
# divider register is 0, so clk_set_rate(tcon_lcd, 144 MHz) can
# never take: lcd_div models a divider that does not exist, and the
# panel pixel clock is pll_video0x4 / tcon_div = 288/6 = 48 MHz in
# every build. Alpha.11 ships Option A (the lie-and-compensate
# timing muOS ships on the RG28XX itself): patch 0016 reverts
# 0012's lcd_div so the clk_tbl row is stock {6, 1, 1, 0} again,
# and DTS patch 0017 declares lcd_dclk_freq=48 with lcd_ht=1172, so
# the request math is honest (48 x 6 x 1 = 288, an exact PLL table
# rate), the real pixel clock stays 48 MHz, and the doubled line
# total restores the designed refresh: 48 MHz / (1172 x 686) =
# Alpha.12 supersedes the Option A choice (see ALPHA12.md): run
# #34 proved Option A landed exactly as designed (refresh 59.7 Hz,
# the lcd_clk_config mismatch warning gone, self-report
# dclk(48000000) == target(48000000)) but the picture was STILL
# wavy/blurry -- the remaining suspect is the 48 MHz pixel clock
# itself, twice the ~24 MHz class this ST7701 panel is designed
# for. Alpha.12 therefore activates the prepared Option C: patch
# 0018 changes the clk_tbl HV row's tcon_div 6 -> 12, the TCON0
# DCLK hardware divider the BSP really programs (disp_al_tcon.c
# -> tcon0_set_dclk_div), giving a true 24 MHz pixel clock at the
# stock totals (24 x 12 x 1 = 288, still an exact PLL rate), and
# the alpha.11 DTS timing patch is no longer applied, so the DTS
# keeps the stock lcd_dclk_freq=24 / lcd_ht=586. The 0013
# self-report now proves it from the log: expect
# tcon_clk(288000000) / tcon_div(12) = dclk(24000000),
# target(24000000).
patch -d "$KERNEL_SOURCE" -p1 --forward < "$REPO_ROOT/kernel/patches/0013-rg28xx-alpha11-dclk-self-report.patch"
patch -d "$KERNEL_SOURCE" -p1 --forward < "$REPO_ROOT/kernel/patches/0016-rg28xx-alpha11-revert-lcd-div.patch"
patch -d "$KERNEL_SOURCE" -p1 --forward < "$REPO_ROOT/kernel/patches/0018-rg28xx-alpha11-option-c-fallback-tcon-div.patch"
# Alpha.13's patch 0019 (tcon_div 12 -> 13) is intentionally NOT
# applied: it existed only to serve alpha.13's mainline timing set
# (DTS patch 0020), which run #37 REJECTED on hardware (see
# ALPHA14.md). Alpha.14 keeps patch 0018's tcon_div=12, so the
# pixel clock stays a true 24 MHz at lcd_dclk_freq=24 (24 x 12 =
# 288, an exact PLL table rate), and the 0013 self-report prints
# tcon_clk(288000000) / tcon_div(12) = dclk(24000000),
# target(24000000), exactly as in run #36.
# Alpha.7: patch 0002 (lcd_hbp 66 / lcd_ht 606 / lcd_frm 1) is intentionally
# NOT applied. Those values are not the stock RG28XX timings: the pinned
# Knulli/stock DTS ships lcd_hbp=56, lcd_ht=586, lcd_frm=0 (24 MHz dclk,
# 480x640, ~59.7 Hz), and the alpha.6 hardware log's 17.33 ms vsync period
# (57.7 Hz) proves the patched 606 total is what produced the unstable,
# partially-scanned-out panel. The stock values are asserted below
# (alpha.11's Option A exception via the DTS timing patch was
# reverted by alpha.12's Option C; hbp/frm and all other fields
# remain exactly stock).
patch --forward "$DTS_SOURCE" < "$REPO_ROOT/kernel/patches/0004-rg28xx-legacy-audio-bindings.patch"
# Alpha.9: patch 0010 fixes three DTS defects proven on hardware by the
# alpha.7/compact test (see ALPHA9.md): the gpio (acin) power-supply node
# the AXP2202 USB driver cross-references was disabled, so vbus-det and
# the acin supply never registered; the internal codec node carried only
# two of the three clocks the pinned sun50iw9 codec driver requires
# (pll_audio, pll_audiox4, codec_4x) and no vcc33_audio supply, so its
# probe failed -ENOENT; and codec_plat had no reg resource for the
# cpudai driver. The patched-DTS hash above covers 0004 + 0010 + 0011 + 0014 + 0015 + 0021 + 0023 + 0024.
patch --forward "$DTS_SOURCE" < "$REPO_ROOT/kernel/patches/0010-rg28xx-alpha9-dts-fixes.patch"
# Alpha.10: patch 0011 completes the acin fix alpha.9 started. Enabling
# gpio_power_supply exposed that the three PMU detect-GPIO properties
# (pmu_vbus_det_gpio, pmu_acin_usbid_drv, pmu_acin_det_gpio) carry only
# three argument cells while the sunxi pinctrl node declares
# #gpio-cells = 6, so OF phandle parsing fails ("arguments longer than
# property") and both AXP2202 power drivers fail to obtain their GPIOs.
# 0011 pads the three specifiers to the full six-cell sunxi form
# (port, pin, mul_sel, then 0xffffffff "no change" for pull/drv/data,
# the same filler the other specifiers in this DTS use). See ALPHA10.md.
patch --forward "$DTS_SOURCE" < "$REPO_ROOT/kernel/patches/0011-rg28xx-alpha10-acin-gpio-cells.patch"
# Alpha.11: patch 0014 returns gpio_power_supply to its stock
# status="disabled" (the exact inverse of 0010's status hunk; 0011's
# six-cell padding is kept). Run #33 proved the three PMU detect-GPIO
# specifiers name PH12/PH13/PH14, which do not exist on sun50iw9p1
# (PH has pins 0-10), so gpio_to_irq() returns -EINVAL: the gpio
# power driver failed its probe and the failure inside
# axp2202_acin_vbus_det_init() killed the whole axp2202 usb_power
# probe (-22). The donor DTBs carry the identical specifiers with
# this node disabled -- on shipping donor firmware the pins are
# never consumed and the driver uses PMIC-internal VBUS detection
# (AXP2202_COMM_STAT0). Alpha.11 restores that configuration and
# hardens the vendored axp2202_usb_power.c so a vbus-det GPIO
# failure can never unregister the USB supply again. The patched-DTS
# hash above covers 0004 + 0010 + 0011 + 0014 + 0015 + 0021 + 0023 + 0024 (see ALPHA14.md).
patch --forward "$DTS_SOURCE" < "$REPO_ROOT/kernel/patches/0014-rg28xx-alpha11-gpio-power-off.patch"
# Alpha.11: patch 0015 fixes the same six-cell disease in the codec
# node: gpio-spk (the speaker-amp enable) carried only three argument
# cells, so the run #33 log shows "OF: /soc@03000000/codec@0x05096000:
# arguments longer than property" twice per boot and the codec driver
# fell back to gpio-spk:0 -- the speaker amp could never be enabled
# even though the card registered. 0015 pads it to the full six-cell
# form, the last short GPIO specifier in the tree. The patched-DTS
# hash above covers 0004 + 0010 + 0011 + 0014 + 0015 + 0021 + 0023 + 0024 (see ALPHA14.md).
patch --forward "$DTS_SOURCE" < "$REPO_ROOT/kernel/patches/0015-rg28xx-alpha11-codec-gpio-spk-cells.patch"
# Alpha.11: patch 0017 was the DTS half of the Option A display
# fix (lcd_dclk_freq 24 -> 48 and lcd_ht 586 -> 1172). Alpha.12
# supersedes Option A with Option C (patch 0018, tcon_div 6->12;
# see ALPHA12.md), which restores the stock totals, so 0017 is no
# longer applied. Alpha.13's mainline timing set (patch 0020) is
# likewise no longer applied: run #37 rejected it on hardware
# (see ALPHA14.md). Alpha.14 instead corrects the one place the
# alpha.12 contract was never actually stock: the pinned DTS
# source is Knulli's U-Boot DTS, whose lcd0 carries ht=586,
# hbp=56, frm=0 -- but BOTH DTBs inside the stock BaseOS image
# (the boot_package DTB the bootloader runs, and the boot.img DTB
# Anbernic's shipping kernel runs) carry ht=606, hbp=66, frm=1,
# as does muOS on hbp/frm. Patch 0021 sets exactly those three
# fields to the true stock values, so the kernel timing contract
# is now identical, field for field, to the one the stock product
# uses in both of its stages. The patched-DTS hash above covers
# 0004 + 0010 + 0011 + 0014 + 0015 + 0021 + 0023 + 0024 (no 0017, no 0020).
patch --forward "$DTS_SOURCE" < "$REPO_ROOT/kernel/patches/0021-rg28xx-alpha14-stock-timings.patch"
# Alpha.16: patch 0023 is a deliberate single-variable A/B against
# run #39, NOT a correction of the stock contract: it returns
# lcd_frm to 0 (LCD_FRM_BYPASS) while ht/hbp and every other field
# stay at the true stock values 0021 established. Runs #38/#39
# (frm=1) duplicate the Android-stage frame at half height in the
# user's videos; run #36 (frm=0, same panel, same DE) showed a
# single launcher UI. The FRM audit behind this is in ALPHA16.md:
# struct panel_extend_para carries no FRM table at all, the stock
# panel's cfg_panel_info writes only the gamma and cmap tables
# (both byte-identical to ours), and the TCON FRM pattern table is
# a hard-coded constant inside tcon0_frm() in the pinned tree --
# so there is no panel-side FRM data to fix, and the enable bit
# itself is the only FRM variable left to isolate.
patch --forward "$DTS_SOURCE" < "$REPO_ROOT/kernel/patches/0023-rg28xx-alpha16-frm-bypass.patch"
# Alpha.17: patch 0024 reverts lcd_ht 606 -> 586 and lcd_hbp
# 66 -> 56 as ONE porch contract, lcd_frm staying 0 (patch
# 0023). This is a deliberate single-variable deviation test,
# NOT a correction of alpha.14: alpha.14's finding stands --
# both stock BaseOS DTBs carry ht 606 / hbp 66, so those values
# are the true stock contract. But stock values are proven only
# in the stock U-Boot + stock kernel chain and in our
# bootloader reserved-FB stage; they have never been proven
# under the donor Android DE/HWC commit path. The run record
# separates cleanly on exactly these two fields: run #36
# (ht 586 / hbp 56 / frm 0) is the only build ever observed
# with a single Android-stage image, while runs #38/#39/#40
# (ht 606 / hbp 66, frm 1 then 0) all duplicate the frame at
# half height, along the panel's native horizontal axis --
# the axis ht/hbp govern. Reverting both fields together
# restores the exact run-#36 lcd contract (the patched DTS is
# byte-identical to the alpha.12 chain, hash b8d6ebd8...);
# splitting them would create a never-observed hybrid. Pass =
# single full-frame launcher; fail = ht/hbp exonerated and the
# next round adds DE layer/commit logging instead of another
# timing change. See ALPHA17.md.
patch --forward "$DTS_SOURCE" < "$REPO_ROOT/kernel/patches/0024-rg28xx-alpha17-porch-revert.patch"
printf '%s  %s\n' "$EXPECTED_DTS_SHA256" "$DTS_SOURCE" | sha256sum --check --strict

export ARCH=arm64
export CROSS_COMPILE="$TOOLCHAIN_PREFIX"
make -C "$KERNEL_SOURCE" sun50iw9p1smp_h700_android_defconfig
# Match the Android-compatible settings embedded in the known-good H700 kernel
# where this public BSP exposes the same symbols. Motorcomm is also required by
# an unconditional helper reference in this source; RG28XX has no Ethernet PHY,
# so that driver remains dormant.
"$KERNEL_SOURCE/scripts/config" --file "$KERNEL_SOURCE/.config" \
    --enable MOTORCOMM_PHY \
    --enable FHANDLE \
    --enable CGROUP_DEVICE \
    --enable CGROUP_PERF \
    --enable MODULE_FORCE_LOAD \
    --disable HZ_300 \
    --enable HZ_100 \
    --set-val HZ 100 \
    --set-str CMDLINE "earlyprintk=sunxi-uart,0x05000000 loglevel=8 initcall_debug=0 console=ttyS0 init=/init" \
    --disable ANDROID_PARANOID_NETWORK \
    --enable INPUT_POLLDEV \
    --enable INPUT_JOYDEV \
    --enable KEYBOARD_GPIO_POLLED \
    --enable AXP2202_POWER \
    --enable AXP2202_GPIO_POWER \
    --disable FRAMEBUFFER_CONSOLE
make -C "$KERNEL_SOURCE" olddefconfig

MISSING_CONFIG=0
for required in \
    CONFIG_ANDROID_BINDER_IPC=y \
    CONFIG_ASHMEM=y \
    CONFIG_ZRAM=y \
    CONFIG_MODVERSIONS=y \
    CONFIG_MOTORCOMM_PHY=y \
    CONFIG_FHANDLE=y \
    CONFIG_CGROUP_DEVICE=y \
    CONFIG_CGROUP_PERF=y \
    CONFIG_MODULE_FORCE_LOAD=y \
    CONFIG_HZ_100=y \
    CONFIG_HZ=100 \
    CONFIG_INPUT_POLLDEV=y \
    CONFIG_INPUT_JOYDEV=y \
    CONFIG_KEYBOARD_GPIO_POLLED=y \
    CONFIG_MFD_AXP2101=y \
    CONFIG_MFD_AXP2101_I2C=y \
    CONFIG_REGULATOR_AXP2101=y \
    CONFIG_INPUT_AXP2101_PEK=y \
    CONFIG_AXP2202_POWER=y \
    CONFIG_AXP2202_GPIO_POWER=y \
    'CONFIG_SUNXI_GPU_TYPE="mali-g31"'
do
    grep -Fqx "$required" "$KERNEL_SOURCE/.config" || {
        echo "ERROR: H700 Android defconfig is missing $required" >&2
        MISSING_CONFIG=1
    }
done
[ "$MISSING_CONFIG" -eq 0 ] || exit 1
# Alpha.11 clean-boot guard: no framebuffer console may ever bind to
# the panel FB. The shipped config already has no VT/fbcon at all;
# this keeps it that way explicitly. (The scrolling boot text seen on
# hardware is the donor BootAnimation binary's Select-gated boot-log
# overlay, not kernel printk -- see ALPHA11.md; the file-based boot
# report/logcat are independent of both and keep working.)
if grep -q '^CONFIG_FRAMEBUFFER_CONSOLE=y' "$KERNEL_SOURCE/.config"; then
    echo "ERROR: CONFIG_FRAMEBUFFER_CONSOLE must not be enabled" >&2
    exit 1
fi

make -C "$KERNEL_SOURCE" -j"$(nproc)" Image modules_prepare

MODULE_DIR="$KERNEL_SOURCE/output/lib/modules/4.9.170"
mkdir -p "$MODULE_DIR"
make -C "$KERNEL_SOURCE/modules/gpu" \
    LICHEE_MOD_DIR="$MODULE_DIR" \
    LICHEE_KDIR="$KERNEL_SOURCE"

mkdir -p "$OUTPUT_DIR"
gzip -n -9 -c "$KERNEL_SOURCE/arch/arm64/boot/Image" > "$OUTPUT_DIR/rg28xx-kernel.img.gz"
"$KERNEL_SOURCE/scripts/dtc/dtc" -I dts -O dtb \
    -o "$OUTPUT_DIR/rg28xx.dtb" "$DTS_SOURCE"
install -m 0644 "$MODULE_DIR/mali_kbase.ko" "$OUTPUT_DIR/mali_kbase.ko"
install -m 0644 "$KERNEL_SOURCE/.config" "$OUTPUT_DIR/rg28xx-kernel.config"

gzip -dc "$OUTPUT_DIR/rg28xx-kernel.img.gz" > "$OUTPUT_DIR/rg28xx-kernel.Image"
for marker in binder.devices 'ashmem: initialized' fog_fj035fhd05_v1 'axp2202-bat-power-supply' 'axp2202-battery'; do
    grep -aFq "$marker" "$OUTPUT_DIR/rg28xx-kernel.Image" || {
        echo "ERROR: built kernel is missing marker: $marker" >&2
        exit 1
    }
done
grep -aFq 'Anbernic RG28XX' "$OUTPUT_DIR/rg28xx.dtb"
# The RG28XX DTS carries the complete AXP2202 PMIC node (twi5 @0x34):
# regulators, battery and USB power supplies and the PEK power key. Assert
# the compiled DTB keeps them. Alpha.8 vendors the AXP2202 driver family
# (see the install block above and ALPHA8.md), so these nodes now bind;
# the stock charge parameters asserted in the Python block below are the
# safety contract the battery driver programs into the chip and must not
# drift: charge target 4100 mV, runtime/suspend/shutdown charge current
# 1500 mA, battery capacity 3000 mAh — all exactly as stock DTS ships.
for marker in 'x-powers,axp2202' 'axp2202-bat-power-supply' 'axp2202-usb-power-supply' 'axp2202-cldo1' 'axp2101-pek'; do
    grep -aFq "$marker" "$OUTPUT_DIR/rg28xx.dtb" || {
        echo "ERROR: built DTB is missing PMIC marker: $marker" >&2
        exit 1
    }
done
grep -aFq 'fog_fj035fhd05_v1' "$OUTPUT_DIR/rg28xx.dtb"
for marker in gpio-spk sunxi,cpudai-controller sunxi,audio-codec sndcodec vcc33_audio-supply; do
    grep -aFq "$marker" "$OUTPUT_DIR/rg28xx.dtb" || {
        echo "ERROR: built DTB is missing audio binding marker: $marker" >&2
        exit 1
    }
done
"$KERNEL_SOURCE/scripts/dtc/dtc" -I dtb -O dts "$OUTPUT_DIR/rg28xx.dtb" > "$OUTPUT_DIR/rg28xx.dts"
python3 - "$OUTPUT_DIR/rg28xx.dts" <<'PY'
from pathlib import Path
import re
import sys

text = Path(sys.argv[1]).read_text()
expected = {
    # Display contract: alpha.14 established the TRUE stock
    # timing set -- the one carried by both DTBs inside the stock
    # BaseOS image (boot_package DTB and boot.img DTB, parsed
    # directly from the image; see ALPHA14.md): dclk 24 MHz (real
    # 24 MHz via patch 0018's tcon_div 12), ht 606, hbp 66
    # (= sync 6 + back porch 60), hspw 6, vt 686, vbp 26
    # (= sync 6 + back porch 20), vspw 6. That finding stands:
    # 606/66 ARE Anbernic's stock kernel values. Two deliberate,
    # documented deviations are layered on it as single-variable
    # A/Bs against the duplicated Android-stage frame:
    # alpha.16 set lcd_frm to 0 (patch 0023; run #40 cleared frm
    # -- the duplication persisted with frm bypassed), and
    # alpha.17 now reverts ht/hbp to 586/56 (patch 0024),
    # restoring the exact run-#36 contract -- the only one ever
    # observed single-image in Android. Stock values are proven
    # in the bootloader reserved-FB stage, never under the donor
    # HWC commit path; if this A/B fails, timings are exonerated
    # outright and the hunt moves to DE layer/commit logging
    # (see ALPHA17.md).
    # clk_phase/sync_polarity stay at the stock 0 -- every
    # known-good config for this panel uses 0; the clk_phase
    # flip remains the documented next single-variable test if
    # the picture is still soft on the stock set. Asserting
    # every field means a silent timing/polarity drift can no
    # longer pass the build.
    "lcd_hbp": 0x38,
    "lcd_ht": 0x24a,
    "lcd_frm": 0,
    "lcd_dclk_freq": 0x18,
    "lcd_x": 0x1e0,
    "lcd_y": 0x280,
    "lcd_hv_if": 0,
    "lcd_hspw": 0x06,
    "lcd_vbp": 0x1a,
    "lcd_vt": 0x2ae,
    "lcd_vspw": 0x06,
    "lcd_hv_clk_phase": 0,
    "lcd_hv_sync_polarity": 0,
    "lcd_gamma_en": 0,
    "lcd_cmap_en": 0,
    "pa_ctl_level": 1,
    # Stock AXP2202 charge contract (alpha.8 safety assertions): the
    # vendored battery driver programs exactly these DTS values.
    "pmu_init_chgvol": 0x1004,
    "pmu_runtime_chgcur": 0x5dc,
    "pmu_suspend_chgcur": 0x5dc,
    "pmu_shutdown_chgcur": 0x5dc,
    "pmu_battery_cap": 0xbb8,
}
for key, expected_value in expected.items():
    match = re.search(rf"\b{key}\s*=\s*<0x([0-9a-fA-F]+)>", text)
    if not match or int(match.group(1), 16) != expected_value:
        print(f"ERROR: compiled DTB has incorrect {key}", file=sys.stderr)
        raise SystemExit(1)
# Alpha.9 DTS contract (patch 0010, see ALPHA9.md) as revised by
# alpha.11 (patch 0014, see ALPHA11.md): gpio_power_supply must be
# status="disabled", exactly as stock and as in both donor DTBs --
# its pmu_acin_det_gpio names PH14, which does not exist on
# sun50iw9p1, so enabling it only buys a failed probe; VBUS detection
# is PMIC-internal. The codec must carry the three clocks the
# sun50iw9 codec driver indexes (pll_audio, pll_audiox4, codec_4x);
# codec_plat must share the codec register window (so its reg occurs
# at least twice in the tree).
if not re.search(r"gpio_power_supply\s*\{[^}]*status\s*=\s*\"disabled\"", text, re.S):
    print("ERROR: compiled DTB gpio_power_supply is not status=disabled", file=sys.stderr)
    raise SystemExit(1)
if not re.search(r"clocks\s*=\s*<0x78 0x0*7 0x102>;", text):
    print("ERROR: compiled DTB codec clocks are not <pll_audio pll_audiox4 codec_4x>", file=sys.stderr)
    raise SystemExit(1)
if len(re.findall(r"reg\s*=\s*<0x0+ 0x5096000 0x0+ 0x31c>;", text)) < 2:
    print("ERROR: compiled DTB codec_plat is missing the codec reg window", file=sys.stderr)
    raise SystemExit(1)
# Alpha.10 DTS contract (patch 0011, see ALPHA10.md): the three PMU
# detect-GPIO specifiers must be full six-cell sunxi GPIO references
# (phandle + port, pin, mul_sel, pull, drv_level, data). With only
# three argument cells the OF parser rejects them ("arguments longer
# than property") because the pinctrl node declares #gpio-cells = 6,
# and the AXP2202 acin/vbus-det path can never obtain its GPIOs.
for prop, pin in (("pmu_acin_usbid_drv", "0x0*c"), ("pmu_vbus_det_gpio", "0x0*d"),
                  ("pmu_acin_det_gpio", "0x0*e")):
    pattern = (rf"{prop}\s*=\s*<0x4b 0x0*7 {pin} 0x0*1 "
               rf"0xffffffff 0xffffffff 0xffffffff>;")
    if not re.search(pattern, text):
        print(f"ERROR: compiled DTB {prop} is not a full six-cell GPIO specifier",
              file=sys.stderr)
        raise SystemExit(1)
# Alpha.11 DTS contract (patch 0015, see ALPHA11.md): the codec
# node's gpio-spk (speaker-amp enable) must likewise be a full
# six-cell specifier; the short form made the OF parser reject it
# ("arguments longer than property" in the run #33 log) and the
# codec driver fell back to gpio-spk:0, so the amp never enabled.
if not re.search(r"gpio-spk\s*=\s*<0x4b 0x0*8 0x0*5 0x0*1 "
                 r"0xffffffff 0xffffffff 0xffffffff>;", text):
    print("ERROR: compiled DTB gpio-spk is not a full six-cell GPIO specifier",
          file=sys.stderr)
    raise SystemExit(1)
# lcd_hv_smode must stay absent (= driver default 0, parallel
# RGB888). A serial-RGB/CCIR656 value here would pack the pixel
# stream 3-wide and produce a period-3 column interleave on this
# parallel-wired panel (see ALPHA11.md, stripe hypothesis STR-2).
if "lcd_hv_smode" in text:
    print("ERROR: compiled DTB unexpectedly carries lcd_hv_smode",
          file=sys.stderr)
    raise SystemExit(1)
PY
rm -f "$OUTPUT_DIR/rg28xx.dts"
"${TOOLCHAIN_PREFIX}readelf" -h "$OUTPUT_DIR/mali_kbase.ko" | grep -Fq 'AArch64'
rm -f "$OUTPUT_DIR/rg28xx-kernel.Image"

KERNEL_SOURCE="$KERNEL_SOURCE" DTS_SOURCE="$DTS_SOURCE" OUTPUT_DIR="$OUTPUT_DIR" \
EXPECTED_COMMIT="$EXPECTED_COMMIT" python3 - <<'PY'
import hashlib
import json
import os
from pathlib import Path

out = Path(os.environ["OUTPUT_DIR"])
source = Path(os.environ["KERNEL_SOURCE"])
dts = Path(os.environ["DTS_SOURCE"])

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

files = {}
for name in ("rg28xx-kernel.img.gz", "rg28xx.dtb", "mali_kbase.ko", "rg28xx-kernel.config"):
    path = out / name
    files[name] = {"bytes": path.stat().st_size, "sha256": sha(path)}

manifest = {
    "target": "Anbernic RG28XX",
    "kernel_source": "https://github.com/orangepi-xunlong/linux-orangepi.git",
    "kernel_commit": os.environ["EXPECTED_COMMIT"],
    "kernel_defconfig": "sun50iw9p1smp_h700_android_defconfig",
    "toolchain": "Linaro GCC 5.3.1-2016.05 aarch64-linux-gnu",
    "dts_source": dts.name,
    "dts_sha256": sha(dts),
    "files": files,
}
(out / "source-build-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
PY

echo "Built RG28XX kernel artifacts in $OUTPUT_DIR"

