#!/system/bin/sh
# The compiled grower is inherited from the base image; it validates the common
# eight-partition layout before touching GPT or ext4 metadata. The ext4
# superblock is the independent authority for idempotence: after GPT expansion
# the inherited --probe may still use its cached /proc/partitions view.
say() { printf '<6>RG28_STORAGE: %s\n' "$*" > /dev/kmsg; }
tool=/vendor/bin/rg34xx-grow-storage
probe_log=/dev/rg28xx-storage-probe.txt
storage_matches_partition() {
    rg28xx_partition_sectors="$(cat /sys/class/block/mmcblk0p8/size 2>/dev/null)"
    case "$rg28xx_partition_sectors" in ''|*[!0-9]*) return 1 ;; esac
    [ "$rg28xx_partition_sectors" -gt 0 ] || return 1
    rg28xx_filesystem_blocks="$(dumpe2fs -h /dev/block/mmcblk0p8 2>/dev/null | awk -F: '/^Block count/ {gsub(/ /,"",$2); print $2; exit}')"
    rg28xx_filesystem_block_size="$(dumpe2fs -h /dev/block/mmcblk0p8 2>/dev/null | awk -F: '/^Block size/ {gsub(/ /,"",$2); print $2; exit}')"
    case "$rg28xx_filesystem_blocks" in ''|*[!0-9]*) return 1 ;; esac
    case "$rg28xx_filesystem_block_size" in ''|*[!0-9]*) return 1 ;; esac
    [ "$rg28xx_filesystem_blocks" -gt 0 ] && [ "$rg28xx_filesystem_block_size" -gt 0 ] || return 1
    rg28xx_filesystem_bytes=$((rg28xx_filesystem_blocks * rg28xx_filesystem_block_size))
    rg28xx_partition_bytes=$((rg28xx_partition_sectors * 512))
    [ "$rg28xx_filesystem_bytes" = "$rg28xx_partition_bytes" ]
}

if storage_matches_partition; then
    say "Filesystem already matches partition: ${rg28xx_filesystem_bytes} bytes; expansion skipped"
    exit 0
fi
"$tool" --probe > "$probe_log" 2>&1
probe=$?
while IFS= read -r line; do say "$line"; done < "$probe_log"
if [ "$probe" = 0 ]; then exit 0; fi
if [ "$probe" != 10 ]; then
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
say 'First boot: expanding Android storage. Keep the device powered.'
/system/bin/e2fsck -p -f /dev/block/mmcblk0p8 >> "$report" 2>&1
checked=$?
if [ "$checked" != 0 ] && [ "$checked" != 1 ]; then
    say "Filesystem check refused expansion: result=$checked"
    sync
    umount "$save"
    exit 0
fi

"$tool" --grow --backup-dir "$save" >> "$report" 2>&1
result=$?
case "$result" in
    0) say 'Storage already complete' ;;
    10)
        /system/bin/resize2fs /dev/block/mmcblk0p8 >> "$report" 2>&1
        resized=$?
        say "Offline filesystem resize result=$resized"
        if [ "$resized" = 0 ]; then
            if storage_matches_partition; then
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
    11) say 'Partition expanded; restart once to finish filesystem growth' ;;
    *) say "Storage expansion refused or failed: result=$result" ;;
esac
tail -n 12 "$report" | while IFS= read -r line; do say "$line"; done
sync
umount "$save"
exit 0
