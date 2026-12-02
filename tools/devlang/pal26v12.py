# SPDX-License-Identifier: BSD-2-Clause
"""Lower fixed-OR 26V12 macrocells to the native compiler's DL interface."""
import re
import struct

from .hardware import Array, Feedback, FixedClock, FuseMap, Mux, Package, Register, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, Expr, expanded, symbol


def compile_model(device):
    templates, instances = device.all('macrocell_template'), device.all('macrocell')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell', 'macrocell_template')]))
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse',
              'inputs', 'outputs', 'clocks', 'asynchronous_reset', 'synchronous_preset'),
          ('power', 'array', 'pin_columns'))
    expect(d, dict(architecture='pal26v12', default_fuse=0, clocks=[1, 4],
                   asynchronous_reset='product(logic, 0)', synchronous_preset='product(logic, 149)'))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    expect(power, dict(ground=21, supply=7))
    expect(d, dict(package='PLCC28', pins=28, fuses=7848))
    package = Package('PLCC28', 28, tuple(range(1, 29)))
    input_pins = [1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 13, 14, 28]
    output_pins = [27, 26, 25, 24, 23, 22, 20, 19, 18, 17, 16, 15]
    require(d.fields['inputs'] == input_pins and d.fields['outputs'] == sorted(output_pins),
            'invalid 26V12 logic pin allocation')
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=150, columns=52, first_fuse=0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array(a.name, a.fields['rows'], a.fields['columns'], a.fields['first_fuse'], **crosspoint.fields)
    nfuses = integer(d.fields['fuses'], 1, 65535, 'fuse count')
    owners = FuseMap(nfuses)
    owners.claim_range(array.first_fuse, array.fuse_count, 'logic array')
    columns = d.one('pin_columns')
    shape(columns, children=('pin',))
    require(sorted(c.name for c in columns.children) == sorted(d.fields['inputs']),
            'input column map must cover the logic inputs')
    pin_columns = {}
    for p in columns.children:
        shape(p, ('high', 'low'))
        pin_columns[p.name] = tuple(integer(p.fields[k], 0, 51, f'pin {p.name} column')
                                   for k in ('high', 'low'))
    require(pin_columns == {p: ((4*i, 4*i+1) if i<13 else (2,3)) for i,p in enumerate(input_pins)},
            'invalid input columns')
    require(len(templates) == 1 and len(instances) == 12, '26V12 requires a template and twelve cells')
    template = templates[0]
    shape(template, ('parameters',), ('product_terms', 'setting', 'register', 'output', 'feedback'))
    require([c.name for c in template.all('setting')] == ['mode', 'clock', 'feedback'],
            '26V12 requires mode, clock and feedback settings')
    require([c.name for c in template.all('register')] == ['state'],
            '26V12 requires exactly the state register')
    parameters = [atom(v) for v in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
    require(len(set(parameters)) == len(parameters), 'duplicate template parameter')
    cells, rows, used_columns = [], {0, 149}, [v for pair in pin_columns.values() for v in pair]
    for instance in instances:
        require(instance.parent == template.name and not instance.children and
                set(instance.fields) == set(parameters), 'invalid macrocell template instance')
        env = expanded(instance).fields
        require(all(type(v) is int for v in env.values()), 'template parameters must be integers')
        cell = expanded(Block(template.kind, children=template.children), env)
        products = cell.one('product_terms')
        shape(products, ('sum', 'output_enable'))
        total = call(products.fields['sum'], 'rows', 3)
        enable = call(products.fields['output_enable'], 'product', 2)
        require(total[0] == enable[0] == symbol('logic'), 'cell products must use the logic array')
        sum_terms, output_enable = array.product(*total[1:]), array.product(enable[1])
        require(sum_terms.first_row == output_enable.first_row + 1 and
                sum_terms.count in (8, 10, 12, 14, 16), 'invalid 26V12 product-term allocation')
        occupied = set(range(output_enable.first_row, sum_terms.first_row + sum_terms.count))
        require(not occupied & rows, 'overlapping product rows')
        rows.update(occupied)
        mode = cell.one('setting', 'mode')
        choices = dict(registered_inverted=0, registered_normal=1,
                       combinational_inverted=2, combinational_normal=3)
        shape(mode, ('fuses', *choices))
        expect(mode, choices)
        require(isinstance(mode.fields['fuses'], list) and len(mode.fields['fuses']) == 2 and
                mode.fields['fuses'][1] == mode.fields['fuses'][0] + 12, 'mode fuses must occupy the two twelve-bit banks')
        selector = Selector(tuple(mode.fields['fuses']), {key: mode.fields[key] for key in choices})
        owners.claim(selector.positions, f'{instance.name}.mode')
        clock = cell.one('setting', 'clock')
        shape(clock, ('fuses', 'pin4', 'pin1'))
        expect(clock, dict(pin4=0, pin1=1))
        require(isinstance(clock.fields['fuses'], list) and len(clock.fields['fuses']) == 1,
                'clock requires one selector fuse')
        clock_selector = Selector(tuple(clock.fields['fuses']), dict(pin4=0, pin1=1))
        owners.claim(clock_selector.positions, f'{instance.name}.clock')
        clock_mux = Mux(clock_selector, dict(pin4=FixedClock(4), pin1=FixedClock(1)))
        feedback = cell.one('setting', 'feedback')
        shape(feedback, ('fuses', 'opposite', 'automatic'))
        expect(feedback, dict(opposite=0, automatic=1))
        require(isinstance(feedback.fields['fuses'], list) and len(feedback.fields['fuses']) == 1,
                'feedback requires one selector fuse')
        feedback_selector = Selector(tuple(feedback.fields['fuses']), dict(opposite=0, automatic=1))
        owners.claim(feedback_selector.positions, f'{instance.name}.feedback')
        reg = cell.one('register', 'state')
        shape(reg, ('data', 'clock', 'edge', 'type', 'asynchronous_reset', 'synchronous_preset', 'power_up'))
        expect(reg, dict(data='sum', clock='clock', edge='rising', type='d',
                         asynchronous_reset='device.asynchronous_reset',
                         synchronous_preset='device.synchronous_preset', power_up='low'))
        register = Register('state', sum_terms, clock_mux, 'd',
                            array.product(0), array.product(149), 'low')
        output = cell.one('output')
        shape(output, ('pin', 'source', 'registered', 'combinational', 'enable'))
        expect(output, dict(source='mode', registered='state.q', combinational='sum', enable='output_enable'))
        pin = integer(output.fields['pin'], 15, 27, 'output pin')
        fb = cell.one('feedback')
        shape(fb, ('source', 'registered_automatic', 'registered_opposite', 'combinational_automatic', 'combinational_opposite', 'high_column', 'low_column'))
        expect(fb, dict(source='mode_feedback', registered_automatic='inverted(state.q)', registered_opposite=f'pin_level({pin})',
                        combinational_automatic=f'pin_level({pin})', combinational_opposite='inverted(state.q)'))
        pair = tuple(integer(fb.fields[k], 0, 51, 'feedback column') for k in ('high_column', 'low_column'))
        used_columns.extend(pair)
        output_mux = Mux(selector, {key: (Expr('call', (symbol('not'), source)) if key.endswith('inverted') else source)
            for key in choices for source in [('state.q' if key.startswith('registered') else sum_terms)]})
        feedback_mux = Mux(selector, {key: Mux(feedback_selector,
            dict(automatic='inverted(state.q)' if key.startswith('registered') else f'pin_level({pin})',
                 opposite=f'pin_level({pin})' if key.startswith('registered') else 'inverted(state.q)')) for key in choices})
        cells.append(dict(pin=pin, products=sum_terms, enable=output_enable, mode=selector,
                          clock=clock_selector, feedback_mode=feedback_selector,
                          register=register, output=output_mux, feedback=Feedback(feedback_mux, *pair, pin)))
    require(rows == set(range(array.rows)), 'product rows are not completely assigned')
    require(sorted(used_columns) == list(range(array.columns)), 'input columns overlap or are unassigned')
    require(sorted(c['pin'] for c in cells) == sorted(output_pins), 'duplicate or missing output cell')
    cells.sort(key=lambda c: -c['pin'])
    require([c['enable'].first_row for c in cells] == sorted(c['enable'].first_row for c in cells),
            'product rows must follow descending reference output order')
    require(all(c['mode'].positions == (7800 + i, 7812 + i) for i, c in enumerate(cells)),
            '26V12 mode selectors must follow physical cell order')
    require([(c['pin'], c['enable'].first_row, c['products'].count) for c in cells] ==
            [(27,1,8),(26,10,8),(25,19,10),(24,30,12),(23,43,14),(22,58,16),
             (20,75,16),(19,92,14),(18,107,12),(17,120,10),(16,131,8),(15,140,8)], 'invalid physical row allocation')
    require([c['feedback'].high_column for c in cells] == list(range(6,51,4)) and
            [c['feedback'].low_column for c in cells] == list(range(7,52,4)), 'invalid feedback columns')
    require(all(c['clock'].positions == (7824+i,) and c['feedback_mode'].positions == (7836+i,)
                for i,c in enumerate(cells)), 'clock and feedback banks must follow cell order')
    owners.complete()
    return dict(name=device.name, architecture='pal26v12', mnemonic=mnemonic, fuses=nfuses,
                variants={mnemonic: ()}, package=package, array=array, cells=cells,
                columns=pin_columns, fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result = []
    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))
    emit(9, text='')
    for i, cell in enumerate(model['cells']):
        group = 2*i+1
        emit(14, group, 2, cell['pin'])
        emit(3, group, 1, 1)
        emit(17, group, 2, text='Pin #')
        for position, label in zip((*cell['mode'].positions, *cell['clock'].positions, *cell['feedback_mode'].positions),
                                   ('Pol ', 'Mode ', 'Clock ', 'Feed ')):
            emit(14, group, 3, position)
            emit(7, group, 3)
            emit(4, group, text=label)
            emit(5, group, 3, 0, 1, 1, 'x-')
            emit(10, group, 1)
        emit(8, group)
        group += 1
        emit(3, group, 1, cell['products'].count+1, 0, cell['enable'].first_fuse)
        emit(7, group)
        emit(5, group, 0, 0, 1, 52, 'x-')
        emit(10, group, 1)
        emit(8, group, d=52)
    for group, first, label in ((25,0,'AR '),(26,7748,'SP ')):
        emit(3, group, 1, 1, 0, first)
        emit(7, group)
        emit(4, group, text=label)
        emit(5, group, 0, 0, 1, 52, 'x-')
        emit(10, group, 1)
        emit(8, group, d=52)
    emit(2, text='')
    return result


