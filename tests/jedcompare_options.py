#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
# Copyright (c) 2026, LinCUPL team
"""Check jedcompare's ignored pins."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def main():
    bindir = Path(sys.argv[1]).resolve()
    suffix = '.exe' if os.name == 'nt' else ''
    library = bindir.parent / 'share/lincupl/lincupl.dl'
    if not library.is_file():
        print('SKIP: device library is required')
        return 77
    source = Path(__file__).resolve().parent
    checks = 0
    with tempfile.TemporaryDirectory(prefix='jedcompare options ') as temp:
        root = Path(temp)
        empty = root / 'empty'
        empty.mkdir()
        env = dict(os.environ, LIBCUPL=str(library), LINCUPL_SHARE=str(library.parent),
                   FITTERDIR=str(empty))
        env.pop('LINCUPL_FITTERS', None)
        serial = 0

        def run(tool, args, cwd=root, code=0):
            nonlocal checks
            result = subprocess.run([str(bindir / (tool + suffix)), *map(str, args)], cwd=cwd,
                                    env=env, capture_output=True, text=True, timeout=120)
            assert result.returncode == code, (tool, args, result.returncode,
                                               result.stdout + result.stderr)
            checks += 1
            return result.stdout + result.stderr

        def compile_map(text, options='-j'):
            nonlocal serial
            serial += 1
            work = root / f'map{serial}'
            work.mkdir()
            (work / 'test.pld').write_text(f'Name test; {text}')
            run('cupl', [options, '-u', library, 'test.pld'], work)
            return work / 'test.jed'

        def compare(*args, code=0):
            return run('jedcompare', ['-u', library, *args], code=code)

        # A spare output for debugging is an interface difference, unless
        # it is ignored. The ignored pin is reported in both modes.
        gal = 'Device g22v10; Pin 2 = a; Pin 3 = b; Pin 23 = y;\n'
        plain = compile_map(gal + 'y = a & b;\n')
        debug = compile_map(gal + 'Pin 22 = dbg;\ny = a & b; dbg = a;\n')
        reader = compile_map(gal + 'Pin 22 = c;\ny = a & b & c;\n')
        for mode in ([], ['--sequential']):
            out = compare(*mode, plain, debug, code=1)
            assert 'Different pin interfaces: P22' in out, out
            for spelling in ('22', 'P22', 'p22', '22,22'):
                out = compare(*mode, '-i', spelling, plain, debug)
                assert 'Outputs compared: 1 (ignored: P22)' in out and 'Equivalent:' in out, out
            out = compare(*mode, '--ignore-pins', '22,P14', debug, plain)
            assert 'Outputs compared: 1 (ignored: P14, P22)' in out, out
            # A pin one map reads cannot be ignored where the other drives it.
            out = compare(*mode, '-i', '22', reader, debug, code=2)
            assert 'interface conflict: P22' in out and 'Equivalent' not in out, out
            # Ignoring an input both maps read still enumerates it.
            out = compare(*mode, '-i', '2', plain, plain)
            assert 'Outputs compared: 1 (ignored: P2)' in out, out
            if not mode:
                assert 'Equivalent: 4 combinations' in out, out
            out = compare(*mode, '-i', '2', plain, compile_map(gal + 'y = b;\n'), code=1)
            assert 'Not equivalent: P23' in out, out
            out = compare(*mode, '-i', '25', plain, plain, code=2)
            assert 'no pin P25' in out, out
        for bad in ('0', 'x', '12,', ',12', 'P', '256', '12;13', ''):
            assert 'Usage:' in compare('-i', bad, plain, plain, code=2)
        assert 'Usage:' in compare('--list-state', '-i', '22', plain, code=2)

        # t16c reads its three-state pins back: P12 from io (P16), P17
        # from y (P18), and y from z. Only ignoring all three removes the
        # unknown levels of disabled outputs.
        work = root / 't16c'
        work.mkdir()
        shutil.copy(source / 'csim_jed/t16c.pld', work)
        run('cupl', ['-j', '-u', library, 't16c.pld'], work)
        t16c = work / 't16c.jed'
        out = compare('--sequential', t16c, t16c, code=2)
        assert 'P12 is indeterminate' in out, out
        out = compare('--sequential', '-i', '12', t16c, t16c, code=2)
        assert 'indeterminate output at P17' in out and 'Step 0:' in out, out
        out = compare('--sequential', '-i', '12,17,18', t16c, t16c)
        assert 'Outputs compared: 2 (ignored: P12, P17, P18)' in out, out
        assert 'Equivalent:' in out, out

    print(f'{checks} ignored-pin checks passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
