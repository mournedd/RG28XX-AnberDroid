# RG28XX Recovery Center

The Andr36oid GPT layout has no dedicated recovery partition. A TWRP-style
recovery image cannot be added honestly without replacing the Android boot
partition or redesigning the boot chain. This port therefore provides two
recoverable layers instead.

## Controller Recovery Center

Open **Start/Menu → Recovery Center** in RG28XX Home. D-pad and A operate every
item; destructive power actions require a second A press.

- Export diagnostics to `/sdcard/RG28XX-Recovery/`.
- Restart a frozen Android System UI.
- restore the original Sprout/Andr36oid launcher.
- reset USB to ADB-only mode.
- toggle the guarded Game Boost profile from the Quick Panel.
- reboot or shut down cleanly.

Privileged actions are explicit and use Magisk's `su` prompt. The original
launcher remains installed as a fallback even though RG28XX Home is the default.

## Offline boot recovery

Every release publishes the validated stock boot partition and checksum. The
host-side `replace-boot` command can restore it to a decompressed full image.
See `MAGISK.md` for the safe patch and restore procedure.

If Android does not boot at all, power off, remove the experimental card and use
an untouched stock card. The project does not claim to provide an on-device
recovery environment before physical RG28XX boot testing confirms the boot keys
and display path.
