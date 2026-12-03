# SPDX-License-Identifier: BSD-2-Clause
"""Single-product gates with independent polarity and a shared enable."""
import re
import struct

from .hardware import Array, FuseMap, Package, Selector
from .model import atom, call, expect, integer, require, shape
from .syntax import Block, expanded, symbol


def compile_model(device):
    templates, instances = device.all('macrocell_template'), device.all('macrocell')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell', 'macrocell_template')]))
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse',
              'inputs', 'outputs', 'global_enable'), ('power', 'array', 'pin_columns'))
    architecture = atom(d.fields['architecture'])
    require(architecture in ('pls103', 'pls162', 'pls163'), 'unsupported gate array')
    npins = 28 if architecture == 'pls103' else 24
    count = 5 if architecture == 'pls162' else 9
    width = 24 if architecture == 'pls163' else 32
    interleaved = architecture == 'pls103'
    inputs = list(range(width//4, 0, -1)) + list(range(npins-1, npins-width//4-1, -1))
    outputs = ([18,17,16,15,13,12,11,10,9] if interleaved else
               [14,13,11,10,9] if count == 5 else [16,15,14,13,11,10,9,8,7])
    enable = outputs[0]+1
    expect(d, dict(package=f'DIP{npins}', pins=npins, fuses=count*(width+1),
                   default_fuse=0, inputs=inputs, outputs=outputs,
                   global_enable=f'inverted(pin({enable}))'))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid mnemonic')
    power = d.one('power'); shape(power, ('ground','supply'))
    expect(power, dict(ground=npins//2,supply=npins))
    package = Package(f'DIP{npins}',npins,tuple(range(1,npins+1)))
    a = d.one('array','logic')
    shape(a, ('rows','columns','row_stride','first_fuse','address_order'), ('crosspoint',))
    expect(a, dict(rows=count,columns=width,row_stride=width+int(interleaved),
                   first_fuse=0,address_order='row_major'))
    cp=a.one('crosspoint');shape(cp,('connected','disconnected'))
    expect(cp,dict(connected=0,disconnected=1))
    # The physical stride may include the cell's polarity fuse.
    array=Array('logic',count,a.fields['row_stride'])
    owners=FuseMap(d.fields['fuses'])
    mapping=d.one('pin_columns');shape(mapping,children=('pin',))
    columns={}
    for p in mapping.children:
        shape(p,('high','low'))
        require(p.name in inputs and p.name not in columns,'invalid input pin')
        columns[p.name]=tuple(integer(p.fields[k],0,width-1,'input column') for k in ('high','low'))
    require(set(columns)==set(inputs) and sorted(c for pair in columns.values() for c in pair)==list(range(width)),
            'input columns must cover the AND plane exactly once')
    require(len(templates)==1 and len(instances)==count,'invalid gate cell count')
    template=templates[0];shape(template,('parameters',),('product_terms','setting','output','feedback'))
    parameters=[atom(p) for p in expanded(Block('parameters',fields=template.fields)).fields['parameters']]
    require(len(parameters)==len(set(parameters)),'duplicate template parameter')
    cells=[]
    for index,instance in enumerate(instances):
        require(instance.parent==template.name and not instance.children and set(instance.fields)==set(parameters),
                'invalid gate instance')
        values=expanded(instance).fields
        require(all(type(v) is int for v in values.values()),'gate parameters must be integers')
        cell=expanded(Block(template.kind,children=template.children),values)
        product=cell.one('product_terms');shape(product,('sum',))
        require(call(product.fields['sum'],'product',2)==(symbol('logic'),index),'invalid gate product')
        terms=array.product(index);owners.claim_range(terms.first_fuse,width,f'{instance.name}.product')
        setting=cell.one('setting','polarity');shape(setting,('fuses','active_low','active_high'))
        require(len(cell.all('setting'))==1,'unexpected gate selector')
        position=terms.first_fuse+width if interleaved else count*width+index
        expect(setting,dict(fuses=[position],active_low=0,active_high=1))
        selector=Selector((position,),dict(active_low=0,active_high=1))
        owners.claim(selector.positions,f'{instance.name}.polarity')
        output=cell.one('output');shape(output,('pin','source','polarity','enable'))
        expect(output,dict(pin=outputs[index],source='sum',polarity='polarity',enable='device.global_enable'))
        feedback=cell.one('feedback');shape(feedback,('source',));expect(feedback,dict(source='none'))
        cells.append(dict(pin=outputs[index],products=terms,polarity=selector))
    owners.complete()
    return dict(name=device.name,architecture=architecture,mnemonic=mnemonic,variants={mnemonic:()},
                package=package,fuses=d.fields['fuses'],array=array,input_width=width,columns=columns,
                inputs=inputs,outputs=outputs,enable=enable,cells=cells,fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result,group=[],0
    def emit(op,a=0,b=0,c=0,d=0,text=''):
        result.append(text_field(text,9)+struct.pack('<BBIIII',op,group,a,b,c,d))
    def begin(first):
        nonlocal group
        group+=1;emit(3,a=1,b=1,c=0,d=first)
    def end():
        emit(10,a=1);emit(8)
    cells,width=model['cells'],model['input_width']
    interleaved=model['architecture']=='pls103'
    emit(1)
    for i,cell in enumerate(cells):
        begin(cell['products'].first_fuse);emit(4,text=f'*G {i:02d}')
        emit(4,text='*A')
        emit(5,b=cell['polarity'].positions[0]-cell['products'].first_fuse,
             c=1,d=1,text='LH')
        emit(4,text='*I');emit(6,c=2,d=width,text='0HL-');end()
    group+=1;emit(2);emit(9)
    for cell in cells:
        begin(cell['products'].first_fuse);emit(7)
        emit(5,c=1,d=width+int(interleaved),text='x-');end()
    if not interleaved:
        begin(cells[0]['polarity'].positions[0]);emit(7)
        emit(5,c=1,d=len(cells),text='x-');end()
    group+=1;emit(2)
    return result


def sections(model,options):
    from . import binary as dl
    require(not options,'gate arrays have no option variants')
    result=[[] for _ in range(dl.SECTION_COUNT)]
    cells,columns=model['cells'],model['columns'];npins=model['package'].pins
    attr=bytearray(152)
    for off,code,value in [(0,'H',1),(2,'B',npins//2),(3,'B',npins),(8,'H',npins),
            # Expansion requires ten initial rows even for smaller arrays.
            (21,'I',model['fuses']),(29,'H',len(cells)),(37,'H',max(10,len(cells))),
            (39,'H',len(cells)+1),(41,'H',len(columns)+4),(43,'B',5)]:
        struct.pack_into('<'+code,attr,off,value)
    result[3]=[bytes(attr)]
    for line,pin in enumerate(columns,1):
        high,low=columns[pin]
        result[6].append(dl.record(16,dl.PIN_FIELDS,dict(line=line,pin=pin,high=high,low=low)))
    for pin,kind in [(model['enable'],9),(npins//2,dl.GROUND),(npins,dl.SUPPLY)]:
        result[6].append(dl.record(16,dl.PIN_FIELDS,dict(line=len(result[6])+1,pin=pin,kind=kind)))
    result[10].append(dl.record(13,dl.LINK_FIELDS,dict(line=len(columns)+1,pin=model['enable'],
                                                   extension=dl.OE_TERM,member=1,source_pin=1)))
    for index,cell in enumerate(cells,1):
        result[7].append(dl.record(39,dl.NODE_FIELDS,dict(array=index,pin=cell['pin'],extension=dl.ARRAY,
            kind=3,first=cell['products'].first_fuse,width=model['input_width'],terms=1)))
        for choice,kind in [('active_high',dl.NORMAL_OUTPUT),('active_low',dl.INVERTED_OUTPUT)]:
            result[7].append(dl.record(39,dl.NODE_FIELDS,dict(array=index,pin=cell['pin'],kind=kind,
                select=cell['polarity'].encode(choice),first=cell['polarity'].positions[0],width=1,active=1)))
        result[10].append(dl.record(13,dl.LINK_FIELDS,dict(line=index,pin=cell['pin'])))
    result[8]=plot_program(model)
    return result
