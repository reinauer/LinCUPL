# SPDX-License-Identifier: BSD-2-Clause
"""Stopping a native build must also stop its fitter and descendants."""
import http.client
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
from urllib.parse import parse_qs, urlsplit

if os.name != 'posix':
    print('SKIP: executable-script process-tree fixture requires POSIX')
    sys.exit(0)

binary = Path(sys.argv[1]).resolve()


def wait_for(predicate, message, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.02)
    raise AssertionError(message)


with tempfile.TemporaryDirectory(prefix='webcupl-process-tree-') as temporary:
    directory = Path(temporary)
    root = directory / 'project'
    tools = directory / 'tools'
    root.mkdir()
    tools.mkdir()
    for name in ('slow.pld', 'fresh.pld'):
        (root / name).write_text('Name Cancel; Device g22v10;\n')

    grandchild = tools / 'grandchild.py'
    grandchild.write_text('''import os, pathlib, time
pathlib.Path('grandchild.started').write_text(str(os.getpid()))
time.sleep(1)
pathlib.Path('grandchild.jed').write_text('stale descendant result')
''')
    child = tools / 'child.py'
    child.write_text(f'''import os, pathlib, subprocess, sys, time
subprocess.Popen([sys.executable, {str(grandchild)!r}])
pathlib.Path('child.started').write_text(str(os.getpid()))
time.sleep(1)
pathlib.Path('late.jed').write_text('stale fitter result')
pathlib.Path('fresh.jed').write_text('stale fitter result')
''')
    compiler = tools / 'cupl'
    compiler.write_text(f'''#!{sys.executable}
import pathlib, subprocess, sys, time
if sys.argv[-1].endswith('fresh.pld'):
    pathlib.Path('fresh.jed').write_text('fresh build result')
else:
    subprocess.Popen([sys.executable, {str(child)!r}])
    time.sleep(20)
''')
    compiler.chmod(0o755)
    proc = subprocess.Popen(
        [str(binary), '--no-browser', '--tools', str(tools), str(root)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        address = ''
        for _ in range(3):
            line = proc.stdout.readline().strip()
            if line.startswith('http://'):
                address = line
        assert address, 'No workspace URL'
        parsed = urlsplit(address)
        token = parse_qs(parsed.fragment)['token'][0]

        def request(path, data=None):
            connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
            connection.request('GET' if data is None else 'POST', path,
                               None if data is None else json.dumps(data),
                               {'Authorization': 'Bearer ' + token,
                                'Content-Type': 'application/json'})
            response = connection.getresponse()
            status, body = response.status, json.loads(response.read())
            connection.close()
            assert status == 200, (status, body)
            return body

        def slow_build():
            for name in ('child.started', 'grandchild.started'):
                (root / name).unlink(missing_ok=True)
            request('/api/run', {'source': 'slow.pld', 'action': 'build'})
            wait_for(lambda: all((root / name).exists()
                                 for name in ('child.started', 'grandchild.started')),
                     'Fitter descendants did not start')

        slow_build()
        request('/api/stop', {})
        wait_for(lambda: not request('/api/job')['running'], 'Cancelled job did not finish')
        assert request('/api/job')['cancelled']
        request('/api/run', {'source': 'fresh.pld', 'action': 'build'})
        wait_for(lambda: not request('/api/job')['running'], 'Following build did not finish')
        assert request('/api/job')['exitCode'] == 0
        time.sleep(1.2)
        assert not (root / 'late.jed').exists(), 'Cancelled fitter kept writing files'
        assert not (root / 'grandchild.jed').exists(), 'Cancelled descendant kept writing files'
        assert (root / 'fresh.jed').read_text() == 'fresh build result'

        slow_build()
        proc.terminate()
        proc.communicate(timeout=5)
        assert proc.returncode == 0, 'Server did not shut down cleanly'
        time.sleep(1.2)
        assert not (root / 'late.jed').exists(), 'Fitter survived server shutdown'
        assert not (root / 'grandchild.jed').exists(), 'Descendant survived server shutdown'
        print('PASS: stopping a build and server shutdown terminate fitter descendants')
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        # Also clean up the fixture if an implementation regression left it alive.
        for marker in ('child.started', 'grandchild.started'):
            if (root / marker).exists():
                try:
                    os.kill(int((root / marker).read_text()), signal.SIGKILL)
                except ProcessLookupError:
                    pass
