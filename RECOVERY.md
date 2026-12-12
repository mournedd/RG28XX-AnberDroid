# RG28XX Recovery Center

The Andr36oid GPT layout has no dedicated recovery partition. A TWRP-style
recovery image cannot be added honestly without replacing the Android boot
partition or redesigning the boot chain. This port therefore provides two
recoverable layers instead.

## Controller Recovery Center (alpha.7, no root)

Alpha.7 removed Magisk, so the Recovery Center only offers actions that
work through normal Android APIs — no root-gated items, no dead buttons:

- Export diagnostics (build/kernel/battery/thermal info readable without
  root) to the RG28XX Home app storage.
- Switch to the original Sprout/Andr36oid launcher as a fallback home.
- Open Android Settings.

Removed with root: RNDIS USB-network toggle (USB stays in the donor's
ADB-only default), Game Boost, System UI restart, shell reboot/poweroff.
Use the hardware power button for shutdown; reboot by powering off and on.

## Offline boot recovery

Every build publishes the validated stock boot partition and checksum. The
host-side `replace-boot` command can restore it to a decompressed full
image. See `MAGISK.md` for the stock-boot restore procedure.

If Android does not boot at all, power off, remove the experimental card
and use an untouched stock card. The project does not claim to provide an
on-device recovery environment before physical RG28XX boot testing
confirms the boot keys and display path.
