# SPDX-License-Identifier: BSD-2-Clause
"""GAL24V10 compiler-map geometry and its three qualified routing modes."""
import re
import struct

from .hardware import Array, FixedClock, FuseMap, Mux, Package, Register, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, expanded, symbol

OUTPUTS = (26, 25, 24, 23, 22, 20, 19, 18, 17, 16)
INPUTS = (2, 28, 3, 27, 4, 5, 6, 8, 9, 10, 11, 12, 13, 14)


def compile_model(device):
    templates, instances = device.all('macrocell_template'), device.all('macrocell')
    d = expanded(Block(device.kind, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell_template', 'macrocell')]))
    shape(d, ('architecture', 'mnemonic', 'mode', 'package', 'pins', 'fuses',
              'default_fuse', 'global_clock', 'global_enable'),
          ('power', 'array', 'pin_columns', 'setting', 'signature', 'mode_devices'))
    expect(d, dict(architecture='gal24', package='PLCC28', pins=28, fuses=3942, default_fuse=0,
                   global_clock='pin(1)', global_enable='inverted(pin(15))'))
    mode = atom(d.fields['mode'])
    require(mode in ('automatic', 'registered', 'complex', 'simple'), 'invalid GAL24V10 mode')
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    expect(power, dict(ground=21, supply=7))
    package = Package('PLCC28', 28, tuple(range(1, 29)))
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=80, columns=48, first_fuse=0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array('logic', 80, 48, **crosspoint.fields)
    owners = FuseMap(d.fields['fuses'])
    owners.claim_range(0, array.fuse_count, 'logic array')
    require(len(d.all('setting')) == 1, 'one global mode selector is required')
    setting = d.one('setting', 'mode')
    shape(setting, ('fuses', 'registered', 'complex', 'simple'))
    expect(setting, dict(fuses=[3860, 3861], registered=2, complex=3, simple=1))
    selector = Selector((3860, 3861), dict(registered=2, complex=3, simple=1))
    owners.claim(selector.positions, 'device mode')
    signature = d.one('signature')
    shape(signature, ('first_fuse', 'bits'))
    expect(signature, dict(first_fuse=3862, bits=80))
    owners.claim_range(3862, 80, 'signature')
    columns = d.one('pin_columns')
    shape(columns, ('registered', 'complex', 'simple'))
    routes = {}
    for name in ('registered', 'complex', 'simple'):
        sources = columns.fields[name]
        expected = set(INPUTS) | (set(OUTPUTS) if name == 'registered' else set(OUTPUTS[1:-1]) | {1, 15})
        require(isinstance(sources, list) and len(sources) == 24 and set(sources) == expected,
                'column sources must cover the mode inputs and feedback')
        routes[name] = {p: (2*i, 2*i+1) for i, p in enumerate(sources)}
    require(len(templates) == 1 and len(instances) == 10, 'one template and ten cells are required')
    template = templates[0]
    shape(template, ('parameters',), ('product_terms', 'setting', 'register', 'output', 'feedback'))
    require([s.name for s in template.all('setting')] == ['polarity', 'cell_mode'] and
            [r.name for r in template.all('register')] == ['state'], 'invalid cell controls')
    parameters = [atom(p) for p in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
    require(len(set(parameters)) == len(parameters), 'duplicate cell parameters')
    cells, occupied = [], set()
    for instance in instances:
        require(instance.parent == template.name and not instance.children and
                set(instance.fields) == set(parameters), 'invalid macrocell instance')
        c = expanded(Block(template.kind, children=template.children), expanded(instance).fields)
        products = c.one('product_terms')
        shape(products, ('registered', 'simple', 'combinational', 'output_enable'))
        terms = {}
        for name, value in products.fields.items():
            args = call(value, 'product' if name == 'output_enable' else 'rows',
                        2 if name == 'output_enable' else 3)
            require(args[0] == symbol('logic'), 'products must use logic array')
            terms[name] = array.product(*args[1:])
        first = terms['registered'].first_row
        require(terms['registered'].count == 8 and terms['simple'] == terms['registered'] and
                terms['combinational'] == array.product(first+1, 7) and
                terms['output_enable'] == array.product(first), 'invalid product allocation')
        rows = set(range(first, first+8))
        require(not occupied & rows, 'overlapping macrocell rows')
        occupied.update(rows)
        s = c.one('setting', 'polarity')
        shape(s, ('fuses', 'inverted', 'normal'))
        expect(s, dict(inverted=0, normal=1))
        require(isinstance(s.fields['fuses'], list) and len(s.fields['fuses']) == 1, 'polarity needs one fuse')
        polarity = Selector(tuple(s.fields['fuses']), dict(inverted=0, normal=1))
        owners.claim(polarity.positions, f'{instance.name}.polarity')
        s = c.one('setting', 'cell_mode')
        shape(s, ('fuses', 'registered', 'combinational', 'simple_output', 'simple_input'))
        expect(s, dict(registered=0, combinational=1, simple_output=0, simple_input=1))
        require(isinstance(s.fields['fuses'], list) and len(s.fields['fuses']) == 1, 'cell mode needs one fuse')
        registered = Selector(tuple(s.fields['fuses']), dict(registered=0, combinational=1))
        simple = Selector(tuple(s.fields['fuses']), dict(simple_output=0, simple_input=1))
        owners.claim(registered.positions, f'{instance.name}.cell_mode')
        r = c.one('register', 'state')
        shape(r, ('data', 'clock', 'edge', 'type', 'power_up'))
        expect(r, dict(data='xor(registered,polarity)', clock='device.global_clock', edge='rising',
                       type='d', power_up='low'))
        register = Register('state', Mux(polarity, dict(inverted=terms['registered'],
                            normal=symbol('inverted(registered)'))), FixedClock(d.fields['global_clock']),
                            'd', None, None, 'low')
        output = c.one('output')
        shape(output, ('pin', 'registered', 'combinational', 'registered_enable',
                       'combinational_enable', 'simple_enable'))
        pin = integer(output.fields['pin'], 16, 26, 'output pin')
        expect(output, dict(registered='inverted(state.q)', combinational='inverted(xor(sum,polarity))',
                            registered_enable='device.global_enable', combinational_enable='output_enable',
                            simple_enable='always'))
        fb = c.one('feedback')
        shape(fb, ('registered', 'combinational'))
        expect(fb, dict(registered='inverted(state.q)', combinational=f'pin_level({pin})'))
        feedback = Mux(selector, dict(registered=Mux(registered, dict(fb.fields)),
                                      complex=fb.fields['combinational'], simple=fb.fields['combinational']))
        cells.append(dict(pin=pin, products=terms, register=register, feedback=feedback,
                          polarity=polarity, registered=registered, simple=simple))
    require(occupied == set(range(80)) and sorted(c['pin'] for c in cells) == sorted(OUTPUTS),
            'missing products or duplicate outputs')
    cells.sort(key=lambda c: -c['pin'])
    for i, cell in enumerate(cells):
        require(cell['products']['registered'].first_row == 8*i and
                cell['polarity'].positions == (3840+i,) and cell['registered'].positions == (3850+i,),
                'cell resources must follow output order')
    alternatives = {}
    if mode == 'automatic':
        b = d.one('mode_devices')
        shape(b, ('registered', 'complex', 'simple'))
        alternatives = {k: atom(v) for k, v in b.fields.items()}
        require(len(set(alternatives.values())) == 3, 'mode alternatives must be distinct')
    else:
        require(not d.all('mode_devices'), 'fixed mode cannot select alternatives')
    owners.complete()
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    return dict(name=device.name, architecture='gal24', mnemonic=mnemonic, variants={mnemonic: ()},
                mode=mode, package=package, enable_pin=15, fuses=3942, array=array, columns=routes, cells=cells,
                selector=selector, signature=signature.fields, alternatives=alternatives,
                fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result = []

    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))

    emit(9, text='')
    emit(3, 1, 1, model['array'].rows)
    emit(7, 1)
    emit(5, 1, 0, 0, 1, model['array'].columns, 'x-')
    emit(10, 1, 1)
    emit(8, 1, d=model['array'].columns)
    for group, cell in enumerate(model['cells'], 2):
        emit(14, group, 2, cell['pin'])
        emit(14, group, 3, cell['polarity'].positions[0])
        emit(14, group, 4, cell['registered'].positions[0])
        emit(3, group, 1, 1)
        emit(17, group, 2, 0, text='Pin #')
        for reg, label in [(3, ' XOR'), (4, ' AC1')]:
            emit(7, group, reg)
            emit(4, group, text=label)
            emit(5, group, reg, 0, 1, 1, 'x-')
        emit(10, group, 1)
        emit(8, group)
    for group, label, first, count in [(12, 'SYN', 3860, 1), (13, 'AC0', 3861, 1), (14, 'User', 3862, 80)]:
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
    require(not options, 'GAL24V10 modes use separate declarations')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    mode, cells, array = model['mode'], model['cells'], model['array']
    automatic, registered, simple = mode == 'automatic', mode == 'registered', mode == 'simple'
    clocked, count = automatic or registered, len(cells)
    attr = bytearray(152)
    for offset, code, value in [(0, 'H', 1), (2, 'B', 21), (3, 'B', 7), (8, 'B', 28),
            (21, 'I', model['fuses']), (25, 'H', count if clocked else 0), (27, 'B', count if clocked else 0),
            (29, 'H', array.rows), (37, 'H', 7*count), (39, 'H', count*(3 if clocked else 1 if simple else 2)+1),
            (41, 'H', 29 if clocked else 27), (43, 'B', 1), (44, 'H', count),
            (47, 'B', 2 if registered else 0), (49, 'B', int(clocked)),
            (61, 'B', model['signature']['bits']), (62, 'I', model['signature']['first_fuse'])]:
        struct.pack_into('<'+code, attr, offset, value)
    if clocked:
        attr[51:57] = bytes([dl.D, 0, 1, dl.D, 0, 1])
    result[3] = [bytes(attr)]
    functions = [] if simple else [('oe', dl.OE)] + ([('d', dl.D)] if clocked else [])
    result[4] = [dl.text_field(name, 20) + bytes([code]) for name, code in functions]

    def pin(**values):
        result[6].append(dl.record(16, dl.PIN_FIELDS, values))

    def node(**values):
        result[7].append(dl.record(39, dl.NODE_FIELDS, values))

    def link(**values):
        result[10].append(dl.record(13, dl.LINK_FIELDS, values))

    if automatic:
        for line, p in enumerate([p for p in range(1, 29) if p not in (7, 21)], 1):
            pin(line=line, pin=p)
        # Inactive automatic-view annotations are retained; fixed modes
        # use the declared package power pins after alternative selection.
        pin(line=27, pin=14, kind=dl.GROUND)
        pin(line=28, pin=28, kind=dl.SUPPLY)
    else:
        columns = model['columns'][mode]
        order = [1] + [p for p in columns if p != 1] + ([15] if registered else [])
        for line, p in enumerate(order, 1):
            values = dict(line=line, pin=p)
            if registered and p in (1, 15):
                values['kind'] = 5 if p == 1 else 9
            else:
                values.update(high=columns[p][0], low=columns[p][1])
                if simple and p in OUTPUTS[1:-1]:
                    # The established simple-mode input operand selects
                    # positive pad feedback through the XOR position.
                    values.update(value=1, bits=1, fuse=3840+OUTPUTS.index(p))
                elif not simple and (p in OUTPUTS or not registered and p in (14, 15)):
                    values['kind'] = dl.FEEDBACK
            pin(**values)
        pin(line=len(order)+1, pin=7, kind=dl.SUPPLY)
        pin(line=len(order)+2, pin=21, kind=dl.GROUND)
    for i, cell in enumerate(cells):
        p, products = cell['pin'], cell['products']
        pol, ac1 = cell['polarity'].positions[0], cell['registered'].positions[0]
        oe, comb, reg = (3*i+1, 3*i+2, 3*i+3) if clocked else (2*i+1, 2*i+2, 0)
        if simple:
            comb = i+1
        if not simple:
            node(array=oe, pin=p, extension=dl.ARRAY, kind=dl.NEGATIVE if registered and p == 19 else dl.CONTROL,
                 first=0 if automatic else products['output_enable'].first_fuse, width=array.columns, terms=1)
            node(array=oe, pin=p, extension=dl.OE, kind=dl.CONTROL, default=2)
        for number, function, terms in [(comb, dl.NONE, products['simple' if simple else 'combinational'])] + (
                [(reg, dl.D, products['registered'])] if clocked else []):
            node(array=number, pin=p, extension=dl.ARRAY, kind=dl.NEGATIVE,
                 first=0 if automatic else terms.first_fuse, width=array.columns,
                 terms=8 if automatic and function == dl.NONE and p <= 18 else terms.count)
            for kind, value in [(dl.NORMAL_OUTPUT, 1), (dl.INVERTED_OUTPUT, 0)]:
                # Preserve the first simple negative-output operand; its
                # XOR bit is already zero in the initialized image.
                first = ac1 if simple and i == 0 and kind == dl.INVERTED_OUTPUT else pol
                values = {} if automatic else dict(select=value, value=int(not simple and function == dl.NONE),
                                                     first=first, config=ac1, width=1, bits=1)
                node(array=number, pin=p, extension=function, kind=kind,
                     has_default=int(function == dl.NONE), sharing=int(clocked), active=1, **values)
    if automatic:
        for choice, condition, priority in [('registered', 1, 4), ('complex', 3, 3),
                                            ('complex', 2, 2), ('simple', 4, 1)]:
            result[12].append(dl.text_field(model['alternatives'][choice], 20)+bytes([condition, priority]))
    else:
        encoded = model['selector'].encode(mode)
        initializers = [(3862, 3941, 0), (3851 if mode == 'complex' else 3850, 3859, 1),
                        (3860, 3860, encoded & 1)]
        if not registered:
            initializers.append((3860, 3860, encoded & 1))
        initializers.append((3861, 3861, encoded >> 1))
        result[9] = [struct.pack('<IIB', *r) for r in initializers]
        if registered:
            for group, source, function in [(0, 1, dl.CK), (1, 15, dl.OE_TERM)]:
                link(line=1 if group == 0 else 26, pin=source, extension=function, group=group,
                     member=1, source_pin=1)
                for i, cell in enumerate(cells):
                    link(line=3*i+3, pin=cell['pin'], extension=dl.D, group=group)
        if not simple:
            for i, cell in enumerate(cells):
                oe, comb = (3*i+1, 3*i+2) if registered else (2*i+1, 2*i+2)
                group = i+2 if registered else i+1
                link(line=comb, pin=cell['pin'], group=group, compiler_link=1)
                link(line=oe, pin=cell['pin'], extension=dl.OE, group=group, member=1, compiler_link=1)
        if mode == 'complex':
            link()  # Retained empty connection terminator.
    result[8] = plot_program(model)
    return result
