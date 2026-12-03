# SPDX-License-Identifier: BSD-2-Clause
"""Bidirectional single-product gates with shared direction controls."""
import re
import struct

from .hardware import Array, Feedback, FuseMap, Mux, Package, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, expanded, symbol


def compile_model(device):
    templates = device.all('macrocell_template')
    instances = device.all('macrocell')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell', 'macrocell_template')]))
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse',
              'inputs', 'outputs'), ('power', 'array', 'control_bank', 'pin_columns'))
    outputs = [7, 8, 9, 11, 12, 13, 14, 15, 16, 17, 18, 19]
    expect(d, dict(architecture='pls151', package='DIP20', pins=20, fuses=564,
                   default_fuse=0, inputs=list(range(1, 7)), outputs=outputs))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid mnemonic')
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    expect(power, dict(ground=10, supply=20))
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=15, columns=36, first_fuse=0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array('logic', 15, 36)
    owners = FuseMap(564)
    controls = []
    require(len(d.all('control_bank')) == 3, 'PLS151 requires three shared controls')
    for i in range(3):
        control = d.one('control_bank', f'bank{i}')
        shape(control, ('product', 'polarity'))
        expect(control, dict(product=f'product(logic, {14 - i})', polarity='active_low'))
        product = array.product(14 - i)
        owners.claim_range(product.first_fuse, 36, f'bank{i} control')
        controls.append(dict(product=product, polarity='active_low'))
    columns = {}
    mapping = d.one('pin_columns')
    shape(mapping, children=('pin',))
    inputs = d.fields['inputs']
    for p in mapping.children:
        shape(p, ('high', 'low'))
        require(p.name in inputs + outputs and p.name not in columns, 'invalid input pin')
        columns[p.name] = tuple(integer(p.fields[k], 0, 35, 'input column')
                                for k in ('high', 'low'))
    require(set(columns) == set(inputs + outputs) and
            sorted(c for pair in columns.values() for c in pair) == list(range(36)),
            'input columns must cover the AND plane exactly once')
    require(len(templates) == 1 and len(instances) == 12, 'invalid gate count')
    template, = templates
    shape(template, ('parameters',), ('product_terms', 'setting', 'output', 'feedback'))
    parameters = [atom(p) for p in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
    require(len(parameters) == len(set(parameters)), 'duplicate template parameter')
    cells = []
    for i, instance in enumerate(instances):
        require(instance.parent == template.name and not instance.children and
                set(instance.fields) == set(parameters), 'invalid gate instance')
        values = expanded(instance).fields
        require(all(type(v) is int for v in values.values()), 'gate parameters must be integers')
        cell = expanded(Block(template.kind, children=template.children), values)
        product = cell.one('product_terms')
        shape(product, ('sum',))
        require(call(product.fields['sum'], 'product', 2) == (symbol('logic'), i),
                'invalid gate product')
        terms = array.product(i)
        owners.claim_range(terms.first_fuse, 36, f'b{i} product')
        require(len(cell.all('setting')) == 2, 'unexpected gate selector')
        selectors = {}
        for name, first, choices in [('polarity', 540, dict(active_low=0, active_high=1)),
                                      ('direction', 552, dict(output=0, input=1))]:
            setting = cell.one('setting', name)
            shape(setting, ('fuses', *choices))
            expect(setting, dict(fuses=[first + i], **choices))
            selector = Selector((first + i,), choices)
            owners.claim(selector.positions, f'b{i} {name}')
            selectors[name] = selector
        output = cell.one('output')
        shape(output, ('pin', 'source', 'polarity', 'enable', 'disabled'))
        expect(output, dict(pin=outputs[i], source='sum', polarity='polarity',
                            enable=f'direction(inverted(control({i // 4})))', disabled='high_z'))
        feedback = cell.one('feedback')
        shape(feedback, ('source', 'high_column', 'low_column'))
        expect(feedback, dict(source=f'pin_level({outputs[i]})'))
        pair = feedback.fields['high_column'], feedback.fields['low_column']
        require(columns[outputs[i]] == pair, 'feedback columns must match the pad')
        cells.append(dict(pin=outputs[i], products=terms, bank=i // 4, **selectors,
                          enable=Mux(selectors['direction'],
                                     dict(output=symbol(f'inverted(control({i // 4}))'), input=symbol('low'))),
                          feedback=Feedback(feedback.fields['source'], *pair, outputs[i])))
    owners.complete()
    return dict(name=device.name, architecture='pls151', mnemonic=mnemonic,
                variants={mnemonic: ()}, package=Package('DIP20', 20, tuple(range(1, 21))),
                fuses=564, array=array, controls=controls, cells=cells, columns=columns,
                inputs=inputs, outputs=outputs, fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result, group = [], 0

    def emit(op, a=0, b=0, c=0, d=0, text=''):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))

    def begin(first):
        nonlocal group
        group += 1
        emit(3, a=1, b=1, d=first)

    def end():
        emit(10, a=1)
        emit(8)

    emit(1)
    begin(552)
    emit(4, text='*DIR')
    emit(6, c=1, d=12, text='A.')
    emit(14, a=0, b=540)
    emit(4, text='*POL')
    emit(6, c=1, d=12, text='LH')
    end()
    for title, rows in [('*T ', range(12)), ('*T D', [14, 13, 12])]:
        for index, row in enumerate(rows):
            begin(row * 36)
            label = f'{index:02d}' if title == '*T ' else str(2 - index)
            emit(4, text=f'{title}{label}*I')
            emit(6, c=2, d=12, text='0HL-')
            emit(4, text='*BI')
            emit(5, b=12, c=2, d=24, text='0HL-')
            end()
    group += 1
    emit(2)
    emit(9)
    for first, width in [(i * 36, 36) for i in range(15)] + [(540, 12), (552, 12)]:
        begin(first)
        emit(7)
        emit(5, c=1, d=width, text='x-')
        end()
    group += 1
    emit(2)
    return result


