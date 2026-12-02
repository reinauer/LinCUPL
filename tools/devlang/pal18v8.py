# SPDX-License-Identifier: BSD-2-Clause
"""Lower fixed-OR PAL18V8 macrocells to the native compiler's DL interface."""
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
    expect(d, dict(architecture='pal18v8', default_fuse=0, global_clock='pin(1)',
                   asynchronous_reset='product(logic, 72)', synchronous_preset='product(logic, 73)'))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    expect(power, dict(ground=10, supply=20))
    expect(d, dict(package='DIP20', pins=20, fuses=2752))
    package = Package('DIP20', 20, tuple(range(1, 21)))
    input_pins = [1, 2, 3, 4, 5, 6, 7, 8, 9, 11]
    output_pins = list(range(19, 11, -1))
    require(d.fields['inputs'] == input_pins and d.fields['outputs'] == sorted(output_pins),
            'invalid PAL18V8 logic pin allocation')
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=74, columns=36, first_fuse=0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array(a.name, a.fields['rows'], a.fields['columns'], a.fields['first_fuse'], **crosspoint.fields)
    nfuses = integer(d.fields['fuses'], 1, 65535, 'fuse count')
    owners = FuseMap(nfuses)
    owners.claim_range(array.first_fuse, array.fuse_count, 'logic array')
    signature = d.one('signature')
    shape(signature, ('first_fuse', 'bits', 'encoding'))
    expect(signature, dict(first_fuse=2680, bits=72, encoding='unresolved'))
    # The map reserves these bits, but their text/character encoding is not
    # established. Own and plot raw storage without emitting signature text.
    owners.claim_range(signature.fields['first_fuse'], signature.fields['bits'],
                       'opaque signature storage')
    columns = d.one('pin_columns')
    shape(columns, children=('pin',))
    require(sorted(c.name for c in columns.children) == sorted(d.fields['inputs']),
            'input column map must cover the logic inputs')
    pin_columns = {}
    for p in columns.children:
        shape(p, ('high', 'low'))
        pin_columns[p.name] = tuple(integer(p.fields[k], 0, 35, f'pin {p.name} column')
                                   for k in ('high', 'low'))
    require(pin_columns == {p: ((4*i, 4*i+1) if i<9 else (2,3)) for i,p in enumerate(input_pins)},
            'invalid input columns')
    require(len(templates) == 1 and len(instances) == 8, 'PAL18V8 requires a template and eight cells')
    template = templates[0]
    shape(template, ('parameters',), ('product_terms', 'setting', 'register', 'output', 'feedback'))
    require([c.name for c in template.all('setting')] == ['mode'],
            'PAL18V8 requires exactly the mode setting')
    require([c.name for c in template.all('register')] == ['state'],
            'PAL18V8 requires exactly the state register')
    parameters = [atom(v) for v in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
    require(len(set(parameters)) == len(parameters), 'duplicate template parameter')
    cells, rows, used_columns = [], {72, 73}, [v for pair in pin_columns.values() for v in pair]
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
                sum_terms.count == 8, 'invalid PAL18V8 product-term allocation')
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
                            array.product(72), array.product(73), 'low')
        output = cell.one('output')
        shape(output, ('pin', 'source', 'registered', 'combinational', 'enable'))
        expect(output, dict(source='mode', registered='state.q', combinational='sum', enable='output_enable'))
        pin = integer(output.fields['pin'], 12, 19, 'output pin')
        fb = cell.one('feedback')
        shape(fb, ('source', 'registered', 'combinational', 'high_column', 'low_column'))
        expect(fb, dict(source='mode', registered='inverted(state.q)', combinational=f'pin_level({pin})'))
        pair = tuple(integer(fb.fields[k], 0, 35, 'feedback column') for k in ('high_column', 'low_column'))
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
    require(all(c['mode'].positions == (2664 + 2 * i, 2665 + 2 * i) for i, c in enumerate(cells)),
            'PAL18V8 mode selectors must follow physical cell order')
    require([(c['pin'], c['enable'].first_row, c['products'].count) for c in cells] ==
            [(19-i, 9*i, 8) for i in range(8)], 'invalid physical row allocation')
    require([c['feedback'].high_column for c in cells] == list(range(6,35,4)) and
            [c['feedback'].low_column for c in cells] == list(range(7,36,4)), 'invalid feedback columns')
    owners.complete()
    return dict(name=device.name, architecture='pal18v8', mnemonic=mnemonic, fuses=nfuses,
                variants={mnemonic: ()}, package=package, array=array, cells=cells,
                columns=pin_columns, signature=signature.fields, fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result = []
    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))
    emit(9, text='')
    for group, cell in enumerate(model['cells'], 1):
        emit(14, group, 2, cell['pin'])
        emit(14, group, 3, cell['mode'].positions[0])
        count = cell['products'].count + 1
        emit(3, group, 1, count, 0, cell['enable'].first_fuse)
        emit(20, group, 1, count, 0, 5)
        emit(17, group, 2, text='Pin #')
        emit(7, group, 3)
        emit(4, group, text='Mode ')
        emit(5, group, 3, 0, 1, 2, 'x-')
        emit(10, group, 1)
        emit(7, group)
        emit(5, group, 0, 0, 1, 36, 'x-')
        emit(10, group, 1)
        emit(8, group, d=36)
    for group, first, count, width, label in ((9,2592,1,36,'AR '),
            (10,2628,1,36,'SP '),(11,2680,9,8,'Meta ')):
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
    require(not options, 'PAL18V8 has no option variants')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    cells, array = model['cells'], model['array']
    attr = bytearray(152)
    values = [(0, 'H', 1), (2, 'B', 10), (3, 'B', 20), (8, 'B', 20),
              (21, 'I', model['fuses']), (25, 'H', len(cells)), (27, 'B', len(cells)),
              (29, 'H', array.rows), (37, 'H', array.rows),
              (39, 'H', 2 * len(cells) + 2), (41, 'H', 13 + len(cells)),
              (43, 'B', 1), (44, 'H', 3 * len(cells)), (49, 'B', 1)]
    for offset, code, value in values:
        struct.pack_into('<' + code, attr, offset, value)
    # Signature emission stays disabled until its character encoding is known.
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
    pin(line=11, pin=10, kind=dl.GROUND)
    pin(line=12, pin=20, kind=dl.SUPPLY)
    for index, cell in enumerate(cells):
        fb = cell['feedback']
        pin(line=13 + index, pin=cell['pin'], kind=7, high=fb.high_column, low=fb.low_column,
            value=1, bits=1, fuse=cell['mode'].positions[1])
        pin(line=13 + index, pin=cell['pin'], kind=11, variant=dl.D,
            high=fb.high_column, low=fb.low_column)
    for index, cell in enumerate(cells):
        oe, total = 2 * index, 2 * index + 1
        rows(oe, cell['enable'], cell['pin'])
        node(array=oe, pin=cell['pin'], extension=dl.OE, kind=dl.CONTROL, default=2)
        rows(total, cell['products'], cell['pin'])
        for extension, mode in [(dl.NONE, 'combinational'), (dl.D, 'registered')]:
            for kind, polarity in [(dl.INVERTED_OUTPUT, 'inverted'), (dl.NORMAL_OUTPUT, 'normal')]:
                node(array=total, pin=cell['pin'], extension=extension, kind=kind,
                     invert=int(extension == dl.D and polarity == 'normal'),
                     select=cell['mode'].encode(f'{mode}_{polarity}'),
                     first=cell['mode'].positions[0], width=len(cell['mode'].positions),
                     has_default=1, sharing=1, active=1)
    for number, function, products in [
            (2*len(cells), dl.AR, cells[0]['register'].asynchronous_reset),
            (2*len(cells)+1, dl.SP, cells[0]['register'].synchronous_preset)]:
        for cell in cells:
            node(array=number, pin=cell['pin'], extension=function, kind=dl.CONTROL, default=3)
        rows(number, products)
    result[8] = plot_program(model)
    def link(line, pin, function, group, member=0, compiler_link=0, source_pin=0):
        result[10].append(dl.record(13, dl.LINK_FIELDS,
            dict(line=line, pin=pin, extension=function, group=group, member=member,
                 compiler_link=compiler_link, source_pin=source_pin)))
    link(1, 1, dl.CK, 1, member=1, source_pin=1)
    for index, cell in enumerate(cells):
        link(2 * index + 1, cell['pin'], dl.D, 1)
    for index, cell in enumerate(cells):
        link(2 * index, cell['pin'], dl.OE, index + 2, 1, 1)
        for extension in (dl.NONE, dl.D):
            link(2 * index + 1, cell['pin'], extension, index + 2, 0, 1)
    for function, number, first_group in [(dl.AR, 2*len(cells), len(cells)+2),
                                        (dl.SP, 2*len(cells)+1, 2*len(cells)+2)]:
        for index, cell in enumerate(cells):
            group = first_group + index
            link(number, cell['pin'], function, group, 1, 1)
            link(2 * index + 1, cell['pin'], dl.D, group, 0, 1)
    link(0, 0, 0, 0)
    return result
