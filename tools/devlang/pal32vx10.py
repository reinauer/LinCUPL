# SPDX-License-Identifier: BSD-2-Clause
"""Lower PAL32VX10 XOR, bypass and dual-feedback hardware into DL records."""
import struct

from .hardware import (Array, Feedback, FixedClock, FuseMap, Mux, Package,
                       Register, Selector, SignalMux)
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, Expr, expanded, symbol


def expression(name, *args):
    return Expr('call', (symbol(name), *args))


def compile_model(device):
    templates, instances = device.all('macrocell_template'), device.all('macrocell')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell', 'macrocell_template')]))
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse',
              'inputs', 'outputs'), ('power', 'array', 'pin_columns', 'pin_map', 'controls'))
    expect(d, dict(architecture='pal32vx10', fuses=9738, default_fuse=0))
    mnemonic, package_name = atom(d.fields['mnemonic']), atom(d.fields['package'])
    require(mnemonic in ('p32vx10', 'p32vx10lcc'), 'unsupported PAL32VX10 interface')
    if package_name == 'DIP24':
        require(mnemonic == 'p32vx10' and d.fields['pins'] == 24 and not d.all('pin_map'),
                'invalid PAL32VX10 DIP24 package')
        package = Package('DIP24', 24, tuple(range(1, 25)))
    else:
        require(mnemonic == 'p32vx10lcc' and package_name == 'PLCC28' and d.fields['pins'] == 28,
                'invalid PAL32VX10 PLCC28 package')
        mapping = d.one('pin_map')
        shape(mapping, ('physical', 'unconnected'))
        require(mapping.fields['physical'] == [2,3,4,5,6,7,9,10,11,12,13,14,16,17,18,19,20,21,23,24,25,26,27,28]
                and mapping.fields['unconnected'] == [1,8,15,22], 'invalid PAL32VX10 pin map')
        package = Package('PLCC28', 28, tuple(mapping.fields['physical']),
                          tuple(mapping.fields['unconnected']), drawing=4)
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    expect(power, dict(ground=12, supply=24))
    inputs, outputs = list(range(1, 12)) + [13], list(range(14, 24))
    require(d.fields['inputs'] == inputs and d.fields['outputs'] == outputs,
            'invalid PAL32VX10 pin allocation')
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=152, columns=64, first_fuse=0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array('logic', 152, 64)
    controls = d.one('controls')
    shape(controls, ('clock', 'synchronous_reset', 'asynchronous_preset'))
    expect(controls, dict(clock='pin(1)', synchronous_reset='product(logic, 0)',
                          asynchronous_preset='product(logic, 151)'))
    reset, preset = array.product(0), array.product(151)
    columns = d.one('pin_columns')
    shape(columns, children=('pin',))
    require(sorted(p.name for p in columns.children) == inputs, 'invalid input column coverage')
    pin_columns = {}
    for p in columns.children:
        shape(p, ('high', 'low'))
        pin_columns[p.name] = tuple(integer(p.fields[k], 0, 63, 'input column') for k in ('high', 'low'))
    require(pin_columns == {p: ((6*i, 6*i+1) if i < 11 else (62,63))
                            for i,p in enumerate(inputs)}, 'invalid PAL32VX10 input columns')
    require(len(templates) == 1 and len(instances) == 10, 'PAL32VX10 requires ten macrocells')
    template = templates[0]
    shape(template, ('parameters',), ('product_terms', 'register', 'setting', 'output', 'feedback'))
    parameters = [atom(v) for v in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
    require(len(set(parameters)) == len(parameters), 'duplicate template parameter')
    require([s.name for s in template.all('setting')] == ['polarity'] and
            [r.name for r in template.all('register')] == ['state'], 'invalid PAL32VX10 cell resources')
    owners, rows = FuseMap(9738), {0, 151}
    owners.claim_range(0, array.fuse_count, 'logic array')
    cells, used_columns = [], [v for pair in pin_columns.values() for v in pair]
    for instance in instances:
        require(instance.parent == template.name and not instance.children and
                set(instance.fields) == set(parameters), 'invalid PAL32VX10 template instance')
        env = expanded(instance).fields
        require(all(type(v) is int for v in env.values()), 'template parameters must be integers')
        cell = expanded(Block(template.kind, children=template.children), env)
        p = cell.one('product_terms')
        shape(p, ('enable', 'bypass', 'xor_term', 'sum'))
        products = {}
        for name in ('enable', 'bypass', 'xor_term', 'sum'):
            args = call(p.fields[name], 'rows' if name == 'sum' else 'product', 3 if name == 'sum' else 2)
            require(args[0] == symbol('logic'), 'cell products must use logic array')
            products[name] = array.product(*args[1:])
            occupied = set(range(products[name].first_row, products[name].first_row + products[name].count))
            require(not rows & occupied, 'overlapping PAL32VX10 rows')
            rows.update(occupied)
        start = products['enable'].first_row
        require([products[k].first_row for k in ('bypass', 'xor_term', 'sum')] ==
                [start+1, start+2, start+3], 'invalid PAL32VX10 product allocation')
        setting = cell.one('setting', 'polarity')
        shape(setting, ('fuses', 'q', 'qbar'))
        expect(setting, dict(q=0, qbar=1))
        require(isinstance(setting.fields['fuses'], list) and len(setting.fields['fuses']) == 1,
                'PAL32VX10 polarity needs one fuse')
        polarity = Selector(tuple(setting.fields['fuses']), dict(q=0, qbar=1))
        owners.claim(polarity.positions, f'{instance.name}.polarity')
        r = cell.one('register', 'state')
        shape(r, ('type', 'data', 'clock', 'edge', 'synchronous_reset', 'asynchronous_preset', 'power_up'))
        expect(r, dict(type='d', data='xor(xor_term, sum)', clock='controls.clock', edge='rising',
                       synchronous_reset='controls.synchronous_reset',
                       asynchronous_preset='controls.asynchronous_preset', power_up='high'))
        data = expression('xor', products['xor_term'], products['sum'])
        register = Register('state', data, FixedClock(1), 'd', None, None, 'high',
                            asynchronous_preset=preset, synchronous_reset=reset)
        output = cell.one('output')
        shape(output, ('pin', 'source', 'enable'))
        expect(output, dict(source='not(mux(bypass, mux(polarity, state.q, not(state.q)), xor(xor_term, sum)))',
                            enable='enable'))
        pin = integer(output.fields['pin'], 14, 23, 'output pin')
        register_source = Mux(polarity, dict(q=register, qbar=expression('not', register)))
        bypass_mux = SignalMux(products['bypass'], register_source, data)
        feedback = {}
        feedback_block = cell.one('feedback')
        shape(feedback_block, children=('register', 'pad'))
        require(len(feedback_block.all('register')) == 1 and
                feedback_block.one('register').name is None, 'invalid register feedback')
        for name in ('register', 'pad'):
            f = feedback_block.one(name)
            shape(f, ('source', 'high_column', 'low_column', 'alias', 'alias_source')
                  if name == 'register' else ('source', 'high_column', 'low_column'))
            expect(f, dict(source='not(state.q)', alias_source='state.q') if name == 'register'
                      else dict(source=f'pin_level({pin})'))
            pair = tuple(integer(f.fields[k], 0, 63, 'feedback column') for k in ('high_column', 'low_column'))
            used_columns.extend(pair)
            alias = integer(f.fields['alias'], 25, 34, 'register alias') if name == 'register' else pin
            source = expression('not', register) if name == 'register' else expression('pin_level', pin)
            feedback[name] = Feedback(source, *pair, alias)
        reg_feedback = feedback['register']
        alias = Feedback(register, reg_feedback.low_column, reg_feedback.high_column, reg_feedback.alias)
        cells.append(dict(pin=pin, products=products, register=register, polarity=polarity,
                          bypass=bypass_mux, output=expression('not', bypass_mux),
                          feedback=feedback, register_alias=alias))
    cells.sort(key=lambda c: -c['pin'])
    expected = [(23,1,8),(22,12,10),(21,25,12),(20,40,14),(19,57,16),
                (18,76,16),(17,95,14),(16,112,12),(15,127,10),(14,140,8)]
    require([(c['pin'], c['products']['enable'].first_row, c['products']['sum'].count)
             for c in cells] == expected, 'invalid PAL32VX10 cell geometry')
    require(rows == set(range(152)) and sorted(used_columns) == list(range(64)),
            'PAL32VX10 row or column coverage is incomplete')
    for i, c in enumerate(cells):
        require(c['polarity'].positions == (9728+i,), 'invalid polarity fuse')
        reg, pad = c['feedback']['register'], c['feedback']['pad']
        require((reg.high_column, reg.low_column, reg.alias, pad.high_column, pad.low_column) ==
                (2+6*i, 3+6*i, 34-i, 4+6*i, 5+6*i), 'invalid PAL32VX10 feedback routing')
    owners.complete()
    return dict(name=device.name, architecture='pal32vx10', mnemonic=mnemonic, fuses=9738,
                variants={mnemonic: ()}, package=package, array=array, cells=cells,
                columns=pin_columns, reset=reset, preset=preset, fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result = []
    def emit(op, group=0, a=0, b=0, c=0, d=0, text=' '):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))
    emit(9, text='')
    for group, cell in enumerate(model['cells'], 1):
        emit(14, group, 2, model['package'].number(cell['pin']))
        emit(14, group, 3, cell['polarity'].positions[0])
        count = cell['products']['sum'].count + 3
        emit(3, group, 1, count, 0, cell['products']['enable'].first_fuse)
        emit(20, group, 1, count, 0, 5)
        emit(17, group, 2, text='Pin #')
        emit(7, group, 3)
        emit(4, group, text='Mode ')
        emit(5, group, 3, 0, 1, 1, 'x-')
        emit(10, group, 1)
        emit(7, group)
        emit(5, group, 0, 0, 1, 64, 'x-')
        emit(10, group, 1)
        emit(8, group, d=64)
    for group, name, product in ((11, 'SR ', model['reset']), (12, 'AP ', model['preset'])):
        emit(3, group, 1, 1, 0, product.first_fuse)
        emit(7, group)
        emit(4, group, text=name)
        emit(5, group, 0, 0, 1, 64, 'x-')
        emit(10, group, 1)
        emit(8, group, d=64)
    emit(2, text='')
    return result