def sections(model, options):
    from . import binary as dl
    require(not options, 'PAL26V12 has no option variants')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    cells, array = model['cells'], model['array']
    attr = bytearray(152)
    for offset, code, value in [(0,'H',1),(2,'B',21),(3,'B',7),(8,'B',28),
            (21,'I',model['fuses']),(25,'H',len(cells)),(27,'B',len(cells)),(29,'H',array.rows),
            (37,'H',array.rows),(39,'H',3*len(cells)+2),(41,'H',17+len(cells)),
            (43,'B',1),(44,'H',3*len(cells)),(49,'B',1)]:
        struct.pack_into('<'+code,attr,offset,value)
    attr[51:57] = bytes([dl.D,0,1,dl.D,0,1])
    result[3] = [bytes(attr)]
    result[4] = [dl.text_field(name,20)+bytes([code]) for name,code in
                 [('ckmux',dl.CKMUX),('oe',dl.OE),('dfb',dl.DFB),('io',dl.IO),('d',dl.D),('ar',dl.AR),('sp',dl.SP)]]
    def pin(**values): result[6].append(dl.record(16,dl.PIN_FIELDS,values))
    def node(**values): result[7].append(dl.record(39,dl.NODE_FIELDS,values))
    def rows(number, terms, pin=0):
        node(array=number,pin=pin,extension=dl.ARRAY,first=terms.first_fuse,width=terms.array.columns,terms=terms.count)
    for line,(p,(high,low)) in enumerate(model['columns'].items(),1):
        pin(line=line,pin=p,kind=dl.CLOCK if p in (1,4) else 0,high=high,low=low)
    pin(line=15,pin=21,kind=dl.GROUND)
    pin(line=16,pin=7,kind=dl.SUPPLY)
    for i,c in enumerate(cells):
        fb=c['feedback']
        for kind,function,variant,value in ((dl.COMBINATIONAL,0,0,1),(dl.REGISTER,0,dl.D,1),
                                           (dl.COMBINATIONAL,dl.IO,255,0),(dl.FEEDBACK,dl.DFB,0,0)):
            pin(line=17+i,pin=c['pin'],kind=kind,extension=function,variant=variant,high=fb.high_column,low=fb.low_column,
                value=value,bits=1,fuse=c['feedback_mode'].positions[0])
    for c in cells: node(pin=c['pin'],extension=dl.AR,kind=dl.CONTROL,default=3)
    rows(0,cells[0]['register'].asynchronous_reset)
    for i,c in enumerate(cells):
        oe,total,clock=3*i+1,3*i+2,3*i+3
        node(array=oe,pin=c['pin'],extension=dl.OE,kind=dl.CONTROL,default=2)
        rows(oe,c['enable'],c['pin'])
        rows(total,c['products'],c['pin'])
        # The ABI high byte stores the gap between consecutive selector bits.
        gap=c['mode'].positions[1]-c['mode'].positions[0]-1
        for function,mode in ((0,'combinational'),(dl.D,'registered')):
            for kind,polarity in ((dl.INVERTED_OUTPUT,'inverted'),(dl.NORMAL_OUTPUT,'normal')):
                node(array=total,pin=c['pin'],extension=function,kind=kind,
                     invert=int(function==dl.D and polarity=='normal'),select=(gap<<8)|c['mode'].encode(mode+'_'+polarity),
                     first=c['mode'].positions[0],width=2,has_default=1,sharing=1,active=1)
        node(array=clock,pin=c['pin'],extension=dl.CKMUX,kind=dl.CONTROL,pair=c['clock'].positions[0],pair_bits=1)
        node(array=clock,extension=dl.ARRAY,width=1,terms=1,sharing=3)
    preset=3*len(cells)+1
    for c in cells:node(array=preset,pin=c['pin'],extension=dl.SP,kind=dl.CONTROL,default=3)
    rows(preset,cells[0]['register'].synchronous_preset)
    def link(**values):result[10].append(dl.record(13,dl.LINK_FIELDS,values))
    for i,c in enumerate(cells):
        for p in (1,4):link(line=p,pin=p,extension=dl.CK,group=i+1,member=1,source_pin=1,config_value=c['clock'].encode('pin'+str(p)))
        link(line=3*i+2,pin=c['pin'],extension=dl.D,group=i+1)
    for i,c in enumerate(cells):
        group=len(cells)+i+1
        link(line=3*i+1,pin=c['pin'],extension=dl.OE,group=group,member=1,compiler_link=1)
        for function in (0,dl.D):link(line=3*i+2,pin=c['pin'],extension=function,group=group,compiler_link=1)
    for function,resource,first in ((dl.AR,0,2*len(cells)+1),(dl.SP,preset,3*len(cells)+1)):
        for i,c in enumerate(cells):
            link(line=resource,pin=c['pin'],extension=function,group=first+i,member=1,compiler_link=1)
            link(line=3*i+2,pin=c['pin'],extension=dl.D,group=first+i,compiler_link=1)
    positions=[c['mode'].positions[1] for c in cells]
    result[9]=[struct.pack('<IIB',min(positions),max(positions),1)]
    result[8]=plot_program(model)
    return result
