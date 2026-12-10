#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""-str NAME=VALUE: the same fit as -str NAME VALUE, for any name length.

The name is the text before the first '=' and the value the text after the
last one.  Names of 12 or more characters (Cascade_Logic, Foldback_Logic,
open_collector) must reach the fitter unchanged: the command echoed on line
4 of the report, the option's value in the report and the JEDEC file are
the same as with the two-word form.  Soft_Buffer (11 characters) is the
control.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

# One output with 12 product terms: wide enough to need the cascade.
ROWS = []
for k in range(12):
    bits = ['-'] * 8
    for j in range(4):
        bits[(k + j) % 8] = '1' if (k >> j) & 1 else '0'
    ROWS.append(''.join(bits) + ' 1')
DESIGN = ('.i 8\n.o 1\n.type f\n.ilb a b c d e f g h\n.ob q\n'
          f'.p {len(ROWS)}\n' + '\n'.join(ROWS) + '\n.e\n')

# name, value, the report line with the option's value or None, and
# whether the fuse map differs from the fit without the option.  Cascade
# logic and open collector outputs are off by default in both modes,
# foldback logic only in the extended mode.
CASES = (
    ('Cascade_Logic', 'ON', ' Cascade_logic =  on', False),
    ('Cascade_Logic', 'OFF', ' Cascade_logic = OFF', False),
    ('Foldback_Logic', 'ON', ' Foldback_logic =  on', False),
    ('open_collector', 'ON', ' Open_collector = ON', True),
    ('Soft_Buffer', 'ON', None, False),
)


def main():
    tool = str(Path(sys.argv[1]).resolve())
    checks = 0
    with tempfile.TemporaryDirectory(prefix='fit150x-strategy-equals-') as tmp:
        root = Path(tmp)
        empty = root / 'empty'
        empty.mkdir()

        def fit(mode, *strategy):
            nonlocal checks
            work = root / str(checks)
            checks += 1
            work.mkdir()
            (work / 'design.tt2').write_text(DESIGN)
            env = dict(os.environ, FITTERDIR=str(empty), LINCUPL_FIT150X_MODE=mode,
                       SOURCE_DATE_EPOCH='1700000000', TZ='UTC')
            command = [tool, '-i', 'design.tt2', '-dev', 'P1504C44']
            for words in strategy:
                command += ['-str', *words]
            result = subprocess.run(command, cwd=work, capture_output=True, text=True,
                                    timeout=60, env=env)
            output = result.stdout + result.stderr
            assert 'runtime error:' not in output and 'Sanitizer' not in output, output
            assert result.returncode == 0, (command, output)
            assert 'Design fits successfully' in output, output
            report = [line for line in (work / 'design.fit').read_text().splitlines()
                      if 'completed in' not in line]
            return report, (work / 'design.jed').read_bytes()

        for mode in ('legacy', 'extended'):
            plain_report, plain_jed = fit(mode)
            assert ' Cascade_logic = OFF' in plain_report, mode
            assert ' Open_collector = OFF' in plain_report, mode
            for name, value, shown, fuses_differ in CASES:
                joined_report, joined_jed = fit(mode, (f'{name}={value}',))
                split_report, split_jed = fit(mode, (name, value))
                assert joined_report == split_report, (mode, name, value)
                assert joined_jed == split_jed, (mode, name, value)
                if mode == 'legacy':
                    assert joined_report[3] == (
                        f'fit1504 -i design.tt2 -dev P1504C44 -{name} {value}'), joined_report[3]
                else:
                    assert f'-{name} {value}' in joined_report, joined_report[:12]
                if shown is not None:
                    assert shown in joined_report, (mode, name, value)
                assert (joined_jed != plain_jed) == fuses_differ, (mode, name, value)

            # several options and an argument with more than one '='
            joined_report, joined_jed = fit(mode, ('JTAG=ON',), ('Cascade_Logic=ON',),
                                            ('Foldback_Logic=x=ON',))
            split_report, split_jed = fit(mode, ('JTAG', 'ON'), ('Cascade_Logic', 'ON'),
                                          ('Foldback_Logic', 'ON'))
            assert joined_report == split_report, mode
            assert joined_jed == split_jed, mode
            assert ' Cascade_logic =  on' in joined_report, mode
            assert ' Foldback_logic =  on' in joined_report, mode

    print(f'PASS: -str NAME=VALUE matches -str NAME VALUE in {checks} fits')


if __name__ == '__main__':
    main()
