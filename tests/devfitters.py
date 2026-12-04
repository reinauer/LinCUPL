#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Check every fitter family, preserved image, native reader and exchange."""
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import devcompile
from devlang import catalog
from devlang.syntax import Error


EXAMPLE = '''format = 1
family Demo {
    architecture = external_fitter
    package { pins = 8 }
    compiler { revision = 1 array_slots = auto input_line_slots = auto }
    exchange { format = 1 executable = "demo" options = [tool_header] }
    capability input { view pin { role = input } }
    capability output {
        parameters = [column]
        view pad { role = feedback high = column low = column + 1 }
        view state { role = register_feedback high = column low = column + 1 }
    }
    portmap {
        ports inputs : input { pins = [1, 2] }
        ports outputs : output { pins = [6, 7] column = [4, 6] }
    }
    cell_type data {
        parameters = [pad, address]
        mode q { pins = [pad] function = d polarity = positive }
        products sum { columns = 8 terms = 2 address = address }
    }
    logic {
        reserved { }
        resource first : data { pad = 6 address = 0 }
        resource second : data { pad = 7 address = 16 }
    }
    route_type clock {
        link source { source_signals = [1] pins = [1] functions = [ck] compiler_link = yes }
        link sinks { resources = [first, second] pins = [6, 7] functions = [d] }
    }
    routing {
        groups = [global_clock]
        route global_clock : clock { }
    }
}
device demo : Demo { }
'''


def rejected(text):
    try:
        devcompile.compile_text(text)
    except Error:
        return
    raise AssertionError('accepted malformed fitter model')


def check_language():
    item, = catalog.entries(devcompile.compile_text(EXAMPLE))
    rows = catalog.records(item['image'])
    assert struct.unpack_from('<HH', rows[3][0], 39) == (3, 8)
    assert [struct.unpack_from('<HH', row) for row in rows[6]] == [
        (1, 1), (2, 2), (6, 6), (6, 6), (7, 7), (7, 7)]
    assert [tuple(row[7:9]) for row in rows[6][2:]] == [(4, 5), (4, 5), (6, 7), (6, 7)]
    assert [struct.unpack_from('<HHB', row) for row in rows[7]] == [
        (0, 0, 0), (1, 6, 1), (1, 0, 14), (2, 7, 1), (2, 0, 14)]
    assert [struct.unpack_from('<I', row, 10)[0] for row in rows[7]] == [0, 0, 0, 0, 16]
    assert [tuple(row) for row in rows[10]] == [
        (1, 0, 1, 0, 0, 15, 0, 1, 0, 0, 0, 1, 0),
        (1, 0, 6, 0, 0, 1, 0, 1, 0, 0, 0, 0, 0),
        (2, 0, 7, 0, 0, 1, 0, 1, 0, 0, 0, 0, 0)]
    pairs = [
        ('architecture = external_fitter', 'architecture = typo'),
        ('column = [4, 6]', 'column = [4]'),
        ('column = [4, 6]', 'column = [4, 256]'),
        ('column = [4, 6]', 'column = [4, 6] extra = 1'),
        ('pins = [6, 7] column', 'pins = [6, -7] column'),
        ('pins = [6, 7] column', 'pins = [6, 6] column'),
        ('pins = [1, 2]', 'pins = [1, 1]'),
        ('view pin { role = input }', 'view pin { role = input repeat = yes }'),
        ('role = feedback high = column', 'role = feedback line = 2 high = column'),
        ('role = register_feedback', 'role = feedback'),
        ('capability input {', 'capability input { parameters = [pins]'),
        ('capability input {', 'capability input { parameters = [signals]'),
        ('route_type clock {', 'route_type clock { parameters = [group]'),
        ('resource first : data', 'resource first : missing'),
        ('products sum {', 'products sum { function = d'),
        ('columns = 8 terms = 2', 'columns = 0 terms = 2'),
        ('columns = 8 terms = 2', 'columns = 8 terms = 0'),
        ('resources = [first, second]', 'resources = [first, missing]'),
        ('source_signals = [1]', 'source_signals = [3]'),
        ('source_signals = [1]', 'source_signals = [1] resources = [first]'),
        ('resources = [first, second]', 'resources = [first]'),
        ('groups = [global_clock]', 'groups = [other_clock]'),
        ('groups = [global_clock]', 'groups = [global_clock, global_clock]'),
        ('compiler { revision = 1', 'compiler { revision = 0'),
        ('compiler { revision = 1', 'compiler { family = pal revision = 1'),
        ('capability input {', 'capability unused { view bad { unknown = 1 } } capability input {'),
        ('ports inputs : input', 'ports inputs : missing'),
        ('reserved { }', 'reserved { array = 1 }'),
    ]
    for before, after in pairs:
        assert before in EXAMPLE
        rejected(EXAMPLE.replace(before, after, 1))
    repeated = EXAMPLE.replace('view pin { role = input }',
        'view pin { role = input } view duplicate { role = input repeat = yes }')
    rows = catalog.records(catalog.entries(devcompile.compile_text(repeated))[0]['image'])
    assert rows[6][0] == rows[6][1] and rows[6][2] == rows[6][3]
    rejected(repeated.replace('role = input repeat', 'role = input high = 1 repeat'))
    return len(pairs) + 1


