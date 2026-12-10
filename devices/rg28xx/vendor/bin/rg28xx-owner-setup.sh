#!/system/bin/sh
fn_marker=/data/local/tmp/rg28xx-fn-v1.configured
pwr_marker=/data/local/tmp/rg28xx-power-v1.configured
say() { log -p i -t RG28_SETUP "$*"; }

if [ "$(getprop persist.andr36oid.setup_done)" = 1 ] &&
   [ -f "$fn_marker" ] && [ -f "$pwr_marker" ]; then
    [ -z "$(getprop persist.sys.fn_hotkeys)" ] && setprop persist.sys.fn_hotkeys 1
    setprop vendor.rg28xx.setup.ready 1
    exit 0
fi

attempt=0
while [ "$attempt" -lt 60 ]; do
    package="$(timeout 10 cmd package path android 2>/dev/null)"
    case "$package" in package:*) break;; esac
    attempt=$((attempt + 1))
    sleep 2
done
[ "$attempt" -lt 60 ] || exit 1

attempt=0
ready=0
while [ "$attempt" -lt 12 ]; do
    attempt=$((attempt + 1))
    global="$(timeout 10 settings get global device_provisioned 2>/dev/null)"
    user="$(timeout 10 settings --user 0 get secure user_setup_complete 2>/dev/null)"
    [ "$global" = 1 ] || timeout 10 settings put global device_provisioned 1
    [ "$user" = 1 ] || timeout 10 settings --user 0 put secure user_setup_complete 1
    global="$(timeout 10 settings get global device_provisioned 2>/dev/null)"
    user="$(timeout 10 settings --user 0 get secure user_setup_complete 2>/dev/null)"
    if [ "$global" = 1 ] && [ "$user" = 1 ]; then ready=1; break; fi
    sleep 2
done
[ "$ready" = 1 ] || exit 2
setprop persist.andr36oid.setup_done 1

# RG28XX Menu is Linux scan code 312 and acts as the Andr36oid FN key.
if [ ! -f "$fn_marker" ]; then
    if timeout 10 settings put global andr36oid_fn_standin scan:312; then
        [ "$(timeout 10 settings get global andr36oid_fn_standin 2>/dev/null)" = scan:312 ] &&
            printf 'scan:312\n' > "$fn_marker"
    fi
fi
[ -z "$(getprop persist.sys.fn_hotkeys)" ] && setprop persist.sys.fn_hotkeys 1

if [ ! -f "$pwr_marker" ]; then
    if timeout 10 settings put global power_button_long_press 1 &&
       [ "$(timeout 10 settings get global power_button_long_press)" = 1 ]; then
        touch "$pwr_marker"
    fi
fi
if [ ! -f "$fn_marker" ] || [ ! -f "$pwr_marker" ]; then
    say 'Owner settings did not verify; retry on the next service start'
    exit 3
fi
setprop vendor.rg28xx.setup.ready 1
say "Owner setup complete"
exit 0
