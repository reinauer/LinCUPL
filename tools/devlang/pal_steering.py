# SPDX-License-Identifier: BSD-2-Clause
"""Lower shared PAL product banks with exclusive output steering."""
import re
import struct

from .hardware import Array, Feedback, FuseMap, Mux, Package, Register, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, expanded, symbol


def compile_model(device):
    templates = device.all('bank_template')
    instances = device.all('bank')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('bank', 'bank_template')]))
    shape(Block(d.kind, fields=d.fields, children=[c for c in d.children if c.kind != 'array']),
          ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse',
              'inputs', 'outputs'), ('power', 'pin_columns', 'pin_map', 'latch_gates'))
    expect(d, dict(architecture='pal_steering', default_fuse=0))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    if atom(d.fields['package']) == 'DIP24':
        require(d.fields['pins'] == 24 and not d.all('pin_map'), 'invalid reference package')
        package = Package('DIP24', 24, tuple(range(1, 25)))
    else:
        expect(d, dict(package='PLCC28', pins=28))
        mapping = d.one('pin_map')
        shape(mapping, ('physical', 'unconnected'))
        require(len(mapping.fields['physical']) == 24, 'incomplete reference pin map')
        package = Package('PLCC28', 28, tuple(mapping.fields['physical']),
                          tuple(mapping.fields['unconnected']), drawing=4)
    power = d.one('power')
    shape(power, ('negative_supply', 'supply'))
    expect(power, dict(negative_supply=12, supply=[6, 19, 24]))
    gated = bool(d.all('latch_gates'))
    if gated:
        gates = d.one('latch_gates')
        shape(gates, ('pins',))
        expect(gates, dict(pins=[1, 13]))
    inputs, outputs = d.fields['inputs'], d.fields['outputs']
    require(isinstance(inputs, list) and isinstance(outputs, list) and
            all(type(p) is int for p in inputs + outputs) and
            sorted(inputs + outputs + [12, 6, 19, 24]) == list(range(1, 25)),
            'logic and power pins must cover the reference package')
    arrays = {}
    owners = FuseMap(integer(d.fields['fuses'], 1, 65535, 'fuse count'))
    require([a.name for a in d.all('array')] == ['logic', 'steering'], 'expected logic and steering arrays')
    for name in ('logic', 'steering'):
        a = d.one('array', name)
        shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
        expect(a, dict(rows=32, columns=40 if name == 'logic' else 2,
                       first_fuse=0 if name == 'logic' else 1288, address_order='row_major'))
        crosspoint = a.one('crosspoint')
        shape(crosspoint, ('connected', 'disconnected'))
        expect(crosspoint, dict(connected=0, disconnected=1))
        arrays[name] = Array(name, a.fields['rows'], a.fields['columns'], a.fields['first_fuse'],
                             **crosspoint.fields)
        owners.claim_range(arrays[name].first_fuse, arrays[name].fuse_count, name)
    columns = d.one('pin_columns')
    shape(columns, ('sources',))
    sources = columns.fields['sources']
    require(isinstance(sources, list) and len(sources) * 2 == arrays['logic'].columns and
            sorted(sources) == sorted(inputs + outputs), 'column pairs must cover every logic pin')
    require(len(templates) == 1 and len(instances) == 4, 'expected one template and four product banks')
    template = templates[0]
    shape(Block(template.kind, fields=template.fields,
                children=[c for c in template.children if c.kind != 'output']),
          ('parameters',), ('product_terms', 'routing'))
    parameters = [atom(v) for v in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
    require(len(set(parameters)) == len(parameters), 'duplicate bank parameter')
    banks, used_rows, used_pins = [], set(), set()
    for instance in instances:
        require(instance.parent == template.name and not instance.children and
                set(instance.fields) == set(parameters), 'invalid bank template instance')
        env = expanded(instance).fields
        require(all(type(v) is int for v in env.values()), 'bank parameters must be integers')
        bank = expanded(Block(template.kind, children=template.children), env)
        products = bank.one('product_terms')
        shape(products, ('shared',))
        args = call(products.fields['shared'], 'rows', 3)
        require(args[0] == symbol('logic'), 'products must use the logic array')
        terms = arrays['logic'].product(*args[1:])
        require(terms.count == 8 and terms.first_row % 8 == 0, 'invalid shared bank allocation')
        rows = set(range(terms.first_row, terms.first_row + terms.count))
        require(not rows & used_rows, 'overlapping product banks')
        used_rows.update(rows)
        routing = bank.one('routing')
        shape(routing, ('array', 'first_row', 'destinations', 'selection'))
        expect(routing, dict(array='steering', first_row=terms.first_row, selection='exclusive'))
        destinations = routing.fields['destinations']
        require(isinstance(destinations, list) and len(destinations) == 2 and
                len(set(destinations)) == 2 and not set(destinations) & used_pins,
                'bank must route to two distinct outputs')
        require([o.name for o in bank.all('output')] == ['left', 'right'], 'expected two bank outputs')
        cells = []
        for side, output in enumerate(bank.all('output')):
            shape(output, ('pin', 'source', 'enable', 'feedback'),
                  ('setting', 'latch') if gated else ('setting',))
            expect(output, dict(pin=destinations[side], enable='always',
                                feedback=f'pin_level({destinations[side]})',
                                source='selected_mode' if gated else 'routed_sum'))
            purpose = 'mode' if gated else 'polarity'
            choices = dict(latched=0, combinational=1) if gated else dict(normal=0, inverted=1)
            setting = output.one('setting', purpose)
            shape(setting, ('fuses', *choices))
            expect(setting, choices)
            require(setting.fields['fuses'] == [1280 + terms.first_row // 4 + side],
                    'selectors must follow bank and destination order')
            selector = Selector(tuple(setting.fields['fuses']), choices)
            owners.claim(selector.positions, f'{instance.name}.{output.name}.{purpose}')
            cell = dict(pin=destinations[side], **{purpose: selector})
            if gated:
                latch = output.one('latch')
                shape(latch, ('data', 'enable', 'power_up'))
                gate = 1 if terms.first_row < 16 else 13
                expect(latch, dict(data='routed_sum', enable=f'pin_low({gate})',
                                   power_up='unknown'))
                storage = Register(str(destinations[side]), latch.fields['data'],
                                   latch.fields['enable'], symbol('l'), symbol('none'),
                                   symbol('none'), 'unknown')
                mux = Mux(selector, dict(latched=storage, combinational=symbol('routed_sum')))
                column = 2 * sources.index(destinations[side])
                cell.update(register=storage, source=mux, gate=gate,
                            feedback=Feedback(output.fields['feedback'], column, column + 1,
                                              destinations[side]))
            cells.append(cell)
        used_pins.update(destinations)
        banks.append(dict(products=terms, routing=arrays['steering'].product(terms.first_row, terms.count),
                          cells=cells))
    require(used_rows == set(range(32)) and used_pins == set(outputs), 'missing products or outputs')
    owners.complete()
    banks.sort(key=lambda b: b['products'].first_row)
    return dict(name=device.name, architecture='pal_steering', mnemonic=mnemonic, variants={mnemonic: ()},
                package=package, fuses=d.fields['fuses'], arrays=arrays, banks=banks, sources=sources,
                outputs=outputs, power=power.fields, fuse_owners=owners.owners, gated=gated)


def plot_program(model):
    from .binary import text_field
    rows = []
    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        rows.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))
    emit(9, text='')
    for group, bank in enumerate(model['banks'], 1):
        # Each bank header names both physical outputs and their polarity.
        # Rows show the shared sum and the two exclusive routing bits.
        emit(14, group, 5, bank['routing'].first_fuse)
        emit(3, group, 1, bank['products'].count, 0, bank['products'].first_fuse)
        emit(20, group, 1, bank['products'].count, d=7 * len(bank['cells']))
        for cell in bank['cells']:
            emit(14, group, 2, model['package'].number(cell['pin']))
            emit(17, group, 2, 0, text='Pin #')
            setting = cell['mode'] if model['gated'] else cell['polarity']
            emit(14, group, 4, setting.positions[0])
            emit(7, group, 4)
            emit(4, group, text=' Mode' if model['gated'] else ' Pol')
            emit(5, group, 4, 0, 1, 1, 'x-')
            emit(10, group, 1)
        emit(7, group)
        emit(5, group, 0, 0, 1, model['arrays']['logic'].columns, 'x-')
        emit(7, group, 5, text='  ')
        emit(5, group, 5, 0, 1, model['arrays']['steering'].columns, 'x-')
        emit(12, group, 5, model['arrays']['steering'].columns)
        emit(10, group, 1)
        emit(8, group, d=model['arrays']['logic'].columns)
    emit(2, text='')
    return rows


