# SPDX-License-Identifier: BSD-2-Clause
"""Lower fixed-OR 26CV12 macrocells to the native compiler's DL interface."""
import re
import struct

from .hardware import Array, Feedback, FixedClock, FuseMap, Mux, Package, Register, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, Expr, expanded, symbol


def compile_model(device):
    templates, instances = device.all('macrocell_template'), device.all('macrocell')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell', 'macrocell_template')]))
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse',
              'inputs', 'outputs', 'global_clock', 'asynchronous_reset', 'synchronous_preset'),
          ('power', 'array', 'pin_columns', 'signature'))
    expect(d, dict(architecture='gal26cv12', default_fuse=0, global_clock='pin(1)',
                   asynchronous_reset='product(logic, 0)', synchronous_preset='product(logic, 121)'))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    expect(power, dict(ground=21, supply=7))
    expect(d, dict(package='PLCC28', pins=28, fuses=6432))
    package = Package('PLCC28', 28, tuple(range(1, 29)))
    input_pins = [1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 13, 14, 28]
    output_pins = [27, 26, 25, 24, 23, 22, 20, 19, 18, 17, 16, 15]
    require(d.fields['inputs'] == input_pins and d.fields['outputs'] == sorted(output_pins),
            'invalid 26CV12 logic pin allocation')
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=122, columns=52, first_fuse=0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array(a.name, a.fields['rows'], a.fields['columns'], a.fields['first_fuse'], **crosspoint.fields)
    nfuses = integer(d.fields['fuses'], 1, 65535, 'fuse count')
    owners = FuseMap(nfuses)
    owners.claim_range(array.first_fuse, array.fuse_count, 'logic array')
    signature = d.one('signature')
    shape(signature, ('first_fuse', 'bits', 'byte_order', 'bit_order', 'default_bit'))
    expect(signature, dict(byte_order='text_order', bit_order='most_significant_first', default_bit=0))
    require((signature.fields['first_fuse'], signature.fields['bits'], nfuses) in
            ((6368, 64, 6432),), 'unsupported 26CV12 signature geometry')
    if signature.fields['bits']:
        owners.claim_range(signature.fields['first_fuse'], signature.fields['bits'], 'signature')
    columns = d.one('pin_columns')
    shape(columns, children=('pin',))
    require(sorted(c.name for c in columns.children) == sorted(d.fields['inputs']),
            'input column map must cover the logic inputs')
    pin_columns = {}
    for p in columns.children:
        shape(p, ('high', 'low'))
        pin_columns[p.name] = tuple(integer(p.fields[k], 0, 51, f'pin {p.name} column')
                                   for k in ('high', 'low'))
    require(pin_columns == {p: ((4*i, 4*i+1) if i<13 else (2,3)) for i,p in enumerate(input_pins)},
            'invalid input columns')
    require(len(templates) == 1 and len(instances) == 12, '26CV12 requires a template and twelve cells')
    template = templates[0]
    shape(template, ('parameters',), ('product_terms', 'setting', 'register', 'output', 'feedback'))
    require([c.name for c in template.all('setting')] == ['mode'],
            '26CV12 requires exactly the mode setting')
    require([c.name for c in template.all('register')] == ['state'],
            '26CV12 requires exactly the state register')
    parameters = [atom(v) for v in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
    require(len(set(parameters)) == len(parameters), 'duplicate template parameter')
    cells, rows, used_columns = [], {0, 121}, [v for pair in pin_columns.values() for v in pair]
    for instance in instances:
        require(instance.parent == template.name and not instance.children and
                set(instance.fields) == set(parameters), 'invalid macrocell template instance')
        env = expanded(instance).fields
        require(all(type(v) is int for v in env.values()), 'template parameters must be integers')
        cell = expanded(Block(template.kind, children=template.children), env)
        products = cell.one('product_terms')
        shape(products, ('sum', 'output_enable'))
        total = call(products.fields['sum'], 'rows', 3)
        enable = call(products.fields['output_enable'], 'product', 2)
        require(total[0] == enable[0] == symbol('logic'), 'cell products must use the logic array')
        sum_terms, output_enable = array.product(*total[1:]), array.product(enable[1])
        require(sum_terms.first_row == output_enable.first_row + 1 and
                sum_terms.count in (8, 10, 12), 'invalid 26CV12 product-term allocation')
        occupied = set(range(output_enable.first_row, sum_terms.first_row + sum_terms.count))
        require(not occupied & rows, 'overlapping product rows')
        rows.update(occupied)
        mode = cell.one('setting', 'mode')
        choices = dict(registered_inverted=0, registered_normal=1,
                       combinational_inverted=2, combinational_normal=3)
        shape(mode, ('fuses', *choices))
        expect(mode, choices)
        require(isinstance(mode.fields['fuses'], list) and len(mode.fields['fuses']) == 2 and
                mode.fields['fuses'][1] == mode.fields['fuses'][0] + 1, 'mode fuses must be adjacent')
        selector = Selector(tuple(mode.fields['fuses']), {key: mode.fields[key] for key in choices})
        owners.claim(selector.positions, f'{instance.name}.mode')
        reg = cell.one('register', 'state')
        shape(reg, ('data', 'clock', 'edge', 'type', 'asynchronous_reset', 'synchronous_preset', 'power_up'))
        expect(reg, dict(data='sum', clock='device.global_clock', edge='rising', type='d',
                         asynchronous_reset='device.asynchronous_reset',
                         synchronous_preset='device.synchronous_preset', power_up='low'))
        register = Register('state', sum_terms, FixedClock(1), 'd',
                            array.product(0), array.product(121), 'low')
        output = cell.one('output')
        shape(output, ('pin', 'source', 'registered', 'combinational', 'enable'))
        expect(output, dict(source='mode', registered='state.q', combinational='sum', enable='output_enable'))
        pin = integer(output.fields['pin'], 15, 27, 'output pin')
        fb = cell.one('feedback')
        shape(fb, ('source', 'registered', 'combinational', 'high_column', 'low_column'))
        expect(fb, dict(source='mode', registered='inverted(state.q)', combinational=f'pin_level({pin})'))
        pair = tuple(integer(fb.fields[k], 0, 51, 'feedback column') for k in ('high_column', 'low_column'))
        used_columns.extend(pair)
        output_mux = Mux(selector, {key: (Expr('call', (symbol('not'), source)) if key.endswith('inverted') else source)
            for key in choices for source in [('state.q' if key.startswith('registered') else sum_terms)]})
        feedback_mux = Mux(selector, {key: 'inverted(state.q)' if key.startswith('registered') else f'pin_level({pin})'
                                      for key in choices})
        cells.append(dict(pin=pin, products=sum_terms, enable=output_enable, mode=selector,
                          register=register, output=output_mux, feedback=Feedback(feedback_mux, *pair, pin)))
    require(rows == set(range(array.rows)), 'product rows are not completely assigned')
    require(sorted(used_columns) == list(range(array.columns)), 'input columns overlap or are unassigned')
    require(sorted(c['pin'] for c in cells) == sorted(output_pins), 'duplicate or missing output cell')
    cells.sort(key=lambda c: -c['pin'])
    require([c['enable'].first_row for c in cells] == sorted(c['enable'].first_row for c in cells),
            'product rows must follow descending reference output order')
    require(all(c['mode'].positions == (6344 + 2 * i, 6345 + 2 * i) for i, c in enumerate(cells)),
            '26CV12 mode selectors must follow physical cell order')
    require([(c['pin'], c['enable'].first_row, c['products'].count) for c in cells] ==
            [(27,1,8),(26,10,8),(25,19,8),(24,28,8),(23,37,10),(22,48,12),
             (20,61,12),(19,74,10),(18,85,8),(17,94,8),(16,103,8),(15,112,8)], 'invalid physical row allocation')
    require([c['feedback'].high_column for c in cells] == list(range(6,51,4)) and
            [c['feedback'].low_column for c in cells] == list(range(7,52,4)), 'invalid feedback columns')
    owners.complete()
    return dict(name=device.name, architecture='gal26cv12', mnemonic=mnemonic, fuses=nfuses,
                variants={mnemonic: ()}, package=package, array=array, cells=cells,
                columns=pin_columns, signature=signature.fields, fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result = []
    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))
    emit(9, text='')
    for group, c in enumerate(model['cells'], 1):
        emit(14, group, 2, c['pin'])
        emit(14, group, 3, c['mode'].positions[0])
        count = c['products'].count + 1
        emit(3, group, 1, count, 0, c['enable'].first_fuse)
        emit(20, group, 1, count, 0, 5)
        emit(17, group, 2, text='Pin #')
        emit(7, group, 3)
        emit(4, group, text='Mode ')
        emit(5, group, 3, 0, 1, 2, 'x-')
        emit(10, group, 1)
        emit(7, group)
        emit(5, group, 0, 0, 1, 52, 'x-')
        emit(10, group, 1)
        emit(8, group, d=52)
    for group, first, count, width, label in ((13,0,1,52,'AR '),(14,6292,1,52,'SP '),(15,6368,8,8,'Sig ')):
        emit(3, group, 1, count, 0, first)
        emit(7, group)
        emit(4, group, text=label)
        emit(5, group, 0, 0, 1, width, 'x-')
        emit(10, group, 1)
        emit(8, group, d=width)
    emit(2, text='')
    return result


