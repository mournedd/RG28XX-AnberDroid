#!/system/bin/sh
# Run discard maintenance at most once per seven days. Unsupported filesystems
# and cards fail quietly and remain usable.
set -u

marker=/data/local/tmp/rg28xx-fstrim.last
interval=604800
now="$(date +%s 2>/dev/null)"
case "$now" in ''|*[!0-9]*) exit 0 ;; esac
last=0
if [ -r "$marker" ]; then
    last="$(cat "$marker" 2>/dev/null)"
    case "$last" in ''|*[!0-9]*) last=0 ;; esac
fi
[ $((now - last)) -ge "$interval" ] || exit 0
command -v fstrim >/dev/null 2>&1 || exit 0

# Let boot I/O settle before asking the microSD controller for discard work.
sleep 120
trimmed=0
for mountpoint in /data /cache; do
    [ -d "$mountpoint" ] || continue
    if grep -q " $mountpoint " /proc/mounts 2>/dev/null; then
        if fstrim "$mountpoint" >/dev/null 2>&1; then trimmed=1; fi
    fi
done
if [ "$trimmed" = 1 ]; then
    printf '%s\n' "$now" > "$marker"
    chmod 0600 "$marker"
    log -p i -t RG28_TRIM "Periodic filesystem trim complete"
fi
