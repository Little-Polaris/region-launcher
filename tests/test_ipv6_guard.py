"""Windows live test. Run outside Region Launcher with the installed RegionSession.exe path.
Requires the matching network service. Uses local ephemeral ports only.
"""
from pathlib import Path
import os
import select
import socket
import subprocess
import sys
import tempfile
import uuid


def loopback(family, kind, protected):
    address = '::1' if family == socket.AF_INET6 else '127.0.0.1'
    block = protected and family == socket.AF_INET6
    with socket.socket(family, kind) as server, socket.socket(family, kind) as client:
        server.bind((address, 0))
        client.settimeout(2)
        if kind == socket.SOCK_STREAM:
            server.listen()
            error = client.connect_ex(server.getsockname())
            if block:
                assert error in (10013, 10047), (address, 'expected immediate refusal', error)
            else:
                assert error == 0, (address, error)
        else:
            # sendto may report success before the packet is blocked. Check the receiver.
            try:
                client.sendto(b'x', server.getsockname())
            except OSError as exc:
                if not block or exc.winerror not in (10013, 10047):
                    raise
        ready = bool(select.select([server], [], [], .3 if block else 2)[0])
        assert ready == (not block), (address, kind, protected, ready)
        if ready and kind == socket.SOCK_DGRAM:
            assert server.recv(1) == b'x'


def verify(protected):
    for family in (socket.AF_INET6, socket.AF_INET):
        for kind in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
            loopback(family, kind, protected)


if __name__ == '__main__':
    script = str(Path(__file__).resolve())
    if sys.argv[1] in ('parent', 'child'):
        assert os.getenv('REGION_LAUNCHER_NETWORK') == '1'
        if sys.argv[1] == 'parent':
            subprocess.run([sys.executable, '-I', script, 'child'], check=True, timeout=12)
        verify(True)
        print('PASS protected TCP and UDP:', sys.argv[1], flush=True)
    else:
        assert not os.getenv('REGION_LAUNCHER_NETWORK'), 'Run outside a managed group'
        verify(False)
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / 'session.ini'
            for mode in ('--network-test', '--run'):
                args = subprocess.list2cmdline(['-I', script, 'parent'])
                config.write_text(f'[session]\nJob=Local\\RegionLauncher.{uuid.uuid4().hex}\n'
                                  f'Application={sys.executable}\nArguments={args}\n'
                                  'ProxyPort=17890\nDnsAddress=127.0.0.153\n', encoding='utf-16')
                result = subprocess.run([sys.argv[1], mode, str(config)], capture_output=True, timeout=50)
                assert result.returncode == 0 and result.stdout.count(b'PASS protected') == 2, result
                print('PASS IPv6 rejected, IPv4 loopback usable for root and child:', mode)
        verify(False)
        print('PASS unmanaged IPv4 and IPv6 loopback before and after both sessions')
