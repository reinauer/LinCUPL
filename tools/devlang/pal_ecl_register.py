# SPDX-License-Identifier: BSD-2-Clause
"""Lower split-clock ECL registers with polarity before D and Q feedback."""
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
              'inputs', 'outputs'), ('power', 'array', 'pin_columns', 'controls'))
    expect(d, dict(architecture='pal_ecl_register', package='DIP24', pins=24,
                   fuses=2056, default_fuse=0))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    power = d.one('power')
    shape(power, ('negative_supply', 'supply'))
    expect(power, dict(negative_supply=12, supply=[6, 19, 24]))
    controls = d.one('controls')
    shape(controls, ('reset', 'disable', 'clocks'))
    expect(controls, dict(reset=1, disable=13, clocks=[9, 16]))
    inputs, outputs = d.fields['inputs'], d.fields['outputs']
    require(isinstance(inputs, list) and isinstance(outputs, list) and
            all(type(p) is int for p in inputs + outputs) and len(inputs) == len(outputs) == 8 and
            sorted(inputs + outputs + [1, 9, 16, 13, 12, 6, 19, 24]) == list(range(1, 25)),
            'ECL logic, control and power pins must cover DIP24 exactly once')
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=64, columns=32, first_fuse=0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array(a.name, 64, 32, **crosspoint.fields)
    owners = FuseMap(d.fields['fuses'])
    owners.claim_range(0, array.fuse_count, 'logic array')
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
        require(setting.fields['fuses'] == [2048 + terms.first_row // 8],
                'ECL polarity fuse must follow its numbered row group')
        selector = Selector(tuple(setting.fields['fuses']), dict(active_high=0, active_low=1))
        owners.claim(selector.positions, f'sum {terms.first_row // 8} polarity')
        output = cell.one('output')
        shape(output, ('pin', 'source', 'polarity', 'enable', 'disabled'))
        expect(output, dict(source='register_state', polarity='active_high',
                            enable='pin_low(13)', disabled='low'))
        pin = integer(output.fields['pin'], 1, 24, 'output pin')
        state = cell.one('register')
        shape(state, ('type', 'data', 'clock', 'edge', 'asynchronous_reset', 'power_up'))
        expect(state, dict(type='d', data='polarity(sum)', edge='rising',
                           asynchronous_reset='pin_level(1)', power_up='unknown'))
        clock_pin, = call(state.fields['clock'], 'pin_level', 1)
        require(clock_pin in controls.fields['clocks'], 'invalid ECL clock pin')
        register = Register(str(pin), Mux(selector,
                            dict(active_high=symbol('sum'), active_low=symbol('inverted(sum)'))),
                            FixedClock(clock_pin), symbol('d'), state.fields['asynchronous_reset'],
                            symbol('none'), 'unknown')
        fb = cell.one('feedback')
        shape(fb, ('source', 'high_column', 'low_column'))
        expect(fb, dict(source='register_state'))
        pair = fb.fields['high_column'], fb.fields['low_column']
        require(pin_columns.get(pin) == pair, 'register feedback must match its array columns')
        cells.append(dict(pin=pin, products=terms, polarity=selector, register=register,
                          feedback=Feedback(fb.fields['source'], *pair, pin),
                          output=output.fields.copy()))
    require(sorted(c['pin'] for c in cells) == sorted(outputs) and used_rows == set(range(64)),
            'missing ECL register or product row')
    cells.sort(key=lambda c: c['products'].first_row)
    owners.complete()
    return dict(name=device.name, architecture='pal_ecl_register', mnemonic=mnemonic,
                variants={mnemonic: ()}, package=Package('DIP24', 24, tuple(range(1, 25))),
                fuses=2056, array=array, columns=pin_columns, cells=cells,
                inputs=inputs, outputs=outputs, controls=controls.fields, power=power.fields,
                fuse_owners=owners.owners)


def sections(model, options):
    from . import binary as dl
    from .pal_simple import plot_program
    require(not options, 'ECL register variants use device inheritance')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    cells, array, columns = model['cells'], model['array'], model['columns']
    controls = model['controls']
    sources = sorted(columns, key=lambda p: columns[p][0])
    order = [controls['reset'], *sources, *controls['clocks'], controls['disable'],
             model['power']['negative_supply'], *model['power']['supply']]
    attr = bytearray(152)
    for offset, code, value in [(0, 'H', 1), (2, 'B', 12), (3, 'B', 24), (8, 'B', 24),
                                (21, 'I', model['fuses']), (25, 'H', len(cells)),
                                (27, 'B', len(cells)), (29, 'H', array.rows),
                                (37, 'H', array.rows), (39, 'H', len(cells) + 1),
                                (41, 'H', len(order) + 1), (43, 'B', 1), (47, 'B', 1)]:
        struct.pack_into('<' + code, attr, offset, value)
    for offset in (51, 53, 54, 56):
        attr[offset] = dl.D
    result[3] = [bytes(attr)]
    result[4] = [dl.text_field('d', 20) + bytes([dl.D])]
    lines = {}
    for line, pin in enumerate(order, 1):
        lines[pin] = line
        values = dict(line=line, pin=pin)
        if pin in columns:
            values.update(high=columns[pin][0], low=columns[pin][1],
                          kind=11 if pin in model['outputs'] else 0)
        else:
            values['kind'] = (24 if pin == controls['reset'] else
                              5 if pin in controls['clocks'] else
                              9 if pin == controls['disable'] else
                              4 if pin == model['power']['negative_supply'] else dl.SUPPLY)
        result[6].append(dl.record(16, dl.PIN_FIELDS, values))
    for number, cell in enumerate(cells, 1):
        terms, selector = cell['products'], cell['polarity']
        result[7].append(dl.record(39, dl.NODE_FIELDS,
            dict(array=number, pin=cell['pin'], extension=dl.ARRAY, kind=dl.NEGATIVE,
                 first=terms.first_fuse, width=array.columns, terms=terms.count)))
        for name, kind in [('active_high', dl.NORMAL_OUTPUT), ('active_low', dl.INVERTED_OUTPUT)]:
            result[7].append(dl.record(39, dl.NODE_FIELDS,
                dict(array=number, pin=cell['pin'], extension=dl.D, kind=kind,
                     select=selector.encode(name), first=selector.positions[0], width=1, active=1)))
        result[7].append(dl.record(39, dl.NODE_FIELDS, dict(array=number, pin=cell['pin'], sharing=2)))
    groups = [(clock, dl.CK, [i for i, c in enumerate(cells, 1)
                              if c['register'].clock.source == clock]) for clock in controls['clocks']]
    groups += [(controls['disable'], dl.OE_TERM, list(range(1, len(cells) + 1))),
               (controls['reset'], 47, list(range(1, len(cells) + 1)))]
    for group, (pin, function, members) in enumerate(groups):
        result[10].append(dl.record(13, dl.LINK_FIELDS,
            dict(line=lines[pin], pin=pin, extension=function, group=group, member=1, source_pin=1)))
        for number in members:
            result[10].append(dl.record(13, dl.LINK_FIELDS,
                dict(line=number, pin=cells[number - 1]['pin'], extension=dl.D, group=group)))
    result[8] = plot_program(model)
    return result
