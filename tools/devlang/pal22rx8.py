# SPDX-License-Identifier: BSD-2-Clause
"""Lower PAL22RX8 XOR products, register bypass and shared controls."""
import re
import struct

from .hardware import Array, Feedback, FixedClock, FuseMap, Mux, Package, Register, Selector
from .model import atom, call, expect, require, shape
from .syntax import Block, Expr, expanded, symbol


MNEMONICS = ('p22rx8', 'p22rx8lcc')


def compile_model(device):
    templates, instances = device.all('macrocell_template'), device.all('macrocell')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell', 'macrocell_template')]))
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse',
              'inputs', 'outputs'), ('power', 'array', 'pin_columns', 'pin_map', 'controls'))
    expect(d, dict(architecture='pal22rx8', default_fuse=0, fuses=3616,
                   inputs=list(range(1, 12)) + [13, 14, 23], outputs=list(range(15, 23))))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    if atom(d.fields['package']) == 'DIP24':
        require(d.fields['pins'] == 24 and not d.all('pin_map'), 'invalid reference package')
        package = Package('DIP24', 24, tuple(range(1, 25)))
    else:
        expect(d, dict(package='PLCC28', pins=28))
        p = d.one('pin_map')
        shape(p, ('physical', 'unconnected'))
        require(isinstance(p.fields['physical'], list) and len(p.fields['physical']) == 24 and
                isinstance(p.fields['unconnected'], list), 'invalid package pin map')
        package = Package('PLCC28', 28, tuple(p.fields['physical']), tuple(p.fields['unconnected']), drawing=4)
    shape(d.one('power'), ('ground', 'supply'))
    expect(d.one('power'), dict(ground=12, supply=24))
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=82, columns=44, first_fuse=0, address_order='row_major'))
    shape(a.one('crosspoint'), ('connected', 'disconnected'))
    expect(a.one('crosspoint'), dict(connected=0, disconnected=1))
    array = Array('logic', 82, 44)
    owners = FuseMap(3616)
    owners.claim_range(0, array.fuse_count, 'logic array')
    controls = d.one('controls')
    shape(controls, ('preset', 'reset', 'priority', 'clock'))
    expect(controls, dict(preset='rows(logic, 80, 1)', reset='rows(logic, 81, 1)', priority='reset', clock='pin(1)'))
    preset, reset = array.product(80), array.product(81)
    pc = d.one('pin_columns')
    shape(pc, ('sources',))
    sources = pc.fields['sources']
    expected = [p for pair in zip(range(2, 12), range(23, 13, -1)) for p in pair] + [1, 13]
    require(sources == expected, 'invalid input and feedback columns')
    require(len(templates) == 1 and len(instances) == 8, 'PAL22RX8 requires one template and eight cells')
    template = templates[0]
    shape(template, ('parameters',), ('product_terms', 'register', 'output', 'feedback'))
    params = expanded(Block('parameters', fields=template.fields)).fields['parameters']
    require(isinstance(params, list), 'macrocell parameters must be a list')
    params = [atom(v) for v in params]
    require(len(params) == len(set(params)), 'duplicate macrocell parameter')
    cells, used_rows, used_pins = [], set(), set()
    for inst in instances:
        require(inst.parent == template.name and not inst.children and set(inst.fields) == set(params),
                'invalid PAL22RX8 macrocell instance')
        env = expanded(inst).fields
        require(all(type(v) is int for v in env.values()), 'macrocell parameters must be integers')
        cell = expanded(Block('cell', children=template.children), env)
        products = cell.one('product_terms')
        shape(products, ('enable', 'xor_term', 'sum'))
        terms = {}
        for key in ('enable', 'xor_term', 'sum'):
            args = call(products.fields[key], 'rows', 3)
            require(args[0] == symbol('logic'), 'products must use the logic array')
            terms[key] = array.product(*args[1:])
            require(terms[key].count == (8 if key == 'sum' else 1), 'invalid product count')
            occupied = set(range(terms[key].first_row, terms[key].first_row + terms[key].count))
            require(not occupied & used_rows, 'overlapping product rows')
            used_rows.update(occupied)
        first = terms['enable'].first_row
        require(first % 10 == 0 and terms['xor_term'].first_row == first + 1 and
                terms['sum'].first_row == first + 2, 'invalid XOR/data row layout')
        pin, index = 22 - first // 10, first // 10
        r = cell.one('register', 'state')
        shape(r, ('type', 'data', 'asynchronous_reset', 'asynchronous_preset', 'power_up'), ('clock',))
        expect(r, dict(type='d', data='xor(xor_term, sum)', asynchronous_reset='controls.reset',
                       asynchronous_preset='controls.preset', power_up='low'))
        ck = r.one('clock')
        shape(ck, ('source', 'edge'))
        expect(ck, dict(source='controls.clock', edge='rising'))
        data = Expr('call', (symbol('xor'), terms['xor_term'], terms['sum']))
        register = Register('state', data, FixedClock(1), 'd', reset, None, 'low')
        output = cell.one('output')
        shape(output, ('pin', 'source', 'enable'), ('setting',))
        expect(output, dict(pin=pin, source='not(mux(mode, state.q, xor(xor_term, sum)))', enable='enable'))
        require(pin not in used_pins, 'duplicate output pin')
        used_pins.add(pin)
        setting = output.one('setting', 'mode')
        shape(setting, ('fuses', 'registered', 'combinational'))
        expect(setting, dict(fuses=[3608 + index], registered=0, combinational=1))
        mode = Selector(tuple(setting.fields['fuses']), dict(registered=0, combinational=1))
        mux = Mux(mode, dict(registered=register, combinational=register.data))
        owners.claim(mode.positions, f'pin {pin} mode')
        fb = cell.one('feedback')
        shape(fb, ('registered', 'combinational'))
        expect(fb, dict(registered='not(state.q)', combinational=f'pin_level({pin})'))
        feedback_mux = Mux(mode, dict(registered='inverted(state.q)', combinational=f'pin_level({pin})'))
        feedback = Feedback(feedback_mux, index * 4 + 6, index * 4 + 7, pin)
        cells.append(dict(pin=pin, products=terms, register=register, mode=mode, output=mux, feedback=feedback))
    require(used_rows == set(range(80)) and used_pins == set(range(15, 23)), 'missing rows or outputs')
    owners.complete()
    cells.sort(key=lambda c: c['products']['enable'].first_row)
    return dict(name=device.name, architecture='pal22rx8', mnemonic=mnemonic, variants={mnemonic: ()},
                package=package, fuses=3616, array=array, sources=sources, cells=cells,
                preset=preset, reset=reset, fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result = []
    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))
    emit(9, text='')
    for group, cell in enumerate(model['cells'], 1):
        emit(14, group, 2, model['package'].number(cell['pin']))
        emit(14, group, 3, cell['mode'].positions[0])
        emit(3, group, 1, 10, 0, cell['products']['enable'].first_fuse)
        emit(20, group, 1, 10, 0, 5)
        emit(17, group, 2, text='Pin #')
        emit(7, group, 3)
        emit(4, group, text='Mode ')
        emit(5, group, 3, 0, 1, 1, 'x-')
        emit(10, group, 1)
        emit(7, group)
        emit(5, group, 0, 0, 1, 44, 'x-')
        emit(10, group, 1)
        emit(8, group, d=44)
    for group, key in ((9, 'preset'), (10, 'reset')):
        emit(3, group, 1, 1, 0, model[key].first_fuse)
        emit(7, group)
        emit(4, group, text='AP ' if key == 'preset' else 'AR ')
        emit(5, group, 0, 0, 1, 44, 'x-')
        emit(10, group, 1)
        emit(8, group, d=44)
    emit(2, text='')
    return result


