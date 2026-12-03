# SPDX-License-Identifier: BSD-2-Clause
"""Describe generic PROM images and lower their logical package interface."""
import re
import struct

from .hardware import FuseMap, Package
from .model import atom, expect, integer, require, shape
from .syntax import expanded


def compile_model(device):
    d = expanded(device)
    shape(d, ('architecture', 'mnemonic', 'package', 'pins'),
          ('power', 'memory', 'output_enable'))
    expect(d, dict(architecture='prom'))
    mnemonic = atom(d.fields['mnemonic'])
    require(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,15}', mnemonic),
            'invalid PROM mnemonic')
    pins = integer(d.fields['pins'], 1, 255, 'package pins')
    package = atom(d.fields['package'])
    require(package == f'DIP{pins}', 'PROM package must match its pin count')
    power = d.one('power')
    shape(power, ('ground', 'supply'))
    memory = d.one('memory')
    shape(memory, ('address_pins', 'data_pins', 'bit_order', 'default_word'))
    expect(memory, dict(bit_order='least_significant_first', default_word=0))
    enable = d.one('output_enable')
    shape(enable, ('pins', 'combine', 'active'))
    expect(enable, dict(combine='all', active='high'))
    address, data, enables = (memory.fields['address_pins'],
                              memory.fields['data_pins'], enable.fields['pins'])
    require(all(isinstance(values, list) for values in (address, data, enables)),
            'PROM pin maps must be lists')
    require(5 <= len(address) <= 13 and len(data) in (4, 8, 16),
            'PROM requires 5..13 address bits and 4, 8 or 16 data bits')
    require(0 <= len(enables) <= 4, 'PROM permits at most four enable inputs')
    roles = address + data + enables + list(power.fields.values())
    require(all(type(p) is int and 1 <= p <= pins for p in roles) and
            sorted(roles) == list(range(1, pins + 1)),
            'PROM address, data, enable and power pins must cover the package once')
    words, width = 1 << len(address), len(data)
    owners = FuseMap(words * width)
    owners.claim_range(0, words * width, 'memory words, low data bit first')
    owners.complete()
    return dict(name=device.name, architecture='prom', mnemonic=mnemonic,
                variants={mnemonic: ()}, package=Package(package, pins, tuple(range(1, pins + 1))),
                power=power.fields, address=address, data=data, enables=enables,
                words=words, width=width, fuses=words * width, fuse_owners=owners.owners)


def sections(model, options):
    from . import binary as dl
    require(not options, 'PROM variants use device inheritance')
    result = [[] for _ in range(dl.SECTION_COUNT)]
    address, data, enables = model['address'], model['data'], model['enables']
    ground, supply = model['power']['ground'], model['power']['supply']
    order = sorted(address + enables + [ground, supply])
    lines = {pin: line for line, pin in enumerate(order, 1)}
    # PROM operands are address/data indices, not AND-array fuse addresses.
    # Preserve the DL marker for absent configuration fuses and its initial
    # equation allocation; neither belongs in the memory's pin description.
    NO_CONFIG_FUSE = 1 << 17
    INITIAL_TERMS = 70
    PROM_TYPE, ASCII_HEX, ENABLE_PIN = 4, 3, 9
    attr = bytearray(152)
    for offset, code, value in [(0, 'H', 4), (2, 'B', ground), (3, 'B', supply),
                                (8, 'B', model['package'].pins), (9, 'B', len(address)),
                                (10, 'B', len(data)), (17, 'B', PROM_TYPE),
                                (21, 'I', model['fuses']), (29, 'H', model['words']),
                                (37, 'H', INITIAL_TERMS), (39, 'H', 2),
                                (41, 'H', len(order) + 1), (43, 'B', ASCII_HEX)]:
        struct.pack_into('<' + code, attr, offset, value)
    result[3] = [bytes(attr)]
    for pin in order:
        kind = (dl.GROUND if pin == ground else dl.SUPPLY if pin == supply
                else ENABLE_PIN if pin in enables else 0)
        result[6].append(dl.record(16, dl.PIN_FIELDS,
            dict(line=lines[pin], pin=pin, kind=kind,
                 high=address.index(pin) if pin in address else 0, fuse=NO_CONFIG_FUSE)))
    for bit, pin in enumerate(data):
        for kind in (dl.INVERTED_OUTPUT, dl.NORMAL_OUTPUT):
            result[7].append(dl.record(39, dl.NODE_FIELDS,
                dict(array=1, pin=pin, kind=kind, first=NO_CONFIG_FUSE,
                     or_first=bit, config=NO_CONFIG_FUSE, active=1)))
    result[7].append(dl.record(39, dl.NODE_FIELDS,
        dict(array=1, extension=dl.ARRAY, kind=dl.POSITIVE, first=NO_CONFIG_FUSE,
             config=NO_CONFIG_FUSE, or_width=len(data), terms=model['words'])))
    BEGIN_FUSES, PROM_WORDS, END = 9, 21, 2
    result[8] = [bytes(9) + struct.pack('<BBIIII', op, 0, 0, 0, 0, 0)
                 for op in (BEGIN_FUSES, PROM_WORDS, END)]
    for pin in sorted(enables):
        result[10].append(dl.record(13, dl.LINK_FIELDS,
            dict(line=lines[pin], pin=pin, extension=dl.OE, group=1, member=1, source_pin=1)))
    for pin in (data if enables else ()):
        result[10].append(dl.record(13, dl.LINK_FIELDS, dict(line=1, pin=pin, group=1)))
    result[11] = [bytes(24)]
    return result
