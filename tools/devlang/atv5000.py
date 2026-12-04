# SPDX-License-Identifier: BSD-2-Clause
"""Lower quadrant arrays, dual registers and shared ATV5000 product banks."""
import re
import struct

from .hardware import Array, Feedback, FixedClock, FuseMap, Mux, Register, Selector
from .model import atom, expect, require, shape as check_shape
from .syntax import Block, Expr, expanded, symbol


def shape(block, fields=(), children=(), repeated=()):
    require(block.parent is None, f'{block.kind}: unexpected inheritance')
    require(all(c.kind in children for c in block.children), f'{block.kind}: unsupported child block')
    for kind in repeated:
        items = block.all(kind)
        require(all(c.name for c in items) and len({c.name for c in items}) == len(items),
                f'{block.kind}: missing or duplicate {kind} name')
    check_shape(Block(block.kind, block.name, fields=block.fields,
                      children=[c for c in block.children if c.kind not in repeated]),
                fields, tuple(c for c in children if c not in repeated))


ARRAYS = {'universal_io': (0, 520, 184), 'regional_io': (95680, 520, 80),
          'universal_buried': (137280, 96, 184), 'regional_buried': (154944, 96, 80)}
IO_PRODUCTS = {'a': ([3], [0, 1, 2]), 'b': ([4, 5], [3, 4, 5]), 'c': ([6], [6, 7, 8]),
               'enable': ([7], []), 'primary_clock': ([0], []), 'primary_reset': ([1], []),
               'primary_preset': ([2], []), 'secondary_clock': ([9], []),
               'secondary_reset': ([8], []), 'secondary_preset': ([], [9])}
BURIED_PRODUCTS = {'data': ([3], [0, 1, 2, 3]), 'clock': ([0], []), 'reset': ([1], []), 'preset': ([2], [])}
IO_SETTINGS = [('share_ab', dict(shared=0, separate=1)), ('primary_type', dict(t=0, d=1)),
               ('primary_clock', dict(product=0, regional_enable=1)), ('share_c', dict(secondary=0, shared=1)),
               ('secondary_type', dict(t=0, d=1)), ('secondary_clock', dict(product=0, regional_enable=1)),
               ('output_mode', dict(registered=0, combinational=1)), ('output_polarity', dict(inverted=0, normal=1)),
               ('input_latch', dict(latched=0, direct=1))]
BURIED_SETTINGS = [('type', dict(t=0, d=1)), ('clock', dict(product=0, regional_enable=1)),
                   ('mode', dict(registered=0, combinational=1))]