def sections(model, options):
    from . import binary as dl
    AP = 5
    require(not options, 'PAL22RX8 has no option variants')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    cells, array = model['cells'], model['array']
    attr = bytearray(152)
    for offset, code, value in [(0, 'H', 1), (2, 'B', 12), (3, 'B', 24), (8, 'B', 24),
            (21, 'I', model['fuses']), (25, 'H', len(cells)), (27, 'B', len(cells)),
            (29, 'H', array.rows), (37, 'H', array.rows), (39, 'H', 2 * len(cells) + 3),
            (41, 'H', 25), (43, 'B', 1), (44, 'H', 3 * len(cells)), (49, 'B', 1)]:
        struct.pack_into('<' + code, attr, offset, value)
    attr[51:57] = bytes([dl.D, 0, 1, dl.D, 0, 1])
    result[3] = [bytes(attr)]
    result[4] = [dl.text_field(name, 20) + bytes([code]) for name, code in
                 [('oe', dl.OE), ('d', dl.D), ('ar', dl.AR), ('ap', AP)]]
    def pin(**values):
        result[6].append(dl.record(16, dl.PIN_FIELDS, values))
    def node(**values):
        result[7].append(dl.record(39, dl.NODE_FIELDS, values))
    def link(**values):
        result[10].append(dl.record(13, dl.LINK_FIELDS, values))
    for index, p in enumerate(model['sources']):
        values = dict(line=index + 1, pin=p, high=2 * index, low=2 * index + 1)
        if 15 <= p <= 22:
            mode = cells[22-p]['mode']
            pin(**values, kind=dl.FEEDBACK, value=mode.encode('combinational'), bits=1, fuse=mode.positions[0])
            pin(**values, kind=11, variant=dl.D)
        else:
            pin(**values, kind=dl.CLOCK if p == 1 else 0)
    pin(line=23, pin=12, kind=dl.GROUND)
    pin(line=24, pin=24, kind=dl.SUPPLY)
    for index, c in enumerate(cells):
        oe, data = 2 * index + 1, 2 * index + 2
        node(array=oe, pin=c['pin'], extension=dl.ARRAY,
             first=c['products']['enable'].first_fuse, width=array.columns, terms=1)
        node(array=oe, pin=c['pin'], extension=dl.OE, kind=dl.CONTROL, default=2)
        node(array=data, pin=c['pin'], extension=dl.ARRAY,
             first=c['products']['xor_term'].first_fuse, width=array.columns, terms=9, split=1)
        for function, choice in ((0, 'combinational'), (dl.D, 'registered')):
            node(array=data, pin=c['pin'], extension=function, kind=dl.NEGATIVE,
                 select=c['mode'].encode(choice), first=c['mode'].positions[0],
                 width=1, has_default=1, sharing=1, active=1)
    for resource, function, key in ((17, AP, 'preset'), (18, dl.AR, 'reset')):
        for c in cells:
            node(array=resource, pin=c['pin'], extension=function, kind=dl.CONTROL, default=3)
        node(array=resource, extension=dl.ARRAY, first=model[key].first_fuse, width=array.columns, terms=1)
    link(line=21, pin=1, extension=dl.CK, group=1, member=1, source_pin=1)
    for i, c in enumerate(cells):
        link(line=2*i+2, pin=c['pin'], extension=dl.D, group=1)
    for i, c in enumerate(cells):
        link(line=2*i+1, pin=c['pin'], extension=dl.OE, group=i+2, member=1, compiler_link=1)
        for function in (0, dl.D):
            link(line=2*i+2, pin=c['pin'], extension=function, group=i+2, compiler_link=1)
    for resource, function, first_group in ((17, AP, 10), (18, dl.AR, 18)):
        for i, c in enumerate(cells):
            link(line=resource, pin=c['pin'], extension=function, group=first_group+i, member=1, compiler_link=1)
            link(line=2*i+2, pin=c['pin'], extension=dl.D, group=first_group+i, compiler_link=1)
    result[8] = plot_program(model)
    return dl.package_sections(model, result)
