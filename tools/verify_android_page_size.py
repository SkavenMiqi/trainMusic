"""Check 16 KB ELF and ZIP alignment in an ARM64 Android APK."""

import argparse
import struct
import tarfile
from zipfile import ZIP_STORED, ZipFile

PAGE_SIZE = 16384


def aligned_elf(data):
    if len(data) < 64 or data[:6] != b'\x7fELF\x02\x01':
        return False
    if struct.unpack_from('<H', data, 18)[0] != 183:  # EM_AARCH64
        return False
    offset = struct.unpack_from('<Q', data, 32)[0]
    stride, count = struct.unpack_from('<HH', data, 54)
    if stride < 56 or offset + stride * count > len(data):
        return False
    segments = [struct.unpack_from('<IIQQQQQQ', data, offset + stride * index)
                for index in range(count)]
    loads = [segment for segment in segments if segment[0] == 1]
    return bool(loads) and all(segment[-1] >= PAGE_SIZE
                               and (segment[2] - segment[3]) % PAGE_SIZE == 0
                               for segment in loads)


def check_apk(path):
    failures = []
    has_python_bundle = False
    with ZipFile(path) as apk:
        libs = [item for item in apk.infolist()
                if item.filename.startswith('lib/arm64-v8a/') and item.filename.endswith('.so')]
        if not libs:
            failures.append('APK contains no ARM64 native libraries')
        for item in libs:
            if not aligned_elf(apk.read(item)):
                failures.append(f'{item.filename}: not a 16 KB-aligned ELF library')
            if item.compress_type == ZIP_STORED:
                apk.fp.seek(item.header_offset + 26)
                name_size, extra_size = struct.unpack('<HH', apk.fp.read(4))
                if (item.header_offset + 30 + name_size + extra_size) % PAGE_SIZE:
                    failures.append(f'{item.filename}: ZIP data is not 16 KB-aligned')

        for name in apk.namelist():
            if not name.startswith('assets/') or not name.endswith(('.tar', '.tar.gz', '.tgz')):
                continue
            with apk.open(name) as stream, tarfile.open(fileobj=stream, mode='r|*') as archive:
                for item in archive:
                    if item.name.startswith('_python_bundle/'):
                        has_python_bundle = True
                    if item.isfile() and item.name.endswith('.so'):
                        with archive.extractfile(item) as library:
                            if not aligned_elf(library.read()):
                                failures.append(f'{name}:{item.name}: not a 16 KB-aligned ELF library')
    if not has_python_bundle:
        failures.append('APK assets do not contain the Python runtime bundle')
    return failures


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('apk')
    failures = check_apk(parser.parse_args().apk)
    if failures:
        raise SystemExit('\n'.join(failures))
    print('APK passed ARM64 16 KB page alignment checks')
