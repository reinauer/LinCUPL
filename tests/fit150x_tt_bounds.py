"""Check the truth-table reader's token buffer boundaries."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


tool = str(Path(sys.argv[1]).resolve())
checks = 0
with tempfile.TemporaryDirectory(prefix='fit150x-tt-bounds-') as tmp:
    root = Path(tmp)
    empty = root / 'empty'
    empty.mkdir()

    def fit(input_name='a', output_name='q', pla_type='f', error=None):
        global checks
        work = root / str(checks)
        checks += 1
        work.mkdir()
        (work / 'design.tt2').write_text(
            f'.i 1\n.o 1\n.type {pla_type}\n.ilb {input_name}\n'
            f'.ob {output_name}\n.p 1\n1 1\n.e\n')
        result = subprocess.run(
            [tool, '-i', 'design.tt2', '-ifmt', 'TT', '-dev', 'P1502C44',
             '-JTAG', 'OFF'], cwd=work, capture_output=True, text=True,
            timeout=20, env=dict(os.environ, FITTERDIR=str(empty)))
        output = result.stdout + result.stderr
        assert 'AddressSanitizer' not in output, output
        assert 'runtime error:' not in output, output
        assert 'internal error:' not in output.lower(), output
        if error is None:
            assert result.returncode == 0, output
            assert 'Design fits successfully' in output, output
            assert (work / 'design.jed').is_file(), output
        else:
            assert result.returncode > 0, (result.returncode, output)
            assert error in output, output
            assert not (work / 'design.jed').exists(), output

    for length in (254, 255):
        fit(input_name='a' * length)
        fit(output_name='q' * length)
    for length in (256, 257, 1601):
        fit(input_name='a' * length, error='Variable name is too long')
        fit(output_name='q' * length, error='Variable name is too long')
        fit(pla_type='f' * length, error='PLA type is too long')
    fit(input_name='a' * 256 + '+', error='Variable name is too long')
    fit(output_name='q' * 256 + '-', error='Variable name is too long')

print(f'fit150x truth-table token bounds: {checks} cases passed')
