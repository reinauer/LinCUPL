# SPDX-License-Identifier: BSD-2-Clause
"""backpin rejects a device image larger than the rest of the library file
before allocating it, and still reads a complete image."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

tool = str(Path(sys.argv[1]).resolve())
header_size, entry_size, count = 199, 26, 1000
data_start = header_size + entry_size * count
name = 'testdev'
image = bytearray(300)
struct.pack_into('<HHI', image, 3 * 20 + 4, 1, 31, 260)   # section 3 at 260
image[260 + 8] = 20                                         # pins
library = bytearray(data_start) + image
struct.pack_into('<HH', library, 0, 0xd431, 0x28)
library[4:11] = b'input\0\0'
library[199:199 + len(name)] = name.encode()
library[216] = 1
struct.pack_into('<II', library, 217, len(image), data_start)
source = b'Name test;\r\nDevice testdev;\r\nPIN 2 = A;\r\n'

with tempfile.TemporaryDirectory(prefix='backpin-bounds-') as tmp:
    root = Path(tmp)

    def run(size):
        lib = bytearray(library)
        struct.pack_into('<I', lib, 217, size)
        (root / 'input.dl').write_bytes(lib)
        (root / 'test.pld').write_bytes(source)
        p = subprocess.run([tool, '-u', 'input.dl', name, 'test.pld'],
                           cwd=root, capture_output=True, text=True, timeout=10)
        assert 'runtime error:' not in p.stderr and 'AddressSanitizer' not in p.stderr, p.stderr
        return p

    p = run(len(image))
    assert 'bad library file' not in p.stdout, (p.returncode, p.stdout)
    for size in [len(image) + 1, 0x7fffffff, 0xffffffff]:
        p = run(size)
        assert p.returncode == 1 and 'bad library file:  ' + name in p.stdout, (size, p.returncode, p.stdout)
