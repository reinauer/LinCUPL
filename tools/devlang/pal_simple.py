# SPDX-License-Identifier: BSD-2-Clause
"""Lower fixed and selectable-polarity sums without feedback or enables."""
import re
import struct

from .hardware import Array, FuseMap, Package, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, expanded, symbol


NOT_CONNECTED = 19


def compile_model(device):
    templates, instances = device.all('macrocell_template'), device.all('macrocell')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell', 'macrocell_template')]))
    d.fields.setdefault('reference_pins', 20)
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'reference_pins', 'fuses', 'default_fuse',
              'inputs', 'outputs', 'output_polarity'), ('power', 'array', 'pin_columns', 'pin_map'))
    architecture = atom(d.fields['architecture'])
    require(architecture in ('pal_simple', 'pal_polarity'), 'unsupported simple PAL architecture')
    programmable = architecture == 'pal_polarity'
    expect(d, dict(default_fuse=0))
    npins = integer(d.fields['reference_pins'], 20, 24, 'reference package pins')
    require(npins == 20 or npins == 24 and programmable, 'unsupported simple PAL package')
    package_name = atom(d.fields['package'])
    require((npins, package_name, d.fields['pins']) in
            ((20, 'DIP20', 20), (24, 'DIP24', 24), (24, 'LCC28', 28)),
            'unsupported simple PAL package')
    mapping = d.all('pin_map')
    if mapping:
        shape(mapping[0], ('physical', 'unconnected', 'ground', 'supply'))
        require(all(isinstance(v, list) for v in mapping[0].fields.values()) and
                len(mapping[0].fields['physical']) == npins, 'incomplete reference pin map')
        package = Package(package_name, d.fields['pins'],
                          **{k: tuple(v) for k, v in mapping[0].fields.items()},
                          drawing=4 if package_name == 'LCC28' else 0)
    else:
        require(d.fields['pins'] == npins, 'package requires a pin map')
        package = Package(package_name, npins, tuple(range(1, npins + 1)))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    polarity = atom(d.fields['output_polarity'])
    require(polarity == 'selectable' if programmable else polarity in ('active_low', 'active_high'),
            'unsupported output polarity')
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    ground, supply = npins // 2, npins
    expect(power, dict(ground=ground, supply=supply))
    inputs, outputs = d.fields['inputs'], d.fields['outputs']
    require(isinstance(inputs, list) and isinstance(outputs, list), 'logic pins must be lists')
    require(all(type(p) is int for p in inputs + outputs) and
            sorted(inputs + outputs + [ground, supply]) == list(range(1, npins + 1)),
            'logic and power pins must cover the package exactly once')
    require(len(inputs) in ((10, 12, 14, 16) if npins == 20 else (12, 14, 16, 18, 20)),
            'unsupported simple PAL input count')
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    rows = 16 if npins == 20 or len(inputs) == 20 else 20
    expect(a, dict(rows=rows, columns=2 * len(inputs), first_fuse=0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array(a.name, a.fields['rows'], a.fields['columns'], **crosspoint.fields)
    nfuses = integer(d.fields['fuses'], 1, 65535, 'fuse count')
    owners = FuseMap(nfuses)
    owners.claim_range(array.first_fuse, array.fuse_count, 'logic array')
    columns = d.one('pin_columns')
    shape(columns, children=('pin',))
    require(sorted(p.name for p in columns.children) == sorted(inputs),
            'input column map must cover the logic inputs')
    pin_columns = {}
    for p in columns.children:
        shape(p, ('high', 'low'))
        pin_columns[p.name] = tuple(integer(p.fields[k], 0, array.columns - 1, 'input column')
                                   for k in ('high', 'low'))
    require(sorted(v for pair in pin_columns.values() for v in pair) == list(range(array.columns)),
            'input columns overlap or are unassigned')
    require(len(templates) == 1 and len(instances) == len(outputs),
            'simple PAL requires a template and one cell per output')
    template = templates[0]
    shape(template, ('parameters',), ('product_terms', 'output', 'setting') if programmable
          else ('product_terms', 'output'))
    parameters = [atom(v) for v in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
    require(len(set(parameters)) == len(parameters), 'duplicate template parameter')
    cells, used_rows = [], set()
    for instance in instances:
        require(instance.parent == template.name and not instance.children and
                set(instance.fields) == set(parameters), 'invalid macrocell template instance')
        env = expanded(instance).fields
        require(all(type(v) is int for v in env.values()), 'template parameters must be integers')
        cell = expanded(Block(template.kind, children=template.children), env)
        products = cell.one('product_terms')
        shape(products, ('sum',))
        args = call(products.fields['sum'], 'rows', 3)
        require(args[0] == symbol('logic'), 'output products must use the logic array')
        terms = array.product(*args[1:])
        occupied = set(range(terms.first_row, terms.first_row + terms.count))
        require(not occupied & used_rows, 'overlapping product rows')
        used_rows.update(occupied)
        output = cell.one('output')
        shape(output, ('pin', 'source', 'polarity', 'enable'))
        expect(output, dict(source='sum', polarity='polarity' if programmable else 'device.output_polarity',
                            enable='always'))
        pin = integer(output.fields['pin'], 1, npins, 'output pin')
        values = dict(pin=pin, products=terms)
        if programmable:
            setting = cell.one('setting', 'polarity')
            shape(setting, ('fuses', 'active_low', 'active_high'))
            expect(setting, dict(active_low=0, active_high=1))
            require(isinstance(setting.fields['fuses'], list) and len(setting.fields['fuses']) == 1,
                    'polarity requires exactly one fuse')
            selector = Selector(tuple(setting.fields['fuses']),
                                {key: setting.fields[key] for key in ('active_low', 'active_high')})
            owners.claim(selector.positions, f'pin {pin} polarity')
            values['polarity'] = selector
        cells.append(values)
    require(sorted(c['pin'] for c in cells) == sorted(outputs), 'duplicate or missing output cell')
    require(used_rows == set(range(array.rows)), 'product rows are not completely assigned')
    cells.sort(key=lambda c: c['products'].first_row)
    if programmable:
        require([c['polarity'].positions[0] for c in cells] ==
                list(range(array.fuse_count, array.fuse_count + len(cells))),
                'polarity fuses must follow the array in output-row order')
    owners.complete()
    return dict(name=device.name, architecture=architecture, mnemonic=mnemonic,
                variants={mnemonic: ()}, package=package, ground=ground, supply=supply,
                fuses=nfuses, array=array, columns=pin_columns, cells=cells,
                polarity=polarity, fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result = []
    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))
    # Each output owns a contiguous range; labels never depend on pin order.
    emit(9, text='')
    for group, cell in enumerate(model['cells'], 1):
        terms = cell['products']
        emit(14, group, 2, cell['pin'])
        emit(3, group, 1, terms.count, 0, terms.first_fuse)
        emit(20, group, 1, terms.count, 0, 1)
        emit(17, group, 2, 0, text='Pin #')
        emit(7, group, 0)
        emit(5, group, 0, 0, 1, model['array'].columns, 'x-')
        emit(10, group, 1)
        emit(8, group, 0, 0, 0, model['array'].columns)
    for group, cell in enumerate(model['cells'], len(model['cells']) + 1):
        if 'polarity' not in cell:
            continue
        emit(14, group, 2, cell['pin'])
        emit(3, group, 1, 1, 0, cell['polarity'].positions[0])
        emit(17, group, 2, 0, text='Pol #')
        emit(7, group, 0)
        emit(5, group, 0, 0, 1, 1, 'x-')
        emit(10, group, 1)
        emit(8, group, 0, 0, 0, 1)
    emit(2, text='')
    return result


def sections(model, options):
    from . import binary as dl
    require(not options, 'simple PAL has no option variants')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    cells, array, columns = model['cells'], model['array'], model['columns']
    package = model['package']
    physical = package.number
    ground, supply = model['ground'], model['supply']
    attr = bytearray(152)
    # Resource slots include the sentinel at index zero and the power pins.
    for offset, code, value in [(0, 'H', 1), (2, 'B', physical(ground)), (3, 'B', physical(supply)),
                                (8, 'B', package.pins), (11, 'B', package.drawing),
                                (21, 'I', model['fuses']), (29, 'H', array.rows),
                                (37, 'H', array.rows), (39, 'H', len(cells) + 1),
                                (41, 'H', len(columns) + 3 + len(package.unconnected) +
                                 len(package.ground) + len(package.supply)), (43, 'B', 1)]:
        struct.pack_into('<' + code, attr, offset, value)
    result[3] = [bytes(attr)]
    # Assign line IDs in package order; fuse columns are independent of IDs.
    pin_values = {physical(p): dict(high=pair[0], low=pair[1]) for p, pair in columns.items()}
    for p, kind in ((ground, dl.GROUND), (supply, dl.SUPPLY)):
        pin_values[physical(p)] = dict(kind=kind)
    for pins, kind in ((package.unconnected, NOT_CONNECTED), (package.ground, dl.GROUND),
                       (package.supply, dl.SUPPLY)):
        for p in pins:
            pin_values[p] = dict(kind=kind)
    for line, (p, values) in enumerate(sorted(pin_values.items()), 1):
        result[6].append(dl.record(16, dl.PIN_FIELDS, dict(line=line, pin=p, **values)))
    polarity = dl.POSITIVE if model['polarity'] == 'active_high' else dl.NEGATIVE
    for number, cell in enumerate(cells, 1):
        terms = cell['products']
        common = dict(array=number, pin=physical(cell['pin']), kind=polarity)
        result[7].append(dl.record(39, dl.NODE_FIELDS, dict(common, extension=dl.ARRAY,
                         first=terms.first_fuse, width=array.columns, terms=terms.count)))
        if 'polarity' in cell:
            selector = cell['polarity']
            for name, kind in [('active_high', dl.NORMAL_OUTPUT), ('active_low', dl.INVERTED_OUTPUT)]:
                result[7].append(dl.record(39, dl.NODE_FIELDS, dict(array=number, pin=physical(cell['pin']),
                                 kind=kind, select=selector.encode(name), first=selector.positions[0],
                                 width=1, active=1)))
        else:
            result[7].append(dl.record(39, dl.NODE_FIELDS, dict(common, active=1)))
    result[8] = plot_program(dict(model, cells=[dict(c, pin=physical(c['pin'])) for c in cells]))
    return result
