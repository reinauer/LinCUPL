#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Audit fixed PAL hardware models against records and independent geometry."""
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
from devlang import binary, catalog, model, syntax
from devlang.compare import canonical, u16
from csim_fixed_pal import geometry
from defects import fuses

NAMES = {f'p{size}{mode}{suffix}' for size in (16, 20) for mode in ('l8', 'r4', 'r6', 'r8')
         for suffix in (('', 'alcc') if size == 16 else ('', 'lcc', 'mlcc'))} | {'p16h8'}


def description(name):
    match = re.fullmatch(r'p(16|20)([lhr])(4|6|8)(.*)', name)
    size, mode, count, suffix = match.groups()
    return int(size), int(count) if mode == 'r' else 0, suffix


def audit(actual, original, name):
    a, _ = canonical(actual, repairs=False, family='pal_fixed')
    b, _ = canonical(original, repairs=False, family='pal_fixed')
    size, registers, suffix = description(name)
    # Revision and initial allocations describe generated compiler tables.
    revisions = {'p16l8': 8, 'p16h8': 8, 'p16r4': 11, 'p16r6': 14, 'p16r8': 10,
                 'p16l8alcc': 1, 'p16r4alcc': 2, 'p16r6alcc': 1, 'p16r8alcc': 1,
                 'p20l8': 8, 'p20r4': 10, 'p20r6': 10, 'p20r8': 9}
    base = name.removesuffix(suffix) if suffix else name
    revision = revisions[name] if name in revisions else revisions[base] + 1
    assert u16(b[3][0], 0) == revision and u16(a[3][0], 0) == 1
    struct.pack_into('<H', b[3][0], 0, 1)
    assert u16(b[3][0], 37) == (120 if suffix == 'alcc' else 70)
    struct.pack_into('<H', b[3][0], 37, 64)
    slots = 17 - registers
    old_slots = {'p16l8alcc': 23, 'p16r4': 14, 'p16r4alcc': 23,
                 'p16r6alcc': 23, 'p16r8': 10}.get(name, slots)
    assert u16(b[3][0], 39) == old_slots and u16(a[3][0], 39) == slots
    struct.pack_into('<H', b[3][0], 39, slots)
    if suffix == 'mlcc':
        assert b[3][0][2] == 14 and a[3][0][2] == 15
        b[3][0][2] = 15
    # Input line IDs follow package order. Product IDs retain row order so
    # catalog compatibility fields still transfer by exact node identity.
    b[6].sort(key=lambda r: u16(r, 2))
    for line, row in enumerate(b[6], 1):
        struct.pack_into('<H', row, 0, line)
    if name == 'p16r4alcc':
        row = next(r for r in b[6] if u16(r, 2) == 10)
        assert row[5] == 11
        row[5] = 7  # Unregistered pad feedback, including when used as input.
    lines = {u16(r, 2): u16(r, 0) for r in b[6]}
    for row in b[10]:
        if row[10]:
            assert row[9] == 1 and u16(row, 5) in (binary.CK, binary.OE_TERM)
            struct.pack_into('<H', row, 0, lines[u16(row, 2)])
    # Plot instruction layout is regenerated. Its complete output is
    # checked against every physical address, label and bit below.
    a[8] = b[8] = []
    assert a == b, (name, 'unreviewed record difference')


