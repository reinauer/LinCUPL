#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Exercise semantic fabric allocation, selectors and malformed graphs."""
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import devcompile
from devlang import catalog
from devlang.syntax import Error

SOURCE = '''format = 1
family CELLS {
 architecture = native_graph
 package { pins = 20 }
 fuses { count = 80 }
 array logic { first_fuse = 0 rows = 4 columns = 16 }
 template register_choice {
  parameters = [name, output_pin, encoding]
  register name {
   pin = output_pin type = d polarity = programmable_positive
   selector { first_fuse = 64 bits = 2 value = encoding gap = 2 }
   allocation { generates_default = yes sharing = exclusive selectable = yes }
  }
 }
}
device graph : CELLS {
 mnemonic = graph
 signal input1 { pin = 1 true_column = 0 complement_column = 1 }
 signal unused { reserve = yes }
 signal input2 { pin = 2 true_column = 2 complement_column = 3 }
 cell sum19 {
  products { array = logic first_row = 1 count = 2 }
  instance selected : register_choice { name = rising output_pin = 19 encoding = 1 }
 }
 cell clear19 {
  products { array = logic first_row = 0 count = 1 }
  control reset { pin = 19 function = ar polarity = control }
 }
 cell sum19 {
  combinational inverted {
   pin = 19 polarity = programmable_negative
   selector { first_fuse = 64 bits = 2 value = 2 gap = 2 }
  }
 }
 net reserved {
  link owner { source = cell(sum19) endpoint = pin(19).d }
  link clock { source = signal(input1) endpoint = pin(1).ck member = 1 source_pin = 1 }
 }
 net reset {
  link owner { source = cell(sum19) endpoint = pin(19).d }
  link reset { source = cell(clear19) endpoint = pin(19).ar member = 1 }
 }
}
'''


def compile_source(source=SOURCE):
    return catalog.records(catalog.entries(devcompile.compile_text(source))[0]['image'])


