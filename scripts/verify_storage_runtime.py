#!/usr/bin/env python3
"""Exercise the shipped Android storage binaries on regular files under QEMU.

No block devices, mounts, GPT writes or filesystem resizing are performed.
This supplements host tests with the actual donor ABI and tool behaviour.
"""
from pathlib import Path
import re
import subprocess
import tempfile

from rg28xx_image import EXPECTED_PARTITIONS, EXPECTED_RAW_BYTES, PortError


def verify_storage_runtime(image, system, vendor, native_head, native_tail):
    from verify_rg28xx_image import mounted_read

    with tempfile.TemporaryDirectory(prefix='rg28xx-storage-runtime-') as directory:
        root = Path(directory)
        libs = root / 'libs'
        libs.mkdir()

        def extract(partition, source, destination):
            data = mounted_read(partition, source)
            if not data.startswith(b'\x7fELF'):
                raise PortError(f'missing Android ELF: {source}')
            destination.write_bytes(data)
            destination.chmod(0o755)

        linker = root / 'linker64'
        tune = root / 'tune2fs'
        grower = root / 'grower'
        extract(system, '/system/apex/com.android.runtime/bin/linker64', linker)
        extract(system, '/system/bin/tune2fs', tune)
        extract(vendor, '/bin/rg34xx-grow-storage', grower)
        pending = [tune, grower]
        seen = set()
        for executable in pending:
            dynamic = subprocess.run(['readelf', '-d', str(executable)],
                                     check=True, capture_output=True, text=True).stdout
            for name in re.findall(r'Shared library: \[([^\]]+)\]', dynamic):
                if name in seen:
                    continue
                if not re.fullmatch(r'[a-zA-Z0-9_.+-]+', name):
                    raise PortError('unsafe Android library name')
                seen.add(name)
                source = (f'/system/apex/com.android.runtime/lib64/bionic/{name}'
                          if name in ('libc.so', 'libdl.so', 'libm.so')
                          else f'/system/lib64/{name}')
                extract(system, source, libs / name)
                pending.append(libs / name)

        def run(binary, *args):
            return subprocess.run(['qemu-aarch64', '-E', f'LD_LIBRARY_PATH={libs}',
                                   str(linker), str(binary), *map(str, args)],
                                  capture_output=True, text=True, timeout=30)

        # Copy only userdata, preserving holes, to inspect the real ext4 header.
        seed = root / 'seed.img'
        offset = EXPECTED_PARTITIONS[-1][1]
        from rg28xx_image import verify_android_layout
        with image.open('rb') as source, seed.open('wb') as destination:
            size = verify_android_layout(source, allow_compact_userdata=True)[-1]['bytes']
            destination.truncate(size)
            source.seek(offset)
            for position in range(0, size, 4 * 1024 * 1024):
                data = source.read(min(4 * 1024 * 1024, size - position))
                if len(data) != min(4 * 1024 * 1024, size - position):
                    raise PortError('truncated userdata fixture')
                if data.count(0) != len(data):
                    destination.seek(position)
                    destination.write(data)
        result = run(tune, '-l', seed)
        if result.returncode:
            raise PortError(f'Android tune2fs failed: {result.stderr}')
        values = {}
        for key in ('Block count', 'Block size'):
            match = re.search(rf'^{key}:\s*(\d+)\s*$', result.stdout, re.M)
            if not match:
                raise PortError(f'Android tune2fs did not report {key}')
            values[key] = int(match.group(1))
        filesystem_bytes = values['Block count'] * values['Block size']
        if not 0 < filesystem_bytes <= size:
            raise PortError('Android tune2fs reports out-of-bounds filesystem')

        card = root / 'card.img'
        with seed.open('rb') as source:
            superblock = source.read(4096)
        plans = []
        for capacity, accepted in ((16_000_000_000, False), (30_000_000_000, True),
                                   (32_000_000_000, True), (64_000_000_000, True)):
            with card.open('wb') as destination:
                destination.truncate(capacity)
                destination.write(native_head)
                destination.seek(EXPECTED_RAW_BYTES - len(native_tail))
                destination.write(native_tail)
                destination.seek(offset)
                destination.write(superblock)
            result = run(grower, '--image', card, '--plan')
            if accepted:
                if result.returncode or 'PLAN_ONLY grow_gpt=1 grow_fs=1' not in result.stdout:
                    raise PortError(f'Android grower rejected {capacity} byte fixture: {result.stdout} {result.stderr}')
            elif not result.returncode or 'unsupported card geometry' not in result.stdout:
                raise PortError('Android grower capacity contract changed')
            plans.append({'card_bytes': capacity, 'accepted': accepted, 'output': result.stdout.strip()})
        return {'android_tune2fs_filesystem_bytes': filesystem_bytes, 'grower_plans': plans}
