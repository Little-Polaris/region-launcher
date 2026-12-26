"""Offline Mihomo routing check. Pass mihomo.exe and ProxySettings' failover-runtime.json.
The only exit is a local SOCKS listener. No subscription or real proxy is used.
"""
import ipaddress
import json
from pathlib import Path
import select
import socket
import ssl
import subprocess
import sys
import tempfile
import time


def client_hello():
    outgoing = ssl.MemoryBIO()
    tls = ssl.create_default_context().wrap_bio(ssl.MemoryBIO(), outgoing, server_hostname='example.test')
    try:
        tls.do_handshake()
    except ssl.SSLWantReadError:
        return outgoing.read()
    raise AssertionError('expected ClientHello')


def probe(mixed, upstream, dest, port, udp=False):
    ip = ipaddress.ip_address(dest)
    target = bytes([4 if ip.version == 6 else 1]) + ip.packed + port.to_bytes(2, 'big')
    if udp:
        with socket.socket(type=socket.SOCK_DGRAM) as client:
            client.sendto(b'\x00\x00\x00' + target + b'probe', mixed)
    else:
        with socket.create_connection(mixed, 3) as client:
            client.sendall(b'\x05\x01\x00')
            assert client.recv(1) + client.recv(1) == b'\x05\x00'
            client.sendall(b'\x05\x01\x00' + target)
            try:
                client.recv(64)
                client.sendall(client_hello() if port in (443, 8443) else b'probe')
            except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                pass
            check_exit(upstream, ip, port, udp)
            return
    check_exit(upstream, ip, port, udp)


def check_exit(upstream, ip, port, udp):
    should_forward = ip.version == 4 or ip.ipv4_mapped is not None
    forwarded = bool(select.select([upstream], [], [], 3 if should_forward else .6)[0])
    assert forwarded == should_forward, (ip, port, udp, forwarded)
    if forwarded:
        with upstream.accept()[0] as peer:
            peer.settimeout(2)
            assert peer.recv(1) == b'\x05'


def main(engine, fixture):
    policy = json.loads(Path(fixture).read_text(encoding='utf-8-sig'))
    with tempfile.TemporaryDirectory() as folder, socket.socket() as upstream:
        upstream.bind(('127.0.0.1', 0))
        upstream.listen()
        with socket.socket() as free:
            free.bind(('127.0.0.1', 0))
            mixed = free.getsockname()
        proxy = dict(name='RegionExit', type='socks5', server='127.0.0.1',
                     port=upstream.getsockname()[1], udp=True)
        rules = policy['rules']
        assert rules == ['IP-CIDR6,::/0,REJECT,no-resolve', 'MATCH,RegionExit']
        config = {'mode': 'rule', 'ipv6': False, 'allow-lan': False, 'bind-address': '127.0.0.1',
                  'mixed-port': mixed[1], 'proxies': [proxy], 'sniffer': policy['sniffer'],
                  'rules': rules + ['MATCH,REJECT']}
        path = Path(folder) / 'test.json'
        path.write_text(json.dumps(config), encoding='utf-8')
        with subprocess.Popen([engine, '-d', folder, '-f', path], stdout=subprocess.DEVNULL,
                              creationflags=subprocess.CREATE_NO_WINDOW) as proc:
            try:
                for _ in range(80):
                    assert proc.poll() is None, 'Mihomo stopped before the test'
                    try:
                        with socket.create_connection(mixed, .2):
                            break
                    except OSError:
                        time.sleep(.1)
                for ip, port in [('::1', 8443), ('2001:db8::1', 443), ('fd20::1', 5000)]:
                    probe(mixed, upstream, ip, port)
                    probe(mixed, upstream, ip, port, udp=True)
                for ip in ('192.0.2.7', '::ffff:192.0.2.8'):
                    probe(mixed, upstream, ip, 443)
                    probe(mixed, upstream, ip, 5000, udp=True)
                print('PASS: native IPv6 refused before SOCKS exit; IPv4/mapped TCP, TLS and UDP routed')
            finally:
                proc.terminate()


if __name__ == '__main__':
    main(*sys.argv[1:])
