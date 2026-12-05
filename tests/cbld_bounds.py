# SPDX-License-Identifier: BSD-2-Clause
"""Reject malformed library strings and records before listing or copying."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

tool = str(Path(sys.argv[1]).resolve())
header_size, entry_size, count = 199, 26, 1000
data_start = header_size + entry_size * count
name = 'abcdefghijklmnop'
image = bytearray(316)
struct.pack_into('<HHI', image, 3 * 20 + 4, 1, 31, 260)
struct.pack_into('<HHI', image, 4 * 20 + 4, 1, 21, 291)
struct.pack_into('<H', image, 260, 2)
image[268] = 24
struct.pack_into('<I', image, 281, 5892)
struct.pack_into('<H', image, 289, 132)
image[291:308] = b'abcdefghijklmnop\0'
image[312:] = b'tail'
library = bytearray(data_start) + image
struct.pack_into('<HH', library, 0, 0xd431, 0x28)
library[4:21] = b'source\0' + b'N' * 10
library[21:38] = b'v1.0\0' + b'R' * 12
library[38:199] = b'description\0' + b'D' * 149
library[199:216] = name.encode() + b'\0'
library[216] = 1
struct.pack_into('<II', library, 217, len(image), data_start)

with tempfile.TemporaryDirectory(prefix='cbld-bounds-') as tmp:
    root = Path(tmp)

    def run(args, expected):
        p = subprocess.run([tool, *args], cwd=root, capture_output=True,
                           text=True, timeout=10)
        assert p.returncode == expected, (args, p.returncode, p.stdout, p.stderr)
        assert 'runtime error:' not in p.stderr and 'AddressSanitizer' not in p.stderr, p.stderr
        return p.stdout

    def listings(flags, expected, filtered=False):
        for flag in flags:
            text = run([f'-u{flag}', 'input.dl', *([name] if filtered else [])], expected)
            if expected:
                assert 'bad library file:' in text, text
            else:
                assert (name.upper() if flag == 'e' else name) in text, text

    def copy_device(selector, expected):
        (root / 'copy.bld').write_text(f'target output source input {selector}\n')
        text = run(['-b', 'copy.bld'], expected)
        if expected:
            assert 'bad library file:' in text, text
        else:
            copied = (root / 'output.dl').read_bytes()
            # The revision and description are copied up to their NULs.
            assert copied[21:38] == b'v1.0' + bytes(13)
            assert copied[38:199] == b'description' + bytes(150)
            assert copied[199:225] == library[199:225]
            assert copied[data_start:] == image

    (root / 'input.dl').write_bytes(library)
    listings('tle', 0)
    listings('tle', 0, filtered=True)
    copy_device(name, 0)
    copy_device('*', 0)

    # Each field ends before the next field, even if later bytes contain NULs.
    for start, length in [(4, 17), (21, 17), (38, 161), (199, 17)]:
        bad = bytearray(library)
        bad[start:start + length] = b'x' * length
        (root / 'input.dl').write_bytes(bad)
        listings('tle', 1)
        copy_device('*', 1)

    # A truncated image and an advertised allocation larger than the file
    # must fail before parsing section headers or copying uninitialized data.
    for size in [0, 1, 259, len(image) + 1, 0xffffffff]:
        bad = bytearray(library)
        struct.pack_into('<I', bad, 217, size)
        (root / 'input.dl').write_bytes(bad)
        listings('le', 1)
        copy_device(name, 1)
        copy_device('*', 1)

    for section, flag in [(3, 'l'), (4, 'e')]:
        for field, fmt, value in [(8, '<I', 0xffffffff), (8, '<I', len(image)),
                                  (4, '<H', 65535), (6, '<H', 0)]:
            bad = bytearray(library)
            struct.pack_into(fmt, bad, data_start + section * 20 + field, value)
            (root / 'input.dl').write_bytes(bad)
            listings(flag, 1)
            listings(flag, 1, filtered=True)

    # An extension name fills at most 19 bytes of its 20-byte field.
    good = bytearray(library)
    good[data_start + 291:data_start + 311] = b'y' * 19 + b'\0'
    (root / 'input.dl').write_bytes(good)
    assert 'Y' * 19 + ' ' in run(['-ue', 'input.dl'], 0)
    bad = bytearray(library)
    bad[data_start + 291:data_start + 311] = b'x' * 20
    (root / 'input.dl').write_bytes(bad)
    listings('e', 1)
