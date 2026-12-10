# Compact userdata and port audit

## Storage design

Alpha.3 failed before Android init: `STARTUP_LAYOUT_VALID=0` and
`NATIVE_HANDOFF_STOP=boot-layout-validation`. A vendor resize script cannot fix
that failure because it runs later. The new path preserves the native validator
and puts a small, statically linked AArch64 init ahead of it.

1. Build-time `e2fsck` checks userdata; `resize2fs` shrinks ext4 to 496 MiB.
2. The packager shrinks partition 8 to 512 MiB and relocates both valid GPT
   copies. The eight-entry donor layout produces a 4,047,504,896-byte raw image
   (previously 12,101,615,616 bytes). The compressed download is not expected to
   shrink by the same amount: most removed space was already compressible zeros.
3. Both stock and Magisk boot images receive the early wrapper, the exact native
   GPT head/tail, and the exact compact GPT head. The kernel, DTB and original
   next init are retained. The wrapper runs outside Magisk, before its preinit.
4. At first boot the wrapper waits for TF1, checks capacity and recognizes the
   exact compact primary metadata. It restores the native backup first, flushes,
   writes primary entries, flushes, and finally commits the primary header. It
   reads back both copies and refreshes kernel partition geometry before handing
   off. If refresh fails, it reboots; it never continues with stale geometry.
5. The wrapper renames the next init back to `/init` in the RAM filesystem and
   executes it as PID 1. The inherited validator now sees its original layout.
6. Before `/data` is mounted, the Android coordinator checks the filesystem,
   lets the inherited validated grower expand GPT to the card, then grows ext4.
   A deferred partition refresh causes a reboot before filesystem growth.

**Minimum supported card capacity is 30,000,000,000 bytes: use 32 GB or larger.**
The inherited grower rejects smaller cards even when the native GPT fits. The
early wrapper enforces its 30 GB–2 TiB range before writing a compact card.
The earlier 16 GB recommendation was incorrect for automatic expansion.
This is a smaller flash image, not support for 4 GB/8 GB/16 GB cards. No partition start
moves; no filesystem is reformatted. Without `--storage-init`, the builder still
supports the original full-size layout.

The early wrapper writes only recognized compact/native sector combinations.
It can retry after interruption between complete sector writes. Unrecognized
metadata, including torn sectors, is not guessed or repaired; the native
validator handles it without wrapper writes. A card that is too small or a
failed restoration stops before Android. Power loss and physical card write
behaviour still require device testing; sector-atomic writes are not assumed.

## Concrete fixes

| Defect | Change |
| --- | --- |
| Build required a missing Android `dumpe2fs` | Use the shipped `tune2fs -l`; reject failed superblock reads. |
| Grower silently rejected 16 GB cards | Enforce its supported 30 GB–2 TiB range before compact GPT restoration; require 32 GB or larger cards. |
| Vsync ioctl copied uninitialized struct padding to userspace | Clear the entire result before filling and copying it. |
| Vsync snapshot froze when the legacy event queue was full | Update the latest IRQ snapshot under the existing lock independently of queue capacity. |
| Small GPT rejected before Android | Restore the exact native GPT before the existing init/validator runs. |
| A full small filesystem incorrectly counted as expansion complete | Completion requires filesystem, partition and card geometry to agree. |
| Already-grown GPT with small ext4 could exit on probe success | Resume filesystem growth independently of GPT growth. |
| Stale kernel partition size after GPT change | Reboot before resizing/mounting, then resume. |
| Trailing sectors smaller than one ext4 block prevented completion | Compare against partition capacity rounded down to a filesystem block. |
| Offline filesystem commands could encounter a mounted device alias | Check mountinfo by device major/minor as well as `/data`. |
| A failed retry could leave an old success marker | Clear it before attempting growth; only create after verified completion. |
| Android 12 KeyMint started beside Android 11 keymaster | Remove its init service and KeyMint VINTF entries; retain keymaster 3.0 and its private libraries. |
| `cp -a` retained build-account ownership on overlay directories and hardware init | Normalize overlay directories and include hardware init in ownership/mode/context handling. |
| Final verification checked only four files | Verify every supplied vendor overlay file's exact bytes, root ownership, permissions and SELinux context. |
| GPT parser read only 92 bytes even when validating a larger header | Read the entire header sector before calculating its CRC. |
| Layout validation ignored partition entry numbers | Require p1 through p8, matching all hardcoded Android device paths. |
| Full layout report could accept ext4 larger than its partition | Reject an out-of-bounds filesystem. |
| Launcher equated an installed `su` command with working root | Require a successful `su -c 'id -u'` returning UID 0. |
| Child output could fill its pipe while the launcher waited | Drain concurrently with a 64 KiB retained-output bound and bounded wait. |
| Launcher callbacks could arrive after destruction | Cancel/suppress late callbacks and preserve interruption. |
| Newly installed apps were absent until launcher recreation | Refresh applications on resume. |
| Home kept the display awake indefinitely | Remove the unconditional keep-screen-on flag. |
| Setup/home marked success without all actions succeeding | Check markers and activity launch results, bound package-manager calls. |
| Rebuilding a version could silently replace its release/tag | Publication is explicit, refuses an existing release and never force-pushes a tag. |

