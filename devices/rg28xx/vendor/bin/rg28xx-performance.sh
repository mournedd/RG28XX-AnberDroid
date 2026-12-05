#!/system/bin/sh
# Guarded H700/1 GiB performance profile. Every kernel write checks that the
# node exists and is writable so vendor-kernel variations fail closed.
set -u

say() { log -p i -t RG28_PERF "$*"; }

write_if() {
    path="$1"
    value="$2"
    if [ -e "$path" ] && [ -w "$path" ]; then
        printf '%s\n' "$value" > "$path" 2>/dev/null || say "write rejected: $path"
    fi
}

choose_word() {
    path="$1"
    shift
    [ -r "$path" ] || return 1
    available="$(cat "$path" 2>/dev/null)"
    for wanted in "$@"; do
        for item in $available; do
            item="${item#\[}"
            item="${item%\]}"
            if [ "$item" = "$wanted" ]; then
                printf '%s\n' "$wanted"
                return 0
            fi
        done
    done
    return 1
}

tune_zram() {
    zram=/sys/block/zram0
    [ -d "$zram" ] || return 0
    active=0
    if [ -r /proc/swaps ] && grep -q 'zram0' /proc/swaps 2>/dev/null; then active=1; fi

    if [ "$active" = 0 ] && [ -r "$zram/disksize" ] && [ "$(cat "$zram/disksize" 2>/dev/null)" = 0 ]; then
        algorithm="$(choose_word "$zram/comp_algorithm" zstd lz4 lzo-rle lzo 2>/dev/null || true)"
        [ -z "$algorithm" ] || write_if "$zram/comp_algorithm" "$algorithm"

        memory_kb="$(awk '/^MemTotal:/ {print $2; exit}' /proc/meminfo 2>/dev/null)"
        case "$memory_kb" in ''|*[!0-9]*) memory_kb=0 ;; esac
        if [ "$memory_kb" -ge 786432 ] && [ "$memory_kb" -le 1310720 ]; then
            # 384 MiB is large enough to absorb background pressure without
            # stealing too much RAM from the emulator/GPU working set.
            write_if "$zram/disksize" 402653184
        fi

        device=
        [ -b /dev/block/zram0 ] && device=/dev/block/zram0
        [ -z "$device" ] && [ -b /dev/zram0 ] && device=/dev/zram0
        if [ -n "$device" ] && command -v mkswap >/dev/null 2>&1 && command -v swapon >/dev/null 2>&1; then
            mkswap "$device" >/dev/null 2>&1 && swapon -p 32758 "$device" >/dev/null 2>&1 || true
        fi
    fi

    if [ -r /proc/swaps ] && grep -q 'zram0' /proc/swaps 2>/dev/null; then
        write_if /proc/sys/vm/swappiness 100
        write_if /proc/sys/vm/page-cluster 0
    else
        write_if /proc/sys/vm/swappiness 60
    fi
}

tune_memory() {
    write_if /proc/sys/vm/vfs_cache_pressure 80
    write_if /proc/sys/vm/min_free_kbytes 12288
    write_if /proc/sys/vm/dirty_background_ratio 5
    write_if /proc/sys/vm/dirty_ratio 15
    write_if /proc/sys/vm/dirty_expire_centisecs 3000
    write_if /proc/sys/vm/dirty_writeback_centisecs 500
    write_if /proc/sys/vm/compact_unevictable_allowed 0
    write_if /proc/sys/vm/oom_dump_tasks 0
    write_if /sys/kernel/mm/transparent_hugepage/enabled never

    # Legacy lowmemorykiller is present on some H700 4.9 builds; lmkd-only
    # kernels simply skip these guarded nodes.
    write_if /sys/module/lowmemorykiller/parameters/minfree \
        '12288,18432,24576,30720,36864,49152'

    ksm=/sys/kernel/mm/ksm
    if [ -d "$ksm" ]; then
        write_if "$ksm/pages_to_scan" 100
        write_if "$ksm/sleep_millisecs" 500
        write_if "$ksm/merge_across_nodes" 1
        write_if "$ksm/run" 1
    fi
}

