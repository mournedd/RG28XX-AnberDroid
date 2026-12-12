# Magisk: removed in alpha.7

Alpha.7 removes Magisk from the build entirely, at the user's request
("remove magisk: not needed").

- The build no longer downloads, checksum-pins or patches anything with
  Magisk. There is no `magisk-boot.img` artifact; the flashable image ships
  the stock (source-built kernel) boot image only.
- This also removes the alpha.4–alpha.6 boot-path failures
  `magiskinit: Cannot find preinit mmcblk0p8, abort!` and
  `magiskinit: Unknown sepolicy setup, abort...`.
- Features that were root-gated are removed, not left as dead UI:
  Recovery Center privileged actions, the RNDIS USB-networking toggle and
  persistent Game Boost. Diagnostics that only need world-readable
  `/proc`/`/sys` and normal Android APIs remain.
- RG28XX Home no longer probes for `su` and no longer shows a ROOT pill.

If root is ever wanted again, patch a copy of the published stock boot
image on a separate Android device with the official Magisk app
(**Install → Select and Patch a File**), then use
`python3 scripts/rg28xx_image.py replace-boot` on a decompressed copy of
the full image, exactly as earlier alphas documented. Do not write a
patched boot image directly to an unknown block device; build a separate
full image and test it on a spare microSD card first.
