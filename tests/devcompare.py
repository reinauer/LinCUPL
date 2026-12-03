#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Compare every hardware family and exercise strict fallback reports."""
from collections import Counter
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import devcompile
from devlang import binary, catalog
from devlang.compare import compare_libraries, records
from devlang.syntax import Error


def changed_byte(entry, section, offset):
    image = bytearray(entry['image'])
    start = struct.unpack_from('<I', image, section * 20 + 8)[0]
    image[start + offset] ^= 173
    return dict(entry, image=bytes(image))


def compare_entries(left, right):
    return compare_libraries(catalog.pack_library([left]),
                             catalog.pack_library([right]))[left['name']]


def cli(source, output, reference, report, device=None):
    command = [sys.executable, str(ROOT / 'tools/devcompile.py'), str(source),
               '-o', str(output), '--compare', str(reference), '--report', str(report)]
    if device:
        command += ['--device', device]
    return subprocess.run(command, capture_output=True, text=True, timeout=20)


def main():
    modes = Counter()
    manifest = json.loads((ROOT / 'devices/manifest.json').read_text())
    for family in manifest['hardware']:
        path = ROOT / 'devices' / family['file']
        data = devcompile.compile_text(path.read_text(), str(path))
        results = compare_libraries(data, data)
        assert set(results) == set(family['devices']), path
        for name, result in results.items():
            assert result['raw_equal'] and result['canonical_equal'], (name, result)
            modes[result['comparison_mode']] += 1
    assert set(modes) == {'strict_records', 'normalized_hardware'}, modes

    source = (ROOT / 'devices/families/pal_complementary.dev').read_text()
    custom = source.replace('mnemonic = p16c1 }', 'mnemonic = custom_gate }', 1)
    data = devcompile.compile_text(custom, devices=['custom_gate'])
    entry, = catalog.entries(data)
    assert compare_entries(entry, entry)['comparison_mode'] == 'strict_records'

    # These byte positions independently identify a physical column, fuse
    # address, reserved fields, compatibility metadata and PROM operands.
    # Neither comparison direction may hide them for a custom mnemonic.
    mutations = 0
    for section, offset in [(6, 7), (7, 18), (3, 31), (6, 9), (3, 20),
                            (7, 26), (3, 9), (3, 10)]:
        altered = changed_byte(entry, section, offset)
        for left, right in ((entry, altered), (altered, entry)):
            result = compare_entries(left, right)
            assert result['comparison_mode'] == 'strict_records'
            assert not result['raw_equal'] and not result['canonical_equal']
            difference, = result['differences']
            assert difference['section'] == binary.SECTION_NAMES[section]
            assert difference['examples'][0]['byte'] == offset
            mutations += 1

    # Strict comparison retains empty records and record counts, while
    # preserving the established storage and terminated-text exclusions.
    sections = records(entry['image'])
    assert not sections[11]
    sections[11].append(bytes(24))
    extra = dict(entry, image=binary.image(sections))
    result = compare_entries(extra, entry)
    assert not result['canonical_equal']
    difference, = result['differences']
    assert difference['section'] == 'fitter_arguments'
    assert (difference['generated_records'], difference['reference_records']) == (1, 0)
    mutations += 1
    stored = bytearray(entry['image'])
    struct.pack_into('<I', stored, 6 * 20 + 12, 0x12345678)
    result = compare_entries(dict(entry, image=bytes(stored)), entry)
    assert not result['raw_equal'] and result['canonical_equal']
    attrs = struct.unpack_from('<I', stored, 3 * 20 + 8)[0]
    end = stored.index(0, attrs + 80, attrs + 112)
    assert end + 1 < attrs + 112
    stored[end + 1] = 173
    result = compare_entries(dict(entry, image=bytes(stored)), entry)
    assert not result['raw_equal'] and result['canonical_equal']
    assert result['generated_omissions'] == {'bytes_after_text_terminator': 1}

    # Reviewed hardware paths retain their existing metadata distinction.
    known = devcompile.compile_text(
        (ROOT / 'devices/families/gal22v10.dev').read_text(), devices=['g22v10'])
    known_entry, = catalog.entries(known)
    result = compare_entries(changed_byte(known_entry, 3, 20), known_entry)
    assert result['comparison_mode'] == 'normalized_hardware'
    assert result['canonical_equal'] and not result['compatibility_equal']
    result = compare_entries(changed_byte(known_entry, 3, 31), known_entry)
    assert not result['canonical_equal']

    altered = changed_byte(entry, 6, 7)
    for reference, equal in [([entry, altered], True), ([altered, entry], False)]:
        result = compare_libraries(data, catalog.pack_library(reference))['custom_gate']
        assert result['canonical_equal'] == equal
    inactive = dict(altered, flags=0)
    assert compare_libraries(data, catalog.pack_library([inactive, entry]))[
        'custom_gate']['canonical_equal']
    missing = catalog.pack_library([known_entry])
    try:
        compare_libraries(data, missing)
    except Error as error:
        assert 'reference library is missing generated device entries' in str(error)
    else:
        raise AssertionError('missing reference entry accepted')

    with tempfile.TemporaryDirectory(prefix='devcompare-') as temporary:
        tmp = Path(temporary)
        custom_path = tmp / 'custom.dev'
        custom_path.write_text(custom)
        cases = [('pal_ecl_register.dev', None, 'strict_records'),
                 ('pal_complementary.dev', None, 'strict_records'),
                 ('gal22v10.dev', 'g22v10', 'normalized_hardware'),
                 (custom_path, 'custom_gate', 'strict_records')]
        for index, (file, device, mode) in enumerate(cases):
            path = file if isinstance(file, Path) else ROOT / 'devices/families' / file
            reference, output, report = [tmp / f'{index}.{suffix}'
                                         for suffix in ('reference', 'dl', 'json')]
            compiled = devcompile.compile_text(path.read_text(), str(path),
                                               [device] if device else None)
            reference.write_bytes(compiled)
            process = cli(path, output, reference, report, device)
            assert process.returncode == 0, process.stderr
            assert output.read_bytes() == compiled
            assert 'raw bytes identical; canonical records match' in process.stdout
            assert f'comparison {mode.replace("_", " ")}' in process.stdout
            assert all(r['comparison_mode'] == mode
                       for r in json.loads(report.read_text()).values())

        reference, output, report = [tmp / f'changed.{suffix}'
                                     for suffix in ('reference', 'dl', 'json')]
        reference.write_bytes(catalog.pack_library([altered]))
        process = cli(custom_path, output, reference, report, 'custom_gate')
        assert process.returncode == 1, process.stderr
        assert output.read_bytes() == data
        assert 'canonical records DIFFER; comparison strict records' in process.stdout
        assert not json.loads(report.read_text())['custom_gate']['canonical_equal']
        previous_report = report.read_bytes()
        reference.write_bytes(missing)
        process = cli(custom_path, output, reference, report, 'custom_gate')
        assert process.returncode == 1 and 'reference library is missing' in process.stderr
        assert output.read_bytes() == data
        assert report.read_bytes() == previous_report
        output, report = tmp / 'missing.dl', tmp / 'missing.json'
        process = cli(custom_path, output, reference, report, 'custom_gate')
        assert process.returncode == 1 and 'reference library is missing' in process.stderr
        assert not output.exists() and not report.exists()

    print(f'PASS: {sum(modes.values())} hardware self-comparisons, '
          f'{mutations} strict mutations, {len(cases) + 3} CLI cases; {dict(modes)}')


if __name__ == '__main__':
    main()
