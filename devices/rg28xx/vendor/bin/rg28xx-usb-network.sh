#!/system/bin/sh
set -eu

marker=/data/local/tmp/rg28xx-usb-network.enabled
say() { log -p i -t RG28_USB "$*"; }

apply_config() {
    config="$1"
    setprop persist.sys.usb.config "$config"
    setprop sys.usb.config none
    sleep 1
    setprop sys.usb.config "$config"
}

enable() {
    apply_config rndis,adb
    touch "$marker"
    chmod 0600 "$marker"
    say "USB networking enabled"
    echo "USB network enabled: RNDIS + ADB"
}

disable() {
    apply_config adb
    rm -f "$marker"
    say "USB networking disabled"
    echo "USB reset to ADB-only mode"
}

case "${1:-status}" in
    enable) enable ;;
    disable|reset) disable ;;
    toggle)
        case "$(getprop sys.usb.config)" in
            *rndis*) disable ;;
            *) enable ;;
        esac
        ;;
    restore)
        if [ -f "$marker" ]; then
            enable >/dev/null
        fi
        ;;
    status)
        getprop sys.usb.config
        ;;
    *)
        echo "usage: $0 {enable|disable|toggle|restore|status}" >&2
        exit 2
        ;;
esac
