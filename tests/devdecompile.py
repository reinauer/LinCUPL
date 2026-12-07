#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Decompile compiled catalogs back into their checked-in descriptions."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import devcompile
from devlang import catalog


def decompile(library, output, names, catalog_manifest=True, expected=0):
    args = [sys.executable, str(ROOT / 'tools/devdecompile.py'), str(library), '-o', str(output)]
    args += ['--catalog'] if catalog_manifest else []
    for name in names:
        args += ['--device', name]
    p = subprocess.run(args, capture_output=True, text=True, timeout=600)
    assert p.returncode == expected, (names[:3], p.stdout, p.stderr)
    return p.stdout + p.stderr


def main():
    checked = 0
    with tempfile.TemporaryDirectory(prefix='devdecompile-') as tmp:
        root = Path(tmp)
        for name in ('Atmel', 'cupl'):
            source = ROOT / 'devices' / name
            library = root / f'{name}.dl'
            library.write_bytes(devcompile.compile_directory(source))
            manifest = json.loads((source / 'manifest.json').read_text(encoding='utf-8'))
            # Decompilation selects first occurrences; cupl's second p16l8
            # entry is a separate checked-in description.
            entries = [e for e in manifest['entries'] if e['occurrence'] == 1]
            output = root / name
            decompile(library, output, [e['name'] for e in entries])
            for entry in entries:
                expected = (source / entry['file']).read_text(encoding='utf-8')
                actual = (output / entry['file']).read_text(encoding='utf-8')
                assert actual == expected, (name, entry['name'])
                checked += 1
            written = json.loads((output / 'manifest.json').read_text(encoding='utf-8'))
            # The compiled library has its own SHA-256 and directory layout;
            # names, files, flags and order follow the source catalog.
            assert [(e['name'], e['file'], e['flags']) for e in written['entries']] == [
                (e['name'], e['file'], e['flags']) for e in entries]
        library = root / 'cupl.dl'
        # Existing output is never overwritten, unknown and repeated
        # mnemonics are rejected, and nothing is written for them.
        assert 'refusing to overwrite' in decompile(library, root / 'cupl', ['p22v10'], expected=1)
        assert 'not in library' in decompile(library, root / 'fresh', ['p99v99'], expected=1)
        assert 'duplicate' in decompile(library, root / 'fresh', ['p22v10', 'p22v10'], expected=1)
        assert not (root / 'fresh').exists() or not any((root / 'fresh').iterdir())
        decompile(library, root / 'plain', ['g16v8'], catalog_manifest=False)
        assert sorted(p.name for p in (root / 'plain').iterdir()) == ['g16v8.dev']
        rebuilt, = catalog.compile_text((root / 'plain/g16v8.dev').read_text(encoding='utf-8'))
        original = {e['name']: e for e in catalog.entries(library.read_bytes())}['g16v8']
        assert rebuilt['image'] == original['image']
    print(f'PASS: {checked} descriptions decompiled byte for byte from compiled catalogs')


if __name__ == '__main__':
    main()
