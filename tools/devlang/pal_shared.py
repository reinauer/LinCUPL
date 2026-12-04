# SPDX-License-Identifier: BSD-2-Clause
"""Lower product banks, routed sums and fixed D-register PAL cells."""
import re
import struct

from .hardware import Array, FuseMap, Package, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, expanded, symbol


MNEMONICS = tuple(f'p{size}{suffix}{package}'
                  for size in (16, 20) for suffix in ('sp8', 'rsp4', 'rsp6', 'rsp8')
                  for package in (('',) if size == 16 else ('', 'lcc'))) + tuple(
    f'p20{suffix}{package}' for suffix in ('s10', 'rs4', 'rs8', 'rs10')
    for package in ('', 'lcc', 'mlcc'))


def compile_model(device):
    templates = {t.name: t for t in device.all('macrocell_template')}
    instances = device.all('macrocell')
    banks = device.all('bank')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell', 'macrocell_template', 'bank')]))
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'reference_pins', 'fuses',
              'default_fuse', 'inputs', 'outputs', 'routing', 'clock_pin', 'enable_pin',
              'power_up'), ('power', 'array', 'pin_columns', 'pin_map', 'unused'))
    expect(d, dict(architecture='pal_shared', default_fuse=0))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    refpins = integer(d.fields['reference_pins'], 20, 24, 'reference pins')
    require(refpins in (20, 24), 'expected a 20- or 24-pin reference package')
    if atom(d.fields['package']) == f'DIP{refpins}':
        require(d.fields['pins'] == refpins and not d.all('pin_map'), 'invalid reference package')
        package = Package(f'DIP{refpins}', refpins, tuple(range(1, refpins + 1)))
    else:
        expect(d, dict(package='PLCC28', pins=28, reference_pins=24))
        p = d.one('pin_map')
        shape(p, ('physical', 'unconnected'))
        require(isinstance(p.fields['physical'], list) and len(p.fields['physical']) == refpins and
                isinstance(p.fields['unconnected'], list), 'invalid package pin map')
        package = Package('PLCC28', 28, tuple(p.fields['physical']), tuple(p.fields['unconnected']), drawing=4)
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    expect(power, dict(ground=refpins // 2, supply=refpins))
    inputs, outputs = d.fields['inputs'], d.fields['outputs']
    require(isinstance(inputs, list) and isinstance(outputs, list) and
            all(type(p) is int for p in inputs + outputs) and
            sorted(inputs + outputs + list(power.fields.values())) == list(range(1, refpins + 1)),
            'inputs, outputs and power must cover the reference package')
    routing = atom(d.fields['routing'])
    require(routing in ('shared', 'exclusive'), 'unknown product routing')
    startup = atom(d.fields['power_up'])
    require(startup == ('low' if routing == 'exclusive' else 'unknown'), 'unsupported register startup')
    clock = integer(d.fields['clock_pin'], 1, refpins, 'clock pin')
    enable = integer(d.fields['enable_pin'], 1, refpins, 'enable pin')
    require(clock in inputs and enable in inputs and clock != enable, 'invalid global controls')
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=80 if routing == 'exclusive' else 64,
                   columns=2 * (refpins - 4), first_fuse=0, address_order='row_major'))
    x = a.one('crosspoint')
    shape(x, ('connected', 'disconnected'))
    expect(x, dict(connected=0, disconnected=1))
    array = Array('logic', a.fields['rows'], a.fields['columns'], **x.fields)
    owners = FuseMap(integer(d.fields['fuses'], 1, 65535, 'fuse count'))
    owners.claim_range(0, array.fuse_count, 'logic array')
    pc = d.one('pin_columns')
    shape(pc, ('sources',))
    sources = pc.fields['sources']
    require(isinstance(sources, list) and len(sources) * 2 == array.columns and
            all(type(p) is int and p in inputs + outputs for p in sources) and
            len(set(sources)) == len(sources), 'invalid input column pairs')
    require(len(instances) == len(outputs), 'one macrocell is required per output')
    cells, occupied = {}, set()

    def product(value, label):
        args = call(value, 'rows', 3)
        require(args[0] == symbol('logic'), f'{label} must use the logic array')
        terms = array.product(*args[1:])
        rows = set(range(terms.first_row, terms.first_row + terms.count))
        require(not occupied & rows, 'overlapping product rows')
        occupied.update(rows)
        return terms

    for inst in instances:
        require(inst.parent in templates and not inst.children, 'invalid macrocell template')
        template = templates[inst.parent]
        shape(template, ('parameters',), ('product_terms', 'register', 'output', 'feedback'))
        params = expanded(Block('parameters', fields=template.fields)).fields['parameters']
        require(isinstance(params, list), 'template parameters must be a list')
        params = [atom(v) for v in params]
        require(len(set(params)) == len(params) and set(inst.fields) == set(params), 'invalid macrocell parameters')
        env = expanded(inst).fields
        require(all(type(v) is int for v in env.values()), 'macrocell parameters must be integers')
        cell = expanded(Block('cell', children=template.children), env)
        output = cell.one('output')
        shape(output, ('pin', 'source', 'enable'), ('setting',))
        pin = integer(output.fields['pin'], 1, refpins, 'output pin')
        require(pin in outputs and pin not in cells, 'duplicate or invalid output pin')
        setting = output.one('setting', 'polarity')
        shape(setting, ('fuses', 'normal', 'inverted'))
        expect(setting, dict(normal=1, inverted=0))
        require(setting.fields['fuses'] == [array.fuse_count + outputs.index(pin)],
                'polarity fuse must follow physical output order')
        polarity = Selector(tuple(setting.fields['fuses']), dict(normal=1, inverted=0))
        owners.claim(polarity.positions, f'{inst.name}.polarity')
        feedback = cell.one('feedback')
        shape(feedback, ('source',))
        reg = cell.all('register')
        oe = None
        if reg:
            require(len(reg) == 1 and reg[0].name == 'state' and not cell.all('product_terms'), 'invalid register cell')
            shape(reg[0], ('data', 'power_up'), ('clock',))
            expect(reg[0], dict(data='xor(sum, polarity)', power_up='device.power_up'))
            ck = reg[0].one('clock')
            shape(ck, ('source', 'edge'))
            expect(ck, dict(source='pin_level(device.clock_pin)', edge='rising'))
            expect(output, dict(source='not(state.q)', enable='low(device.enable_pin)'))
            expect(feedback, dict(source='not(state.q)'))
        else:
            p = cell.one('product_terms')
            shape(p, ('enable',))
            oe = product(p.fields['enable'], 'output enable')
            require(oe.count == 1, 'output enable requires one product')
            expect(output, dict(source='not(xor(sum, polarity))', enable='enable'))
            expect(feedback, dict(source=f'pin_level({pin})'))
        cells[pin] = dict(pin=pin, polarity=polarity, registered=bool(reg), enable=oe,
                          output=output.fields, feedback=feedback.fields['source'])
    registered = [p for p in outputs if cells[p]['registered']]
    require(bool(registered) == (clock not in sources and enable not in sources),
            'registered controls must be dedicated pins')
    expected_sources = set(inputs + [p for p in outputs if p in sources])
    if registered:
        expected_sources -= {clock, enable}
    require(set(sources) == expected_sources, 'missing dedicated input columns')
    lowered = []
    assigned = set()
    for raw in banks:
        bank = expanded(raw)
        shape(bank, ('products', 'outputs'), ('routing',))
        terms = product(bank.fields['products'], 'data products')
        dest = bank.fields['outputs']
        require(isinstance(dest, list) and len(dest) in (1, 2) and
                all(type(p) is int and p in cells for p in dest) and
                len(set(dest)) == len(dest) and not assigned & set(dest), 'invalid bank outputs')
        assigned.update(dest)
        route = None
        if len(dest) == 2:
            r = bank.one('routing')
            shape(r, ('first_fuse', 'selection', 'connected', 'disconnected'))
            expect(r, dict(selection='device.routing', connected=0, disconnected=1))
            first = integer(r.fields['first_fuse'], array.fuse_count + len(cells), owners.count - 1, 'routing start')
            route = Array(bank.name, terms.count, 2, first)
            owners.claim_range(first, route.fuse_count, f'{bank.name}.routing')
        else:
            require(not bank.all('routing') and routing == 'exclusive', 'fixed sum cannot have routing bits')
        lowered.append(dict(products=terms, routing=route, cells=[cells[p] for p in dest]))
    require(assigned == set(outputs) and occupied == set(range(array.rows)), 'unassigned output or product row')
    unused = None
    if d.all('unused'):
        u = d.one('unused')
        shape(u, ('first_fuse', 'count', 'value'))
        expect(u, dict(value=0))
        first = integer(u.fields['first_fuse'], 0, owners.count - 1, 'unused start')
        count = integer(u.fields['count'], 1, owners.count, 'unused length')
        require(first + count == owners.count, 'unused range must be a trailing range')
        owners.claim_range(first, count, 'unused trailing fuses')
        unused = (first, count)
    owners.complete()
    lowered.sort(key=lambda b: b['products'].first_row)
    # Within each bank the data rows lie between its enable rows. Mixed
    # banks can have just one enable, on either side of the data products.
    for bank in lowered:
        terms = bank['products']
        for c in bank['cells']:
            if c['enable']:
                require(c['enable'].first_row in (terms.first_row - 1, terms.first_row + terms.count),
                        'output enable must border its product bank')
    return dict(name=device.name, architecture='pal_shared', mnemonic=mnemonic, variants={mnemonic: ()},
                package=package, reference_pins=refpins, fuses=owners.count, array=array,
                cells=cells, banks=lowered, outputs=outputs, sources=sources, routing=routing,
                power=power.fields, clock=clock, enable=enable, power_up=startup,
                unused=unused, fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result = []
    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))
    emit(9, text='')
    group = 0
    for bank in model['banks']:
        for cell in bank['cells']:
            group += 1
            emit(3, group, 1, 1)
            emit(14, group, 2, model['package'].number(cell['pin']))
            emit(17, group, 2, text='Pin #')
            emit(14, group, 4, cell['polarity'].positions[0])
            emit(7, group, 4)
            emit(4, group, text=' Pol')
            emit(5, group, 4, 0, 1, 1, 'x-')
            emit(10, group, 1)
            if cell['enable']:
                emit(14, group, 4, cell['enable'].first_fuse)
                emit(7, group, 4)
                emit(4, group, text=' OE')
                emit(5, group, 4, 0, 1, model['array'].columns, 'x-')
                emit(10, group, 1)
            emit(8, group)
        group += 1
        emit(14, group, 5, bank['routing'].first_fuse if bank['routing'] else 0)
        emit(3, group, 1, bank['products'].count, 0, bank['products'].first_fuse)
        emit(7, group)
        emit(5, group, 0, 0, 1, model['array'].columns, 'x-')
        if bank['routing']:
            emit(7, group, 5, text='  ')
            emit(5, group, 5, 0, 1, 2, 'x-')
            emit(12, group, 5, 2)
        emit(10, group, 1)
        emit(8, group, d=model['array'].columns)
    if model['unused']:
        group += 1
        first, count = model['unused']
        emit(3, group, 1, 1, 0, first)
        emit(7, group)
        emit(4, group, text=' Unused')
        emit(5, group, 0, 0, 1, count, 'x-')
        emit(10, group, 1)
        emit(8, group)
    emit(2, text='')
    return result


