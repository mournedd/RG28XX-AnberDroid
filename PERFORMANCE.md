# RG28XX performance profile

The performance profile targets the H700, Mali-G31 MP2, 1 GiB RAM and microSD
storage without overclocking, voltage changes or thermal-limit bypasses. All
kernel and sysfs writes go through `write_if`, which requires the node to exist
and be writable. Governor and compression choices are selected only from each
kernel's advertised list.

Implemented profiles:

- 384 MiB guarded ZRAM for the observed 1 GiB configuration, preferring zstd,
  then lz4 and supported lzo variants.
- Balanced swappiness, VFS cache pressure, dirty-page limits, legacy LMK and
  Android lmkd properties, plus KSM when the kernel exposes it.
- Advertised microSD scheduler selection and 512 KiB read-ahead.
- Advertised CPU/GPU governors and frequency bounds; all four A53 cores remain
  online when their `online` nodes are available.
- Persistent **Game Boost** available from RG28XX Home. It selects only
  advertised `performance` governors, never changes clock tables or voltages,
  and refuses activation when any thermal zone is at or above 75°C.
- Read-only thermal observation with a hot-boot schedutil fallback. Trip points,
  cooling devices and shutdown protections are never changed.
- Weekly guarded fstrim for mounted `/data` and `/cache` filesystems.
- Android animation, Doze, app-standby, logging and conservative offline-package
  cleanup suited to a controller-only device.

The profile intentionally excludes touch boost, modem, Wi-Fi/Bluetooth tuning,
GPU/CPU overclocking, undervolting and panel rotation changes.

Root-shell controls are `rg28xx-performance.sh balanced`, `boost`, `toggle`,
`status`, and `report`. Boot-time `apply` restores the last selected mode while
keeping the kernel thermal framework in control.
