# SPDX-License-Identifier: BSD-2-Clause
"""Lower V8 macrocells, input paths and package maps to DL records."""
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
    hd = atom(d.fields['architecture']) == 'palce16v8hd'
    isp = atom(d.fields['architecture']) == 'gal16z8'
    vp = atom(d.fields['architecture']) in ('gal16vp8', 'gal20vp8')
    buffered = hd or vp
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse',
              'inputs', 'outputs', 'global_clock', 'global_enable', 'mode'),
          ('power', 'array', 'pin_columns', 'setting', 'signature', 'product_disable',
           'mode_devices', 'pin_map', 'power_down') + (('latch_bank',) if hd else ()) +
          (('programming',) if isp else ()) + (('mode_behavior',) if vp else ()))
    architecture = atom(d.fields['architecture'])
    require(architecture in ('gal16v8', 'gal20v8', 'palce16v8hd', 'gal16vp8', 'gal20vp8', 'gal16z8'), 'unsupported V8 architecture')
    wide = architecture in ('gal20v8', 'gal20vp8')
    npins, width, first_output = (24, 40, 15) if wide else (20, 32, 12)
    ground, enable_pin = npins // 2, npins // 2 + 1
    outputs = list(range(first_output, first_output + 8))
    inputs = list(range(2, ground)) + ([14, 23] if wide else [])
    grounds, supplies = [ground], [npins]
    programming = None
    if isp:
        npins, ground, enable_pin = 24, 12, 13
        inputs, outputs = list(range(3, 11)), list(range(15, 23))
        grounds, supplies = [12], [24]
        control = d.one('programming')
        shape(control, ('clock', 'data_in', 'data_out', 'mode'), ('output_control',))
        expect(control, dict(clock='pin(2)', data_in='pin(11)', data_out='pin(14)', mode='pin(23)'))
        tc = control.one('output_control')
        shape(tc, ('fuse', 'release', 'hold', 'selection'))
        expect(tc, dict(fuse=2194, release=0, hold=1))
        selection = atom(tc.fields['selection'])
        require(selection in ('release', 'hold'), 'invalid programming output state')
        programming = dict(pins=[2, 11, 14, 23], fuse=tc.fields['fuse'],
                           value=tc.fields[selection])
    if hd:
        npins, ground, enable_pin = 24, 12, 10
        inputs, outputs = list(range(2, 10)), [13, 14, 15, 16, 19, 20, 22, 23]
        grounds, supplies = [12, 17, 21], [11, 18, 24]
    if vp:
        ground, enable_pin = 18 if wide else 15, 12 if wide else 10
        outputs = [14, 15, 16, 17, 19, 20, 21, 22] if wide else [11, 12, 13, 14, 16, 17, 18, 19]
        inputs = [2, 3, 4, 5, 7, 8, 9, 10, 11, 13, 23, 24] if wide else [2, 3, 4, 6, 7, 8, 9, 20]
        grounds, supplies = [ground], [6 if wide else 5]
    base_fuses = 64 * width + 146
    expect(d, dict(default_fuse=0, global_clock='pin(1)',
                   global_enable=f'inverted(pin({enable_pin}))'))
    package_name = atom(d.fields['package'])
    if package_name == f'DIP{npins}':
        require(d.fields['pins'] == npins and not d.all('pin_map'), 'invalid DIP package')
        package = Package(package_name, npins, tuple(range(1, npins + 1)))
    else:
        require((wide or hd or isp) and package_name == 'PLCC28' and d.fields['pins'] == 28, 'unsupported V8 package')
        mapping = d.one('pin_map')
        shape(mapping, ('physical', 'unconnected'))
        require(isinstance(mapping.fields['physical'], list) and len(mapping.fields['physical']) == npins
                and isinstance(mapping.fields['unconnected'], list), 'invalid reference package map')
        package = Package(package_name, 28, tuple(mapping.fields['physical']),
                          tuple(mapping.fields['unconnected']), drawing=4)
    mnemonic, mode = atom(d.fields['mnemonic']), atom(d.fields['mode'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    require(mode in ('automatic', 'registered', 'complex', 'simple'), 'invalid V8 mode')
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    expect(power, dict(ground=grounds if hd else ground, supply=supplies if hd else supplies[0]))
    require(d.fields['inputs'] == inputs and d.fields['outputs'] == outputs, 'invalid V8 pin allocation')
    a = d.one('array', 'logic')
    require(len(d.all('array')) == 1 and len(d.all('setting')) == 1,
            'V8 requires one logic array and one mode selector')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=64, columns=width, first_fuse=0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array(a.name, a.fields['rows'], a.fields['columns'], a.fields['first_fuse'], **crosspoint.fields)
    owners = FuseMap(d.fields['fuses'])
    owners.claim_range(array.first_fuse, array.fuse_count, 'logic array')
    power_down = None
    if d.all('power_down'):
        require(not buffered and not isp, 'this V8 architecture has no power-down selector')
        pd = d.one('power_down')
        shape(pd, ('control', 'fuse', 'disabled', 'pin_controlled', 'selection'))
        pd_pin = 4
        expect(pd, dict(control=f'pin({pd_pin})', fuse=base_fuses,
                        disabled=0, pin_controlled=1, selection='pin_controlled'))
        power_down = dict(pin=pd_pin, fuse=pd.fields['fuse'], value=pd.fields['pin_controlled'])
        owners.claim([power_down['fuse']], 'power-down option')
    if programming:
        owners.claim([programming['fuse']], 'programming output control')
    require(d.fields['fuses'] == base_fuses + (32 if hd else 8 if vp else bool(power_down or programming)), 'invalid V8 fuse count')
    setting = d.one('setting', 'mode')
    shape(setting, ('fuses', 'registered', 'complex', 'simple'))
    expect(setting, dict(fuses=[base_fuses - 2, base_fuses - 1], registered=2, complex=3, simple=1))
    selector = Selector(tuple(setting.fields['fuses']),
                        {k: setting.fields[k] for k in ('registered', 'complex', 'simple')})
    owners.claim(selector.positions, 'device mode')
    signature = d.one('signature')
    shape(signature, ('first_fuse', 'bits', 'byte_order', 'bit_order', 'default_bit'))
    expect(signature, dict(first_fuse=array.fuse_count + 8, bits=64, byte_order='text_order',
                           bit_order='most_significant_first', default_bit=0))
    owners.claim_range(signature.fields['first_fuse'], signature.fields['bits'], 'signature')
    disable = d.one('product_disable')
    shape(disable, ('first_fuse', 'bits', 'enabled', 'disabled'))
    expect(disable, dict(first_fuse=array.fuse_count + 80, bits=64, enabled=1, disabled=0))
    owners.claim_range(disable.fields['first_fuse'], disable.fields['bits'], 'product disables')
    columns = d.one('pin_columns')
    shape(columns, ('registered', 'complex', 'simple'))
    routes = {}
    for name, feedback in [('registered', outputs), ('complex', outputs[1:-1]),
                           ('simple', outputs[:3] + outputs[5:])]:
        pins = columns.fields[name]
        expected = set(inputs) | set(feedback)
        if name != 'registered':
            expected |= {1, enable_pin}
        require(isinstance(pins, list) and len(pins) == width // 2 and
                all(type(p) is int for p in pins) and set(pins) == expected,
                f'{name}: column sources must cover the available inputs and feedback')
        routes[name] = {pin: (2 * i, 2 * i + 1) for i, pin in enumerate(pins)}
    complex_always, unresolved_simple_inputs = False, []
    if vp:
        behavior = d.one('mode_behavior')
        shape(behavior, ('complex', 'unresolved_simple_inputs'))
        expect(behavior, dict(complex='always_combinational',
                              unresolved_simple_inputs=outputs[3:5]))
        complex_always = True
        unresolved_simple_inputs = behavior.fields['unresolved_simple_inputs']
    latches, latch_controls = {}, {}
    if hd:
        require([b.name for b in d.all('latch_bank')] == ['inputs', 'feedback'],
                'PALCE16V8HD requires input and feedback latch banks')
        for name, start, sources in [('inputs', 2194, inputs),
                                     ('feedback', 2202, list(range(2, width, 4)))]:
            bank = d.one('latch_bank', name)
            source_field = 'pins' if name == 'inputs' else 'true_columns'
            shape(bank, (source_field, 'fuses', 'enable', 'transparent', 'bypass', 'latched'))
            expect(bank, {source_field: sources, 'fuses': list(range(start, start + 8)),
                          'enable': 'pin(4)', 'transparent': 'high', 'bypass': 1, 'latched': 0})
            selectors = [Selector((f,), dict(bypass=1, latched=0)) for f in bank.fields['fuses']]
            for s in selectors:
                owners.claim(s.positions, f'{name} latch bypass')
            latches[name] = dict(zip(sources, selectors))
            latch_controls[name] = (bank.fields['enable'], bank.fields['transparent'])
    alternatives = {}
    prefer_complex_feedback = False
    if mode == 'automatic':
        targets = d.one('mode_devices')
        targets.fields.setdefault('combinational_feedback', symbol('complex'))
        shape(targets, ('registered', 'complex', 'simple', 'combinational_feedback'))
        require(targets.fields['combinational_feedback'] in (symbol('complex'), symbol('simple')),
                'combinational feedback preference must be complex or simple')
        prefer_complex_feedback = targets.fields['combinational_feedback'] == symbol('complex')
        alternatives = {k: atom(targets.fields[k]) for k in ('registered', 'complex', 'simple')}
        require(all(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', n)
                    for n in alternatives.values()), 'invalid mode device mnemonic')
        require(len(set(alternatives.values())) == 3 and mnemonic not in alternatives.values(),
                'mode devices must be distinct and cannot refer to the automatic entry')
    else:
        require(not d.all('mode_devices'), 'fixed modes cannot select alternative devices')
    require(len(templates) == 1 and len(instances) == 8, 'V8 requires a template and eight cells')
    template = templates[0]
    shape(template, ('parameters',), ('product_terms', 'setting', 'register', 'output', 'feedback'))
    require([s.name for s in template.all('setting')] ==
            ['polarity', 'cell_mode'] + (['register_type'] if hd else []) + (['buffer'] if buffered else []) and
            [r.name for r in template.all('register')] == ['state'], 'invalid V8 cell controls')
    parameters = [atom(v) for v in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
    require(len(set(parameters)) == len(parameters), 'duplicate template parameter')
    cells, occupied = [], set()
    for instance in instances:
        require(instance.parent == template.name and not instance.children and
                set(instance.fields) == set(parameters), 'invalid macrocell template instance')
        env = expanded(instance).fields
        require(all(type(v) is int for v in env.values()), 'template parameters must be integers')
        cell = expanded(Block(template.kind, children=template.children), env)
        products = cell.one('product_terms')
        shape(products, ('registered', 'simple', 'combinational', 'output_enable'))
        terms = {}
        for name in products.fields:
            args = call(products.fields[name], 'product' if name == 'output_enable' else 'rows',
                        2 if name == 'output_enable' else 3)
            require(args[0] == symbol('logic'), 'cell products must use the logic array')
            terms[name] = array.product(*args[1:])
        first = terms['registered'].first_row
        require(first % 8 == 0 and terms['registered'].count == 8 and
                terms['simple'] == terms['registered'] and
                terms['combinational'] == array.product(first + 1, 7) and
                terms['output_enable'] == array.product(first), 'invalid V8 product allocation')
        rows = set(range(first, first + 8))
        require(not occupied & rows, 'overlapping macrocell product rows')
        occupied.update(rows)
        polarity = cell.one('setting', 'polarity')
        shape(polarity, ('fuses', 'inverted', 'normal'))
        expect(polarity, dict(inverted=0, normal=1))
        require(isinstance(polarity.fields['fuses'], list) and len(polarity.fields['fuses']) == 1,
                'polarity requires one fuse')
        polarity = Selector(tuple(polarity.fields['fuses']), dict(inverted=0, normal=1))
        owners.claim(polarity.positions, f'{instance.name}.polarity')
        ac1 = cell.one('setting', 'cell_mode')
        shape(ac1, ('fuses', 'registered', 'combinational', 'simple_output', 'simple_input'))
        expect(ac1, dict(registered=0, combinational=1, simple_output=0, simple_input=1))
        require(isinstance(ac1.fields['fuses'], list) and len(ac1.fields['fuses']) == 1,
                'cell mode requires one fuse')
        registered = Selector(tuple(ac1.fields['fuses']), dict(registered=0, combinational=1))
        simple = Selector(tuple(ac1.fields['fuses']), dict(simple_output=0, simple_input=1))
        owners.claim(registered.positions, f'{instance.name}.cell_mode')
        reg = cell.one('register', 'state')
        shape(reg, ('data', 'clock', 'edge', 'type', 'power_up'))
        expect(reg, dict(data='polarity(sum)', clock='device.global_clock', edge='rising',
                         type='register_type' if hd else 'd', power_up='low'))
        extra = {}
        if buffered:
            controls = ([('register_type', dict(d=1, t=0))] if hd else [])
            controls += [('buffer', dict(totem_pole=1, open_drain=0))]
            for name, choices in controls:
                control = cell.one('setting', name)
                shape(control, ('fuses', *choices))
                expect(control, choices)
                require(isinstance(control.fields['fuses'], list) and len(control.fields['fuses']) == 1,
                        f'{name} requires one fuse')
                extra[name] = Selector(tuple(control.fields['fuses']), choices)
                owners.claim(extra[name].positions, f'{instance.name}.{name}')
        register = Register('state', terms['registered'], FixedClock(d.fields['global_clock']),
                            extra.get('register_type', 'd'), None, None, 'low')
        output = cell.one('output')
        shape(output, ('pin', 'registered', 'combinational', 'registered_enable',
                       'combinational_enable', 'simple_enable') + (('buffer',) if buffered else ()))
        expect(output, dict(registered='inverted(state.q)', combinational='inverted(polarity(sum))',
                            registered_enable='device.global_enable', combinational_enable='output_enable',
                            simple_enable='always'))
        if buffered:
            expect(output, dict(buffer='buffer'))
        pin = integer(output.fields['pin'], outputs[0], outputs[-1], 'output pin')
        fb = cell.one('feedback')
        shape(fb, ('registered', 'combinational'))
        expect(fb, dict(registered='inverted(state.q)', combinational=f'pin_level({pin})'))
        cells.append(dict(pin=pin, products=terms, polarity=polarity, registered=registered,
                          simple=simple, register=register, output=output.fields,
                          feedback=fb.fields, **extra))
    require(occupied == set(range(array.rows)) and sorted(c['pin'] for c in cells) == outputs,
            'missing product rows or duplicate output pins')
    cells.sort(key=lambda c: -c['pin'])
    require(all(c['products']['registered'].first_row == 8 * i and
                c['polarity'].positions == (array.fuse_count + i,) and
                c['registered'].positions == (array.fuse_count + 72 + i,)
                for i, c in enumerate(cells)), 'cell resources must follow physical output order')
    if hd:
        require(all(c['register_type'].positions == (2218 + i,) and
                    c['buffer'].positions == (2210 + i,) for i, c in enumerate(cells)),
                'register and buffer selectors must follow physical output order')
    if vp:
        require(all(c['buffer'].positions == (base_fuses + i,) for i, c in enumerate(cells)),
                'buffer selectors must follow physical output order')
    owners.complete()
    return dict(name=device.name, architecture=architecture, mnemonic=mnemonic, fuses=d.fields['fuses'],
                variants={mnemonic: ()}, package=package, reference_pins=npins, enable_pin=enable_pin,
                power_down=power_down, programming=programming, prefer_complex_feedback=prefer_complex_feedback,
                grounds=grounds, supplies=supplies, latches=latches, latch_controls=latch_controls,
                complex_always=complex_always, unresolved_simple_inputs=unresolved_simple_inputs,
                array=array, cells=cells, columns=routes, mode=mode, mode_selector=selector,
                global_clock=d.fields['global_clock'], global_enable=d.fields['global_enable'],
                alternatives=alternatives, signature=signature.fields, disable=disable.fields,
                fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result = []
    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))
    hd = model['architecture'] == 'palce16v8hd'
    vp = model['architecture'] in ('gal16vp8', 'gal20vp8')
    emit(9, text='')
    emit(3, 0, 1, 1, 0, model['mode_selector'].positions[0])
    for i, label in enumerate(('SG0 ', 'SG1 ') if hd else ('Syn ', 'Ac0 ')):
        if i:
            emit(12, 0, 0, 1)
        emit(4, text=label)
        emit(7)
        emit(5, 0, 0, 0, 1, 1, 'x-')
    emit(10, 0, 2)
    if model['programming']:
        emit(14, 0, 0, model['programming']['fuse'])
        emit(4, text='TC ')
        emit(7)
        emit(5, 0, 0, 0, 1, 1, 'x-')
        emit(10, 0, 2)
    if hd:
        emit(14, 0, 0, next(iter(model['latches']['inputs'].values())).positions[0])
        emit(4, text='SL2 ')
        emit(7)
        emit(5, 0, 0, 0, 1, 8, 'x-')
        emit(10, 0, 2)
    emit(8)
    pins = [model['package'].number(c['pin']) for c in model['cells']]
    emit(14, 1, 2, pins[0])
    emit(14, 1, 4, model['cells'][0]['polarity'].positions[0])
    emit(14, 1, 5, model['cells'][0]['registered'].positions[0])
    if hd:
        emit(14, 1, 6, next(iter(model['latches']['feedback'].values())).positions[0])
        emit(14, 1, 7, model['cells'][0]['buffer'].positions[0])
        emit(14, 1, 8, model['cells'][0]['register_type'].positions[0])
    if vp:
        emit(14, 1, 6, model['cells'][0]['buffer'].positions[0])
    emit(3, 1, 1, model['array'].rows, 0, model['array'].first_fuse)
    # Update discontinuous package numbering before the next cell header.
    for i, pin in enumerate(pins[1:], 1):
        if pin != pins[i - 1] - 1:
            emit(20, 1, 1, model['array'].rows - 8 * i + 1, 0, 1)
            emit(14, 1, 2, pin)
    emit(18, 1, 9 if hd else 7, 0, 8, 20 if hd else 13 if vp else 9)
    emit(17, 1, 2, 1, text='Pin #')
    labels = [(4, ' Pol'), (5, ' SL0' if hd else ' Ac1')]
    if hd:
        labels += [(6, ' SL3'), (7, ' SL4'), (8, ' SL5')]
    if vp:
        labels += [(6, ' Ac2')]
    for reg, label in labels:
        emit(7, 1, reg)
        emit(4, 1, text=label)
        emit(5, 1, reg, 0, 1, 1, 'x-')
    emit(10, 1, 1, text='')
    emit(12, 1, 4, 1, 5, 1, '')
    if hd:
        emit(12, 1, 6, 1, 7, 1, '')
        emit(12, 1, 8, 1, text='')
    if vp:
        emit(12, 1, 6, 1, text='')
    emit(7, 1)
    emit(5, 1, 0, 0, 1, model['array'].columns, 'x-')
    emit(10, 1, 1)
    emit(8, 1, d=model['array'].columns)
    if model['programming']:
        for group, start, label in [(2, model['signature']['first_fuse'], 'UES '),
                                    (3, model['disable']['first_fuse'], 'PTD ')]:
            emit(3, group, 1, 1, 0, start)
            emit(7, group)
            emit(4, group, text=label)
            emit(5, group, 0, 0, 1, 64, 'x-')
            emit(10, group, 1)
            emit(8, group, d=64)
    emit(2, text='')
    return result


def sections(model, options):
    from . import binary as dl
    require(not options, 'V8 options are selected by device inheritance')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    automatic = model['mode'] == 'automatic'
    mode = 'registered' if automatic else model['mode']
    registered, simple = mode == 'registered', mode == 'simple'
    cells, array, columns = model['cells'], model['array'], model['columns'][mode]
    npins, enable_pin, power_down = model['reference_pins'], model['enable_pin'], model['power_down']
    hd = model['architecture'] == 'palce16v8hd'
    vp = model['architecture'] in ('gal16vp8', 'gal20vp8')
    ground = model['grounds'][0]
    supply = model['supplies'][0] if vp else npins
    per_cell = (3 if registered else 1 if simple else 2) + vp
    attr = bytearray(152)
    for offset, code, value in [(0, 'H', 1), (2, 'B', ground), (3, 'B', supply), (8, 'B', npins),
            (21, 'I', model['fuses']), (25, 'H', len(cells) if registered else 0),
            (27, 'B', len(cells) if registered else 0), (29, 'H', array.rows),
            # Initial compiler workspace, independent of silicon row limits.
            (37, 'H', 70), (39, 'H', (per_cell + hd) * len(cells) + 1),
            (41, 'H', npins + 1 if registered else npins - 1), (43, 'B', 1),
            (44, 'H', 0 if simple and not hd else len(cells)),
            (47, 'B', 2 if hd or (registered and not automatic) else 0),
            (49, 'B', int(registered)), (61, 'B', model['signature']['bits']),
            (62, 'I', model['signature']['first_fuse'])]:
        struct.pack_into('<' + code, attr, offset, value)
    if registered:
        attr[51:57] = bytes([dl.D, 0, 1, dl.D, 0, 1])
    result[3] = [bytes(attr)]
    extensions = [] if simple else [('oe', dl.OE)] + ([('d', dl.D)] if registered else [])
    if hd:
        le = [('le', dl.LE)] if model['package'].name == 'PLCC28' else []
        extensions += ([('lq', dl.LQ), *le, ('iol', dl.IOL)] if simple else
                       ([('t', dl.T)] if registered else []) + [('iol', dl.IOL), ('lq', dl.LQ), *le])
        extensions += [('tec', dl.TEC)]
    if vp:
        extensions += [('tec', dl.TEC)]
    result[4] = [dl.text_field(name, 20) + bytes([code]) for name, code in extensions]
    def pin(**values):
        result[6].append(dl.record(16, dl.PIN_FIELDS, values))
    def node(**values):
        result[7].append(dl.record(39, dl.NODE_FIELDS, values))
    def link(**values):
        result[10].append(dl.record(13, dl.LINK_FIELDS, values))
    cell_by_pin = {c['pin']: c for c in cells}
    ordered = list(columns) if simple and not hd else [1] + [p for p in columns if p != 1]
    if registered:
        ordered.append(enable_pin)
    pin_lines, latch_pins = {}, []
    for line, p in enumerate(ordered + model['grounds'] + model['supplies'], 1):
        pin_lines[p] = line
        kind = (dl.GROUND if p in model['grounds'] else dl.SUPPLY if p in model['supplies'] else
                5 if registered and p == 1 else 9 if registered and p == enable_pin else
                21 if hd and p == 4 else
                dl.FEEDBACK if p in cell_by_pin else 0)
        values = dict(line=line, pin=p, kind=kind)
        if p in columns:
            values.update(zip(('high', 'low'), columns[p]))
        latch = None
        if hd and p in columns:
            latch = model['latches']['inputs'].get(p) or model['latches']['feedback'].get(columns[p][0])
            require(latch is not None, f'pin {p}: missing latch route')
            values.update(value=latch.encode('bypass'), bits=1, fuse=latch.positions[0])
        if power_down and p == power_down['pin']:
            values.update(extension=40, kind=25, high=0, low=0)
        # Simple-mode pads default to inputs. An output equation sets AC1
        # to zero; using its feedback must not write the input default back.
        pin(**values)
        if latch:
            if p in cell_by_pin:
                pin(**dict(values, extension=dl.IOL, value=latch.encode('latched'),
                           kind=dl.COMBINATIONAL if registered else dl.FEEDBACK))
            pin(**dict(values, extension=dl.LQ, value=latch.encode('latched'), kind=0))
            latch_pins.append(p)
    if model['programming']:
        # The native compiler reserves ISP pins using its power-pin kind.
        # Their physical roles live in the programming block, not power.
        for p in model['programming']['pins']:
            pin(line=len(pin_lines) + 1, pin=p, kind=dl.SUPPLY)
            pin_lines[p] = len(pin_lines) + 1
    for i, cell in enumerate(cells):
        p, first = cell['pin'], per_cell * i + 1
        def rows(number, products, kind):
            node(array=number, pin=p, extension=dl.ARRAY, kind=kind,
                 first=products.first_fuse, width=array.columns, terms=products.count)
        def function(number, extension):
            is_register = extension in (dl.D, dl.T)
            config = cell['simple'] if simple else cell['registered']
            choice = 'simple_output' if simple else 'registered' if is_register else 'combinational'
            if hd and is_register:
                config, choice = cell['register_type'], 'd' if extension == dl.D else 't'
            for kind, polarity in [(dl.NORMAL_OUTPUT, 'normal'), (dl.INVERTED_OUTPUT, 'inverted')]:
                node(array=number, pin=p, extension=extension, kind=kind,
                     select=cell['polarity'].encode(polarity), first=cell['polarity'].positions[0], width=1,
                     value=config.encode(choice), config=config.positions[0], bits=1,
                     has_default=int(not is_register), sharing=int(registered), active=1)
        def buffer(number):
            node(array=number, pin=p, extension=dl.ARRAY, kind=1 if simple and model['architecture'] == 'gal16vp8' else 0,
                 first=cell['buffer'].positions[0], width=1, terms=1)
            node(array=number, pin=p, extension=dl.TEC, kind=dl.CONTROL)
        if simple:
            rows(first, cell['products']['simple'], 1)
            function(first, dl.NONE)
            if vp:
                buffer(first + 1)
        else:
            rows(first, cell['products']['output_enable'], dl.CONTROL)
            node(array=first, pin=p, extension=dl.OE, kind=dl.CONTROL, default=2)
            if vp:
                buffer(first + 1)
            rows(first + 1 + vp, cell['products']['combinational'], 1)
            function(first + 1 + vp, dl.NONE)
            if registered:
                rows(first + 2 + vp, cell['products']['registered'], 1)
                function(first + 2 + vp, dl.D)
                if hd:
                    function(first + 2, dl.T)
    if hd:
        for i, cell in enumerate(cells, per_cell * len(cells) + 1):
            node(array=i, pin=cell['pin'], extension=dl.TEC, kind=dl.CONTROL, default=2)
            node(array=i, pin=cell['pin'], extension=dl.ARRAY, first=cell['buffer'].positions[0],
                 width=1, terms=1)
    if registered:
        for p, function, group in [(1, dl.CK, 0), (enable_pin, dl.OE_TERM, 1)]:
            line = pin_lines[p]
            link(line=line, pin=p, extension=function, group=group, member=1, source_pin=1)
            for i, c in enumerate(cells):
                link(line=per_cell * (i + 1), pin=c['pin'], extension=dl.D, group=group)
                if hd:
                    link(line=per_cell * (i + 1), pin=c['pin'], extension=dl.T, group=group)
    if not simple:
        for i, c in enumerate(cells):
            for extension, member in [(dl.NONE, 0), (dl.OE, 1)]:
                link(line=per_cell * i + (1 if member else 2 + vp), pin=c['pin'], extension=extension,
                     group=i + (2 if registered else 1), member=member, compiler_link=1)
    if hd:
        group = len(cells) + (2 if registered else 1) if not simple else 1
        link(line=pin_lines[4], pin=4, extension=dl.LE, group=group, member=1, source_pin=1)
        ordered_latches = [p for p in latch_pins if p not in cell_by_pin] + [p for p in latch_pins if p in cell_by_pin]
        for p in ordered_latches:
            for extension in ([dl.LQ, dl.IOL] if p in cell_by_pin else [dl.LQ]):
                link(line=pin_lines[p], pin=p, extension=extension, group=group, source_pin=1)
    def init(first, count, value):
        result[9].append(struct.pack('<IIB', first, first + count - 1, value))
    init(model['signature']['first_fuse'], model['signature']['bits'], model['signature']['default_bit'])
    if not automatic or hd:
        init(cells[0]['registered'].positions[0], len(cells), 0 if hd and registered else 1)
    init(model['disable']['first_fuse'], model['disable']['bits'], model['disable']['enabled'])
    selected = model['mode_selector'].encode(mode)
    for i, fuse in enumerate(model['mode_selector'].positions):
        init(fuse, 1, (selected >> i) & 1)
    if power_down:
        init(power_down['fuse'], 1, power_down['value'])
    if model['programming']:
        init(model['programming']['fuse'], 1, model['programming']['value'])
    if hd or vp:
        init(cells[0]['buffer'].positions[0], len(cells), cells[0]['buffer'].encode('totem_pole'))
    result[8] = plot_program(model)
    if automatic:
        choices = [('registered', 1), ('complex', 2), ('simple', 4)]
        if model['prefer_complex_feedback']:
            choices.insert(1, ('complex', 3))
        result[12] = [dl.text_field(model['alternatives'][name], 20) + bytes([condition, len(choices) - i])
                      for i, (name, condition) in enumerate(choices)]
    return dl.package_sections(model, result)
