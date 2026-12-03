# SPDX-License-Identifier: BSD-2-Clause
"""Lower four ECL product sums with complementary output pairs."""
import re
import struct

from .hardware import Array, FuseMap, Package
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, expanded, symbol


def compile_model(device):
    d = expanded(device)
    shape(Block(d.kind, d.name, fields=d.fields,
                children=[c for c in d.children if c.kind != 'sum']),
          ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse', 'inputs'),
          ('power', 'array', 'pin_columns', 'unused'))
    expect(d, dict(architecture='pal_ecl_complementary', package='PLCC28', pins=28,
                   fuses=2056, default_fuse=0))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    power = d.one('power')
    shape(power, ('negative_supply', 'supply'))
    expect(power, dict(negative_supply=14, supply=[7, 23, 28]))
    inputs = d.fields['inputs']
    require(isinstance(inputs, list) and all(type(p) is int for p in inputs) and len(inputs) == 16,
            'ECL complementary array requires sixteen input pins')
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=32, columns=32, first_fuse=512, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array(a.name, 32, 32, 512, **crosspoint.fields)
    owners = FuseMap(d.fields['fuses'])
    owners.claim_range(array.first_fuse, array.fuse_count, 'logic array')
    columns = d.one('pin_columns')
    shape(columns, children=('pin',))
    pin_columns = {}
    for p in columns.children:
        shape(p, ('high', 'low'))
        require(p.name in inputs and p.name not in pin_columns, 'invalid ECL input pin')
        pin_columns[p.name] = tuple(integer(p.fields[k], 0, 31, 'array column')
                                   for k in ('high', 'low'))
    require(set(pin_columns) == set(inputs) and
            sorted(v for pair in pin_columns.values() for v in pair) == list(range(32)),
            'ECL input columns overlap or are unassigned')
    cells, used_rows, output_pins = [], set(), []
    names = set()
    for cell in d.all('sum'):
        shape(Block(cell.kind, fields=cell.fields), ('products',))
        require(cell.parent is None and all(c.kind == 'output' for c in cell.children),
                'invalid ECL sum child')
        require(cell.name not in names, 'duplicate ECL sum')
        names.add(cell.name)
        args = call(cell.fields['products'], 'rows', 3)
        require(args[0] == symbol('logic'), 'products must use the logic array')
        terms = array.product(*args[1:])
        require(terms.count == 8 and terms.first_row % 8 == 0,
                'ECL complementary sums require eight aligned rows')
        rows = set(range(terms.first_row, terms.first_row + terms.count))
        require(not used_rows & rows, 'overlapping ECL product sums')
        used_rows.update(rows)
        outputs = []
        for output in cell.all('output'):
            shape(output, ('pin', 'source', 'polarity', 'enable'))
            expect(output, dict(source='sum', enable='always'))
            pin = integer(output.fields['pin'], 1, 28, 'output pin')
            outputs.append(dict(pin=pin, polarity=atom(output.fields['polarity'])))
            output_pins.append(pin)
        require(sorted(o['polarity'] for o in outputs) == ['active_high', 'active_low'],
                'each ECL sum requires one output of each polarity')
        outputs.sort(key=lambda o: o['polarity'])
        cells.append(dict(products=terms, outputs=outputs))
    require(used_rows == set(range(32)), 'missing ECL product sum')
    require(sorted(inputs + output_pins + [14, 7, 23, 28]) == list(range(1, 29)),
            'ECL logic and power pins must cover PLCC28 exactly once')
    cells.sort(key=lambda c: c['products'].first_row)
    unused = d.one('unused')
    shape(unused, ('fuses', 'value'))
    expect(unused, dict(value=0))
    require(isinstance(unused.fields['fuses'], list), 'unused fuse positions must be a list')
    owners.claim(unused.fields['fuses'], 'unused compatible map positions')
    owners.complete()
    return dict(name=device.name, architecture='pal_ecl_complementary', mnemonic=mnemonic,
                variants={mnemonic: ()}, package=Package('PLCC28', 28, tuple(range(1, 29))),
                fuses=2056, array=array, columns=pin_columns, cells=cells, power=power.fields,
                unused=unused.fields['fuses'], fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result = []

    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))

    emit(9, text='')
    for group, cell in enumerate(model['cells'], 1):
        terms = cell['products']
        emit(14, group, 2, cell['outputs'][0]['pin'])
        emit(14, group, 3, cell['outputs'][1]['pin'])
        emit(3, group, 1, terms.count, 0, terms.first_fuse)
        emit(20, group, 1, terms.count, 0, 2)
        emit(17, group, 2, 0, text='Pins #')
        emit(17, group, 3, 0, text='/')
        emit(7, group, 0)
        emit(5, group, 0, 0, 1, 32, 'x-')
        emit(10, group, 1)
        emit(8, group, 0, 0, 0, 32)
    unused = sorted(model['unused'])
    group = len(model['cells'])
    while unused:
        first = unused.pop(0)
        run = 1
        while unused and unused[0] == first + run and run < 32:
            unused.pop(0)
            run += 1
        group += 1
        emit(3, group, 1, 1, 0, first)
        emit(4, group, text='Unused ')
        emit(7, group, 0)
        emit(5, group, 0, 0, 1, run, 'x-')
        emit(10, group, 1)
        emit(8, group, 0, 0, 0, run)
    emit(2, text='')
    return result


def sections(model, options):
    from . import binary as dl
    require(not options, 'ECL complementary sums have no option variants')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    cells, array, columns = model['cells'], model['array'], model['columns']
    attr = bytearray(152)
    for offset, code, value in [(0, 'H', 1), (2, 'B', 14), (3, 'B', 28), (8, 'B', 28),
                                (21, 'I', model['fuses']), (29, 'H', array.rows),
                                (37, 'H', array.rows), (39, 'H', len(cells) + 1),
                                (41, 'H', len(columns) + 5), (43, 'B', 1)]:
        struct.pack_into('<' + code, attr, offset, value)
    result[3] = [bytes(attr)]
    sources = sorted(columns, key=lambda p: columns[p][0])
    for line, pin in enumerate(sources + [14, 7, 23, 28], 1):
        values = dict(line=line, pin=pin)
        if pin in columns:
            values.update(high=columns[pin][0], low=columns[pin][1])
        else:
            values['kind'] = 4 if pin == 14 else dl.SUPPLY
        result[6].append(dl.record(16, dl.PIN_FIELDS, values))
    for number, cell in enumerate(cells, 1):
        terms = cell['products']
        result[7].append(dl.record(39, dl.NODE_FIELDS,
            dict(array=number, extension=dl.ARRAY, kind=dl.NEGATIVE, first=terms.first_fuse,
                 width=array.columns, terms=terms.count)))
        for output in cell['outputs']:
            result[7].append(dl.record(39, dl.NODE_FIELDS,
                dict(array=number, pin=output['pin'], has_default=1, active=1,
                     kind=dl.POSITIVE if output['polarity'] == 'active_high' else dl.NEGATIVE)))
    result[8] = plot_program(model)
    return result
