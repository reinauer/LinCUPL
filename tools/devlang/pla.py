# SPDX-License-Identifier: BSD-2-Clause
"""Shared product arrays with programmable sums and output polarity."""
import re
import struct

from .hardware import Array, FuseMap, Package, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, expanded, symbol


def compile_model(device):
    templates, instances = device.all('macrocell_template'), device.all('macrocell')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell', 'macrocell_template')]))
    architecture = atom(d.fields['architecture'])
    require(architecture in ('pls100', 'pls153', 'pls161', 'pls173'),
            'unsupported PLA architecture')
    io = architecture in ('pls153', 'pls173')
    large = architecture in ('pls161', 'pls173')
    npins = 24 if large else 20 if io else 28
    rows = 32 if io else 48
    width = (44 if large else 36) if io else (24 if large else 32)
    outputs = (list(range(23, 13, -1)) if large else
               [19, 18, 17, 16, 15, 14, 13, 12, 11, 9]) if io else (
               [16, 15, 14, 13, 11, 10, 9, 8] if large else
               [18, 17, 16, 15, 13, 12, 11, 10])
    inputs = (list(range(1, 12)) + [13] if large else list(range(1, 9))) if io else (
              list(range(7, 1, -1)) + list(range(23, 17, -1)) if large else
              list(range(9, 1, -1)) + list(range(27, 19, -1)))
    enable_pin = None if io else 17 if large else 19
    shape(Block(d.kind, d.name, fields=d.fields,
                children=[c for c in d.children if c.kind != 'array']),
          ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse',
              'inputs', 'outputs', 'global_enable'),
          ('power', 'pin_columns', 'pin_map') + (() if io else ('programming',)))
    expect(d, dict(default_fuse=0,
                   global_enable='none' if io else f'inverted(pin({enable_pin}))'))
    require(d.fields['inputs'] == inputs and d.fields['outputs'] == outputs,
            'invalid PLA pin allocation')
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid mnemonic')
    power = d.one('power'); shape(power, ('ground', 'supply'))
    expect(power, dict(ground=npins // 2, supply=npins))
    if not io:
        programming = d.one('programming'); shape(programming, ('enable',))
        expect(programming, dict(enable='pin(1)'))
    mapping = d.all('pin_map')
    if mapping:
        require(architecture == 'pls173', 'unsupported PLA package map')
        expect(d, dict(package='PLCC28', pins=28))
        shape(mapping[0], ('physical', 'unconnected'))
        expect(mapping[0], dict(
            physical=[1, 2, 3, 4, 6, 7, 8, 9, 10, 12, 13, 14,
                      15, 16, 17, 18, 20, 21, 22, 23, 24, 26, 27, 28],
            unconnected=[5, 11, 19, 25]))
        package = Package('PLCC28', 28, tuple(mapping[0].fields['physical']),
                          tuple(mapping[0].fields['unconnected']), drawing=4)
    else:
        expect(d, dict(package=f'DIP{npins}', pins=npins))
        package = Package(f'DIP{npins}', npins, tuple(range(1, npins + 1)))
    require(len(d.all('array')) == (2 if io else 1), 'unexpected PLA arrays')
    logic = d.one('array', 'logic')
    shape(logic, ('rows', 'first_fuse', 'address_order'), ('and_plane', 'or_plane', 'crosspoint'))
    expect(logic, dict(rows=rows, first_fuse=0, address_order='row_major'))
    for kind, columns in [('and_plane', width), ('or_plane', len(outputs))]:
        plane = logic.one(kind); shape(plane, ('columns',)); expect(plane, dict(columns=columns))
    crosspoint = logic.one('crosspoint'); shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    # One physical row interleaves its AND literals and programmable OR links.
    array = Array('logic', rows, width + len(outputs))
    owners = FuseMap(d.fields['fuses'])
    for row in range(rows):
        first = array.product(row).first_fuse
        owners.claim_range(first, width, f'logic[{row}].and')
        owners.claim_range(first + width, len(outputs), f'logic[{row}].or')
    enables = None
    if io:
        enable = d.one('array', 'enables')
        shape(enable, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
        expect(enable, dict(rows=len(outputs), columns=width, first_fuse=array.fuse_count,
                            address_order='row_major'))
        cp = enable.one('crosspoint'); shape(cp, ('connected', 'disconnected'))
        expect(cp, dict(connected=0, disconnected=1))
        enables = Array('enables', len(outputs), width, array.fuse_count)
        owners.claim_range(enables.first_fuse, enables.fuse_count, 'enable products')
    mapping = d.one('pin_columns'); shape(mapping, children=('pin',))
    columns = {}
    for p in mapping.children:
        shape(p, ('high', 'low'))
        require(type(p.name) is int and p.name not in columns, 'duplicate input pin')
        columns[p.name] = tuple(integer(p.fields[k], 0, width - 1, 'input column') for k in ('high', 'low'))
    require(set(columns) == set(inputs + (outputs if io else [])) and
            sorted(c for pair in columns.values() for c in pair) == list(range(width)),
            'input columns must cover the AND plane exactly once')
    require(len(templates) == 1 and len(instances) == len(outputs), 'invalid PLA macrocells')
    template = templates[0]
    shape(template, ('parameters',), ('product_terms', 'setting', 'output', 'feedback'))
    parameters = [atom(p) for p in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
    require(len(parameters) == len(set(parameters)), 'duplicate template parameter')
    cells = []
    for index, instance in enumerate(instances):
        require(instance.parent == template.name and not instance.children and
                set(instance.fields) == set(parameters), 'invalid macrocell instance')
        values = expanded(instance).fields
        require(all(type(v) is int for v in values.values()), 'invalid macrocell parameters')
        cell = expanded(Block(template.kind, children=template.children), values)
        products = cell.one('product_terms')
        shape(products, ('sum', 'output_enable') if io else ('sum',))
        require(call(products.fields['sum'], 'routed', 2) == (symbol('logic'), index),
                'sum must use its programmable OR column')
        enable = None
        if io:
            require(call(products.fields['output_enable'], 'product', 2) ==
                    (symbol('enables'), len(outputs) - 1 - index), 'invalid enable product')
            enable = enables.product(len(outputs) - 1 - index)
        setting = cell.one('setting', 'polarity')
        require(len(cell.all('setting')) == 1, 'unexpected cell selector')
        shape(setting, ('fuses', 'active_high', 'active_low'))
        first = array.fuse_count + (enables.fuse_count if enables else 0)
        expect(setting, dict(fuses=[first + index], active_high=0, active_low=1))
        selector = Selector(tuple(setting.fields['fuses']), dict(active_high=0, active_low=1))
        owners.claim(selector.positions, f'{instance.name}.polarity')
        output = cell.one('output'); shape(output, ('pin', 'source', 'polarity', 'enable'))
        expect(output, dict(pin=outputs[index], source='sum', polarity='polarity',
                            enable='output_enable' if io else 'device.global_enable'))
        feedback = cell.one('feedback'); shape(feedback, ('source',))
        expect(feedback, dict(source=f'pin_level({outputs[index]})' if io else 'none'))
        cells.append(dict(pin=outputs[index], or_column=index, polarity=selector, enable=enable))
    owners.complete()
    return dict(name=device.name, architecture=architecture, mnemonic=mnemonic,
                variants={mnemonic: ()}, package=package,
                fuses=d.fields['fuses'], default_fuse=0, inputs=inputs, outputs=outputs,
                columns=columns, input_width=width, array=array, enables=enables, cells=cells,
                global_enable=enable_pin, programming_enable=None if io else 1,
                ground=npins // 2, supply=npins,
                fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result, group = [], 0
    def emit(op, a=0, b=0, c=0, d=0, text=''):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))
    def begin(first):
        nonlocal group
        group += 1
        emit(3, a=1, b=1, c=0, d=first)
    def end():
        emit(10, a=1)
        emit(8)
    io = model['enables'] is not None
    array, width, outputs = model['array'], model['input_width'], len(model['cells'])
    polarity = model['cells'][0]['polarity'].positions[0]
    # H/L and readable fuse plots share only the numbered hardware resources.
    emit(1)
    begin(polarity)
    emit(4, text='*POL' if io else '*A')
    emit(5 if io else 6, c=1, d=outputs, text='HL')
    end()
    for row in range(array.rows):
        begin(array.product(row).first_fuse)
        emit(4, text=f'*P {row:02d}*I')
        emit(6, c=2, d=len(model['inputs']) * 2 if io else width, text='0HL-')
        if io:
            emit(4, text='*BI')
            emit(6, b=len(model['inputs']) * 2, c=2, d=outputs * 2, text='0HL-')
        emit(4, text='*BO' if io else '*F')
        emit(5 if io else 6, b=width, c=1, d=outputs, text='A.')
        end()
    if io:
        for row in reversed(range(outputs)):
            begin(model['enables'].product(row).first_fuse)
            emit(4, text=f'*P D{row}*I')
            emit(6, c=2, d=len(model['inputs']) * 2, text='0HL-')
            emit(4, text='*BI')
            emit(6, b=len(model['inputs']) * 2, c=2, d=outputs * 2, text='0HL-')
            end()
    group += 1
    emit(2)
    emit(9)
    for a in [array] + ([model['enables']] if io else []):
        for row in range(a.rows):
            begin(a.product(row).first_fuse)
            emit(7)
            emit(5, c=1, d=a.columns, text='x-')
            end()
    begin(polarity)
    emit(7)
    emit(5, c=1, d=outputs, text='x-')
    end()
    group += 1
    emit(2)
    return result


def sections(model, options):
    from . import binary as dl
    require(not options, 'PLA options use distinct descriptions')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    cells, array, enables = model['cells'], model['array'], model['enables']
    width, count, npins = model['input_width'], len(cells), model['package'].pins
    io = enables is not None
    package = model['package']
    physical = package.number
    attr = bytearray(152)
    for offset, code, value in [(0,'H',1), (2,'B',physical(model['ground'])), (3,'B',physical(model['supply'])),
            (8,'H',npins), (11,'B',package.drawing),
            (17,'B',3), (21,'I',model['fuses']), (29,'H',array.rows + (count if io else 0)),
            (37,'H',array.rows + (count if io else 0)), (39,'H',count + 2 if io else 2),
            (41,'H',len(model['columns']) + (3 if io else 4) + len(package.unconnected)), (43,'B',5), (44,'H',count if io else 0)]:
        struct.pack_into('<'+code, attr, offset, value)
    result[3] = [bytes(attr)]
    if io: result[4] = [dl.text_field('oe',20) + bytes([dl.OE])]
    def pin(**values):
        values['pin'] = physical(values['pin'])
        result[6].append(dl.record(16, dl.PIN_FIELDS, values))
    def node(**values):
        if 'pin' in values:
            values['pin'] = physical(values['pin'])
        result[7].append(dl.record(39, dl.NODE_FIELDS, values))
    def link(**values):
        values['pin'] = physical(values['pin'])
        result[10].append(dl.record(13, dl.LINK_FIELDS, values))
    for number, (high,low) in model['columns'].items():
        pin(line=len(result[6])+1,pin=number,kind=dl.FEEDBACK if number in model['outputs'] else 0,
            high=high,low=low)
    if not io: pin(line=len(result[6])+1,pin=model['global_enable'],kind=9)
    pin(line=len(result[6])+1,pin=model['ground'],kind=dl.GROUND)
    pin(line=len(result[6])+1,pin=model['supply'],kind=dl.SUPPLY)
    for number in package.unconnected:
        result[6].append(dl.record(16, dl.PIN_FIELDS,
                                  dict(line=len(result[6]) + 1, pin=number, kind=19)))
    shared = count + 1 if io else 1
    if io:
        for index, cell in enumerate(reversed(cells),1):
            node(array=index,pin=cell['pin'],extension=dl.ARRAY,kind=dl.CONTROL,
                 first=cell['enable'].first_fuse,width=width,terms=1)
            node(array=index,pin=cell['pin'],extension=dl.OE,kind=dl.CONTROL,default=2)
    for cell in cells:
        for inverted in (0,1):
            node(array=shared,pin=cell['pin'],kind=dl.INVERTED_OUTPUT if inverted else dl.NORMAL_OUTPUT,
                 select=inverted,first=cell['polarity'].positions[0],or_first=width+cell['or_column'],
                 width=1,has_default=int(io),active=1)
    node(array=shared,extension=dl.ARRAY,kind=3,width=width,or_width=count,terms=array.rows)
    if not io:
        link(line=len(model['columns'])+1,pin=model['global_enable'],extension=dl.OE_TERM,
             member=1,source_pin=1)
    for index,cell in enumerate(cells,1):
        link(line=shared,pin=cell['pin'],group=index if io else 0,compiler_link=int(io))
        if io:
            link(line=count+1-index,pin=cell['pin'],extension=dl.OE,group=index,member=1,compiler_link=1)
    result[8] = plot_program(model)
    return result