def sections(model, options):
    from . import binary as dl
    require(not options, 'PAL32VX10 has no option variants')
    SR, AP, BYP = 6, 5, 19
    cells, array = model['cells'], model['array']
    result = [[] for _ in range(dl.SECTION_COUNT)]
    attr = bytearray(152)
    for offset, code, value in [(0,'H',10),(2,'B',12),(3,'B',24),(8,'H',24),
            (12,'H',len(cells)),(21,'I',model['fuses']),(25,'H',len(cells)),
            (27,'B',len(cells)),(29,'H',array.rows),(37,'H',array.rows),
            (39,'H',3*len(cells)+3),(41,'H',15+2*len(cells)),
            (43,'B',1),(44,'H',6*len(cells)),(49,'B',2)]:
        struct.pack_into('<'+code, attr, offset, value)
    attr[51:57] = bytes([dl.D,0,1,dl.D,0,1])
    result[3] = [bytes(attr)]
    result[4] = [dl.text_field(name,20)+bytes([code]) for name,code in
                 [('oe',dl.OE),('d',dl.D),('sr',SR),('ap',AP),('byp',BYP),('dfb',dl.DFB),('io',dl.IO)]]
    def pin(**v): result[6].append(dl.record(16, dl.PIN_FIELDS, v))
    def node(**v): result[7].append(dl.record(39, dl.NODE_FIELDS, v))
    def rows(number, product, pin=0, count=None, split=0):
        node(array=number, pin=pin, extension=dl.ARRAY, first=product.first_fuse,
             width=array.columns, terms=product.count if count is None else count, split=split)
    for line, (p, pair) in enumerate(model['columns'].items(), 1):
        pin(line=line, pin=p, kind=dl.CLOCK if p==1 else 0, high=pair[0], low=pair[1])
    pin(line=13, pin=12, kind=dl.GROUND)
    pin(line=14, pin=24, kind=dl.SUPPLY)
    for i,c in enumerate(cells):
        reg, pad = c['feedback']['register'], c['feedback']['pad']
        for ext, kind, variant, fb in [(dl.NONE,dl.FEEDBACK,0,pad), (dl.NONE,11,dl.D,reg),
                                      (dl.IO,dl.FEEDBACK,0,pad), (dl.DFB,11,0,reg)]:
            pin(line=15+i, pin=c['pin'], extension=ext, kind=kind, variant=variant,
                high=fb.high_column, low=fb.low_column)
    for i,c in enumerate(cells):
        fb=c['feedback']['register']
        pair = (fb.high_column, fb.low_column) if model['package'].pins == 28 else (fb.low_column, fb.high_column)
        pin(line=25+i, pin=fb.alias, kind=11, high=pair[0], low=pair[1])
    aliases = [c['feedback']['register'].alias for c in cells]
    physical = [c['pin'] for c in cells]
    for p in aliases+physical:
        node(array=1, pin=p, extension=SR, kind=dl.CONTROL, default=3)
    rows(1,model['reset'],split=1)
    for i,c in enumerate(cells):
        p, products = c['pin'], c['products']
        for offset,name,ext in [(2,'enable',dl.OE),(3,'bypass',BYP)]:
            rows(3*i+offset, products[name], p)
            node(array=3*i+offset, pin=p, extension=ext, kind=dl.CONTROL, default=2)
        total=3*i+4
        rows(total, products['xor_term'], p, products['sum'].count+1, split=1)
        defaults=dict(has_default=1,sharing=1,active=1)
        node(array=total,pin=p,kind=dl.NEGATIVE,**defaults)
        for kind,invert,value in [(dl.NORMAL_OUTPUT,1,1),(dl.INVERTED_OUTPUT,0,0)]:
            node(array=total,pin=p,extension=dl.D,kind=kind,invert=invert,select=value,
                 first=c['polarity'].positions[0],width=1,**defaults)
        node(array=total,pin=aliases[i],extension=dl.D,
             kind=5 if model['package'].pins==28 else dl.CONTROL,**defaults)
    for p in aliases+physical:
        node(array=32,pin=p,extension=AP,kind=dl.CONTROL,default=3)
    rows(32,model['preset'],split=1)
    def link(**v): result[10].append(dl.record(13, dl.LINK_FIELDS, v))
    for i,c in enumerate(cells):
        link(line=2+3*i,pin=c['pin'],extension=dl.OE,group=i+1,member=1,compiler_link=1)
        for ext in (dl.NONE,dl.D):
            link(line=4+3*i,pin=c['pin'],extension=ext,group=i+1,compiler_link=1)
    link(line=1,pin=1,extension=dl.CK,group=11,member=1,source_pin=1)
    for i,c in enumerate(cells):
        for p in (c['pin'],aliases[i]): link(line=4+3*i,pin=p,extension=dl.D,group=11)
    for first,number,ext in [(12,1,SR),(32,32,AP)]:
        for j,p in enumerate(aliases+physical):
            link(line=number,pin=p,extension=ext,group=first+j,member=1,compiler_link=1)
            link(line=4+3*(j%10),pin=p,extension=dl.D,group=first+j,compiler_link=1)
    for i,c in enumerate(cells):
        link(line=3+3*i,pin=c['pin'],extension=BYP,group=52+i,member=1,compiler_link=1)
        link(line=4+3*i,pin=c['pin'],extension=dl.NONE,group=52+i,compiler_link=1)
    result[8] = plot_program(model)
    return dl.package_sections(model, result)