def compile_model(device):
    d = expanded(device)
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse', 'unconnected'),
          ('power', 'array', 'crosspoint', 'inputs', 'regional_feedback', 'universal_feedback',
           'quadrant', 'io_cell', 'buried_cell', 'initialization'), repeated=('array', 'quadrant'))
    expect(d, dict(architecture='atv5000', package='PLCC68', pins=68, fuses=163164, default_fuse=0,
                   unconnected=[16, 20, 50, 54]))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    expect(power, dict(ground=[33, 67], supply=[3, 37]))
    cross = d.one('crosspoint')
    shape(cross, ('connected', 'disconnected', 'address_order'))
    expect(cross, dict(connected=0, disconnected=1, address_order='row_major'))
    require(len(d.all('array')) == 4, 'ATV5000 requires four physical array regions')
    arrays, owners = {}, FuseMap(163164)
    for name, (first, rows, columns) in ARRAYS.items():
        a = d.one('array', name)
        shape(a, ('first_fuse', 'rows', 'columns'))
        expect(a, dict(first_fuse=first, rows=rows, columns=columns))
        arrays[name] = Array(name, rows, columns, first)
        owners.claim_range(first, rows * columns, name)
    inputs = d.one('inputs')
    shape(inputs, ('pins', 'first_column'))
    expect(inputs, dict(pins=[2, 1, 68, 66, 32, 34, 35, 36], first_column=64))
    rf = d.one('regional_feedback')
    shape(rf, ('scope', 'buried_first_column', 'primary_first_column', 'secondary_first_column', 'pair_stride', 'register_source'))
    expect(rf, dict(scope='quadrant', buried_first_column=0, primary_first_column=12,
                    secondary_first_column=14, pair_stride=4, register_source='raw_q'))
    uf = d.one('universal_feedback')
    shape(uf, ('first_column', 'sources', 'source'))
    expect(uf, dict(first_column=80, source='mux(all(registered, separate_ab), bus.independent, mux(input_latch, latch.q, bus))'))
    require(len(d.all('quadrant')) == 4, 'ATV5000 requires four quadrants')
    quadrants, io, buried = [], [], []
    pins = [list(range(4, 16)) + [17], [18, 19] + list(range(21, 32)),
            list(range(38, 50)) + [51], [52, 53] + list(range(55, 66))]
    clocks, latch_clocks = [2, 32, 36, 66], [1, 34, 35, 68]
    for q in range(4):
        block = d.one('quadrant', f'q{q}')
        fields = ('outputs', 'clock_pin', 'latch_clock_pin', 'primary_nodes', 'secondary_nodes', 'buried_nodes', 'bus_nodes')
        shape(block, fields)
        numbering = list(range(13)) if q % 2 else list(range(12, -1, -1))
        bn = list(range(6)) if q % 2 else list(range(5, -1, -1))
        expect(block, dict(outputs=pins[q], clock_pin=clocks[q], latch_clock_pin=latch_clocks[q],
                           primary_nodes=[145 + q*13+j for j in numbering],
                           secondary_nodes=[93 + q*13+j for j in numbering],
                           bus_nodes=[197 + q*13+j for j in numbering],
                           buried_nodes=[69 + q*6+j for j in bn]))
        quadrants.append(block.fields)
        for j, pin in enumerate(block.fields['outputs']):
            io.append(dict(index=q*13+j, quadrant=q, pin=pin, primary=block.fields['primary_nodes'][j],
                           secondary=block.fields['secondary_nodes'][j], bus=block.fields['bus_nodes'][j],
                           register_column=12 + 4 * numbering[j]))
        for j, pin in enumerate(block.fields['buried_nodes']):
            buried.append(dict(index=q*6+j, quadrant=q, pin=pin, register_column=2*bn[j]))
    by_pin = {c['pin']: c for c in io}
    expected_sources = [p for pair in zip(reversed(pins[0]), pins[1]) for p in pair]
    expected_sources += [p for pair in zip(pins[2], reversed(pins[3])) for p in pair]
    require(uf.fields['sources'] == expected_sources, 'invalid universal feedback columns')
    for index, pin in enumerate(expected_sources):
        by_pin[pin]['pad_column'] = 80 + 2*index
    for kind, cells, products, settings, stride, config in (
            ('io', io, IO_PRODUCTS, IO_SETTINGS, 10, 162624),
            ('buried', buried, BURIED_PRODUCTS, BURIED_SETTINGS, 4, 163092)):
        block = d.one(kind + '_cell')
        children = ('products', 'setting', 'register', 'clock_modes') + (('output', 'bus', 'latch') if kind == 'io' else ('feedback',))
        shape(block, ('universal_rows_per_cell', 'regional_rows_per_cell', 'configuration_first_fuse',
                      'configuration_stride', 'asynchronous_priority'), children, repeated=('products', 'setting', 'register'))
        expect(block, dict(universal_rows_per_cell=stride, regional_rows_per_cell=stride,
                           configuration_first_fuse=config, configuration_stride=len(settings), asynchronous_priority='reset'))
        require(len(block.all('products')) == len(products), 'unexpected product bank')
        require(len(block.all('setting')) == len(settings), 'unexpected selector')
        require(len(block.all('register')) == (2 if kind == 'io' else 1), 'unexpected register')
        for key, (global_rows, regional_rows) in products.items():
            product = block.one('products', key)
            shape(product, ('universal_rows', 'regional_rows'))
            expect(product, dict(universal_rows=global_rows, regional_rows=regional_rows))
        for offset, (key, choices) in enumerate(settings):
            setting = block.one('setting', key)
            shape(setting, ('offset', *choices))
            expect(setting, dict(offset=offset, **choices))
        ck = block.one('clock_modes')
        shape(ck, ('product', 'regional_enable'))
        expect(ck, dict(product='rising(product)', regional_enable='gated_rising(quadrant.clock_pin, product)'))
        for c in cells:
            c['products'] = {key: tuple(arrays[region+'_'+kind].product(c['index']*stride+r)
                                       for region, rows in zip(('universal', 'regional'), pair) for r in rows)
                             for key, pair in products.items()}
            c['settings'] = {}
            for offset, (key, choices) in enumerate(settings):
                selector = Selector((config+c['index']*len(settings)+offset,), choices)
                owners.claim(selector.positions, f'{kind} {c["pin"]} {key}')
                c['settings'][key] = selector
        if kind == 'io':
            for key, data in [('primary', 'mux(share_ab, a, any(a, b, mux(share_c, c, false)))'), ('secondary', 'c')]:
                r = block.one('register', key)
                alias = dict(alias_data='mux(output_mode, a, data)') if key == 'primary' else {}
                shape(r, ('data', 'type', 'clock', 'reset', 'preset', 'power_up', *alias))
                expect(r, dict(data=data, type=key+'_type', clock=key+'_clock', reset=key+'_reset', preset=key+'_preset', power_up='low', **alias))
            output = block.one('output')
            shape(output, ('combinational', 'registered', 'polarity', 'enable'))
            expect(output, dict(combinational='any(b, mux(share_ab, false, a), mux(share_c, c, false))',
                                registered='primary.q', polarity='output_polarity', enable='enable'))
            bus = block.one('bus')
            shape(bus, ('source', 'disabled_source', 'independent_source'))
            expect(bus, dict(independent_source='any(b, mux(share_c, c, false))',
                             source='mux(all(registered, separate_ab), independent, output)',
                             disabled_source='pin_level(output.pin)'))
            latch = block.one('latch')
            shape(latch, ('source', 'clock', 'transparent', 'power_up'))
            expect(latch, dict(source='bus', clock='quadrant.latch_clock_pin', transparent='low', power_up='unknown'))
        else:
            r = block.one('register', 'state')
            shape(r, ('data', 'type', 'clock', 'reset', 'preset', 'power_up'))
            expect(r, dict(data='data', type='type', clock='clock', reset='reset', preset='preset', power_up='low'))
            fb = block.one('feedback')
            shape(fb, ('source',))
            expect(fb, dict(source='mux(mode, state.q, data)'))
    def logic(name, *args):
        return Expr('call', (symbol(name), *args))
    for c in io:
        t, s = c['products'], c['settings']
        shared_c = Mux(s['share_c'], dict(secondary=False, shared=t['c']))
        primary_data = Mux(s['share_ab'], dict(separate=t['a'], shared=logic('any', t['a'], t['b'], shared_c)))
        comb = logic('any', t['b'], Mux(s['share_ab'], dict(shared=t['a'], separate=False)), shared_c)
        c['registers'] = {}
        for role, data in (('primary', primary_data), ('secondary', t['c'])):
            clock = Mux(s[role+'_clock'], dict(product=FixedClock(t[role+'_clock']),
                regional_enable=logic('gated_rising', quadrants[c['quadrant']]['clock_pin'], t[role+'_clock'])))
            c['registers'][role] = Register(role, data, clock, s[role+'_type'], t[role+'_reset'], None, 'low')
        c['presets'] = dict(primary=t['primary_preset'], secondary=t['secondary_preset'])
        c['primary_alias_data'] = Mux(s['output_mode'], dict(combinational=t['a'], registered=primary_data))
        c['independent_bus'] = logic('any', t['b'], shared_c)
        output_data = Mux(s['output_mode'], dict(registered='primary.q', combinational=comb))
        c['output'] = Mux(s['output_polarity'], dict(normal=output_data, inverted=logic('not', output_data)))
        c['internal_bus'] = Mux(s['output_mode'], dict(combinational=c['output'], registered=Mux(s['share_ab'],
            dict(shared=c['output'], separate=c['independent_bus']))))
        c['bus_source'] = logic('mux', t['enable'], c['internal_bus'], logic('pin_level', c['pin']))
        c['latch'] = dict(source=c['bus_source'], clock=quadrants[c['quadrant']]['latch_clock_pin'], transparent=0, power_up='unknown')
        pad_feedback = Mux(s['input_latch'], dict(latched='latch.q', direct=c['bus_source']))
        universal = Mux(s['output_mode'], dict(combinational=pad_feedback, registered=Mux(s['share_ab'],
                        dict(shared=pad_feedback, separate='bus.independent'))))
        c['feedback'] = dict(primary=Feedback('primary.q', c['register_column'], c['register_column']+1, c['primary']),
            secondary=Feedback('secondary.q', c['register_column']+2, c['register_column']+3, c['secondary']),
            universal=Feedback(universal, c['pad_column'], c['pad_column']+1, c['bus']))
    for c in buried:
        t, s = c['products'], c['settings']
        clock = Mux(s['clock'], dict(product=FixedClock(t['clock']),
            regional_enable=logic('gated_rising', quadrants[c['quadrant']]['clock_pin'], t['clock'])))
        c['register'] = Register('state', t['data'], clock, s['type'], t['reset'], None, 'low')
        c['preset'] = t['preset']
        c['feedback'] = Feedback(Mux(s['mode'], dict(registered='state.q', combinational=t['data'])),
                                 c['register_column'], c['register_column']+1, c['pin'])
    init = d.one('initialization')
    shape(init, ('primary_clock_cells', 'secondary_clock_cells', 'combinational_output_cells'))
    expect(init, dict(primary_clock_cells=list(range(52)), secondary_clock_cells=list(range(47)),
                      combinational_output_cells=list(range(26))+list(range(27, 47))))
    owners.complete()
    return dict(name=device.name, architecture='atv5000', mnemonic=mnemonic, variants={mnemonic: ()},
                pins=d.fields['pins'], fuses=163164, arrays=arrays, io=io, buried=buried, quadrants=quadrants,
                inputs=inputs.fields['pins'], pad_sources=expected_sources,
                input_columns={pin: (inputs.fields['first_column'] + 2*i,
                                     inputs.fields['first_column'] + 2*i + 1)
                               for i, pin in enumerate(inputs.fields['pins'])},
                universal_first=uf.fields['first_column'],
                initialization=init.fields, fuse_owners=owners.owners)


