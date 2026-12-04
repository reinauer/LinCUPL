# SPDX-License-Identifier: BSD-2-Clause
"""Lower PAL23S8 output, buried storage and observation hardware."""
import struct

from .hardware import (Array, Feedback, FixedClock, FuseMap, Mux, Package,
                       Register, Selector, SignalMux)
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, Expr, expanded, symbol


def expression(name, *args):
    return Expr('call', (symbol(name), *args))


def compile_model(device):
    templates = {t.name: t for t in device.all('macrocell_template')}
    instances = device.all('macrocell')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell', 'macrocell_template')]))
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse',
              'inputs', 'outputs'), ('power', 'array', 'pin_columns', 'controls'))
    expect(d, dict(architecture='pal23s8', mnemonic='p23s8', package='DIP20',
                   pins=20, fuses=6234, default_fuse=0,
                   inputs='[2, 3, 4, 5, 6, 7, 8, 9, 11]', outputs='[12, 13, 14, 15, 16, 17, 18, 19]'))
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    expect(power, dict(ground=10, supply=20))
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=135, columns=46, first_fuse=0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array('logic', 135, 46)
    controls = d.one('controls')
    shape(controls, ('clock', 'observation', 'synchronous_preset', 'asynchronous_reset'))
    expect(controls, dict(clock='pin(1)', observation='product(logic, 132)',
                          synchronous_preset='product(logic, 133)',
                          asynchronous_reset='product(logic, 134)'))
    control = {name: array.product(call(controls.fields[name], 'product', 2)[1])
               for name in ('observation', 'synchronous_preset', 'asynchronous_reset')}
    columns = d.one('pin_columns')
    shape(columns, children=('pin',))
    pin_columns = {}
    for p in columns.children:
        shape(p, ('high', 'low'))
        require(p.name not in pin_columns, 'duplicate input pin')
        pin_columns[p.name] = tuple(integer(p.fields[k], 0, 45, 'input column') for k in ('high', 'low'))
    require(pin_columns == {2:(0,1),3:(4,5),4:(8,9),5:(12,13),6:(16,17),
                            7:(28,29),8:(32,33),9:(36,37),11:(40,41)},
            'invalid PAL23S8 input columns')
    require(len(templates) == 3 and len(instances) == 14, 'PAL23S8 needs fourteen storage cells')
    owners, used_rows = FuseMap(6234), {132,133,134}
    owners.claim_range(0, array.fuse_count, 'logic array')
    used_columns = [c for pair in pin_columns.values() for c in pair]
    cells, buried = [], []
    for instance in instances:
        require(instance.parent in templates and not instance.children, 'invalid macrocell template')
        t = templates[instance.parent]
        shape(t, ('parameters',), ('product_terms', 'register', 'setting', 'output', 'feedback'))
        params = [atom(v) for v in expanded(Block('parameters', fields=t.fields)).fields['parameters']]
        require(len(set(params)) == len(params) and set(params) == set(instance.fields),
                'invalid macrocell parameters')
        env = expanded(instance).fields
        c = expanded(Block(t.kind, children=t.children), env)
        p = c.one('product_terms')
        is_buried = not c.all('output')
        shape(p, ('sum',) if is_buried else ('sum', 'enable'))
        products = {}
        for name, value in p.fields.items():
            args = call(value, 'rows' if name == 'sum' else 'product', 3 if name == 'sum' else 2)
            require(args[0] == symbol('logic'), 'cell products must use logic array')
            product = array.product(*args[1:])
            occupied = set(range(product.first_row, product.first_row+product.count))
            require(not used_rows & occupied, 'overlapping PAL23S8 products')
            used_rows.update(occupied)
            products[name] = product
        r = c.one('register', 'state')
        shape(r, ('type', 'data', 'clock', 'edge', 'asynchronous_reset',
                  'synchronous_preset', 'power_up', 'simulation_startup'))
        expect(r, dict(type='d', data='sum', clock='controls.clock', edge='rising',
                       asynchronous_reset='controls.asynchronous_reset',
                       synchronous_preset='controls.synchronous_preset',
                       power_up='unspecified', simulation_startup='low'))
        register = Register('state', products['sum'], FixedClock(1), 'd',
                            control['asynchronous_reset'], control['synchronous_preset'], 'unspecified')
        f = c.one('feedback')
        shape(f, ('source', 'high_column', 'low_column', 'node') if is_buried
                 else ('source', 'high_column', 'low_column'))
        pair = tuple(integer(f.fields[k], 0, 45, 'feedback column') for k in ('high_column', 'low_column'))
        used_columns.extend(pair)
        if is_buried:
            require(not c.all('setting'), 'buried storage has no selector')
            expect(f, dict(source='not(state.q)'))
            number = integer(f.fields['node'], 21, 26, 'buried node')
            buried.append(dict(node=number, products=products, register=register,
                               feedback=Feedback(expression('not', register), *pair, number)))
            continue
        output = c.one('output')
        shape(output, ('pin', 'source', 'enable', 'observe_node'))
        number = integer(output.fields['pin'], 12, 19, 'output pin')
        selectors = {}
        for setting in c.all('setting'):
            choices = dict(negative=0, positive=1) if setting.name == 'polarity' else (
                dict(high=0, low=1) if setting.name == 'enable_polarity' else
                dict(registered=0, combinational=1) if setting.name == 'drive' else dict(register=0, pad=1))
            require(setting.name in ('polarity', 'enable_polarity', 'drive', 'feedback') and
                    setting.name not in selectors, 'invalid cell selector')
            shape(setting, ('fuses', *choices))
            expect(setting, choices)
            require(isinstance(setting.fields['fuses'], list) and len(setting.fields['fuses']) == 1,
                    'PAL23S8 selectors have one fuse')
            selector = Selector(tuple(setting.fields['fuses']), choices)
            owners.claim(selector.positions, f'{instance.name}.{setting.name}')
            selectors[setting.name] = selector
        configurable = set(selectors) == {'polarity', 'enable_polarity', 'drive', 'feedback'}
        require(configurable or set(selectors) == {'polarity', 'enable_polarity'}, 'incomplete cell selectors')
        source = 'mux(drive, state.q, sum)' if configurable else 'state.q'
        expect(output, dict(source=f'xor(not({source}), polarity)', enable='xor(enable, enable_polarity)'))
        expect(f, dict(source=f'mux(feedback, not(state.q), pin_level({number}))' if configurable else f'pin_level({number})'))
        data_source = Mux(selectors['drive'], dict(registered=register, combinational=products['sum'])) if configurable else register
        normal = Mux(selectors['polarity'], dict(negative=expression('not', data_source), positive=data_source))
        observe = output.fields['observe_node']
        require(observe == symbol('none') or type(observe) is int, 'invalid observation source')
        feedback_source = Mux(selectors['feedback'], dict(register=expression('not', register),
                              pad=expression('pin_level', number))) if configurable else expression('pin_level', number)
        enable = Mux(selectors['enable_polarity'], dict(high=products['enable'], low=expression('not', products['enable'])))
        cells.append(dict(pin=number, products=products, register=register, selectors=selectors,
                          normal=normal, output=normal, enable=enable, observe=observe,
                          feedback=Feedback(feedback_source, *pair, number), configurable=configurable))
    cells.sort(key=lambda c: -c['pin'])
    buried.sort(key=lambda c: c['node'])
    expected = [(19,0,8,2,6210,None),(18,9,10,6,6214,25),(17,26,8,14,6218,23),
                (16,43,12,20,6220,21),(15,76,12,26,6222,22),(14,97,8,34,6224,24),
                (13,112,10,42,6226,26),(12,123,8,44,6230,None)]
    require(len(cells) == 8 and len(buried) == 6, 'invalid output/buried allocation')
    by_node = {b['node']:b for b in buried}
    require(set(by_node) == set(range(21, 27)), 'invalid buried-node allocation')
    for c,(pin,start,count,column,first,observed) in zip(cells, expected):
        require((c['pin'], c['products']['enable'].first_row, c['products']['sum'].first_row,
                 c['products']['sum'].count, c['feedback'].high_column, c['feedback'].low_column) ==
                (pin,start,start+1,count,column,column+1), 'invalid output geometry')
        require(c['configurable'] == (pin in (12,13,18,19)), 'invalid configurable output')
        names = ['enable_polarity', 'polarity'] + (['drive', 'feedback'] if c['configurable'] else [])
        require(all(c['selectors'][name].positions == (first+i,) for i,name in enumerate(names)),
                'invalid output selector positions')
        require(c['observe'] == (symbol('none') if observed is None else observed), 'invalid observation routing')
        if observed is not None:
            c['output'] = SignalMux(control['observation'], c['normal'], expression('not', by_node[observed]['register']))
    expected_buried = [(21,56,10,22),(22,66,10,24),(23,35,8,18),
                       (24,89,8,30),(25,20,6,10),(26,106,6,38)]
    require([(b['node'],b['products']['sum'].first_row,b['products']['sum'].count,
              b['feedback'].high_column) for b in buried] == expected_buried,
            'invalid buried-register geometry')
    require(all(b['feedback'].low_column == b['feedback'].high_column+1 for b in buried),
            'invalid buried feedback polarity')
    require(used_rows == set(range(135)) and sorted(used_columns) == list(range(46)),
            'PAL23S8 row or column coverage is incomplete')
    owners.complete()
    return dict(name=device.name, architecture='pal23s8', mnemonic='p23s8', fuses=6234,
                variants={'p23s8': ()}, package=Package('DIP20',20,tuple(range(1,21))),
                array=array, columns=pin_columns, cells=cells, buried=buried,
                controls=control, fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    out = []
    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        out.append(text_field(text,9)+struct.pack('<BBIIII',op,group,a,b,c,d))
    emit(9,text='')
    ranges = []
    for cell in model['cells']:
        p = cell['products']
        ranges.append((f'Pin #{cell["pin"]}',p['enable'].first_fuse,p['sum'].count+1))
    for cell in model['buried']:
        p = cell['products']['sum']
        ranges.append((f'Node {cell["node"]}',p.first_fuse,p.count))
    for name,p in model['controls'].items():
        ranges.append(({'observation':'OBS','synchronous_preset':'SP','asynchronous_reset':'AR'}[name],p.first_fuse,1))
    for group,(label,first,count) in enumerate(ranges,1):
        emit(4,group,text=label)
        emit(10,group,1)
        emit(3,group,1,count,0,first)
        emit(7,group)
        emit(5,group,0,0,1,model['array'].columns,'x-')
        emit(10,group,1)
        emit(8,group,d=model['array'].columns)
    emit(3,18,1,1,0,model['array'].fuse_count)
    emit(7,18)
    emit(4,18,text='Mode ')
    emit(5,18,0,0,1,model['fuses']-model['array'].fuse_count,'x-')
    emit(10,18,1)
    emit(8,18,d=24)
    emit(2,text='')
    return out


def sections(model, options):
    from . import binary as dl
    require(not options, 'PAL23S8 has no option variants')
    OBS = 32
    cells, buried, array = model['cells'], model['buried'], model['array']
    result = [[] for _ in range(dl.SECTION_COUNT)]
    attr = bytearray(152)
    for offset,code,value in [(0,'H',1),(2,'B',10),(3,'B',20),(8,'B',20),(12,'H',len(buried)),
            (21,'I',model['fuses']),(25,'H',len(cells)+len(buried)),(27,'B',len(cells)+len(buried)),
            (29,'H',array.rows),(37,'H',array.rows),(39,'H',2*len(cells)+len(buried)+4),
            (41,'H',len(model['columns'])+len(cells)+len(buried)+4),(43,'B',1),
            (44,'H',len(cells)+2*(len(cells)+len(buried))),(49,'B',1)]:
        struct.pack_into('<'+code,attr,offset,value)
    attr[51:57] = bytes([dl.D,0,1,dl.D,0,1])
    result[3] = [bytes(attr)]
    result[4] = [dl.text_field(name,20)+bytes([code]) for name,code in
                 [('oe',dl.OE),('d',dl.D),('ar',dl.AR),('sp',dl.SP),('obs',OBS),('io',dl.IO),('dfb',dl.DFB)]]
    def pin(**v): result[6].append(dl.record(16,dl.PIN_FIELDS,v))
    def node(**v): result[7].append(dl.record(39,dl.NODE_FIELDS,v))
    def rows(number,p): node(array=number,extension=dl.ARRAY,first=p.first_fuse,width=array.columns,terms=p.count)
    line = 1
    pin(line=line,pin=1,kind=5)  # Dedicated rising-edge clock input.
    for p,pair in model['columns'].items():
        line += 1
        pin(line=line,pin=p,high=pair[0],low=pair[1])
    for p,kind in [(10,dl.GROUND),(20,dl.SUPPLY)]:
        line += 1
        pin(line=line,pin=p,kind=kind)
    for c in cells:
        line += 1
        f = c['feedback']
        variants = [(dl.NONE,dl.FEEDBACK,0,1),(dl.NONE,11,dl.D,0),(dl.IO,dl.FEEDBACK,0,1),(dl.DFB,11,0,0)] if c['configurable'] else [(dl.NONE,dl.FEEDBACK,0,0)]
        for ext,kind,variant,value in variants:
            extra = dict(value=value,bits=1,fuse=c['selectors']['feedback'].positions[0]) if c['configurable'] else {}
            pin(line=line,pin=c['pin'],extension=ext,kind=kind,variant=variant,
                high=f.high_column,low=f.low_column,**extra)
    for b in buried:
        line += 1
        pin(line=line,pin=b['node'],kind=11,high=b['feedback'].high_column,low=b['feedback'].low_column)
    resources = []
    for i,c in enumerate(cells):
        p,sel = c['pin'],c['selectors']
        oe,data = 2*i+1,2*i+2
        rows(oe,c['products']['enable'])
        for kind,value in [(dl.NORMAL_OUTPUT,0),(dl.INVERTED_OUTPUT,1)]:
            node(array=oe,pin=p,extension=dl.OE,kind=kind,select=value,
                 first=sel['enable_polarity'].positions[0],width=1,
                 default=2 if kind == dl.NORMAL_OUTPUT else 0)
        rows(data,c['products']['sum'])
        common=dict(array=data,pin=p,has_default=1,sharing=1,active=1)
        if c['configurable']:
            for ext,base in [(dl.NONE,6),(dl.D,0)]:
                for kind,invert,value in [(dl.INVERTED_OUTPUT,0,base),(dl.NORMAL_OUTPUT,1,base+1)]:
                    node(extension=ext,kind=kind,invert=invert if ext==dl.D else 0,
                         select=value,first=sel['polarity'].positions[0],width=3,**common)
        else:
            for kind,value in [(dl.INVERTED_OUTPUT,0),(dl.NORMAL_OUTPUT,1)]:
                node(extension=dl.D,kind=kind,select=value,first=sel['polarity'].positions[0],width=1,**common)
        resources.append((p,data))
    for i,b in enumerate(buried):
        number = 2*len(cells)+i+1
        rows(number,b['products']['sum'])
        node(array=number,pin=b['node'],extension=dl.D,kind=dl.CONTROL,invert=1,has_default=1,active=1)
        node(array=number,pin=b['node'],sharing=2)
        resources.append((b['node'],number))
    control_ids = {}
    for i,(name,ext) in enumerate([('observation',OBS),('synchronous_preset',dl.SP),('asynchronous_reset',dl.AR)]):
        number = len(cells)*2+len(buried)+i+1
        control_ids[name] = number
        for p,_ in resources: node(array=number,pin=p,extension=ext,kind=dl.CONTROL,default=3)
        rows(number,model['controls'][name])
    def link(**v): result[10].append(dl.record(13,dl.LINK_FIELDS,v))
    for i,c in enumerate(cells):
        link(line=2*i+1,pin=c['pin'],extension=dl.OE,group=i+1,member=1,compiler_link=1)
        for ext in ([dl.NONE,dl.D] if c['configurable'] else [dl.D]):
            link(line=2*i+2,pin=c['pin'],extension=ext,group=i+1,compiler_link=1)
    group = len(cells)+1
    link(line=1,pin=1,extension=dl.CK,group=group,member=1,source_pin=1)
    for p,number in resources: link(line=number,pin=p,extension=dl.D,group=group)
    for name,ext in [('asynchronous_reset',dl.AR),('synchronous_preset',dl.SP)]:
        for p,number in resources:
            group += 1
            link(line=number,pin=p,extension=dl.D,group=group,compiler_link=1)
            link(line=control_ids[name],pin=p,extension=ext,group=group,member=1,compiler_link=1)
    result[8] = plot_program(model)
    observation = model['controls']['observation']
    result[9] = [struct.pack('<IIB',observation.first_fuse,
                            observation.first_fuse+array.columns-1,0)]
    return result
