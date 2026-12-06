# RG28XX Andr36oid Android 11 Port v5

> [!WARNING]
> Alpha.5 is a display-repair hardware test. Alpha.4 reaches Android and grows
> `/data`, but its panel output is rotated and severely line-corrupted. Use a
> spare microSD card and keep a stock card ready.

## What the alpha.4 boot evidence proved

- The native startup layout passes: `STARTUP_LAYOUT_VALID=1`.
- Android mounts `system`, `vendor`, `product`, and the expanded `userdata`.
- The source-built Mali-G31 module loads and SystemServer starts.
- The display HAL incorrectly forces a 720×480 framebuffer while the kernel
  reports the RG28XX panel's native 480×640 scanout.
- The inherited DTB timing differs from the known-working stock RG28XX timing.
- The Android display HAL repeatedly requests Allwinner vsync-timestamp ioctl
  `0x18`, which the pinned 4.9 BSP did not implement.

## Alpha.5 display repair

- Disables the inherited 720×480 framebuffer override and exposes the native
  480×640 LCD geometry to SurfaceFlinger.
- Changes Android logical rotation from 90° to 270° for the reported inverted
  landscape UI.
- Applies the stock RG28XX horizontal back-porch, horizontal-total, and frame
  modulation values to the source DTS before compiling both DTB copies.
- Extends the source-built kernel with the newer Allwinner
  `DISP_GET_VSYNC_TIMESTAMP` ABI expected by this Android display HAL.
- Retains the complete 12,101,615,616-byte native layout and first-boot storage
  expansion used by alpha.4.

The build still compiles Linux 4.9.170, the RG28XX panel driver, both DTBs, and
the matching `mali_kbase.ko` from pinned source. BaseOS supplies only boot0,
U-Boot firmware, and battery artwork—not a donor kernel or binary donor DTB.

## Root status

The Magisk-patched boot and stock recovery boot are both included. Alpha.4's
log shows Magisk v31.1 aborting because it cannot find its preinit userdata and
does not recognise the vendor sepolicy setup; therefore root is not yet claimed
working. This does not stop normal Android init and is separate from the display
repair.

## Downloads

- `RG28XX-Andr36oid-Android11-port-v5.img.gz` and checksum
- `RG28XX-Andr36oid-Android11-port-v5.manifest.json`
- stock and Magisk-patched boot images with checksums
- source-build manifest and exact kernel configuration

Flashing writes 12,101,615,616 bytes. A 16 GB or larger card is required.

## Retest priorities

1. Confirm the boot log and Android UI are sharp rather than repeated/fuzzy.
2. Confirm Android is upright in the RG28XX's normal landscape orientation.
3. Confirm logs report 480×640 with `override=0` and no `cmd=0x18` error storm.
4. Then test controls, audio, charging, TF2, USB, thermals, suspend/wake, HDMI,
   Magisk, Game Boost, and later-boot storage state.

See [PORTING_NOTES.md](PORTING_NOTES.md) for the evidence and remaining gaps.
