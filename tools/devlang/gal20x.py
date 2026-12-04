# SPDX-License-Identifier: BSD-2-Clause
"""GAL20XV10 split-XOR macrocells and selectable outer feedback paths."""
import re
import struct

from .hardware import Array, FixedClock, FuseMap, Mux, Package, Register, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, expanded, symbol


def compile_model(device):
    templates, instances = device.all('macrocell_template'), device.all('macrocell')
    d = expanded(Block(device.kind, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell_template', 'macrocell')]))
    shape(d, ('architecture', 'mnemonic', 'mode', 'package', 'pins', 'fuses',
              'default_fuse', 'global_clock', 'global_disable'),
          ('power', 'array', 'pin_columns', 'pin_map', 'setting', 'signature'))
    expect(d, dict(architecture='gal20x', fuses=1671, default_fuse=0,
                   global_clock='pin(1)', global_disable='pin(13)'))
    mode = atom(d.fields['mode'])
    require(mode in ('automatic', 'feedback', 'input'), 'unsupported GAL20XV10 routing mode')
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    expect(power, dict(ground=12, supply=24))
    mapping = d.one('pin_map')
    shape(mapping, ('physical', 'unconnected'))
    require(len(mapping.fields['physical']) == 24, 'GAL20XV10 requires a 24-pin logical map')
    package = Package(atom(d.fields['package']), d.fields['pins'],
                      tuple(mapping.fields['physical']), tuple(mapping.fields['unconnected']))
    require((package.name, package.pins, len(package.unconnected)) in
            (('DIP24', 24, 0), ('PLCC28', 28, 4)), 'unsupported GAL20XV10 package')
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=40, columns=40, first_fuse=0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array('logic', 40, 40, **crosspoint.fields)
    owners = FuseMap(d.fields['fuses'])
    owners.claim_range(0, array.fuse_count, 'logic array')
    require(len(d.all('setting')) == 1, 'one global routing selector is required')
    setting = d.one('setting', 'routing')
    shape(setting, ('fuses', 'feedback', 'input'))
    expect(setting, dict(feedback=0, input=1))
    require(setting.fields['fuses'] == [1630], 'invalid routing fuse')
    routing = Selector((1630,), dict(feedback=0, input=1))
    owners.claim(routing.positions, 'outer feedback routing')
    signature = d.one('signature')
    shape(signature, ('first_fuse', 'bits'))
    expect(signature, dict(first_fuse=1631, bits=40))
    owners.claim_range(1631, 40, 'signature')
    inputs = d.one('pin_columns')
    shape(inputs, ('pins', 'first_column', 'stride'))
    expect(inputs, dict(first_column=0, stride=4))
    require(inputs.fields['pins'] == list(range(2, 12)), 'invalid dedicated inputs')
    columns = {p: (4*i, 4*i+1) for i, p in enumerate(inputs.fields['pins'])}
    require(len(templates) == 1 and len(instances) == 10,
            'GAL20XV10 needs one template and ten macrocells')
    template = templates[0]
    shape(template, ('parameters',), ('product_terms', 'setting', 'data_path', 'register', 'output', 'feedback'))
    require([s.name for s in template.all('setting')] == ['polarity', 'terms', 'output_type'],
            'invalid GAL20XV10 cell settings')
    require([r.name for r in template.all('register')] == ['state'], 'one state register is required')
    parameters = [atom(p) for p in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
    require(len(set(parameters)) == len(parameters), 'duplicate cell parameters')
    cells, used = [], set()
    for instance in instances:
        require(instance.parent == template.name and not instance.children and
                set(instance.fields) == set(parameters), 'invalid GAL20XV10 macrocell instance')
        env = expanded(instance).fields
        c = expanded(Block(template.kind, children=template.children), env)
        products = c.one('product_terms')
        shape(products, ('sum', 'left', 'right', 'output_enable'))
        terms = {}
        for name, value in products.fields.items():
            args = call(value, 'product' if name == 'output_enable' else 'rows',
                        2 if name == 'output_enable' else 3)
            require(args[0] == symbol('logic'), 'products must use the logic array')
            terms[name] = array.product(*args[1:])
        first = terms['output_enable'].first_row
        require(terms['sum'] == array.product(first+1, 3) and
                terms['left'] == array.product(first, 2) and
                terms['right'] == array.product(first+2, 2), 'invalid split-XOR product allocation')
        rows = set(range(first, first+4))
        require(not used & rows, 'overlapping macrocell rows')
        used.update(rows)
        selectors = {}
        for name, choices in [('polarity', dict(inverted=0, normal=1)),
                              ('terms', dict(split_xor=0, sum_with_enable=1)),
                              ('output_type', dict(registered=0, combinational=1))]:
            s = c.one('setting', name)
            shape(s, ('fuses', *choices))
            expect(s, choices)
            require(isinstance(s.fields['fuses'], list) and len(s.fields['fuses']) == 1,
                    'cell selectors require one fuse')
            selectors[name] = Selector(tuple(s.fields['fuses']), choices)
            owners.claim(selectors[name].positions, f'{instance.name}.{name}')
        r = c.one('register', 'state')
        shape(r, ('data', 'clock', 'edge', 'type', 'power_up'))
        expect(r, dict(data='selected_data', clock='device.global_clock', edge='rising',
                       type='d', power_up='low'))
        path = c.one('data_path')
        shape(path, ('split_xor', 'sum_with_enable'))
        expect(path, dict(split_xor='xor(left,right)', sum_with_enable='polarity(sum)'))
        data = Mux(selectors['terms'], dict(path.fields))
        register = Register('state', data, FixedClock(d.fields['global_clock']), 'd', None, None, 'low')
        output = c.one('output')
        shape(output, ('pin', 'source', 'registered', 'combinational', 'split_enable', 'sum_enable'))
        pin = integer(output.fields['pin'], 14, 23, 'output pin')
        expect(output, dict(source='output_type', registered='inverted(state.q)', combinational='inverted(selected_data)',
                            split_enable='inverted(device.global_disable)', sum_enable='output_enable'))
        feedback = c.one('feedback')
        shape(feedback, ('registered', 'combinational', 'input_mode', 'high_column', 'low_column'))
        replacement = 'device.global_clock' if pin == 23 else 'device.global_disable' if pin == 14 else 'cell_feedback'
        expect(feedback, dict(registered='inverted(state.q)', combinational=f'pin_level({pin})',
                              input_mode=replacement))
        pair = tuple(integer(feedback.fields[k], 0, 39, 'feedback column')
                     for k in ('high_column', 'low_column'))
        cell_feedback = Mux(selectors['output_type'], {
            name: feedback.fields[name] for name in ('registered', 'combinational')})
        input_feedback = (cell_feedback if replacement == 'cell_feedback' else
                          feedback.fields['input_mode'])
        cells.append(dict(pin=pin, products=terms, register=register, columns=pair,
                          feedback=Mux(routing, dict(feedback=cell_feedback, input=input_feedback)),
                          output=output.fields,
                          **selectors))
    require(used == set(range(40)) and sorted(c['pin'] for c in cells) == list(range(14, 24)),
            'missing products or duplicate macrocell pins')
    cells.sort(key=lambda c: -c['pin'])
    for i, cell in enumerate(cells):
        require(cell['products']['left'].first_row == 4*i and cell['columns'] == (4*i+2, 4*i+3),
                'macrocell rows and columns must follow output order')
        require(all(cell[name].positions == (first+i,) for name, first in
                    [('polarity', 1600), ('terms', 1610), ('output_type', 1620)]),
                'invalid GAL20XV10 selector coordinates')
    owners.complete()
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    return dict(name=device.name, architecture='gal20x', mnemonic=mnemonic, variants={mnemonic: ()},
                mode=mode, package=package, fuses=1671, array=array, columns=columns, cells=cells,
                routing=routing, global_clock=d.fields['global_clock'],
                global_disable=d.fields['global_disable'], signature=signature.fields, fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result = []

    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))

    emit(9, text='')
    emit(3, 1, 1, model['array'].rows)
    emit(7, 1)
    emit(5, 1, 0, 0, 1, model['array'].columns, 'x-')
    emit(10, 1, 1)
    emit(8, 1, d=model['array'].columns)
    for group, cell in enumerate(model['cells'], 2):
        emit(14, group, 2, model['package'].number(cell['pin']))
        for reg, name in enumerate(('polarity', 'terms', 'output_type'), 3):
            emit(14, group, reg, cell[name].positions[0])
        emit(3, group, 1, 1)
        emit(17, group, 2, 0, text='Pin #')
        for reg, label in enumerate((' XOR', ' AC0', ' AC1'), 3):
            emit(7, group, reg)
            emit(4, group, text=label)
            emit(5, group, reg, 0, 1, 1, 'x-')
        emit(10, group, 1)
        emit(8, group)
    for group, label, first, count in [(12, 'SYN', 1630, 1), (13, 'User', 1631, 40)]:
        emit(3, group, 1, 1, 0, first)
        emit(4, group, text=label)
        emit(7, group)
        emit(5, group, 0, 0, 1, count, 'x-')
        emit(10, group, 1)
        emit(8, group)
    emit(2, text='')
    return result


def sections(model, options):
    from . import binary as dl
    require(not options, 'GAL20XV10 routing modes use separate declarations')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    cells, package, array = model['cells'], model['package'], model['array']
    automatic, inputs = model['mode'] == 'automatic', model['mode'] == 'input'
    count, nc = len(cells), len(package.unconnected)
    attr = bytearray(152)
    line_count = 2*count+2 if inputs else 2*count+4
    for offset, code, value in [(0, 'H', 1), (2, 'B', package.number(12)),
            (3, 'B', package.number(24)), (8, 'B', package.pins), (11, 'B', nc),
            (21, 'I', model['fuses']), (25, 'H', count), (27, 'B', count),
            (29, 'H', array.rows), (37, 'H', 7*count), (39, 'H', 3*count+1),
            (41, 'H', line_count+1+(nc if not automatic else 0)), (43, 'B', 1),
            (44, 'H', count), (47, 'B', 2), (49, 'B', 1),
            (61, 'B', model['signature']['bits']), (62, 'I', model['signature']['first_fuse'])]:
        struct.pack_into('<'+code, attr, offset, value)
    attr[51:57] = bytes([dl.D, 0, 1, dl.D, 0, 1])
    result[3] = [bytes(attr)]
    oemux = 43
    result[4] = [dl.text_field(name, 20) + bytes([code])
                 for name, code in [('oe', dl.OE), ('d', dl.D), ('oemux', oemux)]]

    def pin(**values):
        values['pin'] = package.number(values['pin'])
        result[6].append(dl.record(16, dl.PIN_FIELDS, values))

    def node(**values):
        values['pin'] = package.number(values['pin'])
        result[7].append(dl.record(39, dl.NODE_FIELDS, values))

    def link(**values):
        values['pin'] = package.number(values['pin'])
        result[10].append(dl.record(13, dl.LINK_FIELDS, values))

    if not inputs:
        pin(line=1, pin=1, kind=5)  # dedicated clock ABI class
    for i, cell in enumerate(cells):
        line = 2*i+1+int(not inputs)
        high, low = model['columns'][i+2]
        pin(line=line, pin=i+2, high=high, low=low)
        high, low = cell['columns']
        if inputs and i in (0, count-1):
            pin(line=line+1, pin=1 if i == 0 else 13, kind=12 if i == 0 else 13,
                high=high, low=low)
        else:
            for kind in ([dl.FEEDBACK, 11] if i in (0, count-1) else [11, dl.FEEDBACK]):
                pin(line=line+1, pin=cell['pin'], kind=kind, high=high, low=low)
    if not inputs:
        pin(line=line_count-2, pin=13, kind=9)
    pin(line=line_count-1, pin=12, kind=dl.GROUND)
    pin(line=line_count, pin=24, kind=dl.SUPPLY)
    if not automatic:
        for line, p in enumerate(package.unconnected, line_count+1):
            result[6].append(dl.record(16, dl.PIN_FIELDS, dict(line=line, pin=p, kind=19)))
    for i, cell in enumerate(cells):
        oe, mux, data = 3*i+1, 3*i+2, 3*i+3
        p, terms = cell['pin'], cell['products']
        polarity, ac0, ac1 = [cell[name].positions[0] for name in ('polarity', 'terms', 'output_type')]
        node(array=oe, pin=p, extension=dl.ARRAY, kind=dl.CONTROL,
             first=terms['output_enable'].first_fuse, width=array.columns, terms=1)
        oe_setting = {} if automatic else dict(select=1, first=ac0, width=1)
        node(array=oe, pin=p, extension=dl.OE, kind=dl.CONTROL, default=2, **oe_setting)
        # OEMUX is a synthetic compiler resource; 1800 is outside the fuse
        # image and never denotes a physical product row.
        node(array=mux, pin=p, extension=dl.ARRAY, kind=dl.NEGATIVE,
             first=1800, width=1, terms=1, sharing=3)
        node(array=mux, pin=p, extension=oemux, kind=dl.CONTROL, pair=ac0, pair_bits=1)
        # The automatic DIP interface retains its inactive array label.
        label = 13 if automatic and package.pins == 24 and i == 7 else p
        node(array=data, pin=label, extension=dl.ARRAY, kind=dl.NEGATIVE,
             first=terms['sum'].first_fuse, width=array.columns, terms=terms['sum'].count)
        node(array=data, pin=p, extension=dl.ARRAY, kind=dl.NEGATIVE,
             first=terms['left'].first_fuse, width=array.columns,
             terms=terms['sum'].count if automatic else terms['left'].count+terms['right'].count,
             split=0 if automatic else terms['left'].count)
        for function in (dl.NONE, dl.D):
            for kind, polarity_value in [(dl.INVERTED_OUTPUT, 1), (dl.NORMAL_OUTPUT, 0)]:
                values = (dict(select=0x1300+2*int(function == dl.D)+int(kind == dl.NORMAL_OUTPUT),
                               first=polarity, width=2) if automatic else
                          dict(select=int(function == dl.NONE), value=polarity_value,
                               first=ac1, config=polarity, width=1, bits=1))
                node(array=data, pin=p, extension=function, kind=kind,
                     has_default=1, active=1, **values)
        for function in (dl.NONE, dl.D):
            node(array=data, pin=p, extension=function, kind=dl.NEGATIVE,
                 select=int(function == (dl.D if automatic else dl.NONE)),
                 first=ac1, width=1, has_default=int(not automatic), active=1)
    if automatic:
        suffix = 'lcc' if package.pins == 28 else ''
        for name, condition, priority in [('g20xv10f'+suffix, 1, 2), ('g20xv10i'+suffix, 4, 1)]:
            result[12].append(dl.text_field(name, 20) + bytes([condition, priority]))
    else:
        for first, last, value in [(1620, 1629, 1), (1630, 1630, int(inputs)), (1631, 1670, 0)]:
            result[9].append(struct.pack('<IIB', first, last, value))
        for i, cell in enumerate(cells):
            oe, data, group = 3*i+1, 3*i+3, i+1
            link(line=2*count if inputs else 2*count+4, pin=13, extension=dl.OE_TERM,
                 group=group, member=1, source_pin=1)
            link(line=oe, pin=cell['pin'], extension=dl.OE, group=group, member=1, compiler_link=1)
            link(line=data, pin=cell['pin'], extension=dl.NONE, group=group, compiler_link=1)
            link(line=data, pin=cell['pin'], extension=dl.D, group=group)
        link(line=2 if inputs else 1, pin=1, extension=dl.CK,
             group=count+1, member=1, source_pin=1)
        for i, cell in enumerate(cells):
            link(line=3*i+3, pin=cell['pin'], extension=dl.D, group=count+1)
    result[8] = plot_program(model)
    return result