def sections(model, options):
    from . import binary as dl
    AP, CE = 5, 31
    require(not options, 'ATV5000 has no option variants')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    io, buried, quadrants = model['io'], model['buried'], model['quadrants']
    n_io, n_buried = len(io), len(buried)
    n_registers = 2*n_io+n_buried
    n_aliases = n_registers+n_io
    n_rows = sum(a.rows for a in model['arrays'].values())
    buried_base = 9*n_io+1
    primary_base = buried_base+4*n_buried
    bus_base = primary_base+4*n_io
    clock_group_base = sum(2*len(q['outputs'])+1 for q in quadrants)+1
    reset_group_base = clock_group_base+n_registers
    preset_group_base = reset_group_base+n_aliases
    attr = bytearray(152)
    for offset, code, value in [(0,'H',1),(2,'B',33),(3,'B',37),(8,'B',68),(11,'B',1),(12,'H',n_aliases),
            (21,'I',model['fuses']),(25,'H',n_aliases),(27,'B',n_io),(29,'H',n_rows),(37,'H',n_rows),
            (39,'H',bus_base+n_io),(41,'H',n_registers+len(model['inputs'])+2*n_io+6),(43,'B',1),(44,'H',n_aliases+n_registers),(49,'B',1)]:
        struct.pack_into('<'+code,attr,offset,value)
    attr[51:57] = bytes([dl.D,0,1,dl.D,0,1])
    result[3] = [bytes(attr)]
    result[4] = [dl.text_field(n,20)+bytes([v]) for n,v in
                 [('d',dl.D),('t',dl.T),('ar',dl.AR),('ck',dl.CK),('oe',dl.OE),('ap',AP),('io',dl.IO),('ce',CE),('iol',dl.IOL),('lq',dl.LQ)]]
    def pin(**v): result[6].append(dl.record(16,dl.PIN_FIELDS,v))
    def node(**v): result[7].append(dl.record(39,dl.NODE_FIELDS,v))
    def link(**v): result[10].append(dl.record(13,dl.LINK_FIELDS,v))
    # Regional signal IDs follow physical columns within each quadrant.
    for q in range(4):
        for c in sorted(buried[q*6:q*6+6],key=lambda c:c['register_column']):
            feedback = c['feedback']
            for variant in (dl.D,dl.T,0):
                pin(line=q*32+c['register_column']//2+1,pin=c['pin'],kind=dl.REGISTER,
                    variant=variant,high=feedback.high_column,low=feedback.low_column)
        for c in sorted(io[q*13:q*13+13],key=lambda c:c['register_column']):
            line=q*32+c['register_column']//2+1
            primary, secondary = c['feedback']['primary'], c['feedback']['secondary']
            for p in (c['primary'],c['pin']):
                for variant in (dl.D,dl.T):
                    pin(line=line,pin=p,kind=dl.REGISTER,variant=variant,high=primary.high_column,low=primary.low_column)
            for variant in (dl.D,dl.T):
                pin(line=line+1,pin=c['secondary'],kind=dl.REGISTER,variant=variant,high=secondary.high_column,low=secondary.low_column)
    input_lines = {}
    for i,p in enumerate(model['inputs']):
        line=129+i+int(i>0)
        input_lines[p]=line
        high, low = model['input_columns'][p]
        pin(line=line,pin=p,kind=dl.CLOCK,high=high,low=low)
    by_pin={c['pin']:c for c in io}
    pad_lines={}
    for i,p in enumerate(model['pad_sources']):
        line=138+i;pad_lines[p]=line;c=by_pin[p]
        for kind,function,value in ((0,0,1),(0,dl.LQ,0),(dl.COMBINATIONAL,0,1),(dl.FEEDBACK,dl.IOL,0),(dl.COMBINATIONAL,dl.IO,1)):
            feedback = c['feedback']['universal']
            pin(line=line,pin=p,kind=kind,extension=function,high=feedback.high_column,low=feedback.low_column,
                value=value,bits=1,fuse=c['settings']['input_latch'].positions[0])
    for line,p,kind in ((190,3,dl.SUPPLY),(191,37,dl.SUPPLY),(192,33,dl.GROUND),(193,67,dl.GROUND)):
        pin(line=line,pin=p,kind=kind)
    for i,p in enumerate(model['pad_sources']):
        c=by_pin[p]
        feedback = c['feedback']['universal']
        pin(line=194+i,pin=c['bus'],kind=dl.REGISTER,high=feedback.high_column,low=feedback.low_column)
    def product(resource,terms,count=None):
        t=terms[0]
        node(array=resource,extension=dl.ARRAY,first=t.first_fuse,width=t.array.columns,terms=count or len(terms))
    def clock(resource,pin_number,terms,selector):
        product(resource,terms)
        for function,value in ((dl.CK,0),(CE,1)):
            node(array=resource,pin=pin_number,extension=function,kind=dl.CONTROL,
                 select=value,first=selector.positions[0],width=1)
    def control(resource,pin_number,terms,function,default=3):
        product(resource,terms)
        node(array=resource,pin=pin_number,extension=function,kind=dl.CONTROL,default=default)
    for c in io:
        i,p=c['index'],c['pin'];base=9*i+1;s=c['settings'];t=c['products']
        product(base,t['a']+t['b']+t['c'])
        for function in (0,dl.D,dl.T):
            for kind,positive in ((dl.NORMAL_OUTPUT,1),(dl.INVERTED_OUTPUT,0)):
                v=dict(array=base,pin=p,extension=function,kind=kind,
                       select=2*positive+int(function==0),first=s['output_mode'].positions[0],width=2,
                       has_default=1,sharing=1,active=1)
                if function:
                    v.update(invert=1-positive,value=int(function==dl.D),config=s['primary_type'].positions[0],bits=1)
                node(**v)
        clock(base+1,p,t['primary_clock'],s['primary_clock'])
        control(base+2,p,t['enable'],dl.OE,2)
        control(base+3,p,t['primary_preset'],AP)
        control(base+4,p,t['primary_reset'],dl.AR)
        product(base+5,t['c'])
        # The first quadrant combines sharing and type in its legacy selector;
        # other quadrants configure sharing in the product allocator.
        width = 2 if c['quadrant'] == 0 else 1
        for function,value in ((dl.D,1 << (width-1)),(dl.T,0)):
            node(array=base+5,pin=c['secondary'],extension=function,kind=dl.POSITIVE,select=value,
                 first=s['secondary_type'].positions[0]-(width-1),width=width,has_default=1,active=1)
        clock(base+6,c['secondary'],t['secondary_clock'],s['secondary_clock'])
        control(base+7,c['secondary'],t['secondary_preset'],AP)
        control(base+8,c['secondary'],t['secondary_reset'],dl.AR)
    for c in buried:
        base=buried_base+4*c['index'];s=c['settings'];t=c['products'];p=c['pin']
        product(base,t['data'])
        for function,value,width in ((dl.D,1,1),(dl.T,0,1),(0,4,3)):
            node(array=base,pin=p,extension=function,kind=dl.POSITIVE,select=value,
                 first=s['type'].positions[0],width=width,has_default=1,active=1)
        clock(base+1,p,t['clock'],s['clock'])
        control(base+2,p,t['preset'],AP)
        control(base+3,p,t['reset'],dl.AR)
    for c in io:
        base=primary_base+4*c['index'];s=c['settings'];t=c['products'];p=c['primary']
        product(base,c['primary_alias_data'].sources['combinational'])
        for function,value in ((dl.D,1),(dl.T,0)):
            node(array=base,pin=p,extension=function,kind=dl.POSITIVE,select=value,
                 first=s['primary_type'].positions[0],width=1,has_default=1,active=1)
        clock(base+1,p,t['primary_clock'],s['primary_clock'])
        control(base+2,p,t['primary_preset'],AP)
        control(base+3,p,t['primary_reset'],dl.AR)
    for c in io:
        base=bus_base+c['index'];product(base,c['products']['b'])
        node(array=base,pin=c['bus'],kind=dl.POSITIVE,has_default=1,active=1)
    def register_clock(group,resource,data,p,quadrant):
        link(line=resource,pin=p,extension=dl.CK,group=group,member=1)
        ck=quadrants[quadrant]['clock_pin']
        link(line=input_lines[ck],pin=ck,extension=dl.CK,group=group,member=1,source_pin=1)
        for function in (dl.D,dl.T):link(line=data,pin=p,extension=function,group=group)
    for q in range(4):
        for j,c in enumerate(io[q*13:q*13+13]):
            group=q*27+j+1;base=9*c['index']+1
            link(line=base+2,pin=c['pin'],extension=dl.OE,group=group,member=1,compiler_link=1)
            for function in (0,dl.D,dl.T):link(line=base,pin=c['pin'],extension=function,group=group,compiler_link=1)
        for j,c in enumerate(io[q*13:q*13+13]):
            base=9*c['index']+1
            register_clock(q*27+14+j,base+1,base,c['pin'],q)
        group=q*27+27;ck=quadrants[q]['latch_clock_pin']
        link(line=input_lines[ck],pin=ck,extension=dl.CK,group=group,member=1,source_pin=1)
        for c in io[q*13:q*13+13]:
            for function in (dl.LQ,dl.IOL):link(line=pad_lines[c['pin']],pin=c['pin'],extension=function,group=group,source_pin=1)
    registers=[(9*c['index']+6,c['secondary'],c['quadrant'],c) for c in io]
    registers += [(buried_base+4*c['index'],c['pin'],c['quadrant'],c) for c in buried]
    registers += [(primary_base+4*c['index'],c['primary'],c['quadrant'],c) for c in io]
    for i,(base,p,q,c) in enumerate(registers):register_clock(clock_group_base+i,base+1,base,p,q)
    all_registers=[(9*c['index']+1,c['pin'],4,3) for c in io]
    all_registers += [(base,p,3,2) for base,p,q,c in registers]
    for function,start,index in ((dl.AR,reset_group_base,2),(AP,preset_group_base,3)):
        for i,reg in enumerate(all_registers):
            base,p=reg[:2];group=start+i
            link(line=base+reg[index],pin=p,extension=function,group=group,member=1)
            for dest in (dl.D,dl.T):link(line=base,pin=p,extension=dest,group=group)
    init=model['initialization']
    for i in init['primary_clock_cells']:
        p=io[i]['settings']['primary_clock'].positions[0];result[9].append(struct.pack('<IIB',p,p,1))
    for i in init['secondary_clock_cells']:
        p=io[i]['settings']['secondary_clock'].positions[0]
        result[9].append(struct.pack('<IIB',p,p+int(i in init['combinational_output_cells']),1))
    result[8]=plot_program(model)
    return result


