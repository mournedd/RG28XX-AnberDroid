#!/system/bin/sh
# Android-framework tuning for an offline controller-only handheld.
set -u

say() { log -p i -t RG28_OFFLINE "$*"; }
put_setting() {
    namespace="$1" key="$2" value="$3"
    command -v settings >/dev/null 2>&1 || return 0
    settings put "$namespace" "$key" "$value" >/dev/null 2>&1 || true
}

# D-pad navigation should not wait for phone-style window choreography.
put_setting global window_animation_scale 0.0
put_setting global transition_animation_scale 0.0
put_setting global animator_duration_scale 0.0
put_setting global app_standby_enabled 0
put_setting global adaptive_battery_management_enabled 0
put_setting global low_power 0
put_setting global background_process_limit 8
put_setting global activity_manager_constants max_cached_processes=8
put_setting system show_touches 0
put_setting system pointer_location 0

if command -v dumpsys >/dev/null 2>&1; then
    dumpsys deviceidle disable >/dev/null 2>&1 || true
fi

# Disable only packages that are irrelevant on hardware with no radios,
# touchscreen, printer workflow or live-wallpaper use. Every package is checked
# before modification; telephony framework providers are intentionally retained.
for package in \
    com.android.nfc \
    com.android.printspooler \
    com.android.wallpaper.livepicker \
    com.android.dreams.basic \
    com.android.dreams.phototable \
    com.android.cellbroadcastreceiver \
    com.android.cellbroadcastservice \
    com.google.android.printservice.recommendation
do
    if cmd package path "$package" >/dev/null 2>&1; then
        pm disable-user --user 0 "$package" >/dev/null 2>&1 || true
    fi
done

# Keep logd available for crash recovery, but cap volatile buffers. Stop trace
# and stats collectors only when init reports that those optional services exist.
if command -v logcat >/dev/null 2>&1; then
    logcat -G 256K >/dev/null 2>&1 || true
fi
for service in statsd traced traced_probes; do
    state="$(getprop "init.svc.$service")"
    [ -z "$state" ] || setprop ctl.stop "$service" 2>/dev/null || true
done

setprop vendor.rg28xx.offline.ready 1 2>/dev/null || true
say "Offline handheld profile applied"
