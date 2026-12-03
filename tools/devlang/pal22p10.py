# SPDX-License-Identifier: BSD-2-Clause
"""Lower the PAL22P10A's independently enabled combinational cells."""
import re
import struct

from .hardware import Array, Feedback, FuseMap, Mux, Package, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, Expr, expanded, symbol


def compile_model(device):
    templates, instances = device.all('macrocell_template'), device.all('macrocell')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell', 'macrocell_template')]))
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse',
              'inputs', 'outputs'), ('power', 'array', 'pin_columns', 'pin_map'))
    expect(d, dict(architecture='pal22p10', fuses=3970, default_fuse=0))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    expect(power, dict(ground=12, supply=24))
    if atom(d.fields['package']) == 'DIP24':
        require(d.fields['pins'] == 24 and not d.all('pin_map'), 'invalid DIP24 package')
        package = Package('DIP24', 24, tuple(range(1, 25)))
    else:
        expect(d, dict(package='LCC28', pins=28))
        mapping = d.one('pin_map')
        shape(mapping, ('physical', 'unconnected'))
        require(mapping.fields['physical'] == [2,3,4,5,6,7,9,10,11,12,13,14,
                                              16,17,18,19,20,21,23,24,25,26,27,28] and
                mapping.fields['unconnected'] == [1,8,15,22], 'invalid PAL22P10A package map')
        package = Package('LCC28', 28, tuple(mapping.fields['physical']),
                          tuple(mapping.fields['unconnected']), drawing=4)
    require(d.fields['inputs'] == list(range(1, 12)) + [13] and
            d.fields['outputs'] == list(range(23, 13, -1)), 'invalid PAL22P10A logic pins')
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=90, columns=44, first_fuse=0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array('logic', 90, 44)
    owners = FuseMap(d.fields['fuses'])
    columns = d.one('pin_columns')
    shape(columns, children=('pin',))
    require(sorted(p.name for p in columns.children) == d.fields['inputs'], 'incomplete input column map')
    pin_columns = {}
    for p in columns.children:
        shape(p, ('high', 'low'))
        pin_columns[p.name] = tuple(integer(p.fields[k], 0, 43, 'input column') for k in ('high', 'low'))
    require(len(templates) == 1 and len(instances) == 10, 'PAL22P10A requires ten cells and one template')
    template = templates[0]
    shape(template, ('parameters',), ('product_terms', 'setting', 'output', 'feedback'))
    parameters = [atom(v) for v in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
    require(len(set(parameters)) == len(parameters), 'duplicate template parameter')
    cells = []
    for instance in instances:
        require(instance.parent == template.name and not instance.children and
                set(instance.fields) == set(parameters), 'invalid macrocell instance')
        env = expanded(instance).fields
        require(all(type(v) is int for v in env.values()), 'macrocell parameters must be integers')
        cell = expanded(Block(template.kind, children=template.children), env)
        products = cell.one('product_terms')
        shape(products, ('sum', 'output_enable'))
        args, enable = call(products.fields['sum'], 'rows', 3), call(products.fields['output_enable'], 'product', 2)
        require(args[0] == enable[0] == symbol('logic'), 'products must use the logic array')
        terms, oe = array.product(*args[1:]), array.product(enable[1])
        require(terms.count == 8 and terms.first_row == oe.first_row+1, 'invalid PAL22P10A product allocation')
        owners.claim_range(oe.first_fuse, 9*array.columns, f'{instance.name}.products')
        setting = cell.one('setting', 'polarity')
        shape(setting, ('fuses', 'active_low', 'active_high'))
        expect(setting, dict(active_low=0, active_high=1))
        require(isinstance(setting.fields['fuses'], list) and len(setting.fields['fuses']) == 1,
                'polarity requires one fuse')
        polarity = Selector(tuple(setting.fields['fuses']), dict(active_low=0, active_high=1))
        owners.claim(polarity.positions, f'{instance.name}.polarity')
        output = cell.one('output')
        shape(output, ('pin', 'source', 'polarity', 'enable'))
        expect(output, dict(source='sum', polarity='polarity', enable='output_enable'))
        pin = integer(output.fields['pin'], 14, 23, 'output pin')
        fb = cell.one('feedback')
        shape(fb, ('source', 'high_column', 'low_column'))
        expect(fb, dict(source=f'pin_level({pin})'))
        pair = tuple(integer(fb.fields[k], 0, 43, 'feedback column') for k in ('high_column', 'low_column'))
        require(pin not in pin_columns, 'duplicate feedback pin')
        pin_columns[pin] = pair
        driven = Mux(polarity, dict(active_high=terms,
                                   active_low=Expr('call', (symbol('not'), terms))))
        cells.append(dict(pin=pin, products=terms, enable=oe, polarity=polarity, output=driven,
                          feedback=Feedback(f'pin_level({pin})', *pair, pin), registered=False))
    require(sorted(pin_columns) == list(range(1, 12))+list(range(13, 24)), 'missing logic pin')
    require(sorted(v for pair in pin_columns.values() for v in pair) == list(range(44)),
            'input and feedback columns overlap or are unassigned')
    cells.sort(key=lambda c: -c['pin'])
    require([c['pin'] for c in cells] == list(range(23, 13, -1)), 'missing output cell')
    require(all(c['enable'].first_row == 9*i and c['polarity'].positions == (3960+i,)
                for i,c in enumerate(cells)), 'cell rows and polarity fuses must follow output order')
    owners.complete()
    return dict(name=device.name, architecture='pal22p10', mnemonic=mnemonic, variants={mnemonic: ()},
                package=package, fuses=3970, array=array, columns=pin_columns, cells=cells,
                inputs=d.fields['inputs'], outputs=d.fields['outputs'], ground=12, supply=24,
                clock=None, enable=None, polarity='selectable', power_up=0, storage=None,
                pre_register_polarity=False, fuse_owners=owners.owners)


def sections(model, options):
    from . import binary as dl
    from .pal_fixed import sections as fixed_sections
    result = fixed_sections(model, options)
    # The legacy input-line sequence starts with the first package input,
    # then follows array columns. Derive it without storing line IDs.
    physical = model['package'].number
    ordered = [1]+[p for p in sorted(model['columns'], key=model['columns'].get) if p != 1]
    pin_order = [physical(p) for p in ordered+[12,24]] + list(model['package'].unconnected)
    by_pin = {struct.unpack_from('<H', p, 2)[0]: p for p in result[6]}
    result[6] = []
    for line,pin in enumerate(pin_order, 1):
        row = bytearray(by_pin[pin]); struct.pack_into('<H', row, 0, line)
        result[6].append(bytes(row))
    attributes = bytearray(result[3][0]); struct.pack_into('<H', attributes, 0, 2)
    result[3] = [bytes(attributes)]
    return result
