# SPDX-License-Identifier: BSD-2-Clause
"""Lower fixed sums, ECL storage triggers and output masks."""
import struct

from . import binary
from .decoder import binding, initializer, products, selector
from .hardware import FixedClock
from .model import atom, call, require
from .syntax import symbol


def interface_binding(model, cells):
    sections = [[bytearray(r) for r in part] for part in binary.sections(model, ())]
    arrays = [r for r in sections[7] if r[4] == 14]
    require(len({struct.unpack_from('<H', r)[0] for r in arrays}) == len(arrays),
            'ECL arrays require unique resource identities')
    # ARRAY lookup is by resource; function choice order stays unchanged.
    sections[7] = [r for r in sections[7] if r[4] != 14] + arrays
    gates = {p for c in cells if c[9] for p in c[5:7] if p}
    for r in sections[6]:
        if struct.unpack_from('<H', r, 2)[0] in gates and r[5] in (5, 20) and not any(r[4:5] + r[6:]):
            r[5] = 20
    for r in sections[10]:
        if struct.unpack_from('<H', r, 2)[0] in gates and r[5] in (15, 29) and r[9:11] == bytes([1, 1]):
            r[5] = 29
    common = {c[6] for c in cells if c[1] == 1 and c[6]}
    for r in sections[10]:
        if struct.unpack_from('<H', r, 2)[0] not in common or r[5] != 15 or r[9:11] != bytes([1, 1]):
            continue
        group = r[7:9]
        indices = [i for i, c in enumerate(sections[10]) if c[7:9] == group and c[5] == 1 and c[9:11] == bytes(2)]
        targets = [sections[10][i] for i in indices]
        require(len({bytes(t[:4]) for t in targets}) == len(targets), 'duplicate common clock target')
        targets.sort(key=lambda t: struct.unpack_from('<HH', t))
        for i, target in zip(indices, targets):
            sections[10][i] = target
    return binding(sections, profile='common')


def generate(models):
    selected = [m for m in models if m['variants'] and m['architecture'] in
                ('pal_ecl_sum', 'pal_ecl_register', 'pal_ecl_complementary')]
    out = ['#include "devdecode_ecl.h"', '']
    sets = {kind: {} for kind in ('cell', 'route')}
    devices = []
    for m in selected:
        package = m['package']
        cells = []
        for c in m['cells']:
            if 'outputs' in c:
                for output in c['outputs']:
                    cells.append((output['pin'], 0, 2 if output['polarity'] == 'active_high' else 1,
                                  (0xffffffff, 0, 0), products(c['products']), 0, 0, 0, 0, 0, 0))
                continue
            storage = c.get('register')
            clock = common = reset = enable = function = low = mask = 0
            polarity = c['polarity']
            if storage:
                low = atom(storage.kind) == 'latch'
                function = 28 if low else 1
                polarity = storage.data.selector
                require(storage.data.sources == dict(active_high=symbol('sum'), active_low=symbol('inverted(sum)')),
                        'unsupported ECL register data routing')
                trigger = storage.clock.source if isinstance(storage.clock, FixedClock) else storage.clock
                if type(trigger) is int:
                    clock = trigger
                else:
                    operation = atom(trigger.args[0])
                    if operation in ('any', 'all'):
                        local, shared = call(trigger, 'all' if low else 'any', 2)
                        common = call(shared, 'pin_low' if low else 'pin_level', 1)[0]
                    else:
                        local = trigger
                    clock = call(local, 'pin_low' if low else 'pin_level', 1)[0]
                reset = call(storage.asynchronous_reset, 'pin_level', 1)[0]
                if c['output']['enable'] != symbol('always'):
                    enable = call(c['output']['enable'], 'pin_low', 1)[0]
                    mask = c['output']['disabled'] == symbol('low')
            cells.append((package.number(c['pin']), function, 0, selector(polarity, 'active_high'),
                          products(c['products']), *(package.number(p) if p else 0 for p in
                          (clock, common, reset, enable)), int(low), int(mask)))
        routes = tuple((package.number(pin), high, low) for pin, (high, low) in m['columns'].items())
        values = dict(cell=tuple(cells), route=routes)
        for kind, rows in values.items():
            if rows not in sets[kind]:
                index = len(sets[kind]); sets[kind][rows] = index
                out.append(f'static const devdecode_ecl_{kind}_t ecl_{kind}_{index}[] = {{')
                out.extend('    ' + initializer(row) + ',' for row in rows)
                out.append('};\n')
        signature = interface_binding(m, cells)
        fields = (package.pins, int(any(c[1] == 28 for c in cells)),
                  int(any(c[1] == 1 and c[6] for c in cells)), len(cells), len(routes))
        devices.append(f'    {{"{m["mnemonic"]}", {m["fuses"]}, UINT64_C({signature}), '
                       + ', '.join(initializer(v) for v in fields) + ', '
                       + ', '.join(f'ecl_{kind}_{sets[kind][values[kind]]}' for kind in ('cell', 'route')) + '},')
    out.append('const devdecode_ecl_t lincupl_ecl_decoders[] = {')
    out.extend(devices or ['    {0},'])
    out.extend(['};', f'const size_t lincupl_ecl_decoder_count = {len(devices)};', ''])
    return '\n'.join(out)
