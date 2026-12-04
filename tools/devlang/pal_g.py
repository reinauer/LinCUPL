# SPDX-License-Identifier: BSD-2-Clause
"""Lower PAL18G8 and PAL20G10 registered product arrays."""
import re
import struct

from .hardware import Array, Feedback, FixedClock, FuseMap, Mux, Package, Register, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, expanded, symbol


def compile_model(device):
    templates, instances = device.all('macrocell_template'), device.all('macrocell')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell', 'macrocell_template')]))
    shape(d, ('architecture', 'mnemonic', 'generation', 'package', 'pins', 'pin_map',
              'unconnected', 'fuses', 'default_fuse', 'inputs', 'outputs'),
          ('power', 'array', 'pin_columns'))
    expect(d, dict(architecture='pal_g', default_fuse=0))
    generation = atom(d.fields['generation'])
    require(generation in ('g8', 'g10'), 'unsupported G-series macrocell')
    g8 = generation == 'g8'
    count, width, control_bits = (8, 36, 4) if g8 else (10, 44, 3)
    reference_pins, ground, supply, enable = (20, 10, 20, 11) if g8 else (24, 12, 24, 13)
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    package_name = atom(d.fields['package'])
    require(package_name in (('DIP20',) if g8 else ('DIP24', 'LCC28', 'SLCC28', 'MLCC28')),
            'unsupported G-series package')
    package = Package(package_name, d.fields['pins'], tuple(d.fields['pin_map']),
                      tuple(d.fields['unconnected']), drawing=4 if d.fields['pins'] == 28 else 0)
    require(len(package.physical) == reference_pins, 'invalid reference pin map')
    shape(d.one('power'), ('ground', 'supply'))
    expect(d.one('power'), dict(ground=package.number(ground), supply=package.number(supply)))
    inputs, outputs = d.fields['inputs'], d.fields['outputs']
    require(inputs == [*range(1, count + 2), enable] and
            outputs == list(range(supply - count, supply)), 'invalid logic pin allocation')
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=count * 9, columns=width, first_fuse=0, address_order='row_major'))
    shape(a.one('crosspoint'), ('connected', 'disconnected'))
    expect(a.one('crosspoint'), dict(connected=0, disconnected=1))
    array = Array('logic', a.fields['rows'], width)
    nfuses = integer(d.fields['fuses'], 1, 65535, 'fuse count')
    require(nfuses == array.fuse_count + count * control_bits, 'invalid G-series fuse count')
    owners = FuseMap(nfuses)
    owners.claim_range(0, array.fuse_count, 'logic array')
    columns = {}
    shape(d.one('pin_columns'), children=('pin',))
    for p in d.one('pin_columns').children:
        shape(p, ('high', 'low'))
        require(p.name in inputs and p.name not in columns, 'invalid input column pin')
        high = width - 2 if p.name == enable else 4 * (p.name - 1)
        expect(p, dict(high=high, low=high + 1))
        columns[p.name] = (high, high + 1)
    require(set(columns) == set(inputs), 'missing input columns')
    require(len(templates) == 1 and len(instances) == count,
            'G-series requires one template and one cell per output')
    template = templates[0]
    shape(template, ('parameters',), ('product_terms', 'register', 'output', 'feedback'))
    parameters = [atom(v) for v in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
    require(len(parameters) == len(set(parameters)), 'duplicate template parameter')
    cells, used_rows, used_pins, used_columns = [], set(), set(), {v for pair in columns.values() for v in pair}
    for instance in instances:
        require(instance.parent == template.name and not instance.children and
                set(instance.fields) == set(parameters), 'invalid macrocell instance')
        env = expanded(instance).fields
        require(all(type(v) is int for v in env.values()), 'template parameters must be integers')
        cell = expanded(Block(template.kind, children=template.children), env)
        products = cell.one('product_terms')
        shape(products, ('sum', 'enable'))
        terms = {}
        for key, expected_count in (('sum', 8), ('enable', 1)):
            args = call(products.fields[key], 'rows', 3)
            require(args[0] == symbol('logic'), 'product terms must use the logic array')
            terms[key] = array.product(*args[1:])
            require(terms[key].count == expected_count, 'invalid G-series term count')
            occupied = set(range(terms[key].first_row, terms[key].first_row + terms[key].count))
            require(not occupied & used_rows, 'overlapping product rows')
            used_rows.update(occupied)
        index = terms['enable'].first_row // 9
        require(terms['enable'].first_row == 9 * index and terms['sum'].first_row == 9 * index + 1,
                'invalid G-series row allocation')
        r = cell.one('register')
        shape(r, ('type', 'data', 'clock_pin', 'edge', 'power_up', 'update'))
        expect(r, dict(type='d', data='sum', clock_pin=1, edge='rising', power_up='low', update='always'))
        register = Register('q', terms['sum'], FixedClock(1), 'd', None, None, 'low')
        output = cell.one('output')
        shape(output, ('pin', 'polarity_fuse', 'normal', 'inverted', 'source_fuse',
                       'registered', 'combinational', 'enable_fuse', 'global', 'product',
                       'global_enable_pin', 'global_enable_level'))
        pin, first = supply - 1 - index, array.fuse_count + control_bits * index
        expect(output, dict(pin=pin, polarity_fuse=first, normal=1, inverted=0,
                            source_fuse=first + 1, registered=0, combinational=1,
                            enable_fuse=first + 2, **{'global': 0 if g8 else 1},
                            product=1 if g8 else 0, global_enable_pin=enable, global_enable_level=0))
        require(pin not in used_pins, 'duplicate macrocell output')
        used_pins.add(pin)
        polarity = Selector((first,), dict(normal=1, inverted=0))
        source = Mux(Selector((first + 1,), dict(registered=0, combinational=1)),
                     dict(registered=register, combinational=terms['sum']))
        oe = Mux(Selector((first + 2,), dict(global_enable=0 if g8 else 1, product=1 if g8 else 0)),
                 dict(global_enable=enable, product=terms['enable']))
        feedback = cell.one('feedback')
        fields = ('high', 'low', 'source', 'select_fuse', 'registered', 'pad') if g8 else ('high', 'low', 'source')
        shape(feedback, fields)
        high = 4 * index + 2
        expect(feedback, dict(high=high, low=high + 1, source='independent' if g8 else 'output_mode'))
        if g8:
            expect(feedback, dict(select_fuse=first + 3, registered=0, pad=1))
            feedback_source = Mux(Selector((first + 3,), dict(registered=0, pad=1)),
                                  dict(registered='qbar', pad=pin))
        else:
            feedback_source = Mux(source.selector, dict(registered='qbar', combinational=pin))
        require(not used_columns & {high, high + 1}, 'overlapping feedback columns')
        used_columns.update((high, high + 1))
        owners.claim_range(first, control_bits, f'pin {pin} controls')
        cells.append(dict(pin=pin, products=terms['sum'], enable=terms['enable'], register=register,
                          polarity=polarity, source=source, oe=oe, enable_active=output.fields['global_enable_level'],
                          feedback=Feedback(feedback_source, high, high + 1, pin), control=first))
    require(used_rows == set(range(array.rows)) and used_columns == set(range(width)),
            'unassigned product rows or fuse columns')
    require(used_pins == set(outputs), 'missing macrocell output')
    owners.complete()
    cells.sort(key=lambda c: c['products'].first_row)
    return dict(name=device.name, architecture='pal_g', mnemonic=mnemonic, variants={mnemonic: ()},
                generation=generation, package=package, fuses=nfuses, array=array, columns=columns,
                cells=cells, ground=ground, supply=supply, enable_pin=enable, control_bits=control_bits,
                fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result = []
    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))
    emit(9, text='')
    for group, cell in enumerate(model['cells'], 1):
        emit(14, group, 2, model['package'].number(cell['pin']))
        emit(14, group, 3, cell['control'])
        emit(3, group, 1, 9, 0, cell['enable'].first_fuse)
        emit(20, group, 1, 9, 0, 5)
        emit(17, group, 2, 0, text='Pin #')
        emit(7, group, 3)
        emit(4, group, text='Mode ')
        emit(5, group, 3, 0, 1, model['control_bits'], 'x-')
        emit(10, group, 1)
        emit(7, group, 0)
        emit(5, group, 0, 0, 1, model['array'].columns, 'x-')
        emit(10, group, 1)
        emit(8, group, 0, 0, 0, model['array'].columns)
    emit(2, text='')
    return result