tune_storage() {
    for queue in /sys/block/mmcblk*/queue; do
        [ -d "$queue" ] || continue
        scheduler="$(choose_word "$queue/scheduler" mq-deadline kyber none deadline noop 2>/dev/null || true)"
        [ -z "$scheduler" ] || write_if "$queue/scheduler" "$scheduler"
        write_if "$queue/read_ahead_kb" 512
        write_if "$queue/nr_requests" 128
        write_if "$queue/rotational" 0
        write_if "$queue/add_random" 0
        write_if "$queue/iostats" 0
    done
}

set_cpu_governor() {
    requested="$1"
    for policy in /sys/devices/system/cpu/cpufreq/policy* /sys/devices/system/cpu/cpu0/cpufreq; do
        [ -d "$policy" ] || continue
        governor="$(choose_word "$policy/scaling_available_governors" "$requested" schedutil performance 2>/dev/null || true)"
        [ -z "$governor" ] || write_if "$policy/scaling_governor" "$governor"
        if [ -r "$policy/cpuinfo_min_freq" ]; then
            minimum="$(cat "$policy/cpuinfo_min_freq" 2>/dev/null)"
            case "$minimum" in ''|*[!0-9]*) ;; *) write_if "$policy/scaling_min_freq" "$minimum" ;; esac
        fi
        if [ -r "$policy/cpuinfo_max_freq" ]; then
            maximum="$(cat "$policy/cpuinfo_max_freq" 2>/dev/null)"
            case "$maximum" in ''|*[!0-9]*) ;; *) write_if "$policy/scaling_max_freq" "$maximum" ;; esac
        fi
        if [ "$governor" = schedutil ]; then
            write_if "$policy/schedutil/up_rate_limit_us" 1000
            write_if "$policy/schedutil/down_rate_limit_us" 10000
        fi
    done
}

tune_cpu() {
    for cpu in /sys/devices/system/cpu/cpu0 /sys/devices/system/cpu/cpu1 \
               /sys/devices/system/cpu/cpu2 /sys/devices/system/cpu/cpu3; do
        [ -d "$cpu" ] || continue
        [ -e "$cpu/online" ] && write_if "$cpu/online" 1
    done
    set_cpu_governor schedutil
    write_if /dev/cpuset/top-app/cpus 0-3
    write_if /dev/cpuset/foreground/cpus 0-3
    write_if /dev/cpuset/background/cpus 0
    write_if /dev/cpuset/system-background/cpus 0-1
    write_if /dev/cpuset/restricted/cpus 0-1
}

