# SPDX-License-Identifier: BSD-2-Clause
"""Shared AND/OR array with JK fold-back and two register-control banks."""
from dataclasses import dataclass
import re
import struct

from .hardware import Array, Feedback, FixedClock, FuseMap, Mux, Package, Register, Selector
from .model import atom, expect, require, shape
from .syntax import Block, expanded, symbol


@dataclass(frozen=True)
class RoutedSum:
    array: Array
    column: int


@dataclass(frozen=True)
class Logic:
    operation: str
    inputs: tuple


def logic(operation, *inputs):
    return Logic(operation, inputs)


def compile_model(device):
    templates = device.all('macrocell_template')
    instances = device.all('macrocell')
    d = expanded(Block(device.kind, device.name, fields=device.fields,
                       children=[c for c in device.children
                                 if c.kind not in ('macrocell', 'macrocell_template')]))
    shape(Block(d.kind, d.name, fields=d.fields,
                children=[c for c in d.children if c.kind != 'array']), ('architecture', 'mnemonic', 'package', 'pins', 'fuses', 'default_fuse',
              'inputs', 'bidirectional', 'registered', 'global_clock'),
          ('power', 'complement', 'control_bank', 'pin_columns'))
    architecture = atom(d.fields['architecture'])
    require(architecture in ('pls155', 'pls157', 'pls159'), 'invalid sequencer architecture')
    dedicated = architecture == 'pls159'
    mixed = architecture == 'pls157'
    pads = [6, 7, 8, 9] if dedicated else [6, 7, 8, 9, 12, 19] if mixed else [6, 7, 8, 9, 12, 13, 18, 19]
    registers = list(range(12, 20)) if dedicated else list(range(13, 19)) if mixed else [14, 15, 16, 17]
    bank_split = 4 if dedicated or mixed else 2
    sum_last = 33 + len(pads)
    polarity_last = 2103 if dedicated else 2097 if mixed else 2099
    mode_last = 2099 if dedicated else 2103
    expect(d, dict(architecture=architecture, package='DIP20', pins=20, fuses=2108,
                   default_fuse=0, inputs=[2, 3, 4, 5], bidirectional=pads,
                   registered=registers, global_clock='pin(1)'))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid mnemonic')
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    expect(power, dict(ground=10, supply=20))
    owners = FuseMap(2108)
    arrays = {}
    require(len(d.all('array')) == 2, 'sequencer requires two arrays')
    for name, rows, columns, first, outputs in [('logic', 32, 54, 0, 21),
                                               ('controls', 11, 33, 1728, 0)]:
        a = d.one('array', name)
        shape(a, ('rows', 'columns', 'first_fuse', 'literal_columns', 'output_columns'),
              ('crosspoint',))
        expect(a, dict(rows=rows, columns=columns, first_fuse=first,
                       literal_columns=33, output_columns=outputs))
        crosspoint = a.one('crosspoint')
        shape(crosspoint, ('connected', 'disconnected'))
        expect(crosspoint, dict(connected=0, disconnected=1))
        arrays[name] = Array(name, rows, columns, first)
        for row in range(rows):
            owners.claim_range(first + row * columns, 33, f'{name} product {row}')
            if outputs:
                owners.claim_range(first + row * columns + 33, outputs, f'{name} routing {row}')
    a, controls = arrays['logic'], arrays['controls']
    complement = d.one('complement')
    shape(complement, ('source', 'input_column', 'foldback', 'generation_fuse',
                       'connected', 'disconnected', 'default_generation'))
    expect(complement, dict(source='inverted(routed(logic, 33))', input_column=32,
                           foldback='product(controls, 10)', generation_fuse=2091,
                           connected=0, disconnected=1, default_generation='disconnected'))
    generation = Selector((2091,), dict(connected=0, disconnected=1))
    owners.claim(generation.positions, 'complement fold-back generation')
    foldback = controls.product(10)
    complement_source = logic('not', logic('or', RoutedSum(a, 33),
        Mux(generation, dict(connected=foldback, disconnected=0))))
    banks = []
    require(len(d.all('control_bank')) == 2, 'sequencer requires two register banks')
    for index in range(2):
        bank = d.one('control_bank', f'bank{index}')
        choices = dict(enabled_idle=0, enabled=1, pin_controlled=2, disabled=3)
        shape(bank, ('preset', 'reset', 'simultaneous', 'load', 'enable_fuses',
                     *choices, 'enable_pin', 'default_enable'))
        positions = [2104 + 2 * (1 - index if mixed else index),
                     2105 + 2 * (1 - index if mixed else index)]
        product_control = dedicated or (mixed and index == 1)
        preset_index = 7 + 2 * index if product_control else 41 if mixed else 45 - index
        reset_index = 6 + 2 * index if product_control else 40 if mixed else 43 - index
        preset = controls.product(preset_index) if product_control else RoutedSum(a, preset_index)
        reset = controls.product(reset_index) if product_control else RoutedSum(a, reset_index)
        load_index = (0 if index == 0 else 7) if mixed else (4 if dedicated else 8) + index
        expect(bank, dict(preset=f'product(controls, {preset_index})' if product_control else f'routed(logic, {preset_index})',
                          reset=f'product(controls, {reset_index})' if product_control else f'routed(logic, {reset_index})', simultaneous='preset',
                          load=f'product(controls, {load_index})', enable_fuses=positions,
                          **choices, enable_pin='inverted(pin(11))', default_enable='pin_controlled'))
        selector = Selector(tuple(positions), choices)
        owners.claim(selector.positions, f'bank{index} enable')
        banks.append(dict(preset=preset, reset=reset,
                          simultaneous='preset', load=controls.product(load_index),
                          enable=Mux(selector, dict(enabled_idle=1, enabled=1,
                                     pin_controlled=symbol('inverted(pin(11))'), disabled=0))))
    mapping = d.one('pin_columns')
    shape(mapping, children=('pin',))
    columns = {}
    input_order = [2, 3, 4, 5, *registers, *pads]
    require(len(mapping.children) == len(input_order), 'invalid input column count')
    for pin in mapping.children:
        shape(pin, ('high', 'low'))
        require(pin.name in input_order and pin.name not in columns, 'invalid input pin')
        first = 2 * input_order.index(pin.name)
        expect(pin, dict(high=first, low=first + 1))
        columns[pin.name] = (first, first + 1)
    require(len(templates) == 2 and len(instances) == 12, 'invalid macrocell count')
    require({t.name for t in templates} == {'bidirectional', 'registered'}, 'invalid macrocell templates')
    cells = []
    for index, instance in enumerate(instances):
        registered = index >= len(pads)
        kind = 'registered' if registered else 'bidirectional'
        i = index - len(pads) if registered else index
        pin = registers[i] if registered else pads[i]
        name = f'f{i}' if registered else f'b{i}'
        template = next(t for t in templates if t.name == kind)
        shape(template, ('parameters',), ('product_terms', 'setting', 'register', 'output', 'feedback')
              if registered else ('product_terms', 'setting', 'output', 'feedback'))
        parameters = [atom(p) for p in expanded(Block('parameters', fields=template.fields)).fields['parameters']]
        expected = dict(pin=pin, index=i, column=columns[pin][0])
        bank_index = int(i >= bank_split)
        if registered:
            expected['bank'] = bank_index
        require(set(parameters) == set(expected) and len(parameters) == len(expected), 'invalid template parameters')
        require(instance.name == name and instance.parent == kind and not instance.children and
                expanded(instance).fields == expected, 'invalid macrocell instance')
        cell = expanded(Block(template.kind, children=template.children), expected)
        product = cell.one('product_terms')
        require(len(cell.all('setting')) == 1, 'invalid macrocell selector count')
        setting, = cell.all('setting')
        output, feedback = cell.one('output'), cell.one('feedback')
        shape(output, ('pin', 'source', 'enable', 'disabled') if registered else
              ('pin', 'source', 'polarity', 'enable', 'disabled'))
        shape(feedback, ('source', 'high_column', 'low_column'))
        expect(feedback, dict(source='q' if registered else f'pin_level({pin})',
                              high_column=columns[pin][0], low_column=columns[pin][1]))
        if not registered:
            shape(product, ('sum', 'enable'))
            enable_index = i + int(mixed)
            expect(product, dict(sum=f'routed(logic, {sum_last - i})', enable=f'product(controls, {enable_index})'))
            require(setting.name == 'polarity', 'invalid polarity selector')
            shape(setting, ('fuses', 'active_low', 'active_high'))
            expect(setting, dict(fuses=[polarity_last - i], active_low=0, active_high=1))
            polarity = Selector((polarity_last - i,), dict(active_low=0, active_high=1))
            owners.claim(polarity.positions, f'{name} polarity')
            expect(output, dict(pin=pin, source='sum', polarity='polarity', enable='enable', disabled='high_z'))
            total = RoutedSum(a, sum_last - i)
            source = Mux(polarity, dict(active_low=logic('not', total), active_high=total))
            cells.append(dict(name=name, pin=pin, sum=total, polarity=polarity,
                              output=source, enable=controls.product(enable_index),
                              feedback=Feedback(symbol(f'pin_level({pin})'), *columns[pin], pin)))
        else:
            shape(product, ('j', 'k'))
            expect(product, dict(j=f'routed(logic, {52 - 2 * i})', k=f'routed(logic, {53 - 2 * i})'))
            require(setting.name == 'mode', 'invalid register selector')
            shape(setting, ('fuses', 'controlled', 'jk'))
            expect(setting, dict(fuses=[mode_last - i], controlled=0, jk=1))
            mode = Selector((mode_last - i,), dict(controlled=0, jk=1))
            owners.claim(mode.positions, f'{name} mode')
            r = cell.one('register')
            shape(r, ('kind', 'clock', 'edge', 'j', 'k', 'foldback_control',
                      'control_bank', 'power_up', 'simulation_startup'))
            expect(r, dict(kind='jk', clock='global_clock', edge='rising',
                           j=f'wired_or(j, loaded(inverted(pin_level({pin}))))',
                           k=f'wired_or(k, loaded(pin_level({pin})), foldback(inverted(j)))',
                           foldback_control='inverted(product(controls, 10))',
                           control_bank=bank_index, power_up='unspecified', simulation_startup='low'))
            bank = banks[bank_index]
            pad = symbol(f'pin_level({pin})')
            j, k = RoutedSum(a, 52 - 2 * i), RoutedSum(a, 53 - 2 * i)
            effective_j = logic('or', j, logic('and', bank['load'], logic('not', pad)))
            effective_k = logic('or', k, logic('and', bank['load'], pad),
                Mux(mode, dict(controlled=logic('and', logic('not', foldback),
                                               logic('not', effective_j)), jk=0)))
            register = Register(name, dict(j=effective_j, k=effective_k), FixedClock(symbol('pin(1)')),
                                'jk', bank['reset'], None, 'unspecified', bank['preset'])
            expect(output, dict(pin=pin, source='inverted(q)', enable=bank_index, disabled='high_z'))
            cells.append(dict(name=name, pin=pin, j=j, k=k, mode=mode, bank=bank_index,
                              register=register, simulation_startup='low', output=logic('not', register),
                              enable=bank['enable'], feedback=Feedback(register, *columns[pin], pin)))
    owners.complete()
    return dict(name=device.name, architecture=architecture, mnemonic=mnemonic,
                variants={mnemonic: ()}, package=Package('DIP20', 20, tuple(range(1, 21))),
                fuses=2108, array=a, control_array=controls, complement=complement_source,
                generation=generation, banks=banks, cells=cells, columns=columns,
                inputs=d.fields['inputs'], power=dict(power.fields),
                clock=FixedClock(d.fields['global_clock']),
                complement_column=complement.fields['input_column'],
                fuse_owners=owners.owners)


