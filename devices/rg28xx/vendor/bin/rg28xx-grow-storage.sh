#!/system/bin/sh
# The compiled grower is inherited from the base image; it validates the common
# eight-partition layout before touching GPT or ext4 metadata. The ext4
# superblock is the independent authority for idempotence: after GPT expansion
# the inherited --probe may still use its cached /proc/partitions view.
export PATH=/system/bin:/vendor/bin
export LC_ALL=C
say() { printf '<6>RG28_STORAGE: %s\n' "$*" > /dev/kmsg; }
tool=/vendor/bin/rg34xx-grow-storage
probe_log=/dev/rg28xx-storage-probe.txt
storage_matches_partition() {
    rg28xx_partition_sectors="$(cat /sys/class/block/mmcblk0p8/size 2>/dev/null)"
    case "$rg28xx_partition_sectors" in ''|*[!0-9]*) return 1 ;; esac
    [ "$rg28xx_partition_sectors" -gt 0 ] || return 1
    rg28xx_superblock="$(tune2fs -l /dev/block/mmcblk0p8 2>/dev/null)" || return 1
    rg28xx_filesystem_blocks="$(printf '%s\n' "$rg28xx_superblock" | awk -F: '/^Block count/ {gsub(/ /,"",$2); print $2; exit}')"
    rg28xx_filesystem_block_size="$(printf '%s\n' "$rg28xx_superblock" | awk -F: '/^Block size/ {gsub(/ /,"",$2); print $2; exit}')"
    case "$rg28xx_filesystem_blocks" in ''|*[!0-9]*) return 1 ;; esac
    case "$rg28xx_filesystem_block_size" in ''|*[!0-9]*) return 1 ;; esac
    [ "$rg28xx_filesystem_blocks" -gt 0 ] && [ "$rg28xx_filesystem_block_size" -gt 0 ] || return 1
    rg28xx_filesystem_bytes=$((rg28xx_filesystem_blocks * rg28xx_filesystem_block_size))
    rg28xx_partition_bytes=$((rg28xx_partition_sectors * 512))
    # ext4 cannot use a trailing partial filesystem block.
    [ "$rg28xx_filesystem_bytes" = "$((rg28xx_partition_bytes / rg28xx_filesystem_block_size * rg28xx_filesystem_block_size))" ]
}

partition_fills_card() {
    disk_sectors=$(cat /sys/class/block/mmcblk0/size 2>/dev/null)
    start_sectors=$(cat /sys/class/block/mmcblk0p8/start 2>/dev/null)
    part_sectors=$(cat /sys/class/block/mmcblk0p8/size 2>/dev/null)
    case "$disk_sectors:$start_sectors:$part_sectors" in *[!0-9:]*|:*|*::*) return 1 ;; esac
    [ -n "$part_sectors" ] || return 1
    # Allow GPT and the inherited grower's MiB alignment slack at the card end.
    gap=$((disk_sectors - start_sectors - part_sectors))
    [ "$gap" -ge 3 ] && [ "$gap" -le 4096 ]
}

if storage_matches_partition && partition_fills_card; then
    say "Filesystem already matches partition: ${rg28xx_filesystem_bytes} bytes; expansion skipped"
    exit 0
fi
# Never run offline e2fsck/resize2fs against an already mounted filesystem.
userdata_device=$(cat /sys/class/block/mmcblk0p8/dev 2>/dev/null)
case "$userdata_device" in
    ''|*[!0-9:]*|:*|*:) say 'Cannot determine userdata device identity'; exit 0 ;;
esac
if [ ! -r /proc/self/mountinfo ]; then
    say 'Cannot inspect mounted devices; expansion skipped'
    exit 0
fi
if awk -v device="$userdata_device" '$3 == device {found=1} END {exit !found}' /proc/self/mountinfo ||
   awk '$1 == "/dev/block/mmcblk0p8" || $1 == "/dev/mmcblk0p8" || $2 == "/data" {found=1} END {exit !found}' /proc/mounts; then
    say 'Userdata is mounted; offline expansion refused'
    exit 0
fi
"$tool" --probe > "$probe_log" 2>&1
probe=$?
while IFS= read -r line; do say "$line"; done < "$probe_log"
if [ "$probe" != 0 ] && [ "$probe" != 10 ]; then
    say 'Layout probe refused expansion; keeping existing storage'
    exit 0
fi

save=/mnt/vendor/rg28xx-storage
mkdir -p "$save"
if ! mount -t vfat -o nosuid,nodev /dev/block/mmcblk0p1 "$save"; then
    say 'Cannot mount backup partition; expansion skipped without changes'
    exit 0
fi
report="$save/RG28XX-STORAGE-REPORT-v1.txt"
cp "$probe_log" "$report"
rm -f "$save/RG28XX-STORAGE-EXPANDED-v1.txt"
say 'First boot: expanding Android storage. Keep the device powered.'
/system/bin/e2fsck -p -f /dev/block/mmcblk0p8 >> "$report" 2>&1
checked=$?
if [ "$checked" != 0 ] && [ "$checked" != 1 ]; then
    say "Filesystem check refused expansion: result=$checked"
    sync
    umount "$save"
    exit 0
fi

if partition_fills_card || [ "$probe" = 0 ]; then
    # GPT may be complete while the filesystem is still the compact seed.
    result=10
else
    "$tool" --grow --backup-dir "$save" >> "$report" 2>&1
    result=$?
fi
case "$result" in
    0|10)
        /system/bin/resize2fs /dev/block/mmcblk0p8 >> "$report" 2>&1
        resized=$?
        say "Offline filesystem resize result=$resized"
        if [ "$resized" = 0 ]; then
            if storage_matches_partition && partition_fills_card; then
                final=0
            else
                final=1
            fi
            say "Expansion completion check=$final (superblock/partition equality)"
            if [ "$final" = 0 ]; then
                printf '%s\n' 'Android storage expanded successfully' > \
                    "$save/RG28XX-STORAGE-EXPANDED-v1.txt"
            fi
        fi
        ;;
    11)
        say 'Partition expanded; rebooting before filesystem growth'
        sync
        umount "$save"
        setprop sys.powerctl reboot
        # Block mount_all until init processes shutdown. Never resize using a
        # stale kernel partition view or create a reboot-complete marker.
        while :; do sleep 1; done
        ;;
    *) say "Storage expansion refused or failed: result=$result" ;;
esac
tail -n 12 "$report" | while IFS= read -r line; do say "$line"; done
sync
umount "$save"
exit 0
