# SPDX-License-Identifier: BSD-2-Clause
"""Lower shared product banks and separate output routing matrices."""
import copy

from . import binary
from .decoder import binding, initializer, products, selector
from .hardware import Array
from .model import call, require
from .syntax import symbol


def inverted(expression, source):
    if expression == source:
        return 0
    require(call(expression, 'not', 1)[0] == source, 'invalid register feedback source')
    return 1


def interface_binding(model):
    sections = copy.deepcopy(binary.sections(model, ()))
    sections[7] = [bytearray(r) for r in sections[7]]
    for record in sections[7]:
        if record[36] == 2 and not any(record[4:36] + record[37:]):
            record[:4] = bytes(4)
    return binding(sections, profile='common')


def generate(models):
    selected = [m for m in models if m['variants'] and m['architecture'] in ('pal_shared', 'pal_steering')]
    out = ['#include "devdecode_plane.h"', '']
    sets = {kind: {} for kind in ('cell', 'bank', 'route')}
    devices = []
    for m in selected:
        package = m['package']
        shared = m['architecture'] == 'pal_shared'
        gated = m.get('gated', False)
        cells, banks = [], []
        for index, bank in enumerate(m['banks']):
            route = bank['routing']
            if isinstance(route, Array):
                route = route.product(0, route.rows)
            banks.append((products(bank['products']), products(route) if route else (0, 0, 0),
                          route.array.connected if route else 0))
            for column, cell in enumerate(bank['cells']):
                registered = shared and cell['registered']
                gate = package.number(call(cell['register'].clock, 'pin_low', 1)[0]) if gated else 0
                cells.append((package.number(cell['pin']), index, column, 1 if registered else 0, gate,
                              selector(cell['polarity'], 'normal') if not gated else (0xffffffff, 0, 0),
                              selector(cell['mode'], 'latched') if gated else (0xffffffff, 0, 0),
                              products(cell['enable']) if shared and cell['enable'] else (0, 0, 0),
                              inverted(cell['feedback'], symbol('state.q')) if registered else 0,
                              inverted(cell['output']['source'], symbol('state.q')) if registered else 0))
        routes = tuple((package.number(pin), 2 * i, 2 * i + 1) for i, pin in enumerate(m['sources']))
        values = dict(cell=tuple(cells), bank=tuple(banks), route=routes)
        for kind, rows in values.items():
            if rows not in sets[kind]:
                index = len(sets[kind]); sets[kind][rows] = index
                out.append(f'static const devdecode_plane_{kind}_t plane_{kind}_{index}[] = {{')
                out.extend('    ' + initializer(row) + ',' for row in rows)
                out.append('};\n')
        signature = interface_binding(m)
        fields = (m['unused'][0] if m.get('unused') else m['fuses'], package.pins,
                  int(not shared or m['routing'] == 'exclusive'), int(m.get('power_up') == 'low'), int(gated),
                  len(cells), len(banks), len(routes))
        devices.append(f'    {{"{m["mnemonic"]}", {m["fuses"]}, UINT64_C({signature}), '
                       + ', '.join(initializer(v) for v in fields) + ', '
                       + ', '.join(f'plane_{kind}_{sets[kind][values[kind]]}' for kind in ('cell', 'bank', 'route')) + '},')
    out.append('const devdecode_plane_t lincupl_plane_decoders[] = {')
    out.extend(devices or ['    {0},'])
    out.extend(['};', f'const size_t lincupl_plane_decoder_count = {len(devices)};', ''])
    return '\n'.join(out)
