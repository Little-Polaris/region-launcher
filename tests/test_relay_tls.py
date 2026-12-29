"""Offline transparent relay checks. Build with scripts/build.ps1 -RelayTests.
Pass ProxySettings' failover-runtime.json to include the real Mihomo skip-list test."""
import json
import sys
from contextlib import contextmanager
from pathlib import Path
import socket
import subprocess
import time
from test_mihomo_ipv6 import client_hello

BUILD = Path(__file__).resolve().parents[1] / 'build'
IP = b'\x01\xc0\x00\x02\x07'
HOST = b'\x03\x0cexample.test'


def read(sock, n):
    data = bytearray()
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        assert chunk, 'unexpected end of stream'
        data.extend(chunk)
    return bytes(data)


@contextmanager
def relay(upstream, port, private=True):
    with subprocess.Popen([BUILD / 'service-bin/RelayTls.exe', str(upstream[1]),
                           str(port), str(int(private))], stdout=subprocess.PIPE,
                          creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        try:
            local = int(proc.stdout.readline())
            with socket.create_connection(('127.0.0.1', local), 4) as client:
                yield client
            assert proc.wait(5) == 0
        finally:
            if proc.poll() is None:
                proc.kill()


def expect(upstream, target, port, data):
    with upstream.accept()[0] as peer:
        peer.settimeout(4)
        assert read(peer, 3) == b'\x05\x01\x00'
        peer.sendall(b'\x05\x00')
        assert read(peer, 3) == b'\x05\x01\x00'
        assert read(peer, 1) == target[:1], 'wrong SOCKS address type'
        assert read(peer, len(target) - 1) == target[1:]
        assert read(peer, 2) == port.to_bytes(2, 'big')
        peer.sendall(b'\x05\x00\x00\x01' + bytes(6))
        assert read(peer, len(data)) == data, 'relay modified the TLS stream'
        peer.sendall(b'ok')


def check(upstream, pieces, target, port=443, private=True):
    with relay(upstream.getsockname(), port, private) as client:
        for i, piece in enumerate(pieces):
            if i:
                time.sleep(.025)
            client.sendall(piece)
        expect(upstream, target, port, b''.join(pieces))
        assert read(client, 2) == b'ok'


def check_skip_list(upstream, hello):
    # Recreate a destination whose earlier connections failed hostname detection.
    # Both the packaged engine and its mock exit are confined to loopback.
    folder = BUILD / 'verification-relay' / 'mihomo'
    folder.mkdir(exist_ok=True, parents=True)
    with socket.socket() as free:
        free.bind(('127.0.0.1', 0))
        mixed = free.getsockname()
    proxy = dict(name='RegionExit', type='socks5', server='127.0.0.1',
                 port=upstream.getsockname()[1], udp=True)
    policy = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8-sig'))
    config = {'mixed-port': mixed[1], 'mode': 'rule', 'ipv6': False, 'allow-lan': False,
              'bind-address': '127.0.0.1', 'proxies': [proxy], 'sniffer': policy['sniffer'],
              'rules': policy['rules'] + ['MATCH,REJECT']}
    path = folder / 'test.json'
    path.write_text(json.dumps(config), encoding='utf-8')
    with subprocess.Popen([BUILD / 'service-bin/proxy/mihomo.exe', '-d', folder, '-f', path],
                          stdout=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW) as engine:
        try:
            for _ in range(80):
                assert engine.poll() is None
                try:
                    with socket.create_connection(mixed, .2):
                        break
                except OSError:
                    time.sleep(.1)
            def via_engine(data, target, private):
                with relay(mixed, 443, private) as client:
                    client.sendall(data)
                    expect(upstream, target, 443, data)
                    assert read(client, 2) == b'ok'

            via_engine(hello, HOST, False)
            for _ in range(6):
                via_engine(b'not TLS' * 25, IP, True)
            via_engine(hello, IP, False)  # Old IP-only path now loses the hostname.
            via_engine(hello, HOST, True)
            print('PASS: real Mihomo after six failed sniffs: old route IP, new route domain')
        finally:
            engine.terminate()


def main():
    hello = client_hello()
    assert b'example.test' in hello
    with socket.socket() as upstream:
        upstream.bind(('127.0.0.1', 0))
        upstream.listen()
        upstream.settimeout(4)
        check(upstream, [hello], HOST)
        check(upstream, [hello[:1], hello[1:4], hello[4:70], hello[70:]], HOST, 8443)
        body = hello[5:]
        split = b''.join(hello[:3] + len(chunk).to_bytes(2, 'big') + chunk
                         for chunk in (body[:2], body[2:70], body[70:]))
        check(upstream, [split], HOST)
        check(upstream, [hello], IP, private=False)
        check(upstream, [hello], IP, port=8080)
        check(upstream, [b'not TLS'], IP)
        check(upstream, [hello[:30]], IP)
        check(upstream, [b'\x16\x03\x01\xff\xff'], IP)
        check(upstream, [hello.replace(b'example.test', b'example\0test')], IP)
        check(upstream, [hello.replace(b'example.test', b'123.45.67.89')], IP)
        check(upstream, [hello.replace(b'example.test', b'secondx.test')], b'\x03\x0csecondx.test')
        if len(sys.argv) > 1:
            check_skip_list(upstream, hello)
        print('PASS: TLS hostname, split reads/records, shared addresses, invalid names, IP fallback and byte preservation')


if __name__ == '__main__':
    main()
