# Credits, Project Lineage, and Third-Party Ownership

This RG28XX port is an adaptation and integration project. It would not exist
without the work listed below. Credit, copyright, trademarks, and licenses
remain with their respective authors and projects. Mention here does not imply
that an upstream author developed, tested, supports, or endorses this port.

## Direct repository lineage

- **kobyfletch008** — owner of
  [`kobyfletch008/rg34xxsp-andr36oid-rg28xx`](https://github.com/kobyfletch008/rg34xxsp-andr36oid-rg28xx),
  the repository in which this RG28XX adaptation was requested and developed.
  The repository description explicitly preserves that the inherited RG34XX SP
  work is not the fork owner's original work.
- **gamecorner-033** — maintainer of
  [`gamecorner-033/rg34xxsp-andr36oid`](https://github.com/gamecorner-033/rg34xxsp-andr36oid),
  the immediate parent fork. Credit includes its performance-first RG34XX SP
  work, build and verification pipeline, Windows card updaters, RetroArch
  configuration, microG helper, optimization analysis, and V48 integration.
- **Bkrouse95** — author identity recorded across the performance-fork commits
  inherited by this repository.
- **icameronrb** — creator and physical-device tester of the original RG34XX SP
  Android port, now maintained as
  [`icameronrb/RG34XXSP-AnberDroid`](https://github.com/icameronrb/RG34XXSP-AnberDroid)
  (formerly `RG34XXSP-Andr36oid`). Credit includes H700/RG34XX SP bring-up,
  display adaptation, storage resizing, USB correction, control mapping,
  hardware testing, video-allocator diagnosis/fix, release images, and the V43
  image used as this port's Android base.

## Andr36oid Android base

- **[Andr36oid](https://github.com/andr36oid)** — the Android 11 handheld base,
  LineageOS device integration, launcher, controller/emulator framework,
  first-start/storage tooling, gamepad keyboard, Controller Tester, JoyMouse,
  handheld settings, guides, and release infrastructure.
- **itskenny0, turtleletortue, sonic011gamer, notime2d8**, and every Andr36oid
  contributor — explicitly credited by the upstream RG34XX SP project. The
  common-device repository currently identifies turtleletortue,
  sonic011gamer, and notime2d8 among its contributors.
- **Andr36oid JoyMouse contributors** — the inherited cursor service traces to
  Andr36oid's `joyMouse` work, including the upstream checkpoint identified by
  the RG34XX SP project as commit
  `0c77af628427f60dd40f6f136f45af851aac7b26`.
- **well83** — the T95 H616 Android 12 `b25-final` work used by the upstream
  RG34XX SP port as an Allwinner Android donor. This port still runs the
  Andr36oid Android 11 system; this credit records the vendor/platform lineage.

## RG28XX board donor and Linux handheld ecosystem

- **[BaseOS](https://github.com/pvaibhav/BaseOS)** and **pvaibhav** — provider
  of validated RG28XX boot0, U-Boot firmware, battery artwork, and detailed
  public H700 panel research. Alpha.3 does not install its kernel or DTB.
- **[KNULLI](https://github.com/knulli-cfw/knulli-linux)** and all KNULLI
  contributors — the alpha.1 RG28XX board donor and continuing source for
  auditable device enablement, input mapping, artwork, and hardware research.
- **Mikhailzrick** — author identified by KNULLI git history for the exact
  RG28XX board and boot-package paths pinned by this port; also credited by
  KNULLI for RG28XX input mapping and other handheld improvements.
- **acmeplus, chrizzo-hb, and dopazz**, together with the wider KNULLI team,
  testers, supporters, Discord community, and documentation contributors —
  credited by KNULLI for the firmware and project infrastructure from which the
  RG28XX donor is derived.
- **JohnnyOnFlame** — credited by KNULLI for RG28XX rotation,
  SDL, Linux, and porting patches used in the broader RG28XX enablement work.
- **[Batocera](https://batocera.org/)** and its contributors — KNULLI is a
  Batocera-derived custom firmware. KNULLI specifically thanks **susan34,
  dmanlfc, and demetris** among the Batocera team.
- KNULLI's upstream acknowledgements also include the **muOS team**
  (**xonglebongle, antikk, Corey**), the **PortMaster team** (including
  **kloptops and Cebion**), **TheGammaSqueeze/Gamma**, **Ant** and the Art Book
  Next theme, and the **ROCKNIX team**. Those credits belong to KNULLI's broader
  ecosystem; listing them here does not claim their direct participation in
  this Android port.

## Controls, emulation, and frontend conventions

- **[libretro/RetroArch](https://github.com/libretro/RetroArch)** and all core,
  frontend, driver, documentation, and platform contributors — the Android
  emulation frontend targeted by the included RG28XX autoconfiguration.
- **ArkOS, dArkOS, christianhaitian**, and their contributors — the save-file,
  menu, and hotkey conventions referenced by the inherited RetroArch defaults.
- **[Daijishō](https://github.com/TapiocaFox/Daijishou)** and its developers,
  including **TapiocaFox, Post-Mortem, Jetup13, official-wizard**, and the wider
  community — the launcher distributed by the upstream Android image.
- **SproutLauncher / Andr36oid Launcher** and its upstream contributors — the
  controller-oriented upstream launcher retained in the image as an emergency
  fallback and used as a behavioral reference for controller navigation.
- **RG28XX Home** — original controller-first launcher code, Recovery Center,
  dark interface and USB-network integration created for this repository with
  OpenAI Codex assistance under the repository maintainer's direction.
- **OpenAI image generation** — assisted with the original retro-dark RG28XX
  boot artwork; the maintainer selected the direction and the repository build
  converts it into the device-specific 32-bit bitmap.

## Android, kernel, and hardware platform projects

- **[Android Open Source Project](https://source.android.com/)** and its
  contributors — Android framework, platform services, build system, init,
  VINTF, input stack, and userspace foundations.
- **[LineageOS](https://lineageos.org/)** and its contributors — the LineageOS
  18.1 / Android 11 system base used by Andr36oid.
- **[Linux](https://kernel.org/)** and its contributors — the kernel foundation,
  including the vendor 4.9.170 line used by the source-built RG28XX kernel.
- **[Orange Pi](https://github.com/orangepi-xunlong/linux-orangepi)** and the
  Allwinner BSP contributors — public H700 Android kernel source pinned by the
  alpha.6 build.
- **YuzukiHD** — host of the checksum-pinned Linaro GCC 5.3.1 toolchain archive
  used to reproduce the vendor kernel ABI and matching Mali module.
- **[YuzukiHD/TinyVision](https://github.com/YuzukiHD/TinyVision)** — source
  of the vendored AXP2202 PMIC driver family in `kernel/axp2202/`
  (`kernel/linux-4.9` at commit
  `356b94946a4887b721423f41711c7bc94fe74a18`): the Allwinner BSP 4.9
  axp2101-family MFD/regulator/PEK files with AXP2202 support and the
  `axp2202_battery.c` / `axp2202_usb_power.c` / `axp2202_gpio_power.c`
  power supplies, imported unmodified under GPLv2 with their original
  copyright headers (alpha.8, see ALPHA8.md). The underlying drivers are
  Allwinner BSP / X-Powers code; the AXP2202 register map was
  cross-checked against mainline Linux's AXP717 support by Andre
  Przywara and the Linux contributors (AXP2202 is the BSP name for the
  same chip).
- **[Magisk](https://github.com/topjohnwu/Magisk)**, **topjohnwu**, and Magisk
  contributors — official root implementation downloaded from its upstream
  release and checksum-verified during the build; it is not committed here.
- **Anbernic** — RG28XX and RG34XX SP hardware, stock firmware, kernel/platform
  integration, and device-specific reference material used by the upstream
  ports. This project is unofficial and is not endorsed by Anbernic.
- **Allwinner** — H700/H616 platform, BSP, boot firmware formats, display,
  multimedia, PMIC, and vendor components present in the underlying firmware.
- **Arm** and **Mali** contributors — AArch64 platform and Mali-G31 graphics
  technology used by the H700 devices.
- **Realtek** — wireless components inherited in the RG34XX SP source history.
  RG28XX startup deliberately disables those absent devices.
- **Allwinner-Homlet H6 BSP Linux 4.9** and
  **[LPF970915/H700Android](https://github.com/LPF970915/H700Android)** — related
  H700/Allwinner research references acknowledged by the upstream port. They
  are not the Android base distributed or downloaded by this builder.

## Build, verification, and hosting tools

- **Git and GitHub**, including **GitHub Actions**, `actions/checkout`,
  `actions/setup-python`, `actions/setup-java`, `gradle/actions/setup-gradle`,
  and `actions/upload-artifact` — source history,
  automation, and build-artifact delivery.
- **Python**, **GNU coreutils**, **GNU gzip**, **curl**, **util-linux**, and
  **e2fsprogs** contributors — tooling used by the reproducible image builder,
  GPT/boot tooling, download verification, loop mounting, and ext4 checks.
- **OpenAI Codex** — assisted with RG28XX hardware research, implementation of
  the board/image patcher and Android overlay, regression tests, documentation,
  CI workflow, and source packaging. Project direction and the decision to
  publish remain with the repository owner/maintainer.

## License and redistribution statement

The source repository does not claim ownership of third-party firmware,
applications, kernels, artwork, trademarks, or binaries. The Andr36oid V43
image, RG28XX BaseOS firmware input, kernel source/toolchain, DTS source, and
Magisk APK are obtained from upstream projects at build time and must pass
pinned integrity checks. Their original licenses and conditions continue to
apply.

No ROM collection or commercial game content is included. Users are
responsible for complying with applicable licenses and for using software and
game dumps they are legally entitled to use.

If an upstream contributor or project has been omitted or described
incorrectly, please open an issue or pull request so attribution can be
corrected. This credit record is intended to grow rather than erase provenance.