def sections(model, options):
    from . import binary as dl
    require(not options, 'PLS151 has no option variants')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    attr = bytearray(152)
    for off, code, value in [(0, 'H', 1), (2, 'B', 10), (3, 'B', 20), (8, 'B', 20),
                             (21, 'I', 564), (29, 'H', 15), (37, 'H', 15),
                             (39, 'H', 16), (41, 'H', 21), (43, 'B', 5), (44, 'H', 12)]:
        struct.pack_into('<' + code, attr, off, value)
    result[3] = [bytes(attr)]
    result[4] = [dl.text_field('oe', 20) + bytes([dl.OE])]
    for line, (pin, pair) in enumerate(model['columns'].items(), 1):
        values = dict(line=line, pin=pin, high=pair[0], low=pair[1])
        if pin in model['outputs']:
            cell = model['cells'][model['outputs'].index(pin)]
            values.update(kind=7, value=1, bits=1, fuse=cell['direction'].positions[0])
        result[6].append(dl.record(16, dl.PIN_FIELDS, values))
    for pin, kind in [(10, dl.GROUND), (20, dl.SUPPLY)]:
        result[6].append(dl.record(16, dl.PIN_FIELDS, dict(line=len(result[6]) + 1, pin=pin, kind=kind)))
    # Control resources precede data resources in the compiler interface.
    for bank in (2, 1, 0):
        resource = 3 - bank
        for cell in reversed(model['cells'][4 * bank:4 * bank + 4]):
            result[7].append(dl.record(39, dl.NODE_FIELDS,
                dict(array=resource, pin=cell['pin'], extension=dl.OE, kind=4, default=2)))
        result[7].append(dl.record(39, dl.NODE_FIELDS,
            dict(array=resource, extension=dl.ARRAY, kind=4,
                 first=model['controls'][bank]['product'].first_fuse, width=36, terms=1)))
    for index, cell in enumerate(model['cells'], 4):
        result[7].append(dl.record(39, dl.NODE_FIELDS,
            dict(array=index, pin=cell['pin'], extension=dl.ARRAY, kind=3,
                 first=cell['products'].first_fuse, width=36, terms=1)))
        for choice, kind in [('active_high', dl.NORMAL_OUTPUT), ('active_low', dl.INVERTED_OUTPUT)]:
            result[7].append(dl.record(39, dl.NODE_FIELDS,
                dict(array=index, pin=cell['pin'], kind=kind, select=cell['polarity'].encode(choice),
                     first=cell['polarity'].positions[0], width=1, has_default=1, active=1)))
    for group, cell in enumerate(reversed(model['cells']), 1):
        result[10].append(dl.record(13, dl.LINK_FIELDS,
            dict(line=3 - cell['bank'], pin=cell['pin'], extension=dl.OE,
                 group=group, member=1, compiler_link=1)))
        result[10].append(dl.record(13, dl.LINK_FIELDS,
            dict(line=4 + model['outputs'].index(cell['pin']), pin=cell['pin'],
                 group=group, compiler_link=1)))
    result[8] = plot_program(model)
    return result
