"""Compare 1400-byte LAN sends with Windows UDP segmentation on the same path."""
import argparse
import base64
import ipaddress
import json
import socket
import subprocess
import time
from pathlib import Path


RECEIVER = """
import socket, time, os, sys
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)
s.bind(('192.168.211.3', 0))
s.settimeout(8)
print(s.getsockname()[1], flush=True)
count = bad = 0
while True:
    data, addr = s.recvfrom(65535)
    if addr[0] != sys.argv[1]: continue
    if data == b'end': break
    if not count: start = time.perf_counter()
    count += 1
    bad += len(data) != 1400
    last = time.perf_counter()
inode = os.fstat(s.fileno()).st_ino
with open('/proc/net/udp') as sockets:
    drops = next(int(row[-1]) for line in sockets if len(row := line.split()) > 9 and row[9] == str(inode))
print(count, bad, last - start, drops, flush=True)
"""


def sample(batch, known_hosts, source="192.168.211.209", interface=None):
    source = str(ipaddress.IPv4Address(source))
    encoded = base64.b64encode(RECEIVER.encode()).decode()
    command = ["ssh", "-b", "192.168.211.209", "-o", "BatchMode=yes", "-o",
               "ConnectTimeout=5", "-o", "StrictHostKeyChecking=yes", "-o",
               "HostKeyAlgorithms=ssh-ed25519", "-o", "GlobalKnownHostsFile=NUL",
               "-o", f"UserKnownHostsFile={known_hosts}", "debian_l",
               f"""python3 -c "import base64;exec(base64.b64decode('{encoded}'))" {source}"""]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as ctl:
        port = int(ctl.stdout.readline())
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            if interface is not None:
                # Windows IP_UNICAST_IF takes the interface index in network byte order.
                option = 31
                index = interface.to_bytes(4, "big")
                sender.setsockopt(socket.IPPROTO_IP, option, index)
                if sender.getsockopt(socket.IPPROTO_IP, option) != interface:
                    raise RuntimeError("UDP interface selection failed")
            sender.bind((source, 0))
            sender.connect(("192.168.211.3", port))
            if batch > 1:
                sender.setsockopt(socket.IPPROTO_UDP, 2, 1400)  # UDP_SEND_MSG_SIZE
            payload = bytes(batch * 1400)
            sent = 0
            start = time.perf_counter()
            while time.perf_counter() - start < 4:
                if sender.send(payload) != len(payload):
                    raise RuntimeError("Short UDP send")
                sent += batch
                while time.perf_counter() - start < sent * 11200 / 1.2e9:
                    pass
            elapsed = time.perf_counter() - start
            time.sleep(0.15)
            for _ in range(3):
                sender.send(b"end")
        count, bad, duration, drops = ctl.stdout.readline().split()
        if ctl.wait(timeout=10) or int(bad) or int(count) > sent:
            raise RuntimeError("Invalid receiver report")
        return dict(batch=batch, source=source, interface=interface, sent=sent, received=int(count), invalid_sizes=int(bad), socket_drops=int(drops),
                    sender_mbps=round(sent * 0.0112 / elapsed, 1),
                    receiver_mbps=round(int(count) * 0.0112 / float(duration), 1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("known_hosts", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--source", type=ipaddress.IPv4Address, default="192.168.211.209")
    parser.add_argument("--interface", type=int)
    parser.add_argument("--single-packet", action="store_true")
    args = parser.parse_args()
    with args.output.open("x", encoding="utf-8") as log:
        for batch in ((1,) if args.single_packet else (1, 16, 16, 1)):
            result = sample(batch, args.known_hosts, args.source, args.interface)
            print(json.dumps(result), file=log, flush=True)
