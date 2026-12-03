# SPDX-License-Identifier: BSD-2-Clause
"""Lower NAND address-decoder cells with independent pad and sum feedback."""
import re
import struct

from .hardware import Array, Feedback, FuseMap, Mux, Package, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, expanded, symbol


def compile_model(device):
    templates, instances = device.all('macrocell_template'), device.all('macrocell')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell', 'macrocell_template')]))
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse', 'inputs'),
          ('power', 'array', 'pin_columns'))
    expect(d, dict(architecture='pal18n8', package='DIP20', pins=20, fuses=304, default_fuse=0))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    expect(power, dict(ground=10, supply=20))
    inputs = d.fields['inputs']
    require(inputs == [1, 2, 3, 4, 5, 6, 7, 8, 9, 11], 'invalid dedicated input pins')
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=8, columns=36, first_fuse=0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array(a.name, a.fields['rows'], a.fields['columns'], **crosspoint.fields)
    owners = FuseMap(d.fields['fuses'])
    columns = d.one('pin_columns')
    shape(columns, children=('pin',))
    require(sorted(p.name for p in columns.children) == inputs, 'incomplete dedicated input columns')
    pin_columns = {}
    for p in columns.children:
        shape(p, ('high', 'low'))
        pin_columns[p.name] = tuple(integer(p.fields[k], 0, 35, 'input column') for k in ('high', 'low'))
    require(len(templates) == 1 and len(instances) == 8, 'PAL18N8 requires eight NAND cells')
    template = templates[0]
    shape(template, ('parameters',), ('product_terms', 'setting', 'output', 'feedback'))
    parameters = [atom(v) for v in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
    require(len(parameters) == len(set(parameters)), 'duplicate cell parameter')
    cells = []
    for instance in instances:
        require(instance.parent == template.name and not instance.children and
                set(instance.fields) == set(parameters), 'invalid NAND cell instance')
        env = expanded(instance).fields
        require(all(type(v) is int for v in env.values()), 'cell parameters must be integers')
        cell = expanded(Block(template.kind, children=template.children), env)
        products = cell.one('product_terms')
        shape(products, ('sum',))
        args = call(products.fields['sum'], 'rows', 3)
        require(args[0] == symbol('logic') and args[2] == 1, 'NAND cell requires one data product')
        terms = array.product(*args[1:])
        owners.claim_range(terms.first_fuse, array.columns, f'row {terms.first_row} data')
        selectors = {}
        for name, choices in [('feedback_source', dict(pad=0, sum=1)),
                              ('drive', dict(input=0, output=1))]:
            setting = cell.one('setting', name)
            shape(setting, ('fuses', *choices))
            expect(setting, choices)
            require(isinstance(setting.fields['fuses'], list) and len(setting.fields['fuses']) == 1,
                    'cell selector requires one fuse')
            selector = Selector(tuple(setting.fields['fuses']), choices)
            owners.claim(selector.positions, f'row {terms.first_row} {name}')
            selectors[name] = selector
        require(len(cell.all('setting')) == 2, 'unexpected NAND cell setting')
        output = cell.one('output')
        shape(output, ('pin', 'source', 'polarity', 'enable'))
        expect(output, dict(source='sum', polarity='active_low', enable='drive.output'))
        pin = integer(output.fields['pin'], 12, 19, 'output pin')
        feedback = cell.one('feedback')
        shape(feedback, ('source', 'pad', 'sum', 'high_column', 'low_column'))
        expect(feedback, dict(source='feedback_source', sum='sum'))
        require(call(feedback.fields['pad'], 'pin_level', 1) == (pin,), 'pad feedback requires its own output')
        high, low = [integer(feedback.fields[k], 0, 35, 'feedback column') for k in ('high_column', 'low_column')]
        require(pin not in pin_columns, 'duplicate output pin')
        pin_columns[pin] = high, low
        fb = Feedback(Mux(selectors['feedback_source'], dict(pad=feedback.fields['pad'], sum=terms)),
                      high, low, pin)
        cells.append(dict(pin=pin, products=terms, feedback=fb, drive=selectors['drive']))
    cells.sort(key=lambda c: c['products'].first_row)
    for index, cell in enumerate(cells):
        require(cell['pin'] == 19 - index and cell['products'].first_row == index,
                'NAND rows must follow descending output pins')
        require(cell['feedback'].source.selector.positions == (288 + index,) and
                cell['drive'].positions == (296 + index,), 'invalid NAND selector address')
    require(sorted(v for pair in pin_columns.values() for v in pair) == list(range(36)),
            'input and feedback columns overlap or are unassigned')
    owners.complete()
    return dict(name=device.name, architecture='pal18n8', mnemonic=mnemonic,
                variants={mnemonic: ()}, package=Package('DIP20', 20, tuple(range(1, 21))),
                array=array, fuses=d.fields['fuses'], inputs=inputs, columns=pin_columns,
                cells=cells, fuse_owners=owners.owners)


def sections(model, options):
    from . import binary as dl
    from .pal_simple import plot_program
    require(not options, 'PAL18N8 has no option variants')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    cells, array, columns = model['cells'], model['array'], model['columns']
    by_pin = {cell['pin']: cell for cell in cells}
    attr = bytearray(152)
    # expand_frame requires at least ten initial rows and grows as needed.
    for offset, code, value in [(0, 'H', 1), (2, 'B', 10), (3, 'B', 20), (8, 'B', 20),
                               (21, 'I', model['fuses']), (29, 'H', array.rows),
                               (37, 'H', max(10, array.rows)), (39, 'H', len(cells) + 1),
                               (41, 'H', len(columns) + 3), (43, 'B', 1), (44, 'H', len(cells))]:
        struct.pack_into('<' + code, attr, offset, value)
    result[3] = [bytes(attr)]
    result[4] = [dl.text_field('int', 20) + bytes([38])]
    for line, pin in enumerate(sorted([*columns, 10, 20]), 1):
        values = dict(line=line, pin=pin)
        if pin in columns:
            values.update(high=columns[pin][0], low=columns[pin][1])
        else:
            values['kind'] = dl.GROUND if pin == 10 else dl.SUPPLY
        if pin in by_pin:
            selector = by_pin[pin]['feedback'].source.selector
            values.update(bits=1, fuse=selector.positions[0])
            result[6].append(dl.record(16, dl.PIN_FIELDS, dict(values, kind=dl.FEEDBACK,
                             value=selector.encode('pad'))))
            # The compiler's .int value has the output's active-low
            # sense. Its swapped literals address the uninverted sum.
            result[6].append(dl.record(16, dl.PIN_FIELDS, dict(values, kind=11, extension=38,
                             high=columns[pin][1], low=columns[pin][0], value=selector.encode('sum'))))
        else:
            result[6].append(dl.record(16, dl.PIN_FIELDS, values))
    for number, cell in enumerate(cells, 1):
        common = dict(array=number, pin=cell['pin'], kind=dl.NEGATIVE)
        result[7].append(dl.record(39, dl.NODE_FIELDS, dict(common, extension=dl.ARRAY,
                         first=cell['products'].first_fuse, width=array.columns, terms=1)))
        result[7].append(dl.record(39, dl.NODE_FIELDS, dict(common, select=cell['drive'].encode('output'),
                         first=cell['drive'].positions[0], width=1, has_default=1, active=1)))
    result[8] = plot_program(model)
    end = result[8].pop()
    for index, cell in enumerate(cells):
        for label, selector in [('FB #', cell['feedback'].source.selector), ('OE #', cell['drive'])]:
            group = 9 + 2 * index + (label == 'OE #')
            def emit(op, a=0, b=0, c=0, d=0, text=' '):
                result[8].append(dl.text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))
            emit(14, 2, cell['pin'])
            emit(3, 1, 1, 0, selector.positions[0])
            emit(17, 2, text=label)
            emit(7)
            emit(5, 0, 0, 1, 1, 'x-')
            emit(10, 1)
            emit(8, d=1)
    result[8].append(end)
    return result
