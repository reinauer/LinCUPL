# SPDX-License-Identifier: BSD-2-Clause
"""Lower PAL18P8 polarity cells and PAL18U8 universal cells."""
import re
import struct

from .hardware import Array, Feedback, FixedClock, FuseMap, Mux, Package, Register, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, Expr, expanded, symbol


def compile_model(device):
    templates, instances = device.all('macrocell_template'), device.all('macrocell')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children if c.kind not in ('macrocell_template', 'macrocell')]))
    architecture = atom(d.fields['architecture'])
    require(architecture in ('pal18p8', 'pal18u8'), 'unsupported PAL18 architecture')
    universal = architecture == 'pal18u8'
    controls = ('global_clock', 'global_enable', 'asynchronous_reset', 'synchronous_preset') if universal else ()
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse', 'inputs', 'outputs', *controls),
          ('power', 'array', 'pin_columns'))
    expect(d, dict(package='DIP20', pins=20, fuses=2688 if universal else 2600, default_fuse=0))
    if universal:
        expect(d, dict(global_clock='pin(1)', global_enable='inverted(pin(11))',
                       asynchronous_reset='product(logic, 72)', synchronous_preset='product(logic, 73)'))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    package = Package('DIP20', 20, tuple(range(1, 21)))
    power = d.one('power'); shape(power, ('ground', 'supply')); expect(power, dict(ground=10, supply=20))
    require(d.fields['inputs'] == [*range(1, 10), 11] and d.fields['outputs'] == list(range(12, 20)),
            'invalid PAL18 logic pin allocation')
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=74 if universal else 72, columns=36, first_fuse=0, address_order='row_major'))
    cp = a.one('crosspoint'); shape(cp, ('connected', 'disconnected')); expect(cp, dict(connected=0, disconnected=1))
    array = Array('logic', a.fields['rows'], a.fields['columns'], a.fields['first_fuse'], **cp.fields)
    owners = FuseMap(d.fields['fuses']); owners.claim_range(array.first_fuse, array.fuse_count, 'logic array')
    pins = d.one('pin_columns'); shape(pins, children=('pin',))
    require(sorted(c.name for c in pins.children) == d.fields['inputs'], 'input columns must cover every dedicated input')
    columns = {}
    for p in pins.children:
        shape(p, ('high', 'low'))
        columns[p.name] = tuple(integer(p.fields[k], 0, 35, 'input column') for k in ('high', 'low'))
    expected_columns = {p: (4*(p-2), 4*(p-2)+1) for p in range(2, 10)}
    expected_columns.update({1: (32,33), 11: (34,35)} if universal else {1: (2,3), 11: (30,31)})
    require(columns == expected_columns, 'invalid dedicated input columns')
    require(len(templates) == 1 and len(instances) == 8, 'PAL18 requires one template and eight cells')
    template = templates[0]
    shape(template, ('parameters',), ('product_terms', 'setting', 'register', 'output', 'feedback'))
    settings = ['mode', 'polarity', 'enable_source'] if universal else ['polarity']
    require([c.name for c in template.all('setting')] == settings, 'invalid cell selector set')
    require([c.name for c in template.all('register')] == (['state'] if universal else []), 'invalid cell register set')
    parameters = [atom(v) for v in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
    require(len(parameters) == len(set(parameters)), 'duplicate template parameter')
    rows = {72,73} if universal else set(); used_columns = [v for pair in columns.values() for v in pair]; cells = []
    for instance in instances:
        require(instance.parent == template.name and not instance.children and set(instance.fields) == set(parameters),
                'invalid macrocell instance')
        env = expanded(instance).fields
        require(all(type(v) is int for v in env.values()), 'template parameters must be integers')
        cell = expanded(Block(template.kind, children=template.children), env)
        products = cell.one('product_terms'); shape(products, ('sum', 'output_enable'))
        total, enable = call(products.fields['sum'], 'rows', 3), call(products.fields['output_enable'], 'product', 2)
        require(total[0] == enable[0] == symbol('logic'), 'cell products must use the logic array')
        total, enable = array.product(*total[1:]), array.product(enable[1])
        require(total.first_row == enable.first_row+1 and total.count == 8, 'invalid cell product allocation')
        occupied = set(range(enable.first_row, total.first_row+total.count))
        require(not rows & occupied, 'overlapping cell products'); rows.update(occupied)
        selectors = {}
        choices = {'polarity': dict(inverted=0, normal=1), 'mode': dict(registered=0, combinational=1),
                   'enable_source': dict(product_term=0, global_pin=1)}
        for name in settings:
            setting = cell.one('setting', name); shape(setting, ('fuse', *choices[name])); expect(setting, choices[name])
            selector = Selector((integer(setting.fields['fuse'], 0, d.fields['fuses']-1, 'selector fuse'),), choices[name])
            owners.claim(selector.positions, f'{instance.name}.{name}'); selectors[name] = selector
        output = cell.one('output'); shape(output, ('pin', 'source', 'polarity', 'enable', *(['registered', 'combinational', 'product_enable', 'global_enable'] if universal else [])))
        expect(output, dict(source='mode' if universal else 'sum', polarity='polarity',
                            enable='enable_source' if universal else 'output_enable'))
        if universal:
            expect(output, dict(registered='state.q', combinational='sum',
                                product_enable='output_enable', global_enable='device.global_enable'))
        pin = integer(output.fields['pin'], 12, 19, 'output pin')
        fb = cell.one('feedback')
        shape(fb, ('source', 'high_column', 'low_column', *(['registered', 'combinational'] if universal else [])))
        pair = tuple(integer(fb.fields[k], 0, 35, 'feedback column') for k in ('high_column', 'low_column'))
        used_columns.extend(pair)
        register = None
        if universal:
            reg = cell.one('register', 'state')
            shape(reg, ('data', 'clock', 'edge', 'type', 'asynchronous_reset', 'synchronous_preset', 'power_up'))
            expect(reg, dict(data='sum', clock='device.global_clock', edge='rising', type='d',
                             asynchronous_reset='device.asynchronous_reset', synchronous_preset='device.synchronous_preset', power_up='low'))
            register = Register('state', total, FixedClock(call(d.fields['global_clock'], 'pin', 1)[0]), 'd',
                                array.product(call(d.fields['asynchronous_reset'], 'product', 2)[1]),
                                array.product(call(d.fields['synchronous_preset'], 'product', 2)[1]), 'low')
            source = Mux(selectors['mode'], dict(registered=register, combinational=total))
            enabled = Mux(selectors['enable_source'], dict(product_term=enable, global_pin=d.fields['global_enable']))
            expect(fb, dict(source='mode', registered='inverted(state.q)', combinational=f'pin_level({pin})'))
            feedback = Mux(selectors['mode'], dict(registered='inverted(state.q)', combinational=f'pin_level({pin})'))
        else:
            source, enabled = total, enable
            expect(fb, dict(source=f'pin_level({pin})')); feedback = f'pin_level({pin})'
        output_mux = Mux(selectors['polarity'], dict(normal=source, inverted=Expr('call', (symbol('not'), source))))
        cells.append(dict(pin=pin, products=total, enable=enable, selectors=selectors, register=register,
                          output=output_mux, output_enable=enabled, feedback=Feedback(feedback, *pair, pin)))
    cells.sort(key=lambda c: -c['pin'])
    require([c['pin'] for c in cells] == list(range(19,11,-1)), 'duplicate or missing output cell')
    require(rows == set(range(array.rows)), 'product rows are not completely assigned')
    require(sorted(used_columns) == list(range(36)), 'input columns overlap or are missing')
    for mc, c in enumerate(cells):
        require(c['enable'].first_row == 9*mc, 'cell rows must follow physical output order')
        expected = dict(polarity=(2672 if universal else 2592)+mc)
        if universal: expected.update(mode=2664+mc, enable_source=2680+mc)
        require({k:s.positions[0] for k,s in c['selectors'].items()} == expected, 'invalid physical selector order')
        require(c['feedback'].low_column == c['feedback'].high_column+1, 'invalid feedback columns')
    owners.complete()
    return dict(name=device.name, architecture=architecture, mnemonic=mnemonic, variants={mnemonic: ()},
                fuses=d.fields['fuses'], package=package, array=array, cells=cells, columns=columns,
                fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result = []
    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        result.append(text_field(text,9)+struct.pack('<BBIIII',op,group,a,b,c,d))
    emit(9,text='')
    for group, cell in enumerate(model['cells'],1):
        emit(14,group,2,cell['pin']); emit(3,group,1,9,0,cell['enable'].first_fuse)
        emit(20,group,1,9,0,2); emit(17,group,2,text='Pin #'); emit(10,group,1)
        emit(7,group); emit(5,group,0,0,1,36,'x-');emit(10,group,1);emit(8,group,d=36)
    if model['architecture']=='pal18u8':
        for group,first,label in [(9,2592,'AR '),(10,2628,'SP ')]:
            emit(3,group,1,1,0,first);emit(7,group);emit(4,group,text=label)
            emit(5,group,0,0,1,36,'x-');emit(10,group,1);emit(8,group,d=36)
        banks = [(2664,'Mode '),(2672,'Pol '),(2680,'OE ')]
    else: banks = [(2592,'Pol ')]
    for group,(first,label) in enumerate(banks,11 if model['architecture']=='pal18u8' else 9):
        emit(3,group,1,1,0,first);emit(7,group);emit(4,group,text=label)
        emit(5,group,0,0,1,8,'x-');emit(10,group,1);emit(8,group,d=8)
    emit(2,text='');return result


def sections(model, options):
    from . import binary as dl
    require(not options, 'PAL18P8/U8 has no option variants')
    universal = model['architecture']=='pal18u8';cells=model['cells'];result=[[] for _ in range(dl.SECTION_COUNT)]
    attr=bytearray(152)
    values=[(0,'H',2 if universal else 3),(2,'B',10),(3,'B',20),(8,'B',20),(21,'I',model['fuses']),
            (29,'H',model['array'].rows),(37,'H',model['array'].rows),(39,'H',26 if universal else 17),
            (41,'H',21),(43,'B',1),(44,'H',30 if universal else 8)]
    if universal: values += [(25,'H',8),(27,'B',8),(49,'B',1)]
    for offset,code,value in values:struct.pack_into('<'+code,attr,offset,value)
    if universal:attr[51:57]=bytes([dl.D,0,1,dl.D,0,1])
    result[3]=[bytes(attr)]
    exts=[('oemux',43),('oe',dl.OE),('d',dl.D),('ar',dl.AR),('sp',dl.SP)] if universal else [('oe',dl.OE)]
    result[4]=[dl.text_field(name,20)+bytes([code]) for name,code in exts]
    def pin(**kw):result[6].append(dl.record(16,dl.PIN_FIELDS,kw))
    def node(**kw):result[7].append(dl.record(39,dl.NODE_FIELDS,kw))
    def rows(number,products,p=0,kind=0,sharing=0):
        node(array=number,pin=p,extension=dl.ARRAY,kind=kind,first=products.first_fuse,
             width=products.array.columns,terms=products.count,sharing=sharing)
    if universal:
        for p in range(1,12):
            if p==10:pin(line=p,pin=p,kind=dl.GROUND)
            else:
                high,low=model['columns'][p];pin(line=p,pin=p,kind=12 if p==1 else 13 if p==11 else 0,high=high,low=low)
        pin(line=12,pin=20,kind=dl.SUPPLY)
        for mc,c in enumerate(cells):
            fb=c['feedback'];pin(line=13+mc,pin=c['pin'],kind=7,high=fb.high_column,low=fb.low_column,
                                value=1,bits=1,fuse=c['selectors']['mode'].positions[0])
            pin(line=13+mc,pin=c['pin'],kind=11,variant=dl.D,high=fb.high_column,low=fb.low_column)
        for c in cells:node(array=0,pin=c['pin'],extension=dl.AR,kind=dl.CONTROL,default=3)
        rows(0,cells[0]['register'].asynchronous_reset)
    else:
        # Stable native input-line identities keep archival metadata keyed
        # to the same resources even though the model has separate maps.
        order=[1,2,*[p for i in range(3,9) for p in (i,21-i)],9,11,19,12,10,20]
        feedback={c['pin']:c['feedback'] for c in cells}
        for line,p in enumerate(order,1):
            if p in (10,20):pin(line=line,pin=p,kind=dl.GROUND if p==10 else dl.SUPPLY)
            else:
                pair=model['columns'].get(p)
                if pair is None:pair=(feedback[p].high_column,feedback[p].low_column)
                pin(line=line,pin=p,kind=7 if p in feedback else 0,high=pair[0],low=pair[1])
    for mc,c in enumerate(cells):
        oe=(3 if universal else 2)*mc+1;total=oe+1
        if universal:
            node(array=oe,pin=c['pin'],extension=dl.OE,kind=dl.CONTROL,default=2)
            rows(oe,c['enable'],c['pin'])
        else:
            rows(oe,c['enable'],c['pin'],dl.CONTROL)
            node(array=oe,pin=c['pin'],extension=dl.OE,kind=dl.CONTROL,default=2)
        rows(total,c['products'],c['pin'],0 if universal else 1)
        modes=[(dl.NONE,1),(dl.D,0)] if universal else [(dl.NONE,0)]
        polarities=[(dl.INVERTED_OUTPUT,0),(dl.NORMAL_OUTPUT,1)] if universal else [(dl.NORMAL_OUTPUT,1),(dl.INVERTED_OUTPUT,0)]
        for extension,mode in modes:
            for kind,positive in polarities:
                select=mode+2*positive+(7<<8) if universal else positive
                node(array=total,pin=c['pin'],extension=extension,kind=kind,
                     invert=int(universal and extension==dl.D and positive),select=select,
                     first=c['selectors']['mode' if universal else 'polarity'].positions[0],width=2 if universal else 1,
                     has_default=1,sharing=int(universal),active=1)
        if universal:
            node(array=oe+2,pin=c['pin'],extension=43,kind=dl.CONTROL,
                 pair=c['selectors']['enable_source'].positions[0],pair_bits=1)
            node(array=oe+2,pin=c['pin'],extension=dl.ARRAY,width=1,terms=1,sharing=3)
    if universal:
        for c in cells:node(array=25,pin=c['pin'],extension=dl.SP,kind=dl.CONTROL,default=3)
        rows(25,cells[0]['register'].synchronous_preset)
    result[8]=plot_program(model)
    def link(line,pin,function,group,member=0,compiler_link=0,source_pin=0,config_value=0):
        result[10].append(dl.record(13,dl.LINK_FIELDS,dict(line=line,pin=pin,extension=function,group=group,
                          member=member,compiler_link=compiler_link,source_pin=source_pin,config_value=config_value)))
    if universal:
        link(1,1,dl.CK,1,1,source_pin=1)
        for mc,c in enumerate(cells):link(3*mc+2,c['pin'],dl.D,1)
        for mc,c in enumerate(cells):
            group=mc+2;link(3*mc+1,c['pin'],dl.OE,group,1,1);link(11,11,17,group,1,source_pin=1,config_value=1)
            for function in (dl.NONE,dl.D):link(3*mc+2,c['pin'],function,group,compiler_link=1)
        for number,function,first_group in [(0,dl.AR,10),(25,dl.SP,18)]:
            for mc,c in enumerate(cells):
                link(number,c['pin'],function,first_group+mc,1,1);link(3*mc+2,c['pin'],dl.D,first_group+mc,compiler_link=1)
    else:
        for mc,c in enumerate(cells):
            link(2*mc+2,c['pin'],dl.NONE,mc+1,compiler_link=1);link(2*mc+1,c['pin'],dl.OE,mc+1,1,1)
    return result
