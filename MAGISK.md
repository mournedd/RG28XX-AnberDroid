# Magisk support

The image is **Magisk-compatible but not pre-rooted**. The build publishes the
exact stock Android boot partition alongside the flashable image so users can
patch or restore it without extracting a 12 GB disk image first. Magisk itself
is not redistributed by this repository; download it only from the
[official Magisk project](https://github.com/topjohnwu/Magisk).

Release assets:

- `RG28XX-Andr36oid-Android11-port-v2.stock-boot.img`
- `RG28XX-Andr36oid-Android11-port-v2.stock-boot.img.sha256`

## Patch a copy of the full image

1. Verify the stock-boot checksum.
2. Transfer the stock boot image to an Android device with the official Magisk
   app and choose **Install → Select and Patch a File**.
3. Copy the resulting `magisk_patched-*.img` back to the computer.
4. Decompress a copy of the RG28XX image and install the patched boot image:

```sh
gzip -dk RG28XX-Andr36oid-Android11-port-v2.img.gz
python3 scripts/rg28xx_image.py replace-boot \
  RG28XX-Andr36oid-Android11-port-v2.img \
  magisk_patched.img
gzip -n -9 -c RG28XX-Andr36oid-Android11-port-v2.img \
  > RG28XX-Andr36oid-Android11-port-v2-magisk.img.gz
sha256sum RG28XX-Andr36oid-Android11-port-v2-magisk.img.gz \
  > RG28XX-Andr36oid-Android11-port-v2-magisk.img.gz.sha256
```

The `replace-boot` command validates the complete RG28XX GPT layout, Android
boot header and partition size before writing. To undo the patch, repeat the
command with the published stock boot image.

After Magisk is installed, RG28XX Home detects `su` and uses Magisk's normal
approval prompt for USB networking, diagnostics, reboot and recovery actions.
No root request is made merely by opening the launcher.

Do not write a patched boot image directly to an unknown block device. Build a
separate full image and test it on a spare microSD card first.
