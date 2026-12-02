# SPDX-License-Identifier: BSD-2-Clause
"""Lower shared PAL product banks with exclusive output steering."""
import re
import struct

from .hardware import Array, FuseMap, Package, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, expanded, symbol


def compile_model(device):
    templates = device.all('bank_template')
    instances = device.all('bank')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('bank', 'bank_template')]))
    shape(Block(d.kind, fields=d.fields, children=[c for c in d.children if c.kind != 'array']),
          ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse',
              'inputs', 'outputs'), ('power', 'pin_columns', 'pin_map'))
    expect(d, dict(architecture='pal_steering', default_fuse=0))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    if atom(d.fields['package']) == 'DIP24':
        require(d.fields['pins'] == 24 and not d.all('pin_map'), 'invalid reference package')
        package = Package('DIP24', 24, tuple(range(1, 25)))
    else:
        expect(d, dict(package='PLCC28', pins=28))
        mapping = d.one('pin_map')
        shape(mapping, ('physical', 'unconnected'))
        require(len(mapping.fields['physical']) == 24, 'incomplete reference pin map')
        package = Package('PLCC28', 28, tuple(mapping.fields['physical']),
                          tuple(mapping.fields['unconnected']), drawing=4)
    power = d.one('power')
    shape(power, ('negative_supply', 'supply'))
    expect(power, dict(negative_supply=12, supply=[6, 19, 24]))
    inputs, outputs = d.fields['inputs'], d.fields['outputs']
    require(isinstance(inputs, list) and isinstance(outputs, list) and
            all(type(p) is int for p in inputs + outputs) and
            sorted(inputs + outputs + [12, 6, 19, 24]) == list(range(1, 25)),
            'logic and power pins must cover the reference package')
    arrays = {}
    owners = FuseMap(integer(d.fields['fuses'], 1, 65535, 'fuse count'))
    require([a.name for a in d.all('array')] == ['logic', 'steering'], 'expected logic and steering arrays')
    for name in ('logic', 'steering'):
        a = d.one('array', name)
        shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
        expect(a, dict(rows=32, columns=40 if name == 'logic' else 2,
                       first_fuse=0 if name == 'logic' else 1288, address_order='row_major'))
        crosspoint = a.one('crosspoint')
        shape(crosspoint, ('connected', 'disconnected'))
        expect(crosspoint, dict(connected=0, disconnected=1))
        arrays[name] = Array(name, a.fields['rows'], a.fields['columns'], a.fields['first_fuse'],
                             **crosspoint.fields)
        owners.claim_range(arrays[name].first_fuse, arrays[name].fuse_count, name)
    columns = d.one('pin_columns')
    shape(columns, ('sources',))
    sources = columns.fields['sources']
    require(isinstance(sources, list) and len(sources) * 2 == arrays['logic'].columns and
            sorted(sources) == sorted(inputs + outputs), 'column pairs must cover every logic pin')
    require(len(templates) == 1 and len(instances) == 4, 'expected one template and four product banks')
    template = templates[0]
    shape(Block(template.kind, fields=template.fields,
                children=[c for c in template.children if c.kind != 'output']),
          ('parameters',), ('product_terms', 'routing'))
    parameters = [atom(v) for v in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
    require(len(set(parameters)) == len(parameters), 'duplicate bank parameter')
    banks, used_rows, used_pins = [], set(), set()
    for instance in instances:
        require(instance.parent == template.name and not instance.children and
                set(instance.fields) == set(parameters), 'invalid bank template instance')
        env = expanded(instance).fields
        require(all(type(v) is int for v in env.values()), 'bank parameters must be integers')
        bank = expanded(Block(template.kind, children=template.children), env)
        products = bank.one('product_terms')
        shape(products, ('shared',))
        args = call(products.fields['shared'], 'rows', 3)
        require(args[0] == symbol('logic'), 'products must use the logic array')
        terms = arrays['logic'].product(*args[1:])
        require(terms.count == 8 and terms.first_row % 8 == 0, 'invalid shared bank allocation')
        rows = set(range(terms.first_row, terms.first_row + terms.count))
        require(not rows & used_rows, 'overlapping product banks')
        used_rows.update(rows)
        routing = bank.one('routing')
        shape(routing, ('array', 'first_row', 'destinations', 'selection'))
        expect(routing, dict(array='steering', first_row=terms.first_row, selection='exclusive'))
        destinations = routing.fields['destinations']
        require(isinstance(destinations, list) and len(destinations) == 2 and
                len(set(destinations)) == 2 and not set(destinations) & used_pins,
                'bank must route to two distinct outputs')
        require([o.name for o in bank.all('output')] == ['left', 'right'], 'expected two bank outputs')
        cells = []
        for side, output in enumerate(bank.all('output')):
            shape(output, ('pin', 'source', 'enable', 'feedback'), ('setting',))
            expect(output, dict(pin=destinations[side], source='routed_sum', enable='always',
                                feedback=f'pin_level({destinations[side]})'))
            setting = output.one('setting', 'polarity')
            shape(setting, ('fuses', 'normal', 'inverted'))
            expect(setting, dict(normal=0, inverted=1))
            require(setting.fields['fuses'] == [1280 + terms.first_row // 4 + side],
                    'polarity fuses must follow bank and destination order')
            selector = Selector(tuple(setting.fields['fuses']), dict(normal=0, inverted=1))
            owners.claim(selector.positions, f'{instance.name}.{output.name}.polarity')
            cells.append(dict(pin=destinations[side], polarity=selector))
        used_pins.update(destinations)
        banks.append(dict(products=terms, routing=arrays['steering'].product(terms.first_row, terms.count),
                          cells=cells))
    require(used_rows == set(range(32)) and used_pins == set(outputs), 'missing products or outputs')
    owners.complete()
    banks.sort(key=lambda b: b['products'].first_row)
    return dict(name=device.name, architecture='pal_steering', mnemonic=mnemonic, variants={mnemonic: ()},
                package=package, fuses=d.fields['fuses'], arrays=arrays, banks=banks, sources=sources,
                outputs=outputs, power=power.fields, fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    rows = []
    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        rows.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))
    emit(9, text='')
    for group, bank in enumerate(model['banks'], 1):
        # Each bank header names both physical outputs and their polarity.
        # Rows show the shared sum and the two exclusive routing bits.
        emit(14, group, 5, bank['routing'].first_fuse)
        emit(3, group, 1, bank['products'].count, 0, bank['products'].first_fuse)
        emit(20, group, 1, bank['products'].count, d=7 * len(bank['cells']))
        for cell in bank['cells']:
            emit(14, group, 2, model['package'].number(cell['pin']))
            emit(17, group, 2, 0, text='Pin #')
            emit(14, group, 4, cell['polarity'].positions[0])
            emit(7, group, 4)
            emit(4, group, text=' Pol')
            emit(5, group, 4, 0, 1, 1, 'x-')
            emit(10, group, 1)
        emit(7, group)
        emit(5, group, 0, 0, 1, model['arrays']['logic'].columns, 'x-')
        emit(7, group, 5, text='  ')
        emit(5, group, 5, 0, 1, model['arrays']['steering'].columns, 'x-')
        emit(12, group, 5, model['arrays']['steering'].columns)
        emit(10, group, 1)
        emit(8, group, d=model['arrays']['logic'].columns)
    emit(2, text='')
    return rows


def sections(model, options):
    from . import binary as dl
    require(not options, 'steering PAL has no option variants')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    attr = bytearray(152)
    for offset, code, value in [(0, 'H', 1), (2, 'B', model['power']['negative_supply']),
            (3, 'B', model['power']['supply'][-1]), (8, 'B', 24), (17, 'B', 1),
            (21, 'I', model['fuses']), (29, 'H', model['arrays']['logic'].rows),
            (37, 'H', model['arrays']['logic'].rows), (39, 'H', len(model['banks']) + 1),
            (41, 'H', 25), (43, 'B', 1)]:
        struct.pack_into('<' + code, attr, offset, value)
    result[3] = [bytes(attr)]
    pins = model['sources'] + [model['power']['negative_supply']] + model['power']['supply']
    for line, pin in enumerate(pins, 1):
        values = dict(line=line, pin=pin, kind=dl.FEEDBACK if pin in model['outputs'] else
                      4 if pin == model['power']['negative_supply'] else
                      dl.SUPPLY if pin in model['power']['supply'] else 0)
        if pin in model['sources']:
            column = 2 * model['sources'].index(pin)
            values.update(high=column, low=column + 1)
        result[6].append(dl.record(16, dl.PIN_FIELDS, values))
    for number, bank in enumerate(model['banks'], 1):
        terms, routing = bank['products'], bank['routing']
        result[7].append(dl.record(39, dl.NODE_FIELDS,
            dict(array=number, extension=dl.ARRAY, kind=dl.NEGATIVE, first=terms.first_fuse,
                 or_first=routing.first_fuse, width=terms.array.columns,
                 or_width=routing.array.columns, terms=terms.count)))
        for side, cell in enumerate(bank['cells']):
            for kind, polarity in ((dl.NORMAL_OUTPUT, 'normal'), (dl.INVERTED_OUTPUT, 'inverted')):
                result[7].append(dl.record(39, dl.NODE_FIELDS,
                    dict(array=number, pin=cell['pin'], kind=kind, select=cell['polarity'].encode(polarity),
                         first=cell['polarity'].positions[0], or_first=side, width=1, has_default=1, active=1)))
    result[8] = plot_program(model)
    return dl.package_sections(model, result)
