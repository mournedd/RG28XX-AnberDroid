#!/system/bin/sh
set -eu

if [ "$(id -u)" != 0 ]; then
    echo "Magisk root is required"
    exit 1
fi

case "${1:-}" in
    toggle)
        exec /vendor/bin/rg28xx-usb-network.sh toggle
        ;;
    reset-usb)
        exec /vendor/bin/rg28xx-usb-network.sh reset
        ;;
    boost)
        exec /vendor/bin/rg28xx-performance.sh toggle
        ;;
    diagnostics)
        stamp="$(date +%Y%m%d-%H%M%S)"
        directory=/sdcard/RG28XX-Recovery
        output="$directory/diagnostics-$stamp.txt"
        mkdir -p "$directory"
        {
            echo "RG28XX AnberDroid diagnostics"
            echo "Generated: $(date -Iseconds 2>/dev/null || date)"
            echo
            echo "=== BUILD ==="
            getprop ro.build.fingerprint
            getprop ro.product.model
            getprop ro.vendor.rg28xx.port_revision
            uname -a
            echo
            echo "=== USB ==="
            getprop sys.usb.config
            getprop persist.sys.usb.config
            ip address 2>&1 || true
            echo
            echo "=== STORAGE ==="
            df -h 2>&1 || true
            echo
            echo "=== BATTERY ==="
            dumpsys battery 2>&1 || true
            echo
            echo "=== THERMAL ==="
            dumpsys thermalservice 2>&1 || true
            echo
            echo "=== KERNEL TAIL ==="
            dmesg 2>&1 | tail -n 250 || true
            echo
            echo "=== LOGCAT TAIL ==="
            logcat -d -t 400 2>&1 || true
        } > "$output"
        chmod 0664 "$output"
        echo "Diagnostics saved: $output"
        ;;
    restart-ui)
        pkill -f com.android.systemui 2>/dev/null || killall com.android.systemui 2>/dev/null || true
        echo "System UI restarted"
        ;;
    fallback-home)
        component=org.andr36oid.launcher/games.indiegesindel.sproutlauncher.MainActivity
        cmd package set-home-activity --user 0 "$component" >/dev/null
        am start --user 0 -n "$component" -a android.intent.action.MAIN \
            -c android.intent.category.HOME >/dev/null
        echo "Original launcher restored"
        ;;
    reboot)
        echo "Rebooting Android"
        sync
        setprop sys.powerctl reboot
        ;;
    poweroff)
        echo "Powering off"
        sync
        setprop sys.powerctl shutdown
        ;;
    *)
        echo "usage: $0 {toggle|reset-usb|boost|diagnostics|restart-ui|fallback-home|reboot|poweroff}" >&2
        exit 2
        ;;
esac
