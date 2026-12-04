#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Keep unmodeled ATF750C sleep behavior out of simulation results."""
import itertools
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from defects import fuses


def main():
    bindir = Path(sys.argv[1]).resolve()
    env = dict(os.environ, LINCUPL_SHARE=str(bindir.parent / 'share/lincupl'))
    env.pop('LIBCUPL', None)
    env.pop('FITTERDIR', None)
    checks = 0
    with tempfile.TemporaryDirectory(prefix='csim-750-power-') as tmp:
        root = Path(tmp)

        def run(tool, args, work, expected=0):
            nonlocal checks
            exe = bindir / (tool + ('.exe' if os.name == 'nt' else ''))
            p = subprocess.run([str(exe), *map(str, args)], cwd=work, env=env,
                               capture_output=True, text=True, timeout=30)
            checks += 1
            assert p.returncode == expected, (work.name, args, p.stdout, p.stderr)
            return p.stdout + p.stderr

        for lcc, keeper, registered in itertools.product((False, True), repeat=3):
            name = 'v750cext' + ('ppk' if keeper else '') + ('lcc' if lcc else '')
            work = root / (name + ('-reg' if registered else '-comb'))
            work.mkdir()
            clk, data, pd, output = (2, 3, 5, 27) if lcc else (1, 2, 4, 23)
            source = f'Name test; Device {name}; pin {data}=a; pin {output}=q; '
            source += f'pin {clk}=clk; q.d=a; q.ckmux=clk;' if registered else 'q=a;'
            (work / 'test.pld').write_text(source)
            run('cupl', ['-jaxm1', 'test.pld'], work)
            bits = fuses(work / 'test.jed')
            assert bits[14499:14501] == [1, int(keeper)]
            # The JEDEC path must work without source or equation metadata.
            (work / 'test.pld').unlink()
            (work / 'test.abs').unlink()

            def vectors(order, rows):
                (work / 'test.si').write_text('ORDER:' + order + ';\nVECTORS:\n' +
                                             '\n'.join(rows) + '\n')

            prefix = f'P{clk},' if registered else ''
            clock = 'C' if registered else ''
            order = prefix + f'P{data},P{pd},P{output}'
            vectors(order, [clock + '00L', clock + '10H', clock + '00L'])
            run('csim', ['-fl', 'test'], work)
            # Omitting the dedicated control means active operation.
            vectors(prefix + f'P{data},P{output}', [clock + '0L', clock + '1H'])
            run('csim', ['-fl', 'test'], work)
            vectors(order.replace(f'P{pd}', f'!P{pd}'), [clock + '01L', clock + '11H'])
            run('csim', ['-fl', 'test'], work)
            for value in ('1', 'X', 'Z'):
                vectors(order, [clock + '00L', clock + '1' + value + '*'])
                out = run('csim', ['-fl', 'test'], work, 1)
                assert f'power-down behavior is not modeled; keep P{pd} low' in out, out
            vectors(order.replace(f'P{pd}', f'!P{pd}'), [clock + '00*'])
            assert 'power-down behavior is not modeled' in run('csim', ['-fl', 'test'], work, 1)
            if not registered:
                out = run('jedcompare', ['test.jed', 'test.jed'], work, 2)
                assert '--sequential' in out or 'power-down behavior is not modeled' in out, out
            out = run('jedcompare', ['--sequential', 'test.jed', 'test.jed'], work, 2)
            assert 'power-down behavior is not modeled' in out, out

        # Without EXT, the same physical pad remains an ordinary input.
        for lcc in (False, True):
            work = root / ('normal-lcc' if lcc else 'normal-dip')
            work.mkdir()
            name, data, output = ('v750clcc', 5, 27) if lcc else ('v750c', 4, 23)
            (work / 'test.pld').write_text(
                f'Name test; Device {name}; pin {data}=a; pin {output}=q; q=a;')
            run('cupl', ['-jaxm1', 'test.pld'], work)
            assert fuses(work / 'test.jed')[14499] == 0
            (work / 'test.pld').unlink()
            (work / 'test.abs').unlink()
            (work / 'test.si').write_text(f'ORDER:P{data},P{output};\nVECTORS:\n0L\n1H\n0L\n')
            run('csim', ['-fl', 'test'], work)
            run('jedcompare', ['--sequential', 'test.jed', 'test.jed'], work)
    print(f'PASS: {checks} ATF750C active-mode and unsupported power-down checks')


if __name__ == '__main__':
    main()