def plot_program(model):
    from .binary import text_field
    result=[]
    def emit(op,group=0,a=0,b=0,c=0,d=0,text=' '):
        result.append(text_field(text,9)+struct.pack('<BBIIII',op,group,a,b,c,d))
    emit(9,text='')
    for group,(name,array) in enumerate(model['arrays'].items(),1):
        emit(3,group,1,array.rows,0,array.first_fuse)
        emit(7,group)
        emit(5,group,0,0,1,array.columns,'x-')
        emit(10,group,1)
        emit(8,group,d=array.columns)
    for first_group,cells,label in ((5,model['io'],'Pin #'),(57,model['buried'],'Node ')):
        for index,c in enumerate(cells):
            group=first_group+index
            bits=[p for s in c['settings'].values() for p in s.positions]
            emit(14,group,2,c['pin'])
            emit(3,group,1,1,0,min(bits))
            emit(17,group,2,text=label)
            emit(7,group)
            emit(5,group,0,0,1,len(bits),'x-')
            emit(10,group,1)
            emit(8,group,d=len(bits))
    emit(2,text='')
    return result


def added_compatibility(source, target):
    """Attach metadata to the established complete internal-node view.

    Missing buried and primary records use the corresponding first buried
    cell's metadata. Bus aliases have no selector width. Existing records
    always retain their own bytes; these rules apply only to the documented
    internal additions after resource 521.
    """
    from . import binary as dl
    def u16(r, offset): return struct.unpack_from('<H', r, offset)[0]
    def identity(r): return u16(r, 0), 0 if r[4] == dl.ARRAY else u16(r, 2), r[4]
    a,b=source[3][0],target[3][0]
    if not (a[8]==b[8]==68 and a[21:25]==b[21:25]==struct.pack('<I',163164) and
            a[2:4]==b[2:4]==bytes([33,37]) and u16(a,29)==u16(b,29)==1232):
        return {}
    existing={identity(r) for r in source[7]}
    donors={}
    for r in source[7]:
        key=identity(r)
        if 469<=key[0]<=472:
            require(key not in donors or donors[key]==r[26], 'ambiguous ATV5000 metadata donor')
            donors[key]=r[26]
    if not donors:
        return {}
    result={}
    for row in target[7]:
        key=identity(row)
        if key in existing:continue
        resource,pin,function=key
        if 522<=resource<=564:
            index,slot=divmod(resource-469,4)
            q,j=divmod(index,6)
            owner=69+q*6+(j if q%2 else 5-j)
            require(function in ((dl.ARRAY,dl.D,dl.T,0) if slot==0 else
                                 (dl.ARRAY,dl.CK,31) if slot==1 else
                                 (dl.ARRAY,5) if slot==2 else (dl.ARRAY,dl.AR)), 'invalid added buried function')
        elif 565<=resource<=772:
            index,slot=divmod(resource-565,4)
            q,j=divmod(index,13)
            owner=145+q*13+(j if q%2 else 12-j)
            require(function in ((dl.ARRAY,dl.D,dl.T) if slot==0 else
                                 (dl.ARRAY,dl.CK,31) if slot==1 else
                                 (dl.ARRAY,5) if slot==2 else (dl.ARRAY,dl.AR)), 'invalid added primary function')
        elif 773<=resource<=824:
            index=resource-773;q,j=divmod(index,13)
            owner=197+q*13+(j if q%2 else 12-j);slot=0
            require(function in (dl.ARRAY,0), 'invalid added bus function')
        else:
            continue
        require(pin==(0 if function==dl.ARRAY else owner), 'invalid added internal node identity')
        donor=(469+slot,0 if function==dl.ARRAY else 74,function)
        require(donor in donors, 'missing ATV5000 metadata donor')
        width = 0 if resource>=773 and function==0 else donors[donor]
        classes = result.setdefault(key, {})
        polarity = row[5]
        require(polarity not in classes or classes[polarity] == width,
                'ambiguous added ATV5000 metadata class')
        classes[polarity] = width
    return result
