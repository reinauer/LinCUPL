# SPDX-License-Identifier: BSD-2-Clause
"""Lower RA8 and RA10 asynchronous registers, bypass paths and pad feedback."""
import re
import struct

from .hardware import Array, Feedback, FixedClock, FuseMap, Package, Register, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, Expr, expanded, symbol


MNEMONICS = ('p20ra10', 'p20ra10lcc', 'p20ra10slcc', 'p20ra10mlcc', 'g20ra10', 'g20ra10lcc')


def compile_model(device):
    templates, instances = device.all('macrocell_template'), device.all('macrocell')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell', 'macrocell_template')]))
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse',
              'inputs', 'outputs'), ('power', 'array', 'pin_columns', 'pin_map', 'signature', 'preload'))
    architecture = atom(d.fields['architecture'])
    require(architecture in ('ra8', 'ra10'), 'unsupported asynchronous PAL architecture')
    cells_count = 8 if architecture == 'ra8' else 10
    pins = 2 * cells_count + 4
    ground, output_enable = pins // 2, pins // 2 + 1
    first_output, last_output = output_enable + 1, pins - 1
    rows, columns = 8 * cells_count, 4 * cells_count
    expect(d, dict(default_fuse=0, inputs=[*range(1, ground), output_enable],
                   outputs=list(range(first_output, pins))))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    if atom(d.fields['package']) == f'DIP{pins}':
        require(d.fields['pins'] == pins and not d.all('pin_map'), 'invalid reference package')
        package = Package(f'DIP{pins}', pins, tuple(range(1, pins + 1)))
    else:
        require(cells_count == 10, 'RA8 supports the reference DIP20 package')
        expect(d, dict(package='PLCC28', pins=28))
        p = d.one('pin_map')
        shape(p, ('physical', 'unconnected'))
        require(isinstance(p.fields['physical'], list) and len(p.fields['physical']) == 24 and
                isinstance(p.fields['unconnected'], list), 'invalid package pin map')
        package = Package('PLCC28', 28, tuple(p.fields['physical']), tuple(p.fields['unconnected']), drawing=4)
    shape(d.one('power'), ('ground', 'supply'))
    expect(d.one('power'), dict(ground=ground, supply=pins))
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=rows, columns=columns, first_fuse=0, address_order='row_major'))
    shape(a.one('crosspoint'), ('connected', 'disconnected'))
    expect(a.one('crosspoint'), dict(connected=0, disconnected=1))
    array = Array('logic', rows, columns)
    nfuses = integer(d.fields['fuses'], 1, 65535, 'fuse count')
    owners = FuseMap(nfuses)
    owners.claim_range(0, array.fuse_count, 'logic array')
    signature = d.one('signature')
    shape(signature, ('first_fuse', 'bits', 'byte_order', 'bit_order', 'default_bit'))
    expect(signature, dict(byte_order='text_order', bit_order='most_significant_first', default_bit=0))
    require((signature.fields['first_fuse'], signature.fields['bits'], nfuses) in
            (((0, 0, 2056),) if cells_count == 8 else ((0, 0, 3210), (3210, 64, 3274))),
            'unsupported asynchronous PAL signature geometry')
    if signature.fields['bits']:
        owners.claim_range(signature.fields['first_fuse'], signature.fields['bits'], 'signature')
    preload = d.one('preload')
    shape(preload, ('pin', 'active_level', 'output_disable_pin', 'output_disable_level', 'data'))
    expect(preload, dict(pin=1, active_level=0, output_disable_pin=output_enable, output_disable_level=1,
                         data='not(pin_level(output.pin))'))
    pc = d.one('pin_columns')
    shape(pc, ('sources',))
    sources = pc.fields['sources']
    expected = [p for pair in zip(range(2, ground), range(last_output, output_enable, -1)) for p in pair]
    require(sources == expected, 'invalid asynchronous PAL input and physical feedback columns')
    require(len(templates) == 1 and len(instances) == cells_count,
            'asynchronous PAL requires one template and the specified cells')
    template = templates[0]
    shape(template, ('parameters',), ('product_terms', 'register', 'bypass', 'output', 'feedback'))
    params = expanded(Block('parameters', fields=template.fields)).fields['parameters']
    require(isinstance(params, list), 'macrocell parameters must be a list')
    params = [atom(v) for v in params]
    require(len(params) == len(set(params)), 'duplicate macrocell parameter')
    cells, used_rows, used_pins = [], set(), set()
    for inst in instances:
        require(inst.parent == template.name and not inst.children and set(inst.fields) == set(params),
                'invalid RA10 macrocell instance')
        env = expanded(inst).fields
        require(all(type(v) is int for v in env.values()), 'macrocell parameters must be integers')
        cell = expanded(Block('cell', children=template.children), env)
        products = cell.one('product_terms')
        shape(products, ('enable', 'clock', 'reset', 'preset', 'sum'))
        terms = {}
        for key in ('enable', 'clock', 'reset', 'preset', 'sum'):
            args = call(products.fields[key], 'rows', 3)
            require(args[0] == symbol('logic'), 'products must use the logic array')
            terms[key] = array.product(*args[1:])
            require(terms[key].count == (4 if key == 'sum' else 1), 'invalid RA10 product count')
            occupied = set(range(terms[key].first_row, terms[key].first_row + terms[key].count))
            require(not occupied & used_rows, 'overlapping product rows')
            used_rows.update(occupied)
        first = terms['enable'].first_row
        require(first % 8 == 0 and all(terms[key].first_row == first + offset
                for key, offset in (('clock', 1), ('reset', 2), ('preset', 3), ('sum', 4))),
                'invalid asynchronous PAL control/data row layout')
        pin, index = last_output - first // 8, first // 8
        r = cell.one('register', 'state')
        shape(r, ('type', 'data', 'asynchronous_reset', 'asynchronous_preset', 'power_up'), ('clock',))
        expect(r, dict(type='d', data='xor(sum, polarity)', asynchronous_reset='reset',
                       asynchronous_preset='preset', power_up='low'))
        ck = r.one('clock')
        shape(ck, ('source', 'edge'))
        expect(ck, dict(source='clock', edge='rising'))
        bypass = cell.one('bypass')
        shape(bypass, ('when', 'source', 'state_after'))
        expect(bypass, dict(when='all(reset, preset)', source='xor(sum, polarity)', state_after='unknown'))
        output = cell.one('output')
        shape(output, ('pin', 'source', 'enable'), ('setting',))
        expect(output, dict(pin=pin, source='not(mux(bypass.when, bypass.source, state.q))', enable=f'all(enable, low({output_enable}))'))
        require(pin not in used_pins, 'duplicate output pin')
        used_pins.add(pin)
        setting = output.one('setting', 'polarity')
        shape(setting, ('fuses', 'normal', 'inverted'))
        expect(setting, dict(fuses=[array.fuse_count + index], normal=1, inverted=0))
        polarity = Selector(tuple(setting.fields['fuses']), dict(normal=1, inverted=0))
        owners.claim(polarity.positions, f'pin {pin} polarity')
        data = Expr('call', (symbol('xor'), terms['sum'], polarity))
        register = Register('state', data, FixedClock(terms['clock']), 'd', terms['reset'], None, 'low',
                            asynchronous_preset=terms['preset'])
        fb = cell.one('feedback')
        shape(fb, ('source',))
        expect(fb, dict(source=f'pin_level({pin})'))
        feedback = Feedback(pin, index * 4 + 2, index * 4 + 3, pin)
        cells.append(dict(pin=pin, products=terms, register=register, preset=terms['preset'],
                          polarity=polarity, feedback=feedback,
                          bypass=Expr('call', (symbol('all'), terms['reset'], terms['preset']))))
    require(used_rows == set(range(rows)) and used_pins == set(range(first_output, pins)), 'missing asynchronous PAL rows or outputs')
    owners.complete()
    cells.sort(key=lambda c: c['products']['enable'].first_row)
    return dict(name=device.name, architecture=architecture, mnemonic=mnemonic, variants={mnemonic: ()},
                package=package, fuses=nfuses, array=array, sources=sources, cells=cells,
                signature=signature.fields, ground=ground, output_enable=output_enable,
                fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result = []
    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))
    emit(9, text='')
    for group, cell in enumerate(model['cells'], 1):
        emit(14, group, 2, model['package'].number(cell['pin']))
        emit(14, group, 3, cell['polarity'].positions[0])
        emit(3, group, 1, 8, 0, cell['products']['enable'].first_fuse)
        emit(20, group, 1, 8, 0, 5)
        emit(17, group, 2, text='Pin #')
        emit(7, group, 3)
        emit(4, group, text='Pol ')
        emit(5, group, 3, 0, 1, 1, 'x-')
        emit(10, group, 1)
        emit(7, group)
        emit(5, group, 0, 0, 1, model['array'].columns, 'x-')
        emit(10, group, 1)
        emit(8, group, d=model['array'].columns)
    if model['signature']['bits']:
        emit(3, 11, 1, 8, 0, model['signature']['first_fuse'])
        emit(7, 11)
        emit(4, 11, text='Sig ')
        emit(5, 11, 0, 0, 1, 8, 'x-')
        emit(10, 11, 1)
        emit(8, 11, d=8)
    emit(2, text='')
    return result


