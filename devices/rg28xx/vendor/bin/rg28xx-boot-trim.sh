#!/system/bin/sh
[ "$(getprop persist.andr36oid.boot_trim)" != 0 ] || exit 0
[ ! -d /dev/.rg28xx-boot-trim-done ] || exit 0
sleep 45
[ "$(getprop init.svc.zygote)" = running ] || exit 0
if timeout -k 1 3 /system/bin/cmd activity kill-all; then
    mkdir /dev/.rg28xx-boot-trim-done 2>/dev/null || :
    log -t RG28_TRIM "Post-boot idle app trim completed"
fi
exit 0