def check_manifest(archive, definition, text, root):
    folder = root / 'catalog'
    folder.mkdir()
    source = folder / 'source'
    source.mkdir()
    name = definition['devices'][0]
    # Use the existing standalone archival source as the independent input.
    manifests = [json.loads((ROOT / 'devices' / c / 'manifest.json').read_text())
                 for c in ('Atmel', 'cupl')]
    (folder / 'family.dev').write_text(text)
    entries = [archive[n] for n in definition['devices']]
    good = dict(file='family.dev', devices=definition['devices'])
    selected = devcompile.fitter_entries(folder, [good], entries, {name}, set())
    assert selected[0]['image'] == archive[name]['image']
    invalid = [[], [dict(good, file='../outside.dev')], [dict(good, file='/absolute.dev')],
               [dict(good, file='family.json')], [dict(good, devices=[name, name])],
               [dict(good, devices=[name])], [good, good], [dict(good, devices=['missing'])],
               [dict(good, extra=1)]]
    for definitions in invalid:
        try:
            devcompile.fitter_entries(folder, definitions, entries, None, set())
        except Error:
            pass
        else:
            raise AssertionError(f'accepted invalid fitter registration: {definitions}')
    try:
        devcompile.fitter_entries(folder, [good], entries, {name}, {name})
    except Error:
        pass
    else:
        raise AssertionError('accepted colliding hardware/fitter registration')
    # Format 4 does not need a leftover interface directory. Preserve the
    # old archive order while installing both categories from source.
    names = definition['devices'] + ['p10l8']
    archive_entries = []
    for device in names:
        original = next(ROOT / 'devices' / c / entry['file']
            for c, manifest in zip(('Atmel', 'cupl'), manifests)
            for entry in manifest['entries'] if entry['name'] == device)
        (source / (device + '.dev')).write_text(original.read_text())
        archive_entries.append(dict(name=device, flags=archive[device]['flags'], file=device + '.dev'))
    (source / 'manifest.json').write_text(json.dumps(dict(
        format='lincupl-device-catalog-1', entries=archive_entries)))
    (folder / 'hardware.dev').write_text((ROOT / 'devices/families/pal_simple.dev').read_text())
    manifest = dict(format='lincupl-device-catalog-set-4', catalogs=['source'],
        hardware=[dict(file='hardware.dev', devices=['p10l8'])], fitters=[good])
    (folder / 'manifest.json').write_text(json.dumps(manifest))
    result = catalog.entries(devcompile.compile_directory(folder))
    assert [e['name'] for e in result] == names
    assert all(e['image'] == archive[e['name']]['image'] for e in result[:-1])
    return len(invalid) + 1