def sections(model, options):
    from . import binary as dl
    require(not options, '26CV12 has no option variants')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    cells, array = model['cells'], model['array']
    attr = bytearray(152)
    signature = model['signature']
    # ABI resource pools are derived from the emitted cell/array graph.
    values = [(0, 'H', 1), (2, 'B', 21), (3, 'B', 7), (8, 'B', 28),
              (21, 'I', model['fuses']), (25, 'H', len(cells)), (27, 'B', len(cells)),
              (29, 'H', array.rows), (37, 'H', array.rows),
              (39, 'H', 2 * len(cells) + 3), (41, 'H', 17 + len(cells)),
              (43, 'B', 1), (44, 'H', 3 * len(cells)), (49, 'B', 1),
              (61, 'B', signature['bits']), (62, 'I', signature['first_fuse'])]
    for offset, code, value in values:
        struct.pack_into('<' + code, attr, offset, value)
    attr[51:57] = bytes([dl.D, 0, 1, dl.D, 0, 1])
    result[3] = [bytes(attr)]
    result[4] = [dl.text_field(name, 20) + bytes([code])
                 for name, code in [('oe', dl.OE), ('d', dl.D), ('ar', dl.AR), ('sp', dl.SP)]]
    def pin(**values):
        result[6].append(dl.record(16, dl.PIN_FIELDS, values))
    def node(**values):
        result[7].append(dl.record(39, dl.NODE_FIELDS, values))
    def rows(number, products, p=0):
        node(array=number, pin=p, extension=dl.ARRAY, first=products.first_fuse,
             width=products.array.columns, terms=products.count)
    for line, (p, (high, low)) in enumerate(model['columns'].items(), 1):
        pin(line=line, pin=p, kind=dl.CLOCK if p == 1 else 0, high=high, low=low)
    pin(line=15, pin=21, kind=dl.GROUND)
    pin(line=16, pin=7, kind=dl.SUPPLY)
    for index, c in enumerate(cells):
        fb = c['feedback']
        pin(line=17 + index, pin=c['pin'], kind=7, high=fb.high_column, low=fb.low_column,
            value=1, bits=1, fuse=c['mode'].positions[1])
        pin(line=17 + index, pin=c['pin'], kind=11, variant=dl.D,
            high=fb.high_column, low=fb.low_column)
    for c in cells:
        node(array=1, pin=c['pin'], extension=dl.AR, kind=dl.CONTROL, default=3)
    rows(1, cells[0]['register'].asynchronous_reset)
    for index, c in enumerate(cells):
        oe, total = 2 + 2 * index, 3 + 2 * index
        rows(oe, c['enable'], c['pin'])
        node(array=oe, pin=c['pin'], extension=dl.OE, kind=dl.CONTROL, default=2)
        rows(total, c['products'], c['pin'])
        for extension, mode in [(dl.NONE, 'combinational'), (dl.D, 'registered')]:
            for kind, polarity in [(dl.INVERTED_OUTPUT, 'inverted'), (dl.NORMAL_OUTPUT, 'normal')]:
                node(array=total, pin=c['pin'], extension=extension, kind=kind,
                     invert=int(extension == dl.D and polarity == 'normal'),
                     select=c['mode'].encode(f'{mode}_{polarity}'),
                     first=c['mode'].positions[0], width=len(c['mode'].positions),
                     has_default=1, sharing=1, active=1)
    preset = 2 * len(cells) + 2
    for c in cells:
        node(array=preset, pin=c['pin'], extension=dl.SP, kind=dl.CONTROL, default=3)
    rows(preset, cells[0]['register'].synchronous_preset)
    result[8] = plot_program(model)
    def link(line, pin, function, group, member=0, compiler_link=0, source_pin=0):
        result[10].append(dl.record(13, dl.LINK_FIELDS,
            dict(line=line, pin=pin, extension=function, group=group, member=member,
                 compiler_link=compiler_link, source_pin=source_pin)))
    link(1, 1, dl.CK, 1, member=1, source_pin=1)
    for index, c in enumerate(cells):
        link(3 + 2 * index, c['pin'], dl.D, 1)
    for index, c in enumerate(cells):
        link(2 + 2 * index, c['pin'], dl.OE, index + 2, 1, 1)
        for extension in (dl.NONE, dl.D):
            link(3 + 2 * index, c['pin'], extension, index + 2, 0, 1)
    for function, number, first_group in [(dl.AR, 1, len(cells) + 2), (dl.SP, preset, 2 * len(cells) + 2)]:
        for index, c in enumerate(cells):
            group = first_group + index
            link(number, c['pin'], function, group, 1, 1)
            link(3 + 2 * index, c['pin'], dl.D, group, 0, 1)
    return result
