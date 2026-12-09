# SPDX-License-Identifier: BSD-2-Clause
"""PEEL arrays, independently selected outputs and internal feedback."""
import re
import struct

from .hardware import Array, FixedClock, FuseMap, Mux, Package, Register, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, expanded, symbol


def compile_model(device):
    templates, instances = device.all('macrocell_template'), device.all('macrocell')
    d = expanded(Block(device.kind, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell_template', 'macrocell')]))
    shape(Block(d.kind, fields=d.fields, children=[c for c in d.children if c.kind != 'feedback_modes']),
          ('architecture', 'mnemonic', 'profile', 'package', 'pins', 'logical_pins', 'fuses',
           'default_fuse', 'global_clock', 'normal_encoding', 'register_encoding', 'reset_row', 'preset_row'),
          ('power', 'array', 'pin_columns', 'pin_map', 'standby', 'user_row'))
    expect(d, dict(architecture='peel', default_fuse=0, global_clock='pin(1)'))
    profile = atom(d.fields['profile'])
    require(profile in ('cv8', 'cg10', 'cv10z', 'cv10_compat'), 'unsupported PEEL map profile')
    cv8, compat = profile == 'cv8', profile == 'cv10_compat'
    cells = 8 if cv8 else 10
    logical, width, rows = (20, 36, 74) if cv8 else (24, 44, 92 if profile == 'cg10' else 132)
    # The CG10 map has a DIP24 and a PLCC28 package; the PLCC numbers the
    # same 24 signals around four unconnected pins.
    plcc = compat or (profile == 'cg10' and d.fields.get('package') == symbol('PLCC28'))
    pins = 28 if plcc else logical
    expect(d, dict(logical_pins=logical, pins=pins, package='PLCC28' if plcc else f'DIP{pins}',
                   normal_encoding=0 if cv8 else 1, register_encoding=int(cv8),
                   reset_row=73 if cv8 else 0, preset_row=72 if cv8 else rows-1))
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    expect(power, dict(ground=logical//2, supply=logical))
    mapping = d.one('pin_map')
    shape(mapping, ('physical', 'unconnected'))
    require(len(mapping.fields['physical']) == logical, 'invalid logical package size')
    package = Package(atom(d.fields['package']), pins, tuple(mapping.fields['physical']),
                      tuple(mapping.fields['unconnected']), int(plcc))
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=rows, columns=width, first_fuse=0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array('logic', rows, width, **crosspoint.fields)
    expected_fuses = array.fuse_count + cells*(3 if compat else 4) + (25 if profile == 'cv10z' else 0)
    require(d.fields['fuses'] == expected_fuses, 'invalid PEEL fuse count')
    owners = FuseMap(expected_fuses)
    owners.claim_range(0, array.fuse_count, 'logic array')
    inputs = list(range(1, logical//2)) + [logical//2 + 1]
    outputs = list(range(12,20)) if cv8 else list(range(14,24))
    pinspec = d.one('pin_columns')
    shape(pinspec, ('sources',))
    sources = pinspec.fields['sources']
    require(isinstance(sources, list) and all(type(p) is int for p in sources) and
            sorted(sources) == sorted(inputs + outputs), 'PEEL columns must cover every logic pin')
    columns = {pin: (2*i, 2*i+1) for i, pin in enumerate(sources)}
    routing = {}
    require(len(d.all('feedback_modes')) == 2, 'both feedback mode tables are required')
    for mode in ('registered', 'combinational'):
        choices = (dict(register=0, sum=1, physical=3) if cv8 else
                   dict(register=int(mode == 'combinational'), physical=int(mode == 'registered')))
        if not cv8 and not compat:
            choices['sum'] = 3
        b = d.one('feedback_modes', mode)
        shape(b, tuple(choices))
        expect(b, choices)
        routing[mode] = choices
    require(len(templates) == 1 and len(instances) == cells, 'PEEL needs one template and all macrocells')
    template = templates[0]
    shape(template, ('parameters',), ('product_terms', 'setting', 'register', 'output', 'feedback'))
    require([s.name for s in template.all('setting')] == ['polarity', 'output_type', 'feedback'],
            'invalid PEEL cell settings')
    require(len(template.all('register')) == 1, 'one register per PEEL cell is required')
    parameters = [atom(p) for p in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
    require(len(set(parameters)) == len(parameters), 'duplicate cell parameters')
    occupied = {d.fields['reset_row'], d.fields['preset_row']}
    result = []
    for instance in instances:
        require(instance.parent == template.name and not instance.children and
                set(instance.fields) == set(parameters), 'invalid PEEL cell instance')
        env = dict(d.fields, **expanded(instance).fields)
        c = expanded(Block(template.kind, children=template.children), env)
        termspec = c.one('product_terms')
        shape(termspec, ('sum', 'output_enable'))
        terms = {}
        for name in termspec.fields:
            args = call(termspec.fields[name], 'rows' if name == 'sum' else 'product',
                        3 if name == 'sum' else 2)
            require(args[0] == symbol('logic'), 'PEEL products must use logic array')
            product = array.product(*args[1:])
            for row in range(product.first_row, product.first_row + product.count):
                require(row not in occupied, 'overlapping PEEL products')
                occupied.add(row)
            terms[name] = product
        selectors = {}
        for name, choices in [('polarity', dict(normal=1-int(cv8), inverted=int(cv8))),
                              ('output_type', dict(registered=int(cv8), combinational=1-int(cv8)))]:
            setting = c.one('setting', name)
            shape(setting, ('fuses', *choices))
            expect(setting, choices)
            require(isinstance(setting.fields['fuses'], list) and len(setting.fields['fuses']) == 1,
                    'PEEL output setting must use one fuse')
            selectors[name] = Selector(tuple(setting.fields['fuses']), choices)
            owners.claim(selectors[name].positions, f'{instance.name}.{name}')
        setting = c.one('setting', 'feedback')
        shape(setting, ('fuses',))
        positions = setting.fields['fuses']
        require(isinstance(positions, list) and len(positions) == (1 if compat else 2),
                'invalid feedback selector width')
        owners.claim(positions, f'{instance.name}.feedback')
        fb = c.one('feedback')
        shape(fb, ('register', 'sum', 'physical'))
        output = c.one('output')
        shape(output, ('pin', 'registered', 'combinational', 'enable'))
        pin = integer(output.fields['pin'], outputs[0], outputs[-1], 'macrocell pin')
        expect(output, dict(registered='polarity(state.q)', combinational='polarity(sum)', enable='output_enable'))
        expect(fb, dict(register='inverted(state.q)', sum='sum', physical=f'pin_level({pin})'))
        muxes = {mode: Mux(Selector(tuple(positions), choices),
                           {name: fb.fields[name] for name in choices}) for mode, choices in routing.items()}
        reg = c.one('register', 'state')
        shape(reg, ('data', 'clock', 'edge', 'type', 'power_up', 'asynchronous_reset', 'synchronous_preset'))
        expect(reg, dict(data='sum', clock='device.global_clock', edge='rising', type='d', power_up='low',
                         asynchronous_reset=f'product(logic,{d.fields["reset_row"]})',
                         synchronous_preset=f'product(logic,{d.fields["preset_row"]})'))
        register = Register('state', terms['sum'], FixedClock(d.fields['global_clock']), 'd',
                            array.product(d.fields['reset_row']), array.product(d.fields['preset_row']), 'low')
        result.append(dict(pin=pin, products=terms, register=register, feedback=muxes, **selectors))
    require(occupied == set(range(rows)) and sorted(c['pin'] for c in result) == outputs,
            'missing PEEL products or duplicate outputs')
    result.sort(key=lambda c: -c['pin'])
    first = 1
    capacities = [8]*cells if cv8 or profile == 'cg10' else [8,10,12,14,16,16,14,12,10,8]
    for i, cell in enumerate(result):
        config = array.fuse_count + i*(2 if compat else 4)
        require(cell['polarity'].positions == (config,) and cell['output_type'].positions == (config+1,),
                'output selector coordinates must follow cell order')
        expected = (array.fuse_count+2*cells+i,) if compat else (config+2,config+3)
        require(cell['feedback']['registered'].selector.positions == expected, 'invalid feedback fuse coordinates')
        require(cell['products']['sum'] == array.product(i*8 if cv8 else first+1, capacities[i]) and
                cell['products']['output_enable'] == array.product(64+i if cv8 else first),
                'invalid PEEL product distribution')
        first += capacities[i]+1
    standby, signature = None, None
    if profile == 'cv10z':
        standby = d.one('standby')
        shape(standby, ('fuse', 'automatic', 'disabled'))
        expect(standby, dict(fuse=5848, automatic=0, disabled=1))
        standby = Selector((standby.fields['fuse'],), dict(automatic=0, disabled=1))
        owners.claim(standby.positions, 'automatic standby')
        signature = d.one('user_row')
        shape(signature, ('first_fuse', 'bits'))
        expect(signature, dict(first_fuse=5849, bits=24))
        owners.claim_range(signature.fields['first_fuse'], signature.fields['bits'], 'signature')
        signature = dict(signature.fields)
    else:
        require(not d.all('standby') and not d.all('user_row'), 'unexpected optional fuses')
    owners.complete()
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    return dict(name=device.name, architecture='peel', mnemonic=mnemonic, variants={mnemonic: ()},
                profile=profile, package=package, fuses=expected_fuses, array=array, inputs=inputs,
                columns=columns, cells=result, signature=signature, standby=standby, fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result = []

    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))

    array = model['array']
    emit(9, text='')
    emit(3, 1, 1, array.rows, 0, array.first_fuse)
    emit(7, 1)
    emit(5, 1, 0, 0, 1, array.columns, 'x-')
    emit(10, 1, 1)
    emit(8, 1, d=array.columns)
    for group, cell in enumerate(model['cells'], 2):
        feedback = cell['feedback']['registered'].selector.positions
        for register, value in [(2, model['package'].number(cell['pin'])),
                                (3, cell['polarity'].positions[0]), (4, feedback[0]),
                                (5, cell['products']['output_enable'].first_fuse),
                                (6, cell['products']['sum'].first_fuse)]:
            emit(14, group, register, value)
        emit(3, group, 1, 1)
        emit(17, group, 2, 0, text='Pin #')
        emit(17, group, 5, 0, text=' OE')
        emit(17, group, 6, 0, text=' Data')
        for register, label, count in [(3, ' Out', 2), (4, ' FB', len(feedback))]:
            emit(7, group, register)
            emit(4, group, text=label)
            emit(5, group, register, 0, 1, count, 'x-')
        emit(10, group, 1)
        emit(8, group)
    if model['standby']:
        for group, label, first, count in [
                (len(model['cells'])+2, 'Standby', model['standby'].positions[0], 1),
                (len(model['cells'])+3, 'User', model['signature']['first_fuse'], model['signature']['bits'])]:
            emit(3, group, 1, 1, 0, first)
            emit(4, group, text=label)
            emit(7, group)
            emit(5, group, 0, 0, 1, count, 'x-')
            emit(10, group, 1)
            emit(8, group)
    emit(2, text='')
    return result


def sections(model, options):
    from . import binary as dl
    require(not options, 'PEEL map profiles use their own device declarations')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    profile, package, cells = model['profile'], model['package'], model['cells']
    cv8, compat = profile == 'cv8', profile == 'cv10_compat'
    count, array, columns = len(cells), model['array'], model['columns']
    logical = len(package.physical)
    attr = bytearray(152)
    for offset, code, value in [(0, 'H', 1), (2, 'B', package.number(logical//2)),
            (3, 'B', package.number(logical)), (8, 'B', package.pins),
            (11, 'B', len(package.unconnected)), (21, 'I', model['fuses']),
            (25, 'H', count), (27, 'B', count), (29, 'H', array.rows),
            (37, 'H', 140 if cv8 else 120), (39, 'H', 2*count + (4 if cv8 else 3)),
            (41, 'H', package.pins+1), (43, 'B', 1), (44, 'H', count if cv8 else 3*count),
            (48, 'B', int(cv8)), (49, 'B', 1)]:
        struct.pack_into('<' + code, attr, offset, value)
    attr[51:57] = bytes([dl.D, 0, 1, dl.D, 0, 1])
    if model['signature']:
        attr[61] = model['signature']['bits']
        struct.pack_into('<I', attr, 62, model['signature']['first_fuse'])
    result[3] = [bytes(attr)]
    functions = [('oe', dl.OE), ('d', dl.D), ('ar', dl.AR), ('sp', dl.SP)]
    functions += ([('int', 38), ('dfb', dl.DFB), ('io', dl.IO)] if cv8 else
                  [('io', dl.IO), ('dfb', dl.DFB)] + ([] if compat else [('int', 38)]))
    result[4] = [dl.text_field(name, 20) + bytes([code]) for name, code in functions]

    def pin(**values):
        result[6].append(dl.record(16, dl.PIN_FIELDS, values))

    def node(**values):
        result[7].append(dl.record(39, dl.NODE_FIELDS, values))

    def link(**values):
        result[10].append(dl.record(13, dl.LINK_FIELDS, values))

    bypin = {c['pin']: c for c in cells}
    if compat:
        order = list(columns) + [logical//2, logical]
    else:
        order = (list(range(1, 10)) + [11, 10, 20] if cv8 else
                 list(range(1, 14)) + [24]) + [c['pin'] for c in cells]
    for line, p in enumerate(order, 1):
        physical = package.number(p)
        if p not in bypin:
            kind = dl.GROUND if p == logical//2 else dl.SUPPLY if p == logical else dl.CLOCK if p == 1 else 0
            values = dict(line=line, pin=physical, kind=kind)
            if p in columns:
                values.update(high=columns[p][0], low=columns[p][1])
            pin(**values)
            continue
        cell = bypin[p]
        base = cell['polarity'].positions[0]
        feedback = cell['feedback']['registered'].selector
        common = dict(line=line, pin=physical, high=columns[p][0], low=columns[p][1])
        if cv8:
            for kind, variant, extension, choice in [(dl.FEEDBACK, 0, dl.NONE, 'physical'),
                    (11, dl.D, dl.NONE, 'register'), (11, 0, 38, 'sum'),
                    (11, 0, dl.DFB, 'register'), (dl.FEEDBACK, 0, dl.IO, 'physical')]:
                pin(**common, kind=kind, variant=variant, extension=extension,
                    value=feedback.encode(choice), bits=len(feedback.positions), fuse=feedback.positions[0])
        elif compat:
            for kind, variant, extension, value, fuse in [
                    (dl.FEEDBACK, 0, dl.NONE, 1, base+1), (11, dl.D, dl.NONE, 0, base+1),
                    (11, 0, dl.DFB, 1, feedback.positions[0]),
                    (dl.FEEDBACK, 0, dl.IO, 1, feedback.positions[0])]:
                pin(**common, kind=kind, variant=variant, extension=extension, value=value, bits=1, fuse=fuse)
        else:
            pin(**common, kind=11, variant=dl.D, bits=2, fuse=feedback.positions[0])
            if profile == 'cg10':
                pin(**common, kind=dl.COMBINATIONAL, value=1, bits=3, fuse=base+1)
            else:
                # Its initialized feedback bit is selected by the output
                # record; the plain combinational input has no fuse write.
                pin(**common, kind=dl.COMBINATIONAL, fuse=feedback.positions[0])
            for kind, variant, extension, value in [(dl.FEEDBACK, 0, dl.DFB, 1),
                    (11, 0, 38, 3), (dl.COMBINATIONAL, 255, dl.IO, 1)]:
                pin(**common, kind=kind, variant=variant, extension=extension,
                    value=value, bits=2, fuse=feedback.positions[0])
    for line, physical in enumerate(package.unconnected, len(order)+1):
        pin(line=line, pin=physical, kind=19)

    def product(number, terms, p=0):
        node(array=number, pin=package.number(p), extension=dl.ARRAY,
             first=terms.first_fuse, width=array.columns, terms=terms.count)

    def control(number, function, terms):
        for cell in cells:
            node(array=number, pin=package.number(cell['pin']), extension=function, kind=dl.CONTROL, default=3)
        product(number, terms)

    def enable(number, cell):
        product(number, cell['products']['output_enable'], cell['pin'])
        node(array=number, pin=package.number(cell['pin']), extension=dl.OE, kind=dl.CONTROL, default=2)

    def output(number, cell):
        product(number, cell['products']['sum'], cell['pin'])
        for function, mode in [(dl.NONE, 'combinational'), (dl.D, 'registered')]:
            for kind, polarity in [(dl.INVERTED_OUTPUT, 'inverted'), (dl.NORMAL_OUTPUT, 'normal')]:
                selection = cell['polarity'].encode(polarity) | (cell['output_type'].encode(mode) << 1)
                if cv8:
                    selection |= cell['feedback'][mode].selector.encode('register' if function else 'physical') << 2
                node(array=number, pin=package.number(cell['pin']), extension=function, kind=kind,
                     invert=int(function == dl.D and kind == dl.NORMAL_OUTPUT), select=selection,
                     first=cell['polarity'].positions[0], width=4 if cv8 else 3 if profile == 'cv10z' else 2,
                     has_default=1, sharing=1, active=1)

    if cv8:
        control(1, dl.SP, cells[0]['register'].synchronous_preset)
        control(2, dl.AR, cells[0]['register'].asynchronous_reset)
        for i, cell in enumerate(cells):
            enable(i+3, cell)
        for i, cell in enumerate(cells):
            output(i+count+3, cell)
    else:
        control(1, dl.AR, cells[0]['register'].asynchronous_reset)
        for i, cell in enumerate(cells):
            enable(2*i+2, cell)
            output(2*i+3, cell)
        control(2*count+2, dl.SP, cells[0]['register'].synchronous_preset)
    if cv8 or profile == 'cv10z':
        for cell in cells:
            first = cell['polarity'].positions[0] if cv8 else cell['feedback']['registered'].selector.positions[0]
            last = cell['feedback']['registered'].selector.positions[-1] if cv8 else first
            result[9].append(struct.pack('<IIB', first, last, 1))

    def clock():
        group = count+1 if cv8 else 1
        link(line=1, pin=package.number(1), extension=dl.CK, group=group, member=1, source_pin=1)
        for i, cell in enumerate(cells):
            link(line=i+count+3 if cv8 else 2*i+3, pin=package.number(cell['pin']), extension=dl.D, group=group)

    def enables():
        for i, cell in enumerate(cells):
            group, data, oe = (i+1, i+count+3, i+3) if cv8 else (i+2, 2*i+3, 2*i+2)
            entries = [(data, dl.NONE, 0), (data, dl.D, 0), (oe, dl.OE, 1)]
            if not cv8:
                entries = entries[-1:] + entries[:-1]
            for line, function, member in entries:
                link(line=line, pin=package.number(cell['pin']), extension=function,
                     group=group, member=member, compiler_link=1)

    if cv8:
        enables()
        clock()
    else:
        clock()
        enables()
    for function, target, first_group in [(dl.AR, 2 if cv8 else 1, count+2),
                                         (dl.SP, 1 if cv8 else 2*count+2, 2*count+2)]:
        for i, cell in enumerate(cells):
            entries = [(i+count+3 if cv8 else 2*i+3, dl.D, 0), (target, function, 1)]
            for line, extension, member in entries if cv8 else reversed(entries):
                link(line=line, pin=package.number(cell['pin']), extension=extension,
                     group=first_group+i, member=member, compiler_link=1)
    result[8] = plot_program(model)
    return result