def exchange(bindir, old, new, entries, root):
    exe = bindir / ('cupl.exe' if os.name == 'nt' else 'cupl')
    env = dict(os.environ, LINCUPL_SHARE=str(bindir.parent / 'share/lincupl'))
    env.pop('LIBCUPL', None)
    env.pop('FITTERDIR', None)
    cases = 0
    skipped = set()
    for entry in entries:
        sections = catalog.records(entry['image'])
        attr = sections[3][0]
        pins = [(int.from_bytes(row[2:4], 'little'), row[5]) for row in sections[6]
                if row[4] == 0 and 0 < int.from_bytes(row[2:4], 'little') <= attr[8]
                and row[5] in (0, 7, 11, 12, 13, 14, 16, 21, 22, 23)]
        outputs = [n for n, role in pins if role in (7, 11, 16, 23)]
        if not outputs or not any(n != outputs[0] for n, _ in pins):
            skipped.add(entry['name'])
            input_pin, output = 1, 2
        else:
            output = outputs[0]
            input_pin = next(n for n, _ in pins if n != output)
        for expression in ('a', '!a'):
            results = []
            for label, library in (('old', old), ('new', new)):
                work = root / f'{entry["name"]}-{cases}-{label}'
                work.mkdir()
                (work / 'test.pld').write_text(f'Name test; Device {entry["name"]}; '
                    f'pin {input_pin}=a; pin {output}=y; y={expression};')
                proc = subprocess.run([str(exe), '-bam1', '-u', str(library), 'test.pld'],
                    cwd=work, env=env, capture_output=True, text=True, timeout=15)
                assert proc.returncode == 0, (entry['name'], label, proc.stdout, proc.stderr)
                files = {p.suffix: re.sub(r'^#\s+Created.*$', '', p.read_text(), flags=re.M)
                         for p in work.iterdir() if p.suffix in ('.pla', '.tt2')}
                assert '.pla' in files, entry['name']
                if b'2' in bytes(attr[112:132]):
                    assert '.tt2' in files, entry['name']
                results.append(files)
            assert results[0] == results[1], (entry['name'], expression)
            cases += 1
    assert skipped == {'atfvirtual', 'virtual', 'max5032', 'epm7032', 'ga2000', 'ga3000',
        'ga4000', 'plsi', 'isplsi', 'p8x12', 'p8x12a', 'c332', 'c336', 'c337', 'c338',
        'c339', 'xc73108bg225', 'xc73108pg144'}, skipped
    return cases


def main():
    bindir = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
    rejected_count = check_language()
    manifest = json.loads((ROOT / 'devices/manifest.json').read_text())
    archive = {e['name']: e for e in catalog.entries(
        devcompile.compile_directory(ROOT / 'devices', hardware=False))}
    default = {e['name']: e for e in catalog.entries(devcompile.compile_directory(ROOT / 'devices'))}
    entries, sources = {}, set()
    for definition in manifest['fitters']:
        path = ROOT / 'devices' / definition['file']
        sources.add(path.resolve())
        compiled = catalog.entries(devcompile.compile_text(path.read_text(), str(path)))
        assert [e['name'] for e in compiled] == definition['devices'], path
        for item in compiled:
            name = item['name']
            assert name not in entries, name
            assert catalog.records(item['image'])[3][0][17] == 9
            assert item['image'] == archive[name]['image'] == default[name]['image'], name
            entries[name] = item
    assert len(entries) == 223
    assert set(entries) == {n for n, e in archive.items() if catalog.records(e['image'])[3][0][17] == 9}
    assert sources == {p.resolve() for p in (ROOT / 'devices/fitters').glob('*.dev')}
    chosen = list(entries)[::19]
    selected = catalog.entries(devcompile.compile_directory(ROOT / 'devices', chosen))
    assert [(e['name'], e['image'], e['flags']) for e in selected] == [
        (e['name'], e['image'], e['flags']) for e in default.values() if e['name'] in chosen]
    native = cases = 0
    with tempfile.TemporaryDirectory(prefix='devfitters-') as temp:
        root = Path(temp)
        definition = manifest['fitters'][0]
        rejected_count += check_manifest(archive, definition,
            (ROOT / 'devices' / definition['file']).read_text(), root)
        if bindir:
            old, new = root / 'archive.dl', root / 'families.dl'
            old.write_bytes(catalog.pack_library([archive[n] for n in entries]))
            new.write_bytes(catalog.pack_library(list(entries.values())))
            exe = bindir / ('devlib_read_test.exe' if os.name == 'nt' else 'devlib_read_test')
            for name in entries:
                images = []
                for library in (old, new):
                    output = root / (library.stem + '.image')
                    proc = subprocess.run([str(exe), str(library), name, str(output)],
                                          capture_output=True, text=True, timeout=15)
                    assert proc.returncode == 0, (name, proc.stdout, proc.stderr)
                    images.append(output.read_bytes())
                assert images[0] == images[1], name
                native += 1
            cases = exchange(bindir, old, new, list(entries.values()), root)
    print(f'PASS: {len(entries)} exact fitter images, {native} native readers, '
          f'{cases} fitter exchange cases, {rejected_count} malformed models/registrations')


if __name__ == '__main__':
    main()