def plot_program(model):
    from .binary import text_field
    result, group = [], 0
    dedicated = model['architecture'] == 'pls159'
    mixed = model['architecture'] == 'pls157'
    nb, nf = (4, 8) if dedicated else (6, 6) if mixed else (8, 4)

    def emit(op, a=0, b=0, c=0, d=0, text=''):
        result.append(text_field(text, 9) + struct.pack('<BBIIII', op, group, a, b, c, d))

    def begin(first):
        nonlocal group
        group += 1
        emit(3, a=1, b=1, d=first)

    def end():
        emit(10, a=1)
        emit(8)

    def inputs():
        for label, first, count in [('*I', 0, 8), ('*BI', 8 + 2 * nf, 2 * nb), ('*QP', 8, 2 * nf)]:
            emit(4, text=label)
            emit(6, b=first, c=2, d=count, text='0HL-')

    emit(1)
    begin(2092)
    emit(4, text='*E')
    emit(5, b=14, c=2, d=2, text='0A.-')
    emit(5, b=12, c=2, d=2, text='0A.-')
    emit(4, text='*F/F')
    emit(5, b=0 if dedicated else nb, c=1, d=nf, text='A.')
    emit(4, text='*POL')
    emit(5, b=8 if dedicated else 0, c=1, d=nb, text='LH')
    end()
    for row in range(32):
        begin(row * 54)
        emit(4, text=f'*T{row:02d}*C')
        emit(5, b=32, c=2, d=2, text='0.A-')
        inputs()
        routes = [('*QN', 54 - 2 * nf, 2, 2 * nf, '0HL-')]
        if mixed:
            routes += [('*P', 41, 1, 1, 'A.'), ('*R', 40, 1, 1, 'A.')]
        elif not dedicated:
            routes += [('*P', 44, 1, 2, 'A.'), ('*R', 42, 1, 2, 'A.')]
        routes += [('*BO', 34, 1, nb, 'A.')]
        for label, first, step, count, glyph in routes:
            emit(4, text=label)
            emit(5, b=first, c=step, d=count, text=glyph)
        end()
    order = [10, 9, 8, 5, 7, 6, 4, 3, 2, 1, 0] if dedicated else \
            [10, 9, 8, 7, 0, 6, 5, 4, 3, 2, 1] if mixed else reversed(range(11))
    for row in order:
        begin(1728 + 33 * row)
        labels = ['D0', 'D1', 'D2', 'D3', 'LA', 'LB', 'RA', 'PA', 'RB', 'PB', 'FC'] if dedicated else \
                 ['LA', 'D0', 'D1', 'D2', 'D3', 'D4', 'D5', 'LB', 'RB', 'PB', 'FC'] if mixed else \
                 [*(f'D{i}' for i in range(8)), 'LA', 'LB', 'FC']
        name = labels[row]
        emit(4, text=f'*T{name}*C')
        emit(5, b=32, c=2 if row == 10 else 1, d=2 if row == 10 else 1,
             text='0.A-' if row == 10 else '.-')
        inputs()
        end()
    group += 1
    emit(2)
    emit(9)
    for first, width in [(54 * r, 54) for r in range(32)] + \
                         [(1728 + 33 * r, 33) for r in range(11)] + [(2091, 17)]:
        begin(first)
        emit(7)
        emit(5, c=1, d=width, text='x-')
        end()
    group += 1
    emit(2)
    return result


