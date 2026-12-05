# Magisk support

Alpha.3 is pre-rooted with official Magisk v31.1. The workflow downloads the
APK directly from the official release and rejects it unless its SHA-256 is
`89cefac0a318afa39fb3880c45c87b036c05bc1ebf02a7a715b7f8d7c26ac6e7`.
No Magisk binary is stored in this source repository.

Release assets:

- `RG28XX-Andr36oid-Android11-port-v3.stock-boot.img` and checksum
- `RG28XX-Andr36oid-Android11-port-v3.magisk-boot.img` and checksum

## Restore or repatch a copy of the full image

1. Verify the stock-boot checksum.
2. To create a different patch, transfer the stock boot image to an Android
   device with the official Magisk app and choose **Install → Select and Patch
   a File**.
3. Copy the resulting `magisk_patched-*.img` back to the computer.
4. Decompress a copy of the RG28XX image and install the patched boot image:

```sh
gzip -dk RG28XX-Andr36oid-Android11-port-v3.img.gz
python3 scripts/rg28xx_image.py replace-boot \
  RG28XX-Andr36oid-Android11-port-v3.img \
  magisk_patched.img
gzip -n -9 -c RG28XX-Andr36oid-Android11-port-v3.img \
  > RG28XX-Andr36oid-Android11-port-v3-repatched.img.gz
```

The `replace-boot` command validates the complete RG28XX GPT layout, Android
boot header and partition size before writing. To undo the patch, repeat the
command with the published stock boot image.

After Magisk is installed, RG28XX Home detects `su` and uses Magisk's normal
approval prompt for USB networking, diagnostics, reboot and recovery actions.
No root request is made merely by opening the launcher.

Do not write a patched boot image directly to an unknown block device. Build a
separate full image and test it on a spare microSD card first.