def main():
    sections = compile_source()
    # Independent DL ABI coordinates check allocation and declaration priority.
    header = sections[3][0]
    assert struct.unpack_from('<HH', header, 39) == (3, 4)
    assert [struct.unpack_from('<HH', row) for row in sections[6]] == [(1, 1), (3, 2)]
    assert [(struct.unpack_from('<H', row)[0], row[4]) for row in sections[7]] == [
        (1, 14), (1, 1), (2, 14), (2, 7), (1, 0)]
    assert struct.unpack_from('<I', sections[7][0], 10)[0] == 16
    assert sections[7][0][27] == 16
    assert struct.unpack_from('<H', sections[7][0], 31)[0] == 2
    assert struct.unpack_from('<H', sections[7][1], 7)[0] == 0x201
    assert sections[7][1][35:38] == bytes([1, 1, 1])
    assert [(struct.unpack_from('<H', row)[0], struct.unpack_from('<H', row, 7)[0])
            for row in sections[10]] == [(1, 0), (1, 0), (1, 1), (2, 1)]
    # Moving a product range changes its physical start by the array stride.
    moved = compile_source(SOURCE.replace('first_row = 1 count = 2', 'first_row = 2 count = 2'))
    assert struct.unpack_from('<I', moved[7][0], 10)[0] == 32
    assert moved[7][1:] == sections[7][1:]
    # Explicit archival workspace limits do not change graph identity.
    workspace = compile_source(SOURCE.replace('mnemonic = graph',
                               'mnemonic = graph compiler_workspace { arrays = 7 signals = 9 }'))
    assert struct.unpack_from('<HH', workspace[3][0], 39) == (7, 9)
    assert workspace[6:] == sections[6:]
    zero = compile_source(SOURCE.replace('mnemonic = graph',
                          'mnemonic = graph compiler_workspace { cell_origin = 0 }'))
    assert struct.unpack_from('<HH', zero[3][0], 39) == (2, 4)
    assert [struct.unpack_from('<H', row)[0] for row in zero[7]] == [0, 0, 1, 1, 0]
    sentinel = compile_source(SOURCE.replace('signal input1',
                              'signal reserved { pin = 0 path = not_connected } signal input1', 1))
    assert sentinel[6][0] == bytes(5) + bytes([19]) + bytes(10)
    separate_source = SOURCE.replace('package { pins = 20 }',
                                     'package { pins = 20 } compiler { family = 1 }')
    separate_source = separate_source.replace('rows = 4 columns = 16',
                                             'rows = 4 columns = 16 or_columns = 2 or_layout = separate')
    separate = compile_source(separate_source)
    assert struct.unpack_from('<I', separate[7][0], 10)[0] == 16
    assert separate[7][0][27:29] == bytes([16, 2])
    interleaved_source = separate_source.replace('family = 1', 'family = ifl').replace(
        'or_layout = separate', 'or_layout = interleaved')
    interleaved = compile_source(interleaved_source)
    assert struct.unpack_from('<I', interleaved[7][0], 10)[0] == 18
    or_output_source = interleaved_source.replace('pin = output_pin type = d',
                                                 'pin = output_pin type = d or_offset = 16')
    or_entries = catalog.entries(devcompile.compile_text(or_output_source))
    assert [e['name'] for e in or_entries] == ['graph']
    assert struct.unpack_from('<I', catalog.records(or_entries[0]['image'])[7][1], 14)[0] == 16
    literal = compile_source(interleaved_source.replace('first_row = 1 count = 2',
                                                        'first_row = 1 count = 2 view = all_literals'))
    assert literal[7][0][27:29] == bytes([18, 0])
    contract = '''compiler_address_space placement {
       first_address = 1000 address_limit = 1064 reason = "Native placement operand"
    }'''
    compiler_source = SOURCE.replace('array logic { first_fuse = 0',
                     contract + ' array logic { address_space = compiler first_fuse = 1000')
    compiler = compile_source(compiler_source)
    assert struct.unpack_from('<I', compiler[7][0], 10)[0] == 1016
    inherited = SOURCE + '''
device child : graph {
 mnemonic = child
 package { pins = 24 }
 array logic { first_fuse = 0 rows = 5 columns = 12 }
 template register_choice {
  parameters = [name, output_pin, encoding]
  register name {
   pin = output_pin type = t polarity = programmable_positive
   selector { first_fuse = 64 bits = 2 value = encoding gap = 2 }
   allocation { generates_default = yes sharing = exclusive selectable = yes }
  }
 }
 signal input1 { pin = 1 view = io }
 net reset {
  link extra { source = cell(clear19) endpoint = pin(19).ar member = 1 }
 }
}
'''
    child = catalog.records(catalog.entries(devcompile.compile_text(inherited, devices=['child']))[0]['image'])
    assert child[3][0][8] == 24
    assert child[6][:-1] == sections[6]
    assert struct.unpack_from('<H', child[6][-1])[0] == 1 and child[6][-1][4] == 37
    assert len(child[7]) == len(sections[7]) and child[7][1][4] == 27
    assert struct.unpack_from('<I', child[7][0], 10)[0] == 12
    assert child[10][:-1] == sections[10]
    assert struct.unpack_from('<H', child[10][-1], 7)[0] == 1
    malformed = [
        ('array = logic', 'array = missing'),
        ('source = signal(input1)', 'source = signal(missing)'),
        ('source = cell(clear19)', 'source = signal(clear19)'),
        ('first_row = 1 count = 2', 'first_row = 3 count = 2'),
        ('first_row = 1 count = 2', 'first_row = 0 count = 0'),
        ('first_fuse = 64 bits = 2', 'first_fuse = 77 bits = 2'),
        ('encoding = 1', 'encoding = 4'),
        ('sharing = exclusive', 'sharing = imaginary'),
        ('type = d', 'type = oe'),
        ('pin(1).ck', 'signal(input1).ck'),
        ('architecture = native_graph', 'architecture = native_graph unexpected = 1'),
        ('compiler_workspace { arrays = 7 signals = 9 }', 'compiler { array_slots = 7 }'),
        ('array logic {', 'array overlap { first_fuse = 16 rows = 1 columns = 16 } array logic {'),
        ('function = ar', 'function = array'),
        ('function = ar', 'function = 14'),
        ('function = ar', 'function = dq'),
        ('function = ar', 'function = lq'),
        ('cell clear19 {', 'cell clear19 { combinational invalid { pin = 19 or_offset = 1 }'),
        ('pin = 19 function = ar', 'pin = 19 function = ar or_plane { first_fuse = 4294967295 columns = 200 }'),
        ('signal unused { reserve = yes }', 'signal unused : bad { reserve = yes }'),
        ('fuses { count = 80 }', 'fuses { count = 80 default = 2 }'),
        ('mnemonic = graph', 'mnemonic = graph initialize { first_fuse = 0 last_fuse = 80 }'),
        ('mnemonic = graph', 'mnemonic = graph initialize { first_fuse = 20 last_fuse = 19 }'),
        ('mnemonic = graph', 'mnemonic = graph initialize { first_fuse = 0 last_fuse = 1 value = 255 }'),
    ]
    for before, after in malformed:
        source = SOURCE
        if before.startswith('compiler_workspace'):
            source = source.replace('mnemonic = graph', 'mnemonic = graph ' + before)
        assert before in source
        try:
            compile_source(source.replace(before, after))
        except Error:
            pass
        else:
            raise AssertionError((before, after))
    bad_addressing = (compiler_source.replace(contract, ''),
                   compiler_source.replace('address_limit = 1064', 'address_limit = 1063'),
                   separate_source.replace('or_layout = separate', 'or_layout = interleaved'),
                   interleaved_source.replace('or_layout = interleaved', 'or_layout = separate'),
                   SOURCE.replace('mnemonic = graph',
                                  'mnemonic = graph compiler_workspace { cell_origin = 2 }'),
                   or_output_source.replace('or_offset = 16', 'or_offset = 18'),
                   or_output_source.replace('or_offset = 16', 'or_offset = 4294967295'),
                   separate_source.replace('first_row = 1 count = 2',
                     'first_row = 1 count = 2 or_plane { first_fuse = 78 }'),
                   separate_source.replace('first_row = 1 count = 2',
                     'first_row = 1 count = 2 or_plane { first_fuse = 4294967295 }'))
    for source in bad_addressing:
        try:
            compile_source(source)
        except Error:
            pass
        else:
            raise AssertionError('invalid addressing contract accepted')
    # A cyclic reusable fragment cannot consume unbounded expansion memory.
    recursive = SOURCE.replace('register name {', 'instance recursion : register_choice { '
                               'name = name output_pin = output_pin encoding = encoding } register name {')
    try:
        compile_source(recursive)
    except Error as exc:
        assert 'recursive' in str(exc)
    else:
        raise AssertionError('recursive fragment accepted')
    count = len(malformed) + len(bad_addressing) + 1
    print('PASS: native fabric identity, AND/OR layouts, split selectors, '
          f'control nets, inherited views and {count} malformed models')


if __name__ == '__main__':
    main()
