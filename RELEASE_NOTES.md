# Port v7: compact storage and reliability fixes

This revision adds a 512 MiB userdata seed and restores the original GPT before
native startup validation, then expands storage before mounting `/data`. Raw
image size is approximately 4.05 GB; a 32 GB or larger card is required.
The inherited grower's 30 GB minimum rules out the previously suggested 16 GB
cards for automatic expansion.

It also fixes storage completion/retry logic, removes the incompatible Android
12 KeyMint service, corrects overlay ownership and verification, and improves
launcher command handling, root detection and app refresh. It clears vsync ioctl
padding and keeps the latest timestamp current when the legacy queue is full. See
[the audit](STORAGE_AND_PORT_AUDIT.md) for exact changes and evidence.

Hardware validation and the separate Magisk/sepolicy issue remain outstanding.
Do not interpret successful compilation as a production hardware certification.

---

# RG28XX Andr36oid Android 11 Port v6

> [!WARNING]
> Alpha.6 is an experimental display/GPU/audio bring-up test. Alpha.5 builds
> successfully but has no physical validation in this environment. Alpha.4's
> panel is rotated and severely line-corrupted. Use a spare microSD card and
> keep a stock card ready; no hardware feature is claimed fixed yet.

## What the alpha.4 boot evidence proved

- The native startup layout passes: `STARTUP_LAYOUT_VALID=1`.
- Android mounts `system`, `vendor`, `product`, and the expanded `userdata`.
- The source-built Mali-G31 module loads and SystemServer starts.
- The display HAL incorrectly forces a 720×480 framebuffer while the kernel
  reports the RG28XX panel's native 480×640 scanout.
- The inherited DTB timing differs from the known-working stock RG28XX timing.
- The Android display HAL repeatedly requests Allwinner vsync-timestamp ioctl
  `0x18`, which the pinned 4.9 BSP did not implement.

## Alpha.6 source fixes beyond alpha.5

- Replaces alpha.5's request-time monotonic timestamp with a genuine latest
  display-IRQ timestamp and scanline correction, without consuming the legacy
  framebuffer event queue.
- Binds the existing H700 legacy audio drivers to the RG28XX audio nodes and
  fixes CMA heap allocation/error handling required by gralloc.
- Keeps the native handoff while correcting Magisk preinit discovery to
  `mmcblk0p8`. The independent sepolicy problem remains; root is unverified.
- Prevents stale storage probes from repeating expansion by comparing the
  actual ext4 superblock with the current partition size.
- Adds read-only inspection of the completed image: both DTB consumers, exact
  Mali bytes, display geometry/properties, ownership, modes and SELinux labels.

## Alpha.5 display repair retained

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

- `RG28XX-Andr36oid-Android11-port-v6.img.gz` and checksum
- `RG28XX-Andr36oid-Android11-port-v6.manifest.json`
- `RG28XX-Andr36oid-Android11-port-v6.verification.json`
- stock and Magisk-patched boot images with checksums
- source-build manifest and exact kernel configuration

Flashing writes 12,101,615,616 bytes. A 32 GB or larger card is required.

## Retest priorities

1. Confirm the boot log and Android UI are sharp rather than repeated/fuzzy.
2. Confirm Android is upright in the RG28XX's normal landscape orientation.
3. Confirm logs report 480×640 with `override=0` and no `cmd=0x18` error storm.
4. Then test controls, audio, charging, TF2, USB, thermals, suspend/wake, HDMI,
   Magisk, Game Boost, and later-boot storage state.

See [PORTING_NOTES.md](PORTING_NOTES.md) for the evidence and remaining gaps.