tune_gpu() {
    requested="${1:-balanced}"
    for devfreq in /sys/class/devfreq/*; do
        [ -d "$devfreq" ] || continue
        name="$(basename "$devfreq" | tr '[:upper:]' '[:lower:]')"
        case "$name" in *mali*|*gpu*) ;; *) continue ;; esac
        if [ "$requested" = performance ]; then
            governor="$(choose_word "$devfreq/available_governors" performance simple_ondemand schedutil 2>/dev/null || true)"
        else
            governor="$(choose_word "$devfreq/available_governors" simple_ondemand schedutil performance 2>/dev/null || true)"
        fi
        [ -z "$governor" ] || write_if "$devfreq/governor" "$governor"

        if [ -r "$devfreq/available_frequencies" ]; then
            minimum=
            maximum=0
            for frequency in $(cat "$devfreq/available_frequencies" 2>/dev/null); do
                case "$frequency" in ''|*[!0-9]*) continue ;; esac
                [ -n "$minimum" ] || minimum=$frequency
                [ "$frequency" -lt "$minimum" ] && minimum=$frequency
                [ "$frequency" -gt "$maximum" ] && maximum=$frequency
            done
            [ -z "$minimum" ] || write_if "$devfreq/min_freq" "$minimum"
            [ "$maximum" -eq 0 ] || write_if "$devfreq/max_freq" "$maximum"
        fi
    done
}

hottest_temperature() {
    hottest=0
    for zone in /sys/class/thermal/thermal_zone*; do
        [ -r "$zone/temp" ] || continue
        temperature="$(cat "$zone/temp" 2>/dev/null)"
        case "$temperature" in ''|*[!0-9]*) continue ;; esac
        [ "$temperature" -le "$hottest" ] || hottest=$temperature
    done
    printf '%s\n' "$hottest"
}

set_balanced_mode() {
    rm -f /data/local/rg28xx-game-boost
    set_cpu_governor schedutil
    tune_gpu balanced
    setprop vendor.rg28xx.performance.mode balanced 2>/dev/null || true
    say "Balanced performance mode selected"
}

set_boost_mode() {
    hottest="$(hottest_temperature)"
    if [ "$hottest" -ge 75000 ]; then
        set_cpu_governor schedutil
        tune_gpu balanced
        setprop vendor.rg28xx.performance.mode thermal-guard 2>/dev/null || true
        echo "Boost refused: device temperature is ${hottest}mC"
        return 1
    fi
    mkdir -p /data/local
    : > /data/local/rg28xx-game-boost
    chmod 0600 /data/local/rg28xx-game-boost
    set_cpu_governor performance
    tune_gpu performance
    setprop vendor.rg28xx.performance.mode boost 2>/dev/null || true
    echo "Game boost enabled"
    say "Game boost enabled using advertised governors"
}

check_thermal() {
    hottest=0
    label=unknown
    for zone in /sys/class/thermal/thermal_zone*; do
        [ -r "$zone/temp" ] || continue
        temperature="$(cat "$zone/temp" 2>/dev/null)"
        case "$temperature" in ''|*[!0-9]*) continue ;; esac
        if [ "$temperature" -gt "$hottest" ]; then
            hottest=$temperature
            label="$(cat "$zone/type" 2>/dev/null || echo unknown)"
        fi
    done
    if [ "$hottest" -ge 80000 ]; then
        # Never alter trip points or cooling devices. A hot boot only selects
        # the demand governor and leaves the kernel thermal framework intact.
        set_cpu_governor schedutil
        say "Hot boot guard: ${label}=${hottest}mC"
    fi
}

tune_kernel_overhead() {
    write_if /proc/sys/kernel/sched_schedstats 0
    write_if /proc/sys/kernel/printk_devkmsg off
    write_if /proc/sys/kernel/perf_cpu_time_max_percent 5
    write_if /proc/sys/kernel/sched_child_runs_first 1
    write_if /proc/sys/kernel/timer_migration 0
    write_if /sys/kernel/debug/tracing/tracing_on 0
    write_if /sys/kernel/tracing/tracing_on 0
}

case "${1:-apply}" in
    apply)
        tune_zram
        tune_memory
        tune_storage
        tune_cpu
        tune_gpu balanced
        tune_kernel_overhead
        check_thermal
        if [ -f /data/local/rg28xx-game-boost ]; then
            set_boost_mode || true
        else
            setprop vendor.rg28xx.performance.mode balanced 2>/dev/null || true
        fi
        setprop vendor.rg28xx.performance.ready 1 2>/dev/null || true
        say "Guarded H700 performance profile applied"
        ;;
    balanced)
        set_balanced_mode
        echo "Balanced mode enabled"
        ;;
    boost)
        set_boost_mode
        ;;
    toggle)
        if [ -f /data/local/rg28xx-game-boost ]; then
            set_balanced_mode
            echo "Game boost disabled"
        else
            set_boost_mode
        fi
        ;;
    status)
        mode="$(getprop vendor.rg28xx.performance.mode 2>/dev/null)"
        [ -n "$mode" ] || mode=balanced
        echo "Performance mode: $mode"
        echo "Hottest zone: $(hottest_temperature)mC"
        ;;
    report)
        echo "MemTotal: $(awk '/^MemTotal:/ {print $2 " " $3}' /proc/meminfo 2>/dev/null)"
        echo "Swap: $(awk 'NR > 1 {print $1 ":" $3 "kB"}' /proc/swaps 2>/dev/null)"
        echo "USB: $(getprop sys.usb.config)"
        ;;
    *)
        echo "usage: $0 {apply|balanced|boost|toggle|status|report}" >&2
        exit 2
        ;;
esac
