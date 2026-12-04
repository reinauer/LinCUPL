# SPDX-License-Identifier: BSD-2-Clause
"""Lower PLC18V8Z arrays, shared preset/reset and per-cell routing."""
import re
import struct

from .hardware import Array, FixedClock, FuseMap, Package, Register, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, expanded, symbol


def compile_model(device):
    templates, instances = device.all('macrocell_template'), device.all('macrocell')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell', 'macrocell_template')]))
    # This architecture has two separately addressed arrays.
    shape(Block(d.kind, fields=d.fields, children=[c for c in d.children if c.kind != 'array']),
          ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse',
              'inputs', 'outputs', 'global_clock', 'global_enable', 'mode'),
          ('power', 'pin_columns', 'setting', 'mode_devices'))
    expect(d, dict(architecture='plc18', default_fuse=0, global_clock='pin(1)'))
    pins = integer(d.fields['pins'], 20, 20, 'package pins')
    expect(d, dict(package=f'DIP{pins}', global_enable=f'inverted(pin({pins // 2 + 1}))'))
    width = 36
    inputs = list(range(2, 10))
    last = 19
    outputs = list(range(last - 7, last + 1))
    require(d.fields['inputs'] == inputs and d.fields['outputs'] == outputs, 'invalid PLC pin allocation')
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    expect(power, dict(ground=pins // 2, supply=pins))
    mnemonic, mode = atom(d.fields['mnemonic']), atom(d.fields['mode'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    require(mode in ('automatic', 'registered', 'combinational'), 'invalid PLC compiler mode')
    a = d.one('array', 'logic')
    require(len(d.all('array')) == 2 and len(d.all('setting')) == 1,
            'PLC18 requires logic/control arrays and one global selector')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=72, columns=width, first_fuse=0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array('logic', 72, width, **crosspoint.fields)
    require(d.fields['fuses'] == array.fuse_count + 25 + 2*width, 'invalid PLC18 fuse count')
    owners = FuseMap(d.fields['fuses'])
    owners.claim_range(0, array.fuse_count, 'logic array')
    c = d.one('array', 'controls')
    shape(c, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(c, dict(rows=2, columns=width, first_fuse=array.fuse_count + 25, address_order='row_major'))
    crosspoint = c.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    controls = Array('controls', 2, width, c.fields['first_fuse'], **crosspoint.fields)
    owners.claim_range(controls.first_fuse, controls.fuse_count, 'preset and reset products')
    control = d.one('setting', 'control_pins')
    shape(control, ('fuses', 'inputs', 'clock_enable'))
    expect(control, dict(fuses=[array.fuse_count + 24], inputs=0, clock_enable=1))
    global_selector = Selector(tuple(control.fields['fuses']), dict(inputs=0, clock_enable=1))
    owners.claim(global_selector.positions, 'clock and enable selection')
    columns = d.one('pin_columns')
    shape(columns, ('sources',))
    sources = columns.fields['sources']
    require(isinstance(sources, list) and all(type(p) is int for p in sources) and
            sorted(sources) == sorted([1, *inputs, pins // 2 + 1, *outputs]),
            'PLC column sources must cover every logic pin once')
    routes = {p: (2*i, 2*i+1) for i, p in enumerate(sources)}
    alternatives = {}
    if mode == 'automatic':
        choices = d.one('mode_devices')
        shape(choices, ('registered', 'combinational'))
        alternatives = {k: atom(choices.fields[k]) for k in ('registered', 'combinational')}
        require(len(set(alternatives.values())) == 2 and mnemonic not in alternatives.values() and
                all(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', n) for n in alternatives.values()),
                'invalid PLC alternative devices')
    else:
        require(not d.all('mode_devices'), 'fixed modes cannot select alternatives')
    require(len(templates) == 1 and len(instances) == 8, 'PLC requires one template and eight cells')
    template = templates[0]
    shape(template, ('parameters',), ('product_terms', 'setting', 'register', 'output', 'feedback'))
    require([s.name for s in template.all('setting')] == ['polarity', 'cell_mode'] and
            [r.name for r in template.all('register')] == ['state'], 'invalid PLC cell controls')
    parameters = [atom(p) for p in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
    require(len(set(parameters)) == len(parameters), 'duplicate template parameter')
    cells, occupied = [], set()
    for instance in instances:
        require(instance.parent == template.name and not instance.children and
                set(instance.fields) == set(parameters), 'invalid PLC macrocell instance')
        env = expanded(instance).fields
        require(all(type(v) is int for v in env.values()), 'macrocell parameters must be integers')
        cell = expanded(Block(template.kind, children=template.children), env)
        products = cell.one('product_terms')
        shape(products, ('sum', 'output_enable'))
        terms = {}
        for k in products.fields:
            args = call(products.fields[k], 'product' if k == 'output_enable' else 'rows',
                        2 if k == 'output_enable' else 3)
            require(args[0] == symbol('logic'), 'products must use the logic array')
            terms[k] = array.product(*args[1:])
        first = terms['output_enable'].first_row
        require(first % 9 == 0 and terms['sum'] == array.product(first + 1, 8), 'invalid PLC product group')
        used = set(range(first, first+9))
        require(not occupied & used, 'overlapping PLC products')
        occupied.update(used)
        selectors = {}
        for name, choices in [('polarity', dict(inverted=0, normal=1)),
                              ('cell_mode', dict(bidirectional=0, output=1, input=2, registered=3))]:
            setting = cell.one('setting', name)
            shape(setting, ('fuses', *choices))
            expect(setting, choices)
            positions = setting.fields['fuses']
            require(isinstance(positions, list) and len(positions) == (1 if name == 'polarity' else 2),
                    'invalid PLC selector width')
            selectors[name] = Selector(tuple(positions), choices)
            owners.claim(selectors[name].positions, f'{instance.name}.{name}')
        reg = cell.one('register', 'state')
        shape(reg, ('data', 'clock', 'edge', 'type', 'power_up', 'asynchronous_reset', 'synchronous_preset'))
        expect(reg, dict(data='polarity(sum)', clock='device.global_clock', edge='rising', type='d', power_up='low',
                         asynchronous_reset='product(controls,1)', synchronous_preset='product(controls,0)'))
        register = Register('state', terms['sum'], FixedClock(d.fields['global_clock']), 'd', controls.product(1), controls.product(0), 'low')
        output = cell.one('output')
        shape(output, ('pin', 'registered', 'combinational', 'registered_enable', 'bidirectional_enable',
                       'input_enable', 'output_enable'))
        expect(output, dict(registered='inverted(state.q)', combinational='inverted(polarity(sum))',
                            registered_enable='device.global_enable', bidirectional_enable='output_enable',
                            input_enable='never', output_enable='always'))
        pin = integer(output.fields['pin'], outputs[0], outputs[-1], 'output pin')
        feedback = cell.one('feedback')
        shape(feedback, ('registered', 'bidirectional', 'input', 'output'))
        expect(feedback, dict(registered='state.q', bidirectional=f'pin_level({pin})',
                              input=f'pin_level({pin})', output=0))
        cells.append(dict(pin=pin, products=terms, register=register,
                          output=output.fields, feedback=feedback.fields, **selectors))
    require(occupied == set(range(72)) and sorted(c['pin'] for c in cells) == outputs,
            'missing product rows or duplicate output pins')
    cells.sort(key=lambda c: -c['pin'])
    require(all(c['products']['output_enable'].first_row == 9*i and
                c['polarity'].positions == (array.fuse_count+i,) and
                c['cell_mode'].positions == (array.fuse_count+8+2*i, array.fuse_count+9+2*i)
                for i, c in enumerate(cells)), 'PLC cell resources must follow output order')
    owners.complete()
    return dict(name=device.name, architecture='plc18', mnemonic=mnemonic,
                variants={mnemonic: ()}, package=Package(f'DIP{pins}', pins, tuple(range(1, pins+1))),
                fuses=d.fields['fuses'], inputs=inputs, enable_pin=pins // 2 + 1, array=array, columns=routes, cells=cells,
                global_selector=global_selector, global_clock=d.fields['global_clock'],
                global_enable=d.fields['global_enable'], power=power.fields,
                mode=mode, alternatives=alternatives,
                controls=controls, fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result = []

    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))

    emit(9, text='')
    for group, label, first, count in [
            (0, 'Config', model['global_selector'].positions[0], 1),
            (1, 'SP', model['controls'].product(0).first_fuse, 36),
            (2, 'AR', model['controls'].product(1).first_fuse, 36)]:
        emit(3, group, 1, 1, 0, first)
        emit(4, group, text=label)
        emit(7, group)
        emit(5, group, 0, 0, 1, count, 'x-')
        emit(10, group, 1)
        emit(8, group)
    for i, cell in enumerate(model['cells']):
        header, data = 3 + 2*i, 4 + 2*i
        for register, value in [(2, cell['pin']), (3, cell['polarity'].positions[0]),
                                (4, cell['cell_mode'].positions[0])]:
            emit(14, header, register, value)
        emit(3, header, 1, 1)
        emit(17, header, 2, 0, text='Pin #')
        for register, label, bits in [(3, ' Pol', 1), (4, ' Mode', 2)]:
            emit(7, header, register)
            emit(4, header, text=label)
            emit(5, header, register, 0, 1, bits, 'x-')
        emit(10, header, 1)
        emit(8, header)
        emit(3, data, 1, 9, 0, cell['products']['output_enable'].first_fuse)
        emit(7, data)
        emit(5, data, 0, 0, 1, model['array'].columns, 'x-')
        emit(10, data, 1)
        emit(8, data, d=model['array'].columns)
    emit(2, text='')
    return result


def sections(model, options):
    from . import binary as dl
    require(not options, 'PLC18 compiler views are selected by inheritance')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    cells, array, columns = model['cells'], model['array'], model['columns']
    automatic = model['mode'] == 'automatic'
    registered = model['mode'] != 'combinational'
    per_cell = 3 if automatic else 2
    attr = bytearray(152)
    for offset, code, value in [(0, 'H', 1), (2, 'B', 10), (3, 'B', 20),
            (8, 'B', 20), (21, 'I', model['fuses']), (25, 'H', 8), (27, 'B', 8),
            (29, 'H', array.rows), (37, 'H', 70),
            (39, 'H', per_cell*8 + 1 + 2*registered),
            (41, 'H', 21 + 2*registered), (43, 'B', 1),
            (44, 'H', 16 if registered and not automatic else 8),
            (47, 'B', 2), (49, 'B', 1)]:
        struct.pack_into('<' + code, attr, offset, value)
    if registered:
        attr[51:57] = bytes([dl.D, 0, 1, dl.D, 0, 1])
    result[3] = [bytes(attr)]
    functions = [('oe', dl.OE)]
    if registered:
        functions += [('d', dl.D), ('ar', dl.AR), ('sp', dl.SP)]
    result[4] = [dl.text_field(name, 20) + bytes([function]) for name, function in functions]

    def pin(**values):
        result[6].append(dl.record(16, dl.PIN_FIELDS, values))

    def node(**values):
        result[7].append(dl.record(39, dl.NODE_FIELDS, values))

    def link(**values):
        result[10].append(dl.record(13, dl.LINK_FIELDS, values))

    ordered = [1, *model['inputs'], 11, 10, 20]
    for line, physical in enumerate(ordered, 1):
        kind = (dl.GROUND if physical == 10 else dl.SUPPLY if physical == 20 else
                5 if registered and physical == 1 else 9 if registered and physical == 11 else 0)
        values = dict(line=line, pin=physical, kind=kind)
        if kind == 0:
            values.update(high=columns[physical][0], low=columns[physical][1])
        pin(**values)
    for line, cell in enumerate(cells, len(ordered) + 1):
        high, low = columns[cell['pin']]
        control = cell['cell_mode']
        pin(line=line, pin=cell['pin'], kind=dl.FEEDBACK, high=high, low=low,
            value=int(automatic), bits=1, fuse=control.positions[int(automatic)])
        if registered:
            # The automatic allocation shell uses the complementary logical
            # register convention; its selected fixed view exposes raw Q.
            pin(line=line, pin=cell['pin'], kind=11, variant=dl.D,
                high=low if automatic else high, low=high if automatic else low)
    if registered:
        for line, physical in enumerate((1, 11), 21):
            pin(line=line, pin=0, high=columns[physical][0], low=columns[physical][1])
    for i, cell in enumerate(cells):
        first, physical = per_cell*i + 1, cell['pin']
        oe, data = cell['products']['output_enable'], cell['products']['sum']
        node(array=first, pin=physical, extension=dl.ARRAY, kind=dl.CONTROL,
             first=oe.first_fuse, width=array.columns, terms=oe.count)
        values = dict(array=first, pin=physical, extension=dl.OE, kind=dl.CONTROL, default=2)
        if registered and not automatic:
            values.update(first=cell['cell_mode'].positions[0], width=1)
        node(**values)
        node(array=first + 1, pin=physical, extension=dl.ARRAY,
             first=data.first_fuse, width=array.columns, terms=data.count)
        for function in ([dl.NONE, dl.D] if registered else [dl.NONE]):
            target = first + 2 if automatic and function == dl.D else first + 1
            if target == first + 2:
                node(array=target, pin=physical, extension=dl.ARRAY,
                     first=data.first_fuse, width=array.columns, terms=data.count)
            for kind, polarity in [(dl.NORMAL_OUTPUT, 'normal'), (dl.INVERTED_OUTPUT, 'inverted')]:
                node(array=target, pin=physical, extension=function, kind=kind,
                     invert=int(function == dl.D and not automatic),
                     select=cell['polarity'].encode(polarity),
                     value=cell['cell_mode'].encode('registered' if function == dl.D else 'bidirectional'),
                     first=cell['polarity'].positions[0],
                     config=cell['cell_mode'].positions[0 if automatic or function == dl.D else 1],
                     width=1, bits=2 if automatic or function == dl.D else 1,
                     has_default=int(not automatic or function == dl.NONE), sharing=1, active=1)
    if registered:
        for offset, function in enumerate((dl.SP, dl.AR)):
            target, product = per_cell*8 + 1 + offset, model['controls'].product(offset)
            for cell in reversed(cells):
                node(array=target, pin=cell['pin'], extension=function, kind=dl.CONTROL,
                     default=0 if automatic else 3, sharing=int(automatic))
            node(array=target, extension=dl.ARRAY, kind=dl.CONTROL,
                 first=product.first_fuse, width=array.columns, terms=1)
    if not automatic:
        initial = int(registered)
        result[9] = [struct.pack('<IIB', c['cell_mode'].positions[0],
                                 c['cell_mode'].positions[-1], initial) for c in cells]
        fuse = model['global_selector'].positions[0]
        result[9].append(struct.pack('<IIB', fuse, fuse, initial))
        if registered:
            for line, physical, function, group in [(1, 1, dl.CK, 1), (10, 11, dl.OE_TERM, 2)]:
                link(line=line, pin=physical, extension=function, group=group, member=1, source_pin=1)
                for i, cell in enumerate(cells):
                    link(line=2*i + 2, pin=cell['pin'], extension=dl.D, group=group)
        for i, cell in enumerate(cells):
            group = i + (3 if registered else 1)
            pairs = [(2*i + 1, dl.OE, 1), (2*i + 2, dl.NONE, 0)]
            for line, function, member in pairs if registered else reversed(pairs):
                link(line=line, pin=cell['pin'], extension=function,
                     group=group, member=member, compiler_link=1)
        if registered:
            for offset, function in enumerate((dl.SP, dl.AR)):
                for i, cell in enumerate(cells):
                    group = 11 + offset*8 + i
                    link(line=17 + offset, pin=cell['pin'], extension=function,
                         group=group, member=1, compiler_link=1)
                    link(line=2*i + 2, pin=cell['pin'], extension=dl.D, group=group, compiler_link=1)
    else:
        result[12] = [dl.text_field(model['alternatives'][view], 20) + bytes([condition, 2-i])
                      for i, (view, condition) in enumerate([('registered', 1), ('combinational', 4)])]
    result[8] = plot_program(model)
    return result