## Validation and remaining acceptance

Local tests cover compact/backup GPT, ramdisk preservation, rejected dynamic or
wrong-architecture helpers, restoration retry combinations, undersized/unknown
cards, no-write repeat runs, mounted-device refusal, filesystem failures and
reboot sequencing. The published alpha.6 GPT was also restored byte-for-byte on
a regular sparse fixture, and a second run made no changes. Its real userdata
filesystem passed `e2fsck -fn`, shrank to 496 MiB, passed again, grew back to 8 GiB,
and passed again. No real card was modified and no kernel was built locally.

The code must pass Actions' ARM64 compilation, launcher build/lint and complete
image verification before a test image is accepted. Hardware acceptance remains
with the tester: first boot on multiple card sizes, repeat cold/warm boots,
`/data` size and persistence, recovery boot, interruption/retry, display, sound,
GPU, controls, thermal behaviour, suspend, charging, USB and actual Magisk `su`.
This audit is not a claim that the whole inherited port is production-proven.

The final compact-image verifier also executes the actual donor `tune2fs -l`
and grower under QEMU user-mode emulation, using extracted Android libraries and
regular sparse fixtures only. It requires the real seed filesystem size to fit
the partition and checks grower plans at 30 GB, 32 GB and 64 GB, plus rejection at
16 GB. These checks passed locally against the pinned V43 input and its 496 MiB
seed. QEMU does not emulate MMC partition refresh, PID 1 or physical power loss.
Local compact builds require `qemu-user` and `binutils` as well as image tools.
The actual Android `resize2fs` also grew the 496 MiB seed to 6,955,264 blocks
(4096-byte blocks) in a disposable regular-file fixture; Android `e2fsck -fn`
passed before and after. The actual grower expanded a sparse 32 GiB GPT fixture,
then reported `grow_gpt=0 grow_fs=1`. These are userspace tests, not card tests.

## DTS/DTB compatibility

A compiled DTB must match this Android kernel's drivers and bindings; compiling
stock/KNULLI DTS successfully is insufficient. The current source build already
translates the RG28XX panel/audio bindings for the pinned H700 Android 4.9 kernel,
checks relevant configuration and panel/audio markers, and installs identical
source-built DTB bytes in Android boot and the sunxi U-Boot package. The final
verifier compares both consumers byte-for-byte with the source artifact. This
change does not invent new timing, memory-reservation or PMIC values. Actual
panel timing, GPU memory allocation, audio, charging and suspend need hardware
results. The separate legacy Magisk/sepolicy problem and inherited permissive
SELinux remain open; neither is solved by shrinking storage.
