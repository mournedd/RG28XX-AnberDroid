#!/system/bin/sh
# Apply the existing bounded ART heap profile before zygote starts. RG28XX
# normally reports the 1 GiB profile, while malformed readings fail closed.
export PATH=/system/bin:/vendor/bin
mode=${1:-apply}
source=/proc/meminfo
case "$mode" in
    apply|--report) ;;
    --probe) source=${2:-/proc/meminfo} ;;
    *) echo 'Usage: rg28xx-ram-profile.sh [--report | --probe meminfo-file]'; exit 2 ;;
esac

memory_kb=
if [ -r "$source" ]; then
    while read -r key value units rest; do
        if [ "$key" = 'MemTotal:' ]; then
            [ "$units" = kB ] && [ -z "$rest" ] && memory_kb=$value
            break
        fi
    done < "$source"
fi
case "$memory_kb" in ''|*[!0-9]*) memory_kb=0 ;; esac
[ "${#memory_kb}" -le 7 ] || memory_kb=0
while [ "${memory_kb#0}" != "$memory_kb" ] && [ "$memory_kb" != 0 ]; do
    memory_kb=${memory_kb#0}
done

profile=unsupported
growth=128m
maximum=256m
if [ "$memory_kb" -ge 262144 ] && [ "$memory_kb" -le 4194304 ]; then
    if [ "$memory_kb" -le 655360 ]; then
        profile=512mb-conservative
        growth=96m
        maximum=192m
    elif [ "$memory_kb" -lt 1572864 ]; then
        profile=1gb-rg28xx
    else
        profile=2gb-conservative
        growth=192m
        maximum=512m
    fi
fi
printf 'MemTotal_kB=%s\nProfile=%s\nHeapGrowthLimit=%s\nHeapMaximum=%s\nLowRAMMode=retained\n' \
    "$memory_kb" "$profile" "$growth" "$maximum"
[ "$mode" = apply ] || exit 0

say() { log -t RG28_RAM "$*"; }
if [ "$profile" = unsupported ]; then
    say 'Unrecognized usable RAM; retaining existing settings'
    exit 0
fi
zygote=$(getprop init.svc.zygote)
if [ "$(getprop sys.boot_completed)" = 1 ] ||
   { [ -n "$zygote" ] && [ "$zygote" != stopped ]; }; then
    say 'Zygote already started; reporting only'
    exit 0
fi
old_growth=$(getprop dalvik.vm.heapgrowthlimit)
old_maximum=$(getprop dalvik.vm.heapsize)
if ! setprop dalvik.vm.heapgrowthlimit "$growth" ||
   ! setprop dalvik.vm.heapsize "$maximum" ||
   [ "$(getprop dalvik.vm.heapgrowthlimit)" != "$growth" ] ||
   [ "$(getprop dalvik.vm.heapsize)" != "$maximum" ]; then
    [ -n "$old_growth" ] && setprop dalvik.vm.heapgrowthlimit "$old_growth"
    [ -n "$old_maximum" ] && setprop dalvik.vm.heapsize "$old_maximum"
    say 'Heap properties did not verify; restored previous values'
    exit 0
fi
setprop sys.rg28xx.ram_profile "$profile"
setprop sys.rg28xx.memtotal_kb "$memory_kb"
say "Applied profile=$profile MemTotal_kB=$memory_kb"
exit 0
