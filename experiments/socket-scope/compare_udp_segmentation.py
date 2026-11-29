"""Compare 1400-byte LAN sends with Windows UDP segmentation on the same path."""
import argparse
import base64
import json
import socket
import subprocess
import time
from pathlib import Path


RECEIVER = """
import socket, time, os
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)
s.bind(('192.168.211.3', 0))
s.settimeout(8)
print(s.getsockname()[1], flush=True)
count = bad = 0
while True:
    data, addr = s.recvfrom(65535)
    if addr[0] != '192.168.211.209': continue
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


def sample(batch, known_hosts):
    encoded = base64.b64encode(RECEIVER.encode()).decode()
    command = ["ssh", "-b", "192.168.211.209", "-o", "BatchMode=yes", "-o",
               "ConnectTimeout=5", "-o", "StrictHostKeyChecking=yes", "-o",
               "HostKeyAlgorithms=ssh-ed25519", "-o", "GlobalKnownHostsFile=NUL",
               "-o", f"UserKnownHostsFile={known_hosts}", "debian_l",
               f"""python3 -c "import base64;exec(base64.b64decode('{encoded}'))" """]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as ctl:
        port = int(ctl.stdout.readline())
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            sender.bind(("192.168.211.209", 0))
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
        return dict(batch=batch, sent=sent, received=int(count), invalid_sizes=int(bad), socket_drops=int(drops),
                    sender_mbps=round(sent * 0.0112 / elapsed, 1),
                    receiver_mbps=round(int(count) * 0.0112 / float(duration), 1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("known_hosts", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.output.open("x", encoding="utf-8") as log:
        for batch in (1, 16, 16, 1):
            print(json.dumps(sample(batch, args.known_hosts)), file=log, flush=True)