def main():
    bindir = Path(sys.argv[1]).resolve()
    library = bindir.parent / 'share/lincupl/lincupl.dl'
    source = (ROOT / 'devices/families/pal_fixed.dev').read_text()
    models = {h['mnemonic']: h for h in model.models(syntax.parse(source))}
    assert set(models) == NAMES
    generated = {e['name']: e['image'] for e in catalog.entries(devcompile.compile_text(source))}
    old_data = devcompile.compile_directory(ROOT / 'devices', sorted(NAMES), hardware=False)
    old = {e['name']: e['image'] for e in catalog.entries(old_data)}
    installed = {e['name']: e['image'] for e in catalog.entries(library.read_bytes())}
    for before, after in [('fuses = 2048', 'fuses = 2049'), ('columns = 32', 'columns = 34'),
                          ('first_row = 8', 'first_row = 7'), ('edge = rising', 'edge = falling'),
                          ('power_up = unknown', 'power_up = low'),
                          ('source = inverted(state.q)', 'source = state.q'),
                          ('enable = device.global_enable', 'enable = always'),
                          ('ground = [6, 9, 11, 13, 17, 19, 21]', 'ground = [6, 9, 11, 13, 17, 19, 23]')]:
        assert before in source
        try:
            devcompile.compile_text(source.replace(before, after))
        except syntax.Error:
            pass
        else:
            raise AssertionError(f'accepted invalid fixed PAL model: {after}')
    env = dict(os.environ, LINCUPL_SHARE=str(library.parent))
    env.pop('LIBCUPL', None)
    checks = designs = 0
    with tempfile.TemporaryDirectory(prefix='devpal-fixed-') as tmp:
        root = Path(tmp)
        archive = root / 'archive.dl'
        archive.write_bytes(old_data)

        def run(tool, args, work, expected=0):
            nonlocal checks
            exe = bindir / (tool + ('.exe' if os.name == 'nt' else ''))
            p = subprocess.run([str(exe), *map(str, args)], cwd=work, env=env,
                               capture_output=True, text=True, timeout=30)
            checks += 1
            assert p.returncode == expected, (work.name, tool, args, p.stdout, p.stderr)
            return p.stdout + p.stderr

        for name, h in models.items():
            size, registers, suffix = description(name)
            columns, outputs, clock, enable, pins, registered = geometry(size, registers, suffix)
            width = size * 2
            assert h['array'].rows == 64 and h['array'].columns == width
            assert set(h['fuse_owners']) == set(range(width * 64))
            p = h['package'].number
            assert [p(c['pin']) for c in h['cells']] == outputs
            assert {p(pin): pair for pin, pair in h['columns'].items()} == {
                pin: (2 * i, 2 * i + 1) for i, pin in enumerate(columns)}
            assert {i for i, c in enumerate(h['cells']) if c['registered']} == registered
            for i, c in enumerate(h['cells']):
                assert c['products'].first_row == 8 * i + int(i not in registered)
                assert c['products'].count == (8 if i in registered else 7)
                assert c['enable'] is None if i in registered else c['enable'].first_row == 8 * i
            audit(generated[name], old[name], name)
            audit(installed[name], old[name], name)
            work = root / name
            work.mkdir()
            loaded = work / 'loaded.image'
            run('devlib_read_test', [library, name, loaded], work)
            assert loaded.read_bytes() == installed[name], name
            active_low = name != 'p16h8'
            for pair, pin in enumerate(columns):
                if pin in outputs:
                    continue
                for inverse in (0, 1):
                    body = f'Name test;Device {name};pin {pin}=a;'
                    if registers:
                        body += f'pin {clock}=clk;pin {enable}=oe;'
                    for i, output in enumerate(outputs):
                        body += f'pin {output}={"!" if active_low else ""}q{i};'
                        body += f'q{i}{".d" if i in registered else ""}={"!" if inverse else ""}a;'
                    (work / 'test.pld').write_text(body)
                    run('cupl', ['-jafm0', 'test.pld'], work)
                    bits = fuses(work / 'test.jed')
                    expected = [0] * (width * 64)
                    for i in range(8):
                        row = 8 * i
                        if i not in registered:
                            expected[row * width:(row + 1) * width] = [1] * width
                            row += 1
                        expected[row * width:(row + 1) * width] = [1] * width
                        expected[row * width + 2 * pair + inverse] = 0
                    assert bits == expected, (name, pin, inverse)
                    plot = (work / 'test.doc').read_text().split('Fuse Plot', 1)[1].split('LEGEND', 1)[0]
                    printed = re.findall(r'(?:(?:Pin #(\d+))\s+)?(\d{5})\s+([x-]+)', plot)
                    assert len(printed) == 64, (name, plot)
                    for row, (label, address, chars) in enumerate(printed):
                        assert int(address) == row * width
                        assert label == (str(outputs[row // 8]) if row % 8 == 0 else '')
                        assert chars == ''.join('x-'[b] for b in bits[row * width:(row + 1) * width])
                    run('cupl', ['-jam0', '-u', archive, 'test.pld'], work)
                    assert fuses(work / 'test.jed') == bits, name
                    designs += 1
            # Fill every sum at once to exercise the generated workspace
            # capacities. One additional minterm must not spill into OE
            # or the neighboring cell's products.
            inputs = [pin for pin in columns if pin not in outputs][:4]
            terms = [' & '.join(('' if value >> bit & 1 else '!') + f'a{bit}'
                                for bit in range(4)) for value in range(9)]
            body = f'Name test;Device {name};' + ''.join(
                f'pin {pin}=a{i};' for i, pin in enumerate(inputs))
            if registers:
                body += f'pin {clock}=clk;pin {enable}=oe;'
            equations = []
            for i, output in enumerate(outputs):
                count = 8 if i in registered else 7
                target = f'q{i}{".d" if i in registered else ""}'
                body += f'pin {output}={"!" if active_low else ""}q{i};'
                equations.append(target + '=' + ' # '.join(terms[:count]) + ';')
            (work / 'test.pld').write_text(body.replace(';', ';\n') + '\n'.join(equations))
            run('cupl', ['-jam0', 'test.pld'], work)
            full = fuses(work / 'test.jed')
            expected = [0] * (width * 64)
            for i in range(8):
                start, count = 8 * i, 8 if i in registered else 7
                if i not in registered:
                    expected[start * width:(start + 1) * width] = [1] * width
                    start += 1
                for term in range(count):
                    row = start + term
                    expected[row * width:(row + 1) * width] = [1] * width
                    for bit, pin in enumerate(inputs):
                        expected[row * width + 2 * columns.index(pin) + (1 - (term >> bit & 1))] = 0
            assert full == expected, (name, 'full product capacity')
            order = (['clk', 'oe'] if registers else []) + [f'a{i}' for i in range(4)] + [f'q{i}' for i in range(8)]
            vectors = [('C0' if registers else '') + ''.join(str(value >> bit & 1) for bit in range(4)) +
                       ''.join('LH'[value < (8 if i in registered else 7)] for i in range(8))
                       for value in range(16)]
            (work / 'test.si').write_text('ORDER:' + ','.join(order) + ';\nVECTORS:\n' + '\n'.join(vectors) + '\n')
            run('csim', ['-l', 'test'], work)
            run('csim', ['-fl', 'test'], work)
            run('cupl', ['-jam0', '-u', archive, 'test.pld'], work)
            assert fuses(work / 'test.jed') == full
            count = 8 if 0 in registered else 7
            equations[0] = equations[0][:-1] + ' # ' + terms[count] + ';'
            (work / 'test.pld').write_text(body.replace(';', ';\n') + '\n'.join(equations))
            overflow = run('cupl', ['-jam0', 'test.pld'], work, 1)
            assert 'product terms' in overflow.lower(), overflow
            # Pin 10 is a combinational feedback pad, so it can be input
            # while another cell drives the design. This is a source-level
            # check of the corrected ALCC compiler role, beyond raw JEDEC.
            if name == 'p16r4alcc':
                (work / 'test.pld').write_text('Name test;Device p16r4alcc;pin 10=a;pin 22=!q;q=a;')
                run('cupl', ['-jam0', 'test.pld'], work)
                (work / 'test.si').write_text('ORDER:a,q;\nVECTORS:\n0L\n1H\n0L\n')
                run('csim', ['-l', 'test'], work)
                run('csim', ['-fl', 'test'], work)
    print(f'PASS: 21 fixed PAL hardware models, {designs} independent fuse maps, {checks} native checks')


if __name__ == '__main__':
    main()
