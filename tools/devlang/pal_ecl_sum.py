# SPDX-License-Identifier: BSD-2-Clause
"""Lower ECL product sums with selectable polarity and physical feedback."""
import re
import struct

from .hardware import Array, Feedback, FuseMap, Package, Selector
from .model import atom, call, expect, integer, require, shape
from .pal_simple import plot_program as sum_plot
from .syntax import Block, expanded, symbol


def compile_model(device):
    templates = {t.name: t for t in device.all('macrocell_template')}
    instances = device.all('macrocell')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell', 'macrocell_template')]))
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse',
              'inputs', 'outputs'), ('power', 'array', 'pin_columns', 'unused', 'pin_map'))
    expect(d, dict(architecture='pal_ecl_sum', fuses=2056, default_fuse=0))
    package_name = atom(d.fields['package'])
    npins = integer(d.fields['pins'], 1, 255, 'package pins')
    if d.all('pin_map'):
        # An LCC28 view keeps the DIP24 reference numbering of its family;
        # the map places those pins and leaves four pads unconnected.
        mapping = d.one('pin_map')
        shape(mapping, ('physical', 'unconnected'))
        expect(d, dict(package='LCC28', pins=28))
        require(all(isinstance(v, list) for v in mapping.fields.values()) and
                len(mapping.fields['physical']) == 24, 'incomplete reference pin map')
        package = Package('LCC28', 28, tuple(mapping.fields['physical']),
                          tuple(mapping.fields['unconnected']), drawing=4)
        npins = 24
    else:
        require((package_name, npins) in (('DIP24', 24), ('PLCC28', 28)),
                'ECL sums require DIP24 or PLCC28')
        package = Package(package_name, npins, tuple(range(1, npins + 1)))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    power = d.one('power')
    shape(power, ('negative_supply', 'supply'))
    supplies = [6, 19, 24] if npins == 24 else [7, 23, 28]
    negative_supply = npins // 2
    expect(power, dict(negative_supply=negative_supply, supply=supplies))
    inputs, outputs = d.fields['inputs'], d.fields['outputs']
    require(isinstance(inputs, list) and isinstance(outputs, list) and
            all(type(p) is int for p in inputs + outputs) and
            len(outputs) in ((4, 8) if npins == 24 else (8,)) and
            sorted(inputs + outputs + [negative_supply, *supplies]) == list(range(1, npins + 1)),
            'ECL logic and power pins must cover the package exactly once')
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=8 * len(outputs), columns=32,
                   first_fuse=512 if len(outputs) == 4 else 0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array(a.name, a.fields['rows'], a.fields['columns'], a.fields['first_fuse'],
                  **crosspoint.fields)
    owners = FuseMap(d.fields['fuses'])
    owners.claim_range(array.first_fuse, array.fuse_count, 'logic array')
    columns = d.one('pin_columns')
    shape(columns, children=('pin',))
    pin_columns = {}
    for p in columns.children:
        shape(p, ('high', 'low'))
        require(p.name not in pin_columns and p.name in inputs + outputs, 'invalid input pin')
        pin_columns[p.name] = tuple(integer(p.fields[k], 0, 31, 'array column')
                                   for k in ('high', 'low'))
    require(set(inputs) <= set(pin_columns) and
            sorted(v for pair in pin_columns.values() for v in pair) == list(range(32)),
            'ECL input columns overlap or are unassigned')
    cells, used_rows, feedback = [], set(), set()
    for instance in instances:
        require(instance.parent in templates and not instance.children,
                'invalid ECL macrocell template instance')
        template = templates[instance.parent]
        shape(template, ('parameters',), ('product_terms', 'setting', 'output', 'feedback'))
        parameters = [atom(v) for v in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
        require(len(set(parameters)) == len(parameters) and set(instance.fields) == set(parameters),
                'invalid ECL macrocell parameters')
        env = expanded(instance).fields
        require(all(type(v) is int for v in env.values()), 'template parameters must be integers')
        cell = expanded(Block(template.kind, children=template.children), env)
        products = cell.one('product_terms')
        shape(products, ('sum',))
        args = call(products.fields['sum'], 'rows', 3)
        require(args[0] == symbol('logic'), 'output products must use the logic array')
        terms = array.product(*args[1:])
        require(terms.count == 8 and terms.first_row % 8 == 0, 'ECL sums require eight aligned rows')
        occupied = set(range(terms.first_row, terms.first_row + terms.count))
        require(not occupied & used_rows, 'overlapping ECL product rows')
        used_rows.update(occupied)
        output = cell.one('output')
        shape(output, ('pin', 'source', 'polarity', 'enable'))
        expect(output, dict(source='sum', polarity='polarity', enable='always'))
        pin = integer(output.fields['pin'], 1, npins, 'output pin')
        setting = cell.one('setting', 'polarity')
        shape(setting, ('fuses', 'active_high', 'active_low'))
        expect(setting, dict(active_high=0, active_low=1))
        require(setting.fields['fuses'] == [2048 + terms.first_fuse // 256],
                'ECL polarity fuse must follow its numbered row group')
        selector = Selector(tuple(setting.fields['fuses']), dict(active_high=0, active_low=1))
        owners.claim(selector.positions, f'pin {pin} polarity')
        fb = cell.one('feedback')
        if fb.fields.get('source') == symbol('none'):
            shape(fb, ('source',))
            require(pin not in pin_columns, 'output-only pin cannot supply array columns')
            route = None
        else:
            shape(fb, ('source', 'high_column', 'low_column'))
            expect(fb, dict(source=f'pin_level({pin})'))
            pair = fb.fields['high_column'], fb.fields['low_column']
            require(pin_columns.get(pin) == pair, 'feedback columns must match the physical pad')
            feedback.add(pin)
            route = Feedback(fb.fields['source'], *pair, pin)
        cells.append(dict(pin=pin, products=terms, polarity=selector, feedback=route))
    require(sorted(c['pin'] for c in cells) == sorted(outputs) and
            used_rows == set(range(array.rows)), 'missing ECL output or product row')
    require(set(pin_columns) == set(inputs) | feedback, 'array columns require explicit feedback')
    cells.sort(key=lambda c: c['products'].first_row)
    unused = []
    if d.all('unused'):
        u = d.one('unused')
        shape(u, ('fuses', 'value'))
        expect(u, dict(value=0))
        require(isinstance(u.fields['fuses'], list), 'unused fuse positions must be a list')
        unused = u.fields['fuses']
        owners.claim(unused, 'unused compatible map positions')
    owners.complete()
    return dict(name=device.name, architecture='pal_ecl_sum', mnemonic=mnemonic,
                variants={mnemonic: ()}, package=package,
                fuses=d.fields['fuses'], array=array, columns=pin_columns, cells=cells,
                inputs=inputs, outputs=outputs, power=power.fields, unused=unused,
                fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result = sum_plot(model)[:-1]
    unused = sorted(model['unused'])
    group = 2 * len(model['cells'])
    while unused:
        first = unused.pop(0)
        run = 1
        while unused and unused[0] == first + run and run < 32:
            unused.pop(0)
            run += 1
        group += 1
        # Plot groups are independent of compiler product resources.
        for op, a, b, c, d, text in [(3, 1, 1, 0, first, ' '), (4, 0, 0, 0, 0, 'Unused '),
                                     (7, 0, 0, 0, 0, ' '), (5, 0, 0, 1, run, 'x-'),
                                     (10, 1, 0, 0, 0, ' '), (8, 0, 0, 0, run, ' ')]:
            result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))
    result.append(text_field('', 9) + struct.pack('<BBIIII', 2, 0, 0, 0, 0, 0))
    return result


def sections(model, options):
    from . import binary as dl
    require(not options, 'ECL sum variants use device inheritance')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    cells, array, columns = model['cells'], model['array'], model['columns']
    negative_supply, supplies = model['power']['negative_supply'], model['power']['supply']
    package = model['package']
    attr = bytearray(152)
    for offset, code, value in [(0, 'H', 1), (2, 'B', package.number(negative_supply)),
                                (3, 'B', package.number(supplies[-1])), (8, 'B', package.pins),
                                (11, 'B', package.drawing),
                                (21, 'I', model['fuses']), (29, 'H', array.rows),
                                (37, 'H', array.rows), (39, 'H', len(cells) + 1),
                                (41, 'H', len(columns) + 5 + len(package.unconnected)),
                                (43, 'B', 1)]:
        struct.pack_into('<' + code, attr, offset, value)
    result[3] = [bytes(attr)]
    sources = sorted(columns, key=lambda p: columns[p][0])
    for line, pin in enumerate(sources + [negative_supply, *supplies], 1):
        values = dict(line=line, pin=package.number(pin))
        if pin in columns:
            values.update(high=columns[pin][0], low=columns[pin][1],
                          kind=dl.FEEDBACK if pin in model['outputs'] else 0)
        else:
            values['kind'] = 4 if pin == negative_supply else dl.SUPPLY
        result[6].append(dl.record(16, dl.PIN_FIELDS, values))
    for pin in package.unconnected:
        result[6].append(dl.record(16, dl.PIN_FIELDS,
            dict(line=len(result[6]) + 1, pin=pin, kind=19)))
    for number, cell in enumerate(cells, 1):
        terms, selector = cell['products'], cell['polarity']
        result[7].append(dl.record(39, dl.NODE_FIELDS,
            dict(array=number, extension=dl.ARRAY, kind=dl.NEGATIVE, first=terms.first_fuse,
                 width=array.columns, terms=terms.count)))
        for name, kind in [('active_high', dl.NORMAL_OUTPUT), ('active_low', dl.INVERTED_OUTPUT)]:
            result[7].append(dl.record(39, dl.NODE_FIELDS,
                dict(array=number, pin=package.number(cell['pin']), kind=kind,
                     select=selector.encode(name), first=selector.positions[0], width=1,
                     has_default=1, active=1)))
    result[8] = plot_program(dict(model, cells=[dict(c, pin=package.number(c['pin'])) for c in cells]))
    return result