def sections(model, options):
    from . import binary as dl
    # Asynchronous D, preload and global OE use distinct ABI functions.
    D_ASYNC, AP, GLOBAL_OE = 21, 5, 20
    ra8 = model['architecture'] == 'ra8'
    # Both families preload raw Q from the inverted physical pad.
    preload_function, preload_kind = 25, 17
    require(not options, 'asynchronous PAL has no option variants')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    cells, array, sig = model['cells'], model['array'], model['signature']
    pins, count = len(model['package'].physical), len(cells)
    output_enable, ground = model['output_enable'], model['ground']
    attr = bytearray(152)
    for offset, code, value in [(0, 'H', 1), (2, 'B', ground), (3, 'B', pins), (8, 'B', pins),
            (21, 'I', model['fuses']), (25, 'H', len(cells)), (27, 'B', len(cells)),
            (29, 'H', array.rows), (37, 'H', array.rows), (39, 'H', 5 * len(cells) + 1),
            (41, 'H', pins + 1), (43, 'B', 1), (44, 'H', 3 * len(cells)),
            (46, 'B', 3), (47, 'B', 2), (49, 'B', 1),
            (61, 'B', sig['bits']), (62, 'I', sig['first_fuse'])]:
        struct.pack_into('<' + code, attr, offset, value)
    attr[51:57] = bytes([D_ASYNC, 0, 1, D_ASYNC, 0, 1])
    result[3] = [bytes(attr)]
    result[4] = [dl.text_field(name, 20) + bytes([code]) for name, code in
                 [('oe', dl.OE), ('d', D_ASYNC), ('ar', dl.AR), ('ap', AP), ('ck', dl.CK), ('io', dl.IO)]]
    def pin(**values):
        result[6].append(dl.record(16, dl.PIN_FIELDS, values))
    def node(**values):
        result[7].append(dl.record(39, dl.NODE_FIELDS, values))
    def link(**values):
        result[10].append(dl.record(13, dl.LINK_FIELDS, values))
    pin(line=1, pin=1, kind=preload_kind)
    for index, p in enumerate(model['sources']):
        values = dict(line=index + 2, pin=p, kind=dl.INPUT if index % 2 == 0 else dl.COMBINATIONAL,
                      high=2 * index, low=2 * index + 1)
        pin(**values)
        if index % 2:
            pin(**values, extension=dl.IO, variant=dl.D)
    pin(line=pins - 2, pin=output_enable, kind=9)
    pin(line=pins - 1, pin=ground, kind=dl.GROUND)
    pin(line=pins, pin=pins, kind=dl.SUPPLY)
    for index, c in enumerate(cells):
        for offset, key, function, default in ((1, 'enable', dl.OE, 2), (2, 'clock', dl.CK, 3),
                (3, 'preset', AP, 9), (4, 'reset', dl.AR, 9)):
            number, terms = 5 * index + offset, c['products'][key]
            node(array=number, pin=c['pin'], extension=dl.ARRAY, kind=dl.CONTROL,
                 first=terms.first_fuse, width=array.columns, terms=terms.count)
            node(array=number, pin=c['pin'], extension=function, kind=dl.CONTROL, default=default)
        number, terms = 5 * index + 5, c['products']['sum']
        node(array=number, pin=c['pin'], extension=dl.ARRAY, kind=dl.NEGATIVE,
             first=terms.first_fuse, width=array.columns, terms=terms.count)
        for function in (0, D_ASYNC):
            for kind, choice in ((dl.INVERTED_OUTPUT, 'inverted'), (dl.NORMAL_OUTPUT, 'normal')):
                node(array=number, pin=c['pin'], extension=function, kind=kind,
                     select=c['polarity'].encode(choice), first=c['polarity'].positions[0],
                     width=1, has_default=1, sharing=1, active=1)
    control_group = (2 if ra8 else 3) * count + 1
    for offset, function, first_group, destinations in ((1, dl.OE, 1, (D_ASYNC, 0)),
            (2, dl.CK, count + 1, (D_ASYNC,)), (3, AP, control_group, (D_ASYNC, 0)),
            (4, dl.AR, control_group + count, (D_ASYNC, 0))):
        for index, c in enumerate(cells):
            group = first_group + index
            link(line=5 * index + offset, pin=c['pin'], extension=function, group=group, member=1, compiler_link=1)
            for dest in destinations:
                link(line=5 * index + 5, pin=c['pin'], extension=dest, group=group, compiler_link=1)
    for p, line, function, group, destinations in ((1, 1, preload_function, control_group + 2 * count, (D_ASYNC,)),
            (output_enable, pins - 2, GLOBAL_OE, control_group + 2 * count + 1, (D_ASYNC, 0))):
        link(line=line, pin=p, extension=function, group=group, member=1, source_pin=1)
        for index, c in enumerate(cells):
            for dest in destinations:
                link(line=5 * index + 5, pin=c['pin'], extension=dest, group=group)
    # RA10 carries an empty terminal connection record.
    if not ra8:
        link()
    result[8] = plot_program(model)
    if sig['bits']:
        result[9] = [struct.pack('<IIB', sig['first_fuse'], sig['first_fuse'] + sig['bits'] - 1, sig['default_bit'])]
    return dl.package_sections(model, result)
