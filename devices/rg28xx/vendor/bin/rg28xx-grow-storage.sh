#!/system/bin/sh
# The compiled grower is inherited from the base image; it validates the common
# eight-partition layout before touching GPT or ext4 metadata.
say() { printf '<6>RG28_STORAGE: %s\n' "$*" > /dev/kmsg; }
tool=/vendor/bin/rg34xx-grow-storage
probe_log=/dev/rg28xx-storage-probe.txt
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
            "$tool" --probe >> "$report" 2>&1
            final=$?
            say "Expansion completion check=$final"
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
