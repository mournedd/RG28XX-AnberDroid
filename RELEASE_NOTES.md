# RG28XX Andr36oid Android 11 Port v1

> [!WARNING]
> This is an experimental prerelease. It has passed automated image-building and
> structural checks, but still requires validation on physical RG28XX hardware.
> Use a spare microSD card and keep a known-good card available for recovery.

This release ports the Andr36oid Android 11 image from the Anbernic RG34XX SP to
the Anbernic RG28XX (Allwinner H700). The default build keeps the Android kernel
and replaces the board-specific boot resources and device configuration required
for the RG28XX. The experimental KNULLI donor-kernel option is disabled for this
release.

## Downloads

- `RG28XX-Andr36oid-Android11-port-v1.img.gz` — compressed flashable image
- `RG28XX-Andr36oid-Android11-port-v1.img.gz.sha256` — SHA-256 checksum
- `RG28XX-Andr36oid-Android11-port-v1.manifest.json` — build provenance and hashes

Verify the checksum before flashing. On Linux, place the image and checksum in
the same directory and run:

```sh
sha256sum --check RG28XX-Andr36oid-Android11-port-v1.img.gz.sha256
```

On macOS, use `shasum -a 256 -c` with the checksum filename instead.

Flash the `.img.gz` file to a spare microSD card with a raw-image writer such as
balenaEtcher. Do not copy the compressed file onto an existing filesystem.

## Status and limitations

- Automated source validation and unit tests pass.
- The complete image is built and verified by GitHub Actions.
- Physical boot, display, audio, controls, suspend, charging, Wi-Fi and thermal
  behaviour still require testing on an RG28XX.
- No warranty is provided; flashing and hardware testing are at your own risk.

## Credits and source lineage

This port builds on work from the Andr36oid, AnberDroid, KNULLI, Batocera,
RetroArch/libretro, ArkOS/dArkOS, Android/AOSP, LineageOS, Linux and broader
handheld-development communities. Anbernic, Allwinner and the respective hardware
and software projects retain their trademarks and copyrights.

See the repository's [complete credits and attribution](https://github.com/mournedd/RG28XX-AnberDroid/blob/main/CREDITS.md)
and [porting notes](https://github.com/mournedd/RG28XX-AnberDroid/blob/main/PORTING_NOTES.md)
for the full contributor lineage, upstream sources, licensing notes and technical
provenance.
