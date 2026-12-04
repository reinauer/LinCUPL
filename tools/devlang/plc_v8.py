# SPDX-License-Identifier: BSD-2-Clause
"""Lower PLC V8 arrays, per-cell modes and shared clock/enable routing."""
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
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse',
              'inputs', 'outputs', 'global_clock', 'global_enable', 'mode'),
          ('power', 'array', 'pin_columns', 'setting', 'mode_devices'))
    expect(d, dict(architecture='plc_v8', default_fuse=0, global_clock='pin(1)'))
    pins = integer(d.fields['pins'], 20, 24, 'package pins')
    require(pins in (20, 24), 'PLC V8 requires DIP20 or DIP24')
    expect(d, dict(package=f'DIP{pins}', global_enable=f'inverted(pin({pins // 2 + 1}))'))
    wide, width = pins == 24, 44 if pins == 24 else 36
    inputs = list(range(2, pins // 2)) + ([14, 23] if wide else [])
    last = 22 if wide else 19
    outputs = list(range(last - 7, last + 1))
    require(d.fields['inputs'] == inputs and d.fields['outputs'] == outputs, 'invalid PLC pin allocation')
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    expect(power, dict(ground=pins // 2, supply=pins))
    mnemonic, mode = atom(d.fields['mnemonic']), atom(d.fields['mode'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    require(mode in ('automatic', 'registered', 'combinational'), 'invalid PLC compiler mode')
    a = d.one('array', 'logic')
    require(len(d.all('array')) == len(d.all('setting')) == 1, 'PLC requires one array and global selector')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=72, columns=width, first_fuse=0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array('logic', 72, width, **crosspoint.fields)
    require(d.fields['fuses'] == array.fuse_count + 25, 'invalid PLC fuse count')
    owners = FuseMap(d.fields['fuses'])
    owners.claim_range(0, array.fuse_count, 'logic array')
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
    alternatives, enable_view = {}, None
    if mode == 'automatic':
        choices = d.one('mode_devices')
        shape(choices, ('registered', 'combinational', 'output_enable'))
        alternatives = {k: atom(choices.fields[k]) for k in ('registered', 'combinational')}
        require(atom(choices.fields['output_enable']) in alternatives, 'invalid output-enable view')
        enable_view = atom(choices.fields['output_enable'])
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
        shape(reg, ('data', 'clock', 'edge', 'type', 'power_up'))
        expect(reg, dict(data='polarity(sum)', clock='device.global_clock', edge='rising', type='d', power_up='low'))
        register = Register('state', terms['sum'], FixedClock(d.fields['global_clock']), 'd', None, None, 'low')
        output = cell.one('output')
        shape(output, ('pin', 'registered', 'combinational', 'registered_enable', 'bidirectional_enable',
                       'input_enable', 'output_enable'))
        expect(output, dict(registered='inverted(state.q)', combinational='inverted(polarity(sum))',
                            registered_enable='device.global_enable', bidirectional_enable='output_enable',
                            input_enable='never', output_enable='always'))
        pin = integer(output.fields['pin'], outputs[0], outputs[-1], 'output pin')
        feedback = cell.one('feedback')
        shape(feedback, ('registered', 'bidirectional', 'input', 'output'))
        expect(feedback, dict(registered='inverted(state.q)', bidirectional=f'pin_level({pin})',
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
    return dict(name=device.name, architecture='plc_v8', mnemonic=mnemonic,
                variants={mnemonic: ()}, package=Package(f'DIP{pins}', pins, tuple(range(1, pins+1))),
                fuses=d.fields['fuses'], inputs=inputs, enable_pin=pins // 2 + 1, array=array, columns=routes, cells=cells,
                global_selector=global_selector, global_clock=d.fields['global_clock'],
                global_enable=d.fields['global_enable'], power=power.fields,
                mode=mode, alternatives=alternatives,
                enable_view=enable_view, fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result = []
    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))
    emit(9, text='')
    emit(3, 0, 1, 1, 0, model['global_selector'].positions[0])
    emit(4, text='Controls')
    emit(7)
    emit(5, 0, 0, 0, 1, 1, 'x-')
    emit(10, 0, 1)
    emit(8)
    for group, cell in enumerate(model['cells'], 1):
        header, data = 2*group-1, 2*group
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
    require(not options, 'PLC compiler views are selected by inheritance')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    pins = model['package'].pins
    cells, array, columns = model['cells'], model['array'], model['columns']
    registered = model['mode'] != 'combinational'
    clock, enable, ground = 1, pins // 2 + 1, pins // 2
    # Inactive clock/enable columns retain anonymous compiler line IDs.
    placeholders = registered or pins == 24
    per_cell = 3 if registered else 2
    attr = bytearray(152)
    for offset, code, value in [(0, 'H', 1), (2, 'B', ground), (3, 'B', pins),
            (8, 'B', pins), (21, 'I', model['fuses']), (25, 'H', 8), (27, 'B', 8),
            (29, 'H', array.rows), (37, 'H', 70), (39, 'H', per_cell * 8 + 1),
            (41, 'H', pins + 1 + 2 * placeholders), (43, 'B', 1), (44, 'H', 8),
            (47, 'B', 2), (49, 'B', 1)]:
        struct.pack_into('<' + code, attr, offset, value)
    attr[51:57] = bytes([dl.D, 0, 1, dl.D, 0, 1])
    result[3] = [bytes(attr)]
    result[4] = [dl.text_field(n, 20) + bytes([v]) for n, v in
                 [('oe', dl.OE)] + ([('d', dl.D)] if registered else [])]

    def pin(**v):
        result[6].append(dl.record(16, dl.PIN_FIELDS, v))

    def node(**v):
        result[7].append(dl.record(39, dl.NODE_FIELDS, v))

    def link(**v):
        result[10].append(dl.record(13, dl.LINK_FIELDS, v))

    lines = {}
    ordered = [clock, *model['inputs'], enable, ground, pins]
    for line, p in enumerate(ordered, 1):
        lines[p] = line
        kind = (dl.GROUND if p == ground else dl.SUPPLY if p == pins else
                5 if registered and p == clock else 9 if registered and p == enable else 0)
        values = dict(line=line, pin=p, kind=kind)
        if kind == 0:
            values.update(high=columns[p][0], low=columns[p][1])
        pin(**values)
    for line, cell in enumerate(cells, len(ordered) + 1):
        p, control = cell['pin'], cell['cell_mode']
        high, low = columns[p]
        pin(line=line, pin=p, kind=dl.FEEDBACK, high=high, low=low,
            value=1, bits=1, fuse=control.positions[1])
        # The registered feedback selector exposes physical Q-bar.
        pin(line=line, pin=p, kind=11, variant=dl.D, high=high, low=low)
    if placeholders:
        for line, p in enumerate((clock, enable), len(ordered) + len(cells) + 1):
            pin(line=line, pin=0, high=columns[p][0], low=columns[p][1])
    for i, cell in enumerate(cells):
        first, p = per_cell * i + 1, cell['pin']
        for n, terms, kind in [(first, cell['products']['output_enable'], dl.CONTROL),
                              (first + 1, cell['products']['sum'], 0)] + (
                              [(first + 2, cell['products']['sum'], 0)] if registered else []):
            node(array=n, pin=p, extension=dl.ARRAY, kind=kind,
                 first=terms.first_fuse, width=array.columns, terms=terms.count)
            if n == first:
                node(array=n, pin=p, extension=dl.OE, kind=dl.CONTROL, default=2)
            else:
                extension = dl.D if n == first + 2 else dl.NONE
                mode = 'registered' if extension else 'bidirectional'
                for kind, polarity in [(dl.NORMAL_OUTPUT, 'normal'), (dl.INVERTED_OUTPUT, 'inverted')]:
                    node(array=n, pin=p, extension=extension, kind=kind,
                         select=cell['polarity'].encode(polarity), value=cell['cell_mode'].encode(mode),
                         first=cell['polarity'].positions[0], config=cell['cell_mode'].positions[0],
                         width=1, bits=2, has_default=int(not extension), sharing=1, active=1)
    if registered:
        for p, extension, group in [(clock, dl.CK, 1), (enable, dl.OE_TERM, 2)]:
            link(line=lines[p], pin=p, extension=extension, group=group, member=1, source_pin=1)
            for i, cell in enumerate(cells):
                link(line=per_cell * i + 3, pin=cell['pin'], extension=dl.D, group=group)
    for i, cell in enumerate(cells):
        group = i + 3 if registered or pins == 24 else i + 1
        link(line=per_cell * i + 2, pin=cell['pin'], group=group, compiler_link=1)
        link(line=per_cell * i + 1, pin=cell['pin'], extension=dl.OE,
             group=group, member=1, compiler_link=1)
    fuse = model['global_selector'].positions[0]
    result[9] = [struct.pack('<IIB', fuse, fuse,
                            model['global_selector'].encode('clock_enable' if registered else 'inputs'))]
    result[8] = plot_program(model)
    if model['mode'] == 'automatic':
        choices = [('registered', 1), ('combinational', 4)]
        if model['enable_view'] == 'registered':
            choices.insert(1, ('registered', 2))
        result[12] = [dl.text_field(model['alternatives'][view], 20) + bytes([condition, len(choices) - i])
                      for i, (view, condition) in enumerate(choices)]
    return result
