# SPDX-License-Identifier: BSD-2-Clause
"""Lower the MMI MegaPAL native graphs to routed-plane decoder entries.

MMI 1986 PAL/PLE Handbook, pp. 2-4 and 2-119 to 2-125: each output pair
shares sixteen product terms, and each term has two steering fuses, one
per OR gate. The sum passes a polarity XOR ("the unprogrammed state is
active low") into a D flip-flop; a fuse per bank of eight selects D
(bypassed, combinational) or Q for the inverting output buffer, and the
array reads Q-bar. Each bank has its own clock, active-low output enable
and active-low preload pin; the 64R32 adds an active-low reset (formerly
called preset) per bank. Registers power up low.

The JEDEC addresses of the polarity, steering and bypass fuses are not in
the data sheet; they are the catalog's, which WinCUPL also writes.
"""
from .decoder import FIXED, products, selector
from .hardware import Array, Selector
from .model import atom, call, require

NAMES = ('p32r16', 'p32r16lcc', 'p64r32', 'p64r32pga')
ROLES = {'ck': ('clock', 'clock'), 'oe_term': ('enable', 'output_enable'),
         'extension_25': ('preload', 17), 'extension_26': ('reset', 18)}


def describe(model):
    """Plane cells, banks and routes, and the fuse and pin counts."""
    declarations = model['declarations']
    fields = {b.kind: b.fields for b in declarations if b.kind in ('package', 'fuses')}
    signals = {b.name: b.fields for b in declarations if b.kind == 'signal' and b.name}
    # "The registers power up to a logic LOW" (p. 2-119); ABS simulation
    # reads the same record field.
    simulation = next((b.fields for b in declarations if b.kind == 'simulation'), {})
    require('power_up' in simulation and atom(simulation['power_up']) == 'low',
            'MegaPAL registers power up low')
    require(len(model['graph'].arrays) == 1, 'MegaPAL devices have one product array')
    geometry = next(iter(model['graph'].arrays.values()))
    require(geometry.get('or_columns') == 2, 'MegaPAL terms steer to two OR gates')
    array = Array('plane1', geometry['rows'], geometry['columns'], geometry['first_fuse'])
    # Bank controls of every output, from the connection nets.
    controls = {}
    for net in (b for b in declarations if b.kind == 'net'):
        links = net.all('link')
        heads = [link for link in links if 'source_pin' in link.fields]
        if len(heads) != 1:
            continue
        head = heads[0].fields
        pin_call, role = head['endpoint'].args
        if role not in ROLES:
            continue
        name, path = ROLES[role]
        source = call(head['source'], 'signal', 1)[0]
        signal = signals[atom(source)]
        require(signal.get('path') is not None and
                (atom(signal['path']) if not isinstance(signal['path'], int) else signal['path']) == path,
                'MegaPAL bank control has an unexpected pin type')
        pin = signal['pin']
        require(call(pin_call, 'pin', 1)[0] == pin, 'MegaPAL bank control endpoint differs')
        for link in links:
            if link is heads[0]:
                continue
            target, kind = link.fields['endpoint'].args
            if kind != 'd':
                continue
            output = call(target, 'pin', 1)[0]
            previous = controls.setdefault(output, {}).setdefault(name, pin)
            require(previous == pin, 'MegaPAL output has two bank controls of one kind')
    cells, banks = [], []
    for index, block in enumerate(b for b in declarations if b.kind == 'cell'):
        terms = block.one('products')
        first_row, count = terms.fields['first_row'], terms.fields['count']
        require(count == 16, 'MegaPAL output pairs share sixteen terms')
        steering = terms.one('or_plane').fields['first_fuse']
        require(steering == geometry['first_fuse'] + geometry['rows'] * geometry['columns'] +
                geometry['rows'] // 8 + 2 * first_row, 'MegaPAL steering fuses follow the polarity fuses')
        banks.append((products(array.product(first_row, count)), (steering, count, 2), 0,
                      array.columns, 2))
        outputs = {}
        for variant in block.children:
            if variant.kind not in ('register', 'combinational'):
                continue
            outputs.setdefault(variant.fields['pin'], []).append(variant)
        require(len(outputs) == 2, 'MegaPAL cells drive an output pair')
        for pin, variants in sorted(outputs.items(), key=lambda o: o[1][0].fields.get('or_offset', 0)):
            column = variants[0].fields.get('or_offset', 0)
            require(all(v.fields.get('or_offset', 0) == column for v in variants) and column in (0, 1),
                    'MegaPAL output uses one steering column')
            kinds = {(v.kind, atom(v.fields['polarity'])): v for v in variants}
            require(set(kinds) == {(k, p) for k in ('register', 'combinational')
                                   for p in ('programmable_positive', 'programmable_negative')},
                    'MegaPAL outputs have registered and bypassed functions in both polarities')
            polarities = {}
            for (kind, polarity), v in kinds.items():
                require(kind == 'combinational' or atom(v.fields['type']) == 'd', 'MegaPAL registers are D type')
                s = v.one('selector').fields
                require(s['bits'] == 1, 'MegaPAL polarity is one fuse')
                polarities.setdefault(polarity, set()).add((s['first_fuse'], s.get('value', 0)))
            (high,), (low,) = polarities['programmable_positive'], polarities['programmable_negative']
            require(high[0] == low[0] and high[1] != low[1], 'MegaPAL polarity needs one selector fuse')
            polarity = Selector((high[0],), dict(active_high=high[1], active_low=low[1]))
            bypass = {v.one('configuration').fields['first_fuse'] for (kind, _), v in kinds.items()
                      if kind == 'combinational'}
            require(len(bypass) == 1 and all(v.one('configuration').fields['bits'] == 1 and
                                             v.one('configuration').fields['value'] == 1
                                             for (kind, _), v in kinds.items() if kind == 'combinational'),
                    'MegaPAL bypass is one fuse per bank, blown to bypass')
            bypass = Selector((bypass.pop(),), dict(bypassed=1, registered=0))
            control = controls.get(pin, {})
            require(set(control) >= {'clock', 'enable', 'preload'}, 'MegaPAL output lacks a bank control')
            cells.append((pin, index, column, 1, 0, selector(polarity, 'active_high'),
                          (FIXED, 0, 0), (FIXED, 0, 0), (0, 0, 0), 0, 0,
                          selector(bypass, 'bypassed'), control['clock'], control['enable'],
                          control['preload'], control.get('reset', 0)))
    # A bank shares its bypass fuse and every control pin.
    shared = {}
    for c in cells:
        previous = shared.setdefault(c[11], c[12:])
        require(previous == c[12:], 'MegaPAL bank outputs share their controls')
        require(sum(1 for d in cells if d[11] == c[11]) == 8, 'MegaPAL banks have eight outputs')
    routes = []
    for s in signals.values():
        if 'complement_column' in s:
            low = s['complement_column']
            routes.append((s['pin'], s.get('true_column', low - 1), low))
    routes.sort(key=lambda r: r[1])
    require([c for r in routes for c in r[1:]] == list(range(array.columns)),
            'MegaPAL array inputs cover the columns once')
    # The catalog's p64r32pga gives inputs 29-32 the PGA pins of inputs
    # 25-28; no source has the real ones. Such columns get no pin, and the
    # loader refuses maps whose products read them.
    seen = set()
    for i, (pin, high, low) in enumerate(routes):
        if pin in seen:
            routes[i] = (0, high, low)
        seen.add(pin)
    return fields['fuses']['count'], fields['package']['pins'], tuple(cells), tuple(banks), tuple(routes)