def sections(model, options):
    from . import binary as dl
    require(not options, 'shared PAL has no option variants')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    cells, array, sources = model['cells'], model['array'], model['sources']
    registered = [p for p in model['outputs'] if cells[p]['registered']]
    combinational = [p for p in model['outputs'] if not cells[p]['registered']]
    pins = ([model['clock']] if registered else []) + sources + ([model['enable']] if registered else [])
    pins += [model['power']['ground'], model['power']['supply']]
    for line, p in enumerate(pins, 1):
        kind = (5 if p == model['clock'] and registered else
                9 if p == model['enable'] and registered else
                11 if p in registered else dl.FEEDBACK if p in combinational else
                dl.GROUND if p == model['power']['ground'] else
                dl.SUPPLY if p == model['power']['supply'] else 0)
        values = dict(line=line, pin=p, kind=kind)
        if p in sources:
            values.update(high=2 * sources.index(p), low=2 * sources.index(p) + 1)
        result[6].append(dl.record(16, dl.PIN_FIELDS, values))
    number, data_ids, enable_ids = 0, {}, {}
    def node(**values):
        result[7].append(dl.record(39, dl.NODE_FIELDS, values))
    def enable_node(cell):
        nonlocal number
        number += 1
        enable_ids[cell['pin']] = number
        node(array=number, pin=cell['pin'], extension=dl.ARRAY, kind=dl.CONTROL,
             first=cell['enable'].first_fuse, width=array.columns, terms=1)
        node(array=number, pin=cell['pin'], extension=dl.OE, kind=dl.CONTROL, default=2)
    for bank in model['banks']:
        enables = [c for c in bank['cells'] if c['enable']]
        after = (len(bank['cells']) == 2 and len(enables) == 1 and
                 bank['cells'][0]['registered'])
        for c in ([] if after else enables):
            enable_node(c)
        number += 1
        terms, route = bank['products'], bank['routing']
        # Single combinational sums retain their physical annotation.
        pin = bank['cells'][0]['pin'] if len(bank['cells']) == 1 and enables else 0
        node(array=number, pin=pin, extension=dl.ARRAY, kind=dl.NEGATIVE,
             first=terms.first_fuse, or_first=route.first_fuse if route else 0,
             width=array.columns, or_width=2 if route else 0, terms=terms.count)
        for side, c in enumerate(bank['cells']):
            data_ids[c['pin']] = number
            for kind, choice in ((dl.NORMAL_OUTPUT, 'normal'), (dl.INVERTED_OUTPUT, 'inverted')):
                node(array=number, pin=c['pin'], extension=dl.D if c['registered'] else 0,
                     kind=kind, select=c['polarity'].encode(choice), first=c['polarity'].positions[0],
                     or_first=side, width=1, has_default=int(not c['registered']), active=1)
            if c['registered']:
                node(array=number, pin=c['pin'], sharing=2)
        if after:
            enable_node(enables[0])
    attr = bytearray(152)
    for offset, code, value in [(0, 'H', 1), (2, 'B', model['power']['ground']),
            (3, 'B', model['power']['supply']), (8, 'B', model['reference_pins']),
            (17, 'B', 2 if model['routing'] == 'shared' else 1), (21, 'I', model['fuses']),
            (25, 'H', len(registered)), (27, 'B', len(registered)), (29, 'H', array.rows),
            (37, 'H', array.rows), (39, 'H', number + 1), (41, 'H', len(pins) + 1),
            (43, 'B', 1), (44, 'H', max(2, len(combinational)) if model['routing'] == 'shared' else len(combinational)),
            (47, 'B', 2 if registered or model['routing'] == 'shared' else 0)]:
        struct.pack_into('<' + code, attr, offset, value)
    # The legacy ABS startup convention remains unknown. The JEDEC reader
    # applies the fixed RS raw-Q reset before building simulation cells.
    if registered:
        attr[51:57] = bytes([dl.D, 0, 1, dl.D, 0, 1])
    result[3] = [bytes(attr)]
    result[4] = [dl.text_field(name, 20) + bytes([code]) for name, code in
                 ([('d', dl.D)] if registered else []) + ([('oe', dl.OE)] if combinational or model['routing'] == 'shared' else [])]
    def link(**values):
        result[10].append(dl.record(13, dl.LINK_FIELDS, values))
    for group, p in enumerate(combinational, 1):
        link(line=data_ids[p], pin=p, group=group, compiler_link=1)
        link(line=enable_ids[p], pin=p, extension=dl.OE, group=group, member=1, compiler_link=1)
    if registered:
        for index, (p, ext) in enumerate(((model['clock'], dl.CK), (model['enable'], dl.OE_TERM)),
                                        len(combinational) + (0 if not combinational and model['routing'] == 'exclusive' else 1)):
            link(line=pins.index(p) + 1, pin=p, extension=ext, group=index, member=1, source_pin=1)
            for p in registered:
                link(line=data_ids[p], pin=p, extension=dl.D, group=index)
    result[8] = plot_program(model)
    return dl.package_sections(model, result)