def sections(model, options):
    from . import binary as dl
    require(not options, 'steering PAL has no option variants')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    attr = bytearray(152)
    for offset, code, value in [(0, 'H', 1), (2, 'B', model['power']['negative_supply']),
            (3, 'B', model['power']['supply'][-1]), (8, 'B', 24), (17, 'B', 1),
            (21, 'I', model['fuses']), (29, 'H', model['arrays']['logic'].rows),
            (37, 'H', model['arrays']['logic'].rows), (39, 'H', len(model['banks']) + 1),
            (41, 'H', 25), (43, 'B', 1)]:
        struct.pack_into('<' + code, attr, offset, value)
    if model['gated']:
        struct.pack_into('<HH', attr, 25, 8, 8)
        result[4] = [dl.text_field('l', 20) + bytes([28])]
    result[3] = [bytes(attr)]
    pins = model['sources'] + [model['power']['negative_supply']] + model['power']['supply']
    for line, pin in enumerate(pins, 1):
        values = dict(line=line, pin=pin, kind=dl.FEEDBACK if pin in model['outputs'] else
                      21 if model['gated'] and pin in (1, 13) else
                      4 if pin == model['power']['negative_supply'] else
                      dl.SUPPLY if pin in model['power']['supply'] else 0)
        if pin in model['sources']:
            column = 2 * model['sources'].index(pin)
            values.update(high=column, low=column + 1)
        result[6].append(dl.record(16, dl.PIN_FIELDS, values))
    for number, bank in enumerate(model['banks'], 1):
        terms, routing = bank['products'], bank['routing']
        result[7].append(dl.record(39, dl.NODE_FIELDS,
            dict(array=number, extension=dl.ARRAY, kind=dl.NEGATIVE, first=terms.first_fuse,
                 or_first=routing.first_fuse, width=terms.array.columns,
                 or_width=routing.array.columns, terms=terms.count)))
        for side, cell in enumerate(bank['cells']):
            if model['gated']:
                for function, mode in ((28, 'latched'), (dl.NONE, 'combinational')):
                    result[7].append(dl.record(39, dl.NODE_FIELDS,
                        dict(array=number, pin=cell['pin'], extension=function, kind=dl.POSITIVE,
                             select=cell['mode'].encode(mode), first=cell['mode'].positions[0],
                             or_first=side, width=1, has_default=1, active=1)))
            else:
                for kind, polarity in ((dl.NORMAL_OUTPUT, 'normal'), (dl.INVERTED_OUTPUT, 'inverted')):
                    result[7].append(dl.record(39, dl.NODE_FIELDS,
                        dict(array=number, pin=cell['pin'], kind=kind,
                             select=cell['polarity'].encode(polarity),
                             first=cell['polarity'].positions[0], or_first=side,
                             width=1, has_default=1, active=1)))
    if model['gated']:
        for group, gate in enumerate((1, 13), 1):
            line = model['sources'].index(gate) + 1
            result[10].append(dl.record(13, dl.LINK_FIELDS,
                dict(line=line, pin=gate, extension=dl.LE, group=group, member=1, source_pin=1)))
            for bank_number, bank in enumerate(model['banks'], 1):
                if bank['cells'][0]['gate'] == gate:
                    for cell in bank['cells']:
                        result[10].append(dl.record(13, dl.LINK_FIELDS,
                            dict(line=bank_number, pin=cell['pin'], extension=28, group=group)))
    result[8] = plot_program(model)
    return dl.package_sections(model, result)


