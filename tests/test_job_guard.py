"""Run with the compiled JobGuardTest.exe path. No real proxy or service needed."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request
import urllib.error

if sys.argv[1] == 'parent':
    subprocess.run([sys.executable, '-I', __file__, 'leaf'], check=True, timeout=8)
elif sys.argv[1] == 'leaf':
    assert os.environ['HTTPS_PROXY'].startswith('http://127.0.0.1:')
    try:
        urllib.request.urlopen('https://job-guard.invalid/', timeout=4)
        raise AssertionError('expected synthetic proxy rejection')
    except urllib.error.URLError as e:
        assert '403' in str(e), e
    time.sleep(.4)
else:
    assert 'REGION_LAUNCHER_NETWORK' not in os.environ, 'Run outside an existing launcher session'
    with socket.socket() as server:
        server.bind(('127.0.0.1', 0))
        server.listen()
        server.settimeout(8)
        env = dict(os.environ, HTTPS_PROXY='http://127.0.0.1:1', NO_PROXY='*')
        with subprocess.Popen([sys.argv[1], str(server.getsockname()[1]), sys.executable,
                               str(Path(__file__).resolve())], env=env) as test:
            conn, _ = server.accept()
            with conn:
                conn.settimeout(3)
                assert conn.makefile('rb').readline().startswith(b'CONNECT job-guard.invalid:443 ')
                conn.sendall(b'HTTP/1.1 403 Test\r\nConnection: close\r\n\r\n')
            assert test.wait(12) == 0
    print('PASS unhooked HTTPS CONNECT reached session proxy on dynamic port')