def sections(model, options):
    from . import binary as dl
    require(not options, 'sequencer has no option variants')
    dedicated = model['architecture'] == 'pls159'
    mixed = model['architecture'] == 'pls157'
    nb, nf = (4, 8) if dedicated else (6, 6) if mixed else (8, 4)
    result = [[] for _ in range(dl.SECTION_COUNT)]
    attr = bytearray(152)
    for off, code, value in [(0, 'H', 1), (2, 'B', 10), (3, 'B', 20), (8, 'B', 20),
                             (14, 'B', 1), (17, 'B', 3), (21, 'I', 2108),
                             (25, 'H', nf), (27, 'H', nf), (29, 'H', 43), (37, 'H', 43),
                             (39, 'H', 15), (41, 'H', 22), (43, 'B', 5), (44, 'H', nb),
                             (49, 'B', 1), (51, 'B', 10), (52, 'B', 11), (53, 'B', 2),
                             (54, 'B', 10), (55, 'B', 11), (56, 'B', 2)]:
        struct.pack_into('<' + code, attr, off, value)
    result[3] = [bytes(attr)]
    AP, J, K, CA, FFM = 5, 10, 11, 13, 12
    for name, ext in [('oe', dl.OE), ('d', dl.D), ('ar', dl.AR), ('ap', AP), ('j', J), ('k', K), ('ca', CA)]:
        result[4].append(dl.text_field(name, 20) + bytes([ext]))
    b, f = model['cells'][:nb], model['cells'][nb:]
    pinlist = [(1, 5, (0, 0))] + [(p, 0, model['columns'][p]) for p in model['inputs']]
    pinlist += [(c['pin'], 7, model['columns'][c['pin']]) for c in reversed(b)]
    pinlist += [(c['pin'], 11, model['columns'][c['pin']]) for c in reversed(f)]
    pinlist += [(10, dl.GROUND, (0, 0)), (20, dl.SUPPLY, (0, 0)), (11, 9, (1, 0)), (21, 11, (32, 32))]
    for line, (pin, kind, pair) in enumerate(pinlist, 1):
        result[6].append(dl.record(16, dl.PIN_FIELDS, dict(line=line, pin=pin, kind=kind, high=pair[0], low=pair[1])))

    def node(**values):
        result[7].append(dl.record(39, dl.NODE_FIELDS, values))

    if dedicated or mixed:
        controls = [(1, 1, AP, 'preset'), (2, 1, dl.AR, 'reset')]
        if dedicated:
            controls += [(3, 0, AP, 'preset'), (4, 0, dl.AR, 'reset')]
        for resource, bank, extension, key in controls:
            for cell in reversed([c for c in f if c['bank'] == bank]):
                node(array=resource, pin=cell['pin'], extension=extension, kind=dl.CONTROL,
                     width=1, default=3)
            node(array=resource, extension=dl.ARRAY, kind=dl.CONTROL,
                 first=model['banks'][bank][key].first_fuse, width=33, terms=1)
    for resource, cell in enumerate(reversed(b), 11 - nb):
        node(array=resource, pin=cell['pin'], extension=dl.ARRAY, kind=dl.CONTROL,
             first=cell['enable'].first_fuse, width=33, terms=1)
        node(array=resource, pin=cell['pin'], extension=dl.OE, kind=dl.CONTROL, default=2)
    for i, bank in enumerate(model['banks']):
        for cell in reversed([c for c in f if c['bank'] == i]):
            node(array=11 + i, pin=cell['pin'], extension=dl.OE, kind=dl.CONTROL,
                 first=bank['enable'].selector.positions[0], width=1)
        node(array=11 + i, extension=dl.ARRAY, kind=dl.NEGATIVE, width=2, terms=1, sharing=3)
    for cell in reversed(f):
        node(array=13, pin=cell['pin'], extension=FFM, kind=dl.CONTROL,
             first=cell['mode'].positions[0], width=1)
    node(array=13, extension=dl.ARRAY, kind=dl.CONTROL,
         first=model['control_array'].product(10).first_fuse, width=33, terms=1)
    for cell in reversed(b):
        for choice, kind in [('active_low', dl.INVERTED_OUTPUT), ('active_high', dl.NORMAL_OUTPUT)]:
            node(array=14, pin=cell['pin'], kind=kind, select=cell['polarity'].encode(choice),
                 first=cell['polarity'].positions[0], or_first=cell['sum'].column,
                 width=1, has_default=1, active=1)
    for ext, key in ([] if dedicated else [(AP, 'preset'), (dl.AR, 'reset')]):
        for cell in reversed(f):
            if mixed and cell['bank'] == 1:
                continue
            node(array=14, pin=cell['pin'], extension=ext, kind=dl.CONTROL,
                 or_first=model['banks'][cell['bank']][key].column, default=3)
    for cell in reversed(f):
        for ext, choice, total, sharing in [(J, 'jk', cell['j'], 1), (K, 'jk', cell['k'], 0),
                                           (dl.D, 'controlled', cell['j'], 1)]:
            node(array=14, pin=cell['pin'], extension=ext, kind=dl.NEGATIVE, invert=1,
                 select=cell['mode'].encode(choice), first=cell['mode'].positions[0],
                 or_first=total.column, width=1, has_default=1, sharing=sharing, active=1)
    node(array=14, pin=21, extension=CA, kind=dl.NEGATIVE, or_first=33, active=1)
    node(array=14, pin=21, sharing=2)
    node(array=14, extension=dl.ARRAY, kind=dl.CONTROL, width=33, or_width=21, terms=32)

    def link(**values):
        result[10].append(dl.record(13, dl.LINK_FIELDS, values))

    link(line=1, pin=1, extension=dl.CK, group=1, member=1, source_pin=1)
    for cell in reversed(f):
        for ext in (dl.D, J, K):
            link(line=14, pin=cell['pin'], extension=ext, group=1)
    for index, cell in enumerate(reversed(b)):
        link(line=14, pin=cell['pin'], group=2 + index, compiler_link=1)
        link(line=11 - nb + index, pin=cell['pin'], extension=dl.OE, group=2 + index, member=1, compiler_link=1)
    control_groups = [(AP, f), (dl.AR, f)]
    if mixed:
        control_groups = [(ext, [c for c in f if c['bank'] == bank])
                          for bank in (1, 0) for ext in (AP, dl.AR)]
    group = nb + 2 + int(not dedicated and not mixed)
    for ext, members in control_groups:
        for cell in reversed(members):
            resource = 3 - 2 * cell['bank'] + (ext == dl.AR) if dedicated or (mixed and cell['bank'] == 1) else 14
            link(line=resource, pin=cell['pin'], extension=ext, group=group, member=1, compiler_link=1)
            for function in (dl.D, J):
                link(line=14, pin=cell['pin'], extension=function, group=group, compiler_link=1)
            group += 1
    enable_group = group
    link(line=20 if dedicated else 1, pin=11, extension=dl.OE_TERM, group=enable_group, member=1, source_pin=1)
    for cell in reversed(f):
        for ext in (J, dl.D):
            link(line=14, pin=cell['pin'], extension=ext, group=enable_group)
    if not dedicated:
        link()  # The interface retains its empty connection sentinel.
    for fuse in [model['generation'].positions[0],
                 *sorted(bank['enable'].selector.positions[1] for bank in model['banks'])]:
        result[9].append(struct.pack('<IIB', fuse, fuse, 1))
    result[8] = plot_program(model)
    return result
