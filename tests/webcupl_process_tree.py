# SPDX-License-Identifier: BSD-2-Clause
"""Stopping a native build must also stop its fitter and descendants."""
import http.client
import json
import os
from pathlib import Path
import signal
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import parse_qs, urlsplit

binary = Path(sys.argv[1]).resolve()
fixture = Path(sys.argv[2]).resolve()
windows = os.name == 'nt'
handles = []
if windows:
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.TerminateProcess.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL


def wait_for(predicate, message, timeout=10):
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

    shutil.copy2(fixture, tools / ('cupl.exe' if windows else 'cupl'))
    proc = subprocess.Popen(
        [str(binary), '--no-browser', '--tools', str(tools), str(root)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if windows else 0)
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
            connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=10)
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
            (root / 'release').unlink(missing_ok=True)
            for role in ('compiler', 'child', 'grandchild'):
                (root / (role + '.started')).unlink(missing_ok=True)
            request('/api/run', {'source': 'slow.pld', 'action': 'build'})
            wait_for(lambda: all((root / (role + '.started')).exists() and
                                 (root / (role + '.started')).stat().st_size > 0
                                 for role in ('compiler', 'child', 'grandchild')),
                     'Fitter descendants did not start')
            if windows:
                for role in ('compiler', 'child', 'grandchild'):
                    pid = int((root / (role + '.started')).read_text())
                    # Keep handles open to detect exits without racing PID reuse.
                    handle = kernel.OpenProcess(0x100001, False, pid)  # SYNCHRONIZE | PROCESS_TERMINATE
                    assert handle, ctypes.WinError(ctypes.get_last_error())
                    handles.append(handle)

        def stopped_tree():
            if windows:
                wait_for(lambda: all(kernel.WaitForSingleObject(handle, 0) == 0
                                     for handle in handles),
                         'A cancelled Windows process is still running')
            (root / 'release').touch()
            time.sleep(.3)
            for role in ('compiler', 'child', 'grandchild'):
                assert not (root / (role + '.jed')).exists(), f'Cancelled {role} kept writing files'

        slow_build()
        request('/api/stop', {})
        wait_for(lambda: not request('/api/job')['running'], 'Cancelled job did not finish')
        job = request('/api/job')
        assert job['cancelled'] and job['exitCode'] == -1, job
        assert 'Could not terminate' not in job['output'], job
        request('/api/run', {'source': 'fresh.pld', 'action': 'build'})
        wait_for(lambda: not request('/api/job')['running'], 'Following build did not finish')
        assert request('/api/job')['exitCode'] == 0
        stopped_tree()
        assert (root / 'fresh.jed').read_text() == 'fresh build result'

        slow_build()
        proc.send_signal(signal.CTRL_BREAK_EVENT if windows else signal.SIGTERM)
        proc.communicate(timeout=5)
        assert proc.returncode == 0, 'Server did not shut down cleanly'
        stopped_tree()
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
        if windows:
            for handle in handles:
                if kernel.WaitForSingleObject(handle, 0) != 0:
                    kernel.TerminateProcess(handle, 1)
                    kernel.WaitForSingleObject(handle, 3000)
                kernel.CloseHandle(handle)
        else:
            for marker in ('compiler.started', 'child.started', 'grandchild.started'):
                if not (root / marker).exists():
                    continue
                try:
                    os.kill(int((root / marker).read_text()), signal.SIGKILL)
                except ProcessLookupError:
                    pass