def sections(model, options):
    from . import binary as dl
    require(not options, 'G-series has no option variants')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    cells, array = model['cells'], model['array']
    g8, count, width = model['generation'] == 'g8', len(cells), array.columns
    control_bits, enable = model['control_bits'], model['enable_pin']
    attr = bytearray(152)
    for offset, code, value in [(0, 'H', 1), (2, 'B', model['ground']), (3, 'B', model['supply']),
                               (8, 'B', model['supply']), (21, 'I', model['fuses']), (25, 'H', count),
                               (27, 'B', count), (29, 'H', array.rows), (37, 'H', array.rows),
                               (39, 'H', 3 * count + (0 if g8 else 1)),
                               (41, 'H', 21 if g8 else 26), (43, 'B', 1), (44, 'H', count), (49, 'B', 1)]:
        struct.pack_into('<' + code, attr, offset, value)
    attr[51:57] = bytes([dl.D, 0, 1, dl.D, 0, 1])
    result[3] = [bytes(attr)]
    extensions = [('oe', dl.OE), ('d', dl.D), ('io', dl.IO), ('dfb', dl.DFB)] if g8 else [('d', dl.D), ('oe', dl.OE)]
    result[4] = [dl.text_field(n, 20) + bytes([v]) for n, v in extensions + [('oemux', 43)]]
    def pin(**values):
        result[6].append(dl.record(16, dl.PIN_FIELDS, values))
    def node(**values):
        result[7].append(dl.record(39, dl.NODE_FIELDS, values))
    def link(**values):
        result[10].append(dl.record(13, dl.LINK_FIELDS, values))
    def input_pin(p, line):
        high, low = model['columns'][p]
        pin(line=line, pin=p, kind=dl.CLOCK if p == 1 else 13 if p == enable else 0, high=high, low=low)
    def feedback_pin(i, line):
        cell = cells[i]
        fb = cell['feedback']
        common = dict(line=line, pin=cell['pin'], high=fb.high_column, low=fb.low_column)
        config = dict(value=1, bits=1, fuse=cell['control'] + (3 if g8 else 1))
        pin(**common, kind=dl.FEEDBACK, **config)
        pin(**common, kind=11, variant=dl.D)
        if g8:
            pin(**common, extension=dl.IO, kind=dl.FEEDBACK, **config)
            pin(line=line, pin=cell['pin'], extension=dl.DFB, kind=11,
                high=fb.low_column, low=fb.high_column)
    if g8:
        for i in range(count):
            input_pin(i + 1, 2 * i + 1)
            feedback_pin(i, 2 * i + 2)
        input_pin(9, 17)
        input_pin(enable, 18)
        pin(line=19, pin=10, kind=dl.GROUND)
        pin(line=20, pin=20, kind=dl.SUPPLY)
    else:
        for p in range(1, 12):
            input_pin(p, p)
        pin(line=12, pin=12, kind=dl.GROUND)
        input_pin(enable, 13)
        pin(line=14, pin=24, kind=dl.SUPPLY)
        for i in range(count):
            feedback_pin(i, 16 + i)
    def product(number, cell, terms):
        node(array=number, pin=cell['pin'], extension=dl.ARRAY,
             first=terms.first_fuse, width=width, terms=terms.count)
    def output(number, cell):
        product(number, cell, cell['products'])
        for extension, select in ((dl.NONE, 2), (dl.D, 0 if g8 else 4)):
            for inverse, kind in ((0, dl.INVERTED_OUTPUT), (1, dl.NORMAL_OUTPUT)):
                node(array=number, pin=cell['pin'], extension=extension, kind=kind,
                     invert=int(extension == dl.D and inverse == 1), select=select + inverse,
                     first=cell['control'], width=2 if g8 else 3, has_default=1, sharing=1, active=1)
    def output_enable(number, cell):
        product(number, cell, cell['enable'])
        node(array=number, pin=cell['pin'], extension=dl.OE, kind=dl.CONTROL,
             select=1 if g8 else 0, first=cell['control'] + 2, width=1, default=2)
    def enable_mux(number, cell):
        node(array=number, pin=cell['pin'], extension=dl.ARRAY, width=1, terms=1, sharing=3)
        node(array=number, pin=cell['pin'], extension=43, kind=dl.CONTROL)
    for i, cell in enumerate(cells):
        if g8:
            output_enable(2 * i, cell)
            output(2 * i + 1, cell)
        else:
            output(3 * i + 1, cell)
            output_enable(3 * i + 2, cell)
            enable_mux(3 * i + 3, cell)
    if g8:
        for i, cell in enumerate(cells):
            enable_mux(16 + i, cell)
    link(line=1, pin=1, extension=dl.CK, group=1, member=1, source_pin=1)
    for i, cell in enumerate(cells):
        link(line=2 * i + 1 if g8 else 3 * i + 1, pin=cell['pin'], extension=dl.D, group=1)
    for i, cell in enumerate(cells):
        group, p = 2 + i, cell['pin']
        data_id, oe_id = (2 * i + 1, 2 * i) if g8 else (3 * i + 1, 3 * i + 2)
        link(line=18 if g8 else 13, pin=enable, extension=dl.OE_TERM,
             group=group, member=1, source_pin=1)
        link(line=oe_id, pin=p, extension=dl.OE, group=group, member=1, compiler_link=int(g8))
        if g8:
            link(line=data_id, pin=p, group=group, compiler_link=1)
        link(line=data_id, pin=p, extension=dl.D, group=group, compiler_link=int(g8))
    if not g8:
        for i, cell in enumerate(cells):
            link(line=3 * i + 2, pin=cell['pin'], extension=dl.OE, group=12 + i, member=1, compiler_link=1)
            link(line=3 * i + 1, pin=cell['pin'], group=12 + i, compiler_link=1)
    result[8] = plot_program(model)
    return dl.package_sections(model, result)
