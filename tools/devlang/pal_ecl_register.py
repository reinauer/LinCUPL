# SPDX-License-Identifier: BSD-2-Clause
"""Lower ECL storage with split or combined controls and polarity before D."""
import re
import struct

from .hardware import Array, Feedback, FixedClock, FuseMap, Mux, Package, Register, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, expanded, symbol


def compile_model(device):
    templates = {t.name: t for t in device.all('macrocell_template')}
    instances = device.all('macrocell')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell', 'macrocell_template')]))
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse',
              'inputs', 'outputs'), ('power', 'array', 'pin_columns', 'controls', 'unused', 'pin_map'))
    expect(d, dict(architecture='pal_ecl_register', fuses=2056, default_fuse=0))
    if d.all('pin_map'):
        mapping = d.one('pin_map')
        shape(mapping, ('physical', 'unconnected'))
        expect(d, dict(package='LCC28', pins=28))
        require(all(isinstance(v, list) for v in mapping.fields.values()) and
                len(mapping.fields['physical']) == 24, 'incomplete reference pin map')
        package = Package('LCC28', 28, tuple(mapping.fields['physical']),
                          tuple(mapping.fields['unconnected']), drawing=4)
    else:
        expect(d, dict(package='DIP24', pins=24))
        package = Package('DIP24', 24, tuple(range(1, 25)))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    power = d.one('power')
    shape(power, ('negative_supply', 'supply'))
    expect(power, dict(negative_supply=12, supply=[6, 19, 24]))
    controls = d.one('controls')
    gated = 'common_gate' in controls.fields
    combined = gated or 'common_clock' in controls.fields
    local_key = 'gates' if gated else 'clocks'
    common_key = 'common_gate' if gated else 'common_clock'
    shape(controls, ('reset', local_key, common_key if combined else 'disable'))
    expect(controls, dict(reset=1, **{local_key: [9, 16]},
                         **({common_key: 13} if combined else {'disable': 13})))
    require(('disable' in controls.fields) != combined,
            'ECL storage needs a common control or an output mask')
    inputs, outputs = d.fields['inputs'], d.fields['outputs']
    require(isinstance(inputs, list) and isinstance(outputs, list) and
            all(type(p) is int for p in inputs + outputs) and
            len(outputs) == (4 if combined else 8) and len(inputs) + len(outputs) == 16 and
            sorted(inputs + outputs + [1, 9, 16, 13, 12, 6, 19, 24]) == list(range(1, 25)),
            'ECL logic, control and power pins must cover DIP24 exactly once')
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=8 * len(outputs), columns=32,
                   first_fuse=512 if combined else 0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array(a.name, a.fields['rows'], 32, a.fields['first_fuse'], **crosspoint.fields)
    owners = FuseMap(d.fields['fuses'])
    owners.claim_range(array.first_fuse, array.fuse_count, 'logic array')
    columns = d.one('pin_columns')
    shape(columns, children=('pin',))
    pin_columns = {}
    for p in columns.children:
        shape(p, ('high', 'low'))
        require(p.name not in pin_columns and p.name in inputs + outputs, 'invalid array input')
        pin_columns[p.name] = tuple(integer(p.fields[k], 0, 31, 'array column')
                                   for k in ('high', 'low'))
    require(set(pin_columns) == set(inputs + outputs) and
            sorted(v for pair in pin_columns.values() for v in pair) == list(range(32)),
            'ECL input columns overlap or are unassigned')
    cells, used_rows = [], set()
    for instance in instances:
        require(instance.parent in templates and not instance.children, 'invalid ECL macrocell')
        template = templates[instance.parent]
        shape(template, ('parameters',), ('product_terms', 'setting', 'register', 'output', 'feedback'))
        parameters = [atom(v) for v in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
        require(len(set(parameters)) == len(parameters) and set(instance.fields) == set(parameters),
                'invalid ECL macrocell parameters')
        env = expanded(instance).fields
        require(all(type(v) is int for v in env.values()), 'template parameters must be integers')
        cell = expanded(Block(template.kind, children=template.children), env)
        products = cell.one('product_terms')
        shape(products, ('sum',))
        args = call(products.fields['sum'], 'rows', 3)
        require(args[0] == symbol('logic'), 'output products must use the logic array')
        terms = array.product(*args[1:])
        require(terms.count == 8 and terms.first_row % 8 == 0, 'ECL sums require eight aligned rows')
        occupied = set(range(terms.first_row, terms.first_row + 8))
        require(not occupied & used_rows, 'overlapping ECL product rows')
        used_rows.update(occupied)
        setting = cell.one('setting', 'polarity')
        shape(setting, ('fuses', 'active_high', 'active_low'))
        expect(setting, dict(active_high=0, active_low=1))
        require(setting.fields['fuses'] == [2048 + terms.first_fuse // 256],
                'ECL polarity fuse must follow its numbered row group')
        selector = Selector(tuple(setting.fields['fuses']), dict(active_high=0, active_low=1))
        owners.claim(selector.positions, f'sum {terms.first_row // 8} polarity')
        output = cell.one('output')
        state = cell.all('register')
        register, clock_pin = None, None
        if state:
            state = cell.one('register')
            kind = atom(state.fields.get('type'))
            require(kind in ('d', 'latch'), 'unsupported ECL storage type')
            shape(state, ('type', 'data', 'clock', 'edge', 'asynchronous_reset', 'power_up')
                  if kind == 'd' else
                  ('type', 'data', 'enable', 'asynchronous_reset', 'power_up'))
            expect(state, dict(data='polarity(sum)', asynchronous_reset='pin_level(1)',
                               power_up='unknown'))
            if kind == 'd':
                require(not gated, 'common gates require latches')
                expect(state, dict(edge='rising'))
                clock = state.fields['clock']
                if combined:
                    local, common = call(clock, 'any', 2)
                    common_pin, = call(common, 'pin_level', 1)
                    require(common_pin == controls.fields['common_clock'], 'invalid common clock')
                else:
                    local = clock
                clock_pin, = call(local, 'pin_level', 1)
                trigger = FixedClock(clock if combined else clock_pin)
            else:
                enable = state.fields['enable']
                if combined:
                    require(gated, 'combined latch gates need a common gate')
                    local, common = call(enable, 'all', 2)
                    common_pin, = call(common, 'pin_low', 1)
                    require(common_pin == controls.fields[common_key], 'invalid common gate')
                else:
                    local = enable
                clock_pin, = call(local, 'pin_low', 1)
                trigger = enable
            require(clock_pin in controls.fields[local_key], 'invalid ECL storage control')
            register = Register(str(output.fields.get('pin')), Mux(selector,
                                dict(active_high=symbol('sum'), active_low=symbol('inverted(sum)'))),
                                trigger, symbol(kind), state.fields['asynchronous_reset'],
                                symbol('none'), 'unknown')
            shape(output, ('pin', 'source', 'polarity', 'enable') if combined else
                  ('pin', 'source', 'polarity', 'enable', 'disabled'))
            expect(output, dict(source='register_state', polarity='active_high',
                                **({'enable': 'always'} if combined else
                                   {'enable': 'pin_low(13)', 'disabled': 'low'})))
        else:
            require(not combined, 'combined-control outputs require storage')
            shape(output, ('pin', 'source', 'polarity', 'enable'))
            expect(output, dict(source='sum', polarity='polarity', enable='always'))
        pin = integer(output.fields['pin'], 1, 24, 'output pin')
        fb = cell.one('feedback')
        shape(fb, ('source', 'high_column', 'low_column'))
        expect(fb, dict(source='register_state' if register else f'pin_level({pin})'))
        pair = fb.fields['high_column'], fb.fields['low_column']
        require(pin_columns.get(pin) == pair, 'feedback must match its array columns')
        cells.append(dict(pin=pin, products=terms, polarity=selector, register=register,
                          clock_pin=clock_pin,
                          feedback=Feedback(fb.fields['source'], *pair, pin),
                          output=output.fields.copy()))
    require(sorted(c['pin'] for c in cells) == sorted(outputs) and used_rows == set(range(array.rows)),
            'missing ECL register or product row')
    cells.sort(key=lambda c: c['products'].first_row)
    storage = {c['register'].kind for c in cells if c['register']}
    require(len(storage) == 1, 'ECL arrays require one storage type')
    require(sum(c['register'] is not None for c in cells) in (4, 8),
            'ECL arrays require four or eight storage cells')
    unused = []
    if d.all('unused'):
        u = d.one('unused')
        shape(u, ('fuses', 'value'))
        expect(u, dict(value=0))
        require(isinstance(u.fields['fuses'], list), 'unused fuse positions must be a list')
        unused = u.fields['fuses']
        owners.claim(unused, 'unused compatible map positions')
    owners.complete()
    return dict(name=device.name, architecture='pal_ecl_register', mnemonic=mnemonic,
                variants={mnemonic: ()}, package=package,
                fuses=2056, array=array, columns=pin_columns, cells=cells,
                inputs=inputs, outputs=outputs, controls=controls.fields, power=power.fields,
                unused=unused,
                fuse_owners=owners.owners)


def sections(model, options):
    from . import binary as dl
    from .pal_ecl_sum import plot_program
    require(not options, 'ECL register variants use device inheritance')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    cells, array, columns = model['cells'], model['array'], model['columns']
    controls, package = model['controls'], model['package']
    stored = [c for c in cells if c['register']]
    latch = stored[0]['register'].kind == symbol('latch')
    function = 28 if latch else dl.D
    sources = sorted(columns, key=lambda p: columns[p][0])
    gated = 'common_gate' in controls
    combined = gated or 'common_clock' in controls
    clocks = controls['gates' if gated else 'clocks']
    control_pin = (controls['common_gate' if gated else 'common_clock']
                   if combined else controls['disable'])
    order = [controls['reset'], *sources, *clocks, control_pin,
             model['power']['negative_supply'], *model['power']['supply']]
    attr = bytearray(152)
    for offset, code, value in [(0, 'H', 1), (2, 'B', package.number(12)),
                                (3, 'B', package.number(24)), (8, 'B', package.pins),
                                (11, 'B', package.drawing),
                                (21, 'I', model['fuses']), (25, 'H', len(stored)),
                                (27, 'B', len(stored)), (29, 'H', array.rows),
                                (37, 'H', array.rows), (39, 'H', len(cells) + 1),
                                (41, 'H', package.pins + 1), (43, 'B', 1), (47, 'B', 1)]:
        struct.pack_into('<' + code, attr, offset, value)
    if not latch:
        for offset in (51, 53, 54, 56):
            attr[offset] = dl.D
    result[3] = [bytes(attr)]
    result[4] = [dl.text_field('l' if latch else 'd', 20) + bytes([function])]
    lines = {}
    for line, pin in enumerate(order, 1):
        lines[pin] = line
        values = dict(line=line, pin=package.number(pin))
        if pin in columns:
            values.update(high=columns[pin][0], low=columns[pin][1],
                          kind=11 if any(c['pin'] == pin for c in stored) else
                          dl.FEEDBACK if pin in model['outputs'] else 0)
        else:
            values['kind'] = (24 if pin == controls['reset'] else
                              (20 if gated else 5) if pin in clocks or (combined and pin == control_pin) else
                              9 if pin == control_pin else
                              4 if pin == model['power']['negative_supply'] else dl.SUPPLY)
        result[6].append(dl.record(16, dl.PIN_FIELDS, values))
    for pin in package.unconnected:
        result[6].append(dl.record(16, dl.PIN_FIELDS,
            dict(line=len(result[6]) + 1, pin=pin, kind=19)))
    for number, cell in enumerate(cells, 1):
        terms, selector = cell['products'], cell['polarity']
        pin = package.number(cell['pin'])
        cell_function = function if cell['register'] else 0
        result[7].append(dl.record(39, dl.NODE_FIELDS,
            dict(array=number, pin=pin, extension=dl.ARRAY, kind=dl.NEGATIVE,
                 first=terms.first_fuse, width=array.columns, terms=terms.count)))
        for name, kind in [('active_high', dl.NORMAL_OUTPUT), ('active_low', dl.INVERTED_OUTPUT)]:
            result[7].append(dl.record(39, dl.NODE_FIELDS,
                dict(array=number, pin=pin, extension=cell_function, kind=kind,
                     select=selector.encode(name), first=selector.positions[0], width=1, active=1)))
        if cell['register']:
            result[7].append(dl.record(39, dl.NODE_FIELDS, dict(array=number, pin=pin, sharing=2)))
    control_function = 29 if gated else dl.CK
    stored_numbers = [i for i, c in enumerate(cells, 1) if c['register']]
    groups = [(clock, control_function, [i for i, c in enumerate(cells, 1)
                                        if c['clock_pin'] == clock]) for clock in clocks]
    groups += [(control_pin, control_function if combined else dl.OE_TERM, stored_numbers),
               (controls['reset'], 47, stored_numbers)]
    for group, (pin, function, members) in enumerate(groups):
        result[10].append(dl.record(13, dl.LINK_FIELDS,
            dict(line=lines[pin], pin=package.number(pin), extension=function, group=group, member=1, source_pin=1)))
        for number in members:
            result[10].append(dl.record(13, dl.LINK_FIELDS,
                dict(line=number, pin=package.number(cells[number - 1]['pin']),
                     extension=28 if latch else dl.D, group=group)))
    result[8] = plot_program(dict(model, cells=[dict(c, pin=package.number(c['pin'])) for c in cells]))
    return result