def g8_compatibility(source, target, name):
    """Match the reviewed G8 bypass functions to their original selectors."""
    from . import binary as dl
    if name not in ('p1020g8', 'p1020g8lcc'):
        return {}
    pins = 28 if name.endswith('lcc') else 24
    outputs = (5, 6, 9, 10, 20, 21, 24, 25) if pins == 28 else (4, 5, 7, 8, 17, 18, 20, 21)
    for rows in (source, target):
        h = rows[3][0]
        require(h[2:4] == bytes((pins // 2, pins)) and
                int.from_bytes(h[8:10], 'little') == pins and h[17] == 1 and
                int.from_bytes(h[21:25], 'little') == 1352 and
                int.from_bytes(h[25:27], 'little') == 8 and
                int.from_bytes(h[27:29], 'little') == 8 and
                int.from_bytes(h[29:31], 'little') == 32 and len(rows[7]) == 20,
                'unreviewed ECL G8 compatibility profile')
    def expected(bank, cell=None, bypass=None, original=False):
        if cell is None:
            values = dict(array=bank, extension=dl.ARRAY, kind=dl.NEGATIVE,
                          first=320 * (bank - 1), or_first=1288 + 16 * (bank - 1),
                          width=40, or_width=2, terms=8)
        else:
            values = dict(array=bank, pin=outputs[cell], extension=28 if original or not bypass else 0,
                          kind=(6 if bypass else 7) if original else dl.POSITIVE,
                          select=bypass, first=1280 + cell, or_first=cell % 2,
                          width=1, has_default=1, active=1)
        return dl.record(39, dl.NODE_FIELDS, values)
    def index(rows):
        result = {}
        for raw in rows[7]:
            row = bytearray(raw)
            width, row[26] = row[26], 0
            key = bytes(row)
            require(key not in result, 'ambiguous ECL G8 compatibility record')
            result[key] = width
        return result
    old, new = index(source), index(target)
    result = {}
    for bank in range(1, 5):
        array = expected(bank)
        require(array in old and array in new, 'unreviewed ECL G8 array identity')
        for cell in (2 * bank - 2, 2 * bank - 1):
            for bypass in (0, 1):
                donor = expected(bank, cell, bypass, original=True)
                recipient = expected(bank, cell, bypass)
                require(donor in old and recipient in new, 'unreviewed ECL G8 selector identity')
                result[(bank, outputs[cell], 0 if bypass else 28)] = {dl.POSITIVE: old[donor]}
    return result
