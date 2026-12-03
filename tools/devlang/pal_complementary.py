# SPDX-License-Identifier: BSD-2-Clause
"""Lower one product sum shared by two complementary PAL outputs."""
import re
import struct

from .hardware import Array, FuseMap, Package
from .model import atom, call, expect, integer, require, shape
from .syntax import expanded, symbol


def compile_model(device):
    d = expanded(device)
    shape(d, ('architecture', 'mnemonic', 'package', 'pins', 'reference_pins',
              'fuses', 'default_fuse', 'inputs'),
          ('power', 'array', 'pin_columns', 'pin_map', 'product_terms', 'outputs'))
    expect(d, dict(architecture='pal_complementary', default_fuse=0))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic), 'invalid device mnemonic')
    npins = integer(d.fields['reference_pins'], 1, 255, 'reference package pins')
    require(npins in (20, 24), 'complementary PAL requires DIP20 or DIP24 reference pins')
    mapping = d.all('pin_map')
    require(len(mapping) <= 1, 'duplicate package pin map')
    if mapping:
        shape(mapping[0], ('physical', 'unconnected', 'ground', 'supply'))
        require(all(isinstance(v, list) for v in mapping[0].fields.values()) and
                len(mapping[0].fields['physical']) == npins, 'incomplete reference pin map')
        package = Package(atom(d.fields['package']), d.fields['pins'],
                          **{k: tuple(v) for k, v in mapping[0].fields.items()}, drawing=4)
    else:
        require(d.fields['pins'] == npins, 'package requires a pin map')
        package = Package(atom(d.fields['package']), npins, tuple(range(1, npins + 1)))
    require(not package.ground and not package.supply,
            'complementary PAL packages do not have extra power pins')
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    expect(power, dict(ground=npins // 2, supply=npins))
    inputs = d.fields['inputs']
    require(isinstance(inputs, list) and all(type(p) is int for p in inputs),
            'logic inputs must be an integer list')
    a = d.one('array', 'logic')
    shape(a, ('rows', 'columns', 'first_fuse', 'address_order'), ('crosspoint',))
    expect(a, dict(rows=16, columns=2 * (npins - 4), first_fuse=0, address_order='row_major'))
    crosspoint = a.one('crosspoint')
    shape(crosspoint, ('connected', 'disconnected'))
    expect(crosspoint, dict(connected=0, disconnected=1))
    array = Array(a.name, a.fields['rows'], a.fields['columns'], **crosspoint.fields)
    nfuses = integer(d.fields['fuses'], 1, 65535, 'fuse count')
    products = d.one('product_terms')
    shape(products, ('sum',))
    args = call(products.fields['sum'], 'rows', 3)
    require(args == (symbol('logic'), 0, array.rows), 'the shared sum must use the entire array')
    terms = array.product(*args[1:])
    owners = FuseMap(nfuses)
    owners.claim_range(terms.first_fuse, terms.count * array.columns, 'shared output sum')
    owners.complete()
    columns = d.one('pin_columns')
    shape(columns, children=('pin',))
    require(sorted(p.name for p in columns.children) == sorted(inputs),
            'input columns must cover every logic input')
    pin_columns = {}
    for p in columns.children:
        shape(p, ('high', 'low'))
        pin_columns[p.name] = tuple(integer(p.fields[k], 0, array.columns - 1, 'input column')
                                   for k in ('high', 'low'))
    require(sorted(v for pair in pin_columns.values() for v in pair) == list(range(array.columns)),
            'input columns overlap or are unassigned')
    outputs = []
    pads = d.one('outputs')
    shape(pads, children=('pin',))
    for output in pads.children:
        shape(output, ('source', 'polarity', 'enable'))
        expect(output, dict(source='sum', enable='always'))
        outputs.append(dict(pin=integer(output.name, 1, npins, 'output pin'),
                            polarity=atom(output.fields['polarity']), products=terms))
    require(sorted(o['polarity'] for o in outputs) == ['active_high', 'active_low'],
            'the shared sum requires one output of each polarity')
    require(sorted(inputs + [o['pin'] for o in outputs] + [npins // 2, npins]) ==
            list(range(1, npins + 1)), 'logic and power pins must cover the reference package exactly once')
    # Stable resource order is independent of declaration and package order.
    outputs.sort(key=lambda o: o['pin'])
    return dict(name=device.name, architecture='pal_complementary', mnemonic=mnemonic,
                variants={mnemonic: ()}, package=package, fuses=nfuses, array=array,
                products=terms, columns=pin_columns, outputs=outputs,
                ground=npins // 2, supply=npins, fuse_owners=owners.owners)


def sections(model, options):
    from . import binary as dl
    from .pal_simple import plot_program
    require(not options, 'complementary PAL has no option variants')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    package, array, terms = model['package'], model['array'], model['products']
    physical = package.number
    pin_values = {physical(p): dict(high=pair[0], low=pair[1])
                  for p, pair in model['columns'].items()}
    for pin, kind in [(physical(model['ground']), dl.GROUND),
                      (physical(model['supply']), dl.SUPPLY),
                      *((p, 19) for p in package.unconnected)]:
        pin_values[pin] = dict(kind=kind)
    for line, (pin, values) in enumerate(sorted(pin_values.items()), 1):
        result[6].append(dl.record(16, dl.PIN_FIELDS, dict(line=line, pin=pin, **values)))
    # One array ID represents the shared sum; both output nodes use it.
    result[7].append(dl.record(39, dl.NODE_FIELDS, dict(array=1, extension=dl.ARRAY,
                     first=terms.first_fuse, width=array.columns, terms=terms.count)))
    for output in model['outputs']:
        result[7].append(dl.record(39, dl.NODE_FIELDS, dict(array=1,
                         pin=physical(output['pin']), sharing=1, active=1,
                         kind=dl.POSITIVE if output['polarity'] == 'active_high' else dl.NEGATIVE)))
    attr = bytearray(152)
    for offset, code, value in [(0, 'H', 1), (2, 'B', physical(model['ground'])),
                               (3, 'B', physical(model['supply'])), (8, 'B', package.pins),
                               (11, 'B', package.drawing), (21, 'I', model['fuses']),
                               (29, 'H', array.rows), (37, 'H', array.rows), (39, 'H', 2),
                               (41, 'H', len(pin_values) + 1), (43, 'B', 1)]:
        struct.pack_into('<' + code, attr, offset, value)
    result[3] = [bytes(attr)]
    # The two pads consume one sum; print that physical array only once.
    output = next(o for o in model['outputs'] if o['polarity'] == 'active_high')
    result[8] = plot_program(dict(array=array, cells=[dict(pin=physical(output['pin']), products=terms)]))
    return result
