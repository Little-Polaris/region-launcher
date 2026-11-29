"""Exercise backpressure, sustained duplex traffic, and idle broker streams."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import socket
import struct
import subprocess
import sys
import threading
import time


def duplex(stream, reader, outgoing, incoming):
    def send_blocks():
        for sequence in range(256):
            stream.sendall(bytes([outgoing, sequence]) * 16384)
        if outgoing == 1:
            stream.shutdown(socket.SHUT_WR)

    stream.settimeout(10)
    with ThreadPoolExecutor(max_workers=1) as writer:
        sent = writer.submit(send_blocks)
        for sequence in range(256):
            assert reader.read(32768) == bytes([incoming, sequence]) * 16384
            time.sleep(0.02)
        sent.result()
        if outgoing == 2:
            assert reader.read(1) == b""
            stream.shutdown(socket.SHUT_WR)
        else:
            assert reader.read(1) == b""


def client(scenario):
    if scenario == "delayed-reply":
        with open(os.environ["REGION_LAUNCHER_CONNECT_PIPE"], "r+b", buffering=0) as pipe:
            pipe.write(struct.pack("<IIHH", 2, 0, 1, 3))
            time.sleep(0.2)
            assert pipe.read(8) == bytes(8)
        return
    with socket.create_connection(("203.0.113.42", 443), timeout=5) as stream:
        if scenario == "duplex":
            with stream.makefile("rb") as reader:
                duplex(stream, reader, 1, 2)
            return
        if scenario == "idle":
            stream.settimeout(20)
            stream.sendall(b"A")
            assert stream.recv(1) == b"B"
            stream.sendall(b"C")
            stream.shutdown(socket.SHUT_WR)
            assert stream.recv(1) == b"D"
            assert stream.recv(1) == b""
            return
        def flood():
            try:
                stream.sendall(bytes(32 * 1024 * 1024))
            except OSError:
                pass
        threading.Thread(target=flood, daemon=True).start()
        stream.settimeout(4)
        assert stream.recv(1) == b"K"


def verify(harness, hook, scenario):
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8192)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(8)
        args = subprocess.list2cmdline([str(Path(__file__).resolve()), "--client", scenario])
        with subprocess.Popen([harness, hook, sys.executable, args, str(listener.getsockname()[1])]) as probe:
            if scenario == "delayed-reply":
                assert probe.wait(timeout=8) == 0
                return
            with listener.accept()[0] as stream, stream.makefile("rb") as reader:
                stream.settimeout(5)
                assert reader.read(3) == bytes([5, 1, 0])
                stream.sendall(bytes([5, 0]))
                assert reader.read(10) == bytes([5, 1, 0, 1, 203, 0, 113, 42, 1, 187])
                stream.sendall(bytes([5, 0, 0, 1, 127, 0, 0, 1, 0, 1]))
                if scenario == "duplex":
                    duplex(stream, reader, 2, 1)
                elif scenario == "idle":
                    assert reader.read(1) == b"A"
                    time.sleep(12)
                    stream.sendall(b"B")
                    assert reader.read(1) == b"C"
                    assert reader.read(1) == b""
                    stream.sendall(b"D")
                    stream.shutdown(socket.SHUT_WR)
                else:
                    assert reader.read(1) == bytes(1)
                    time.sleep(1)
                    stream.sendall(b"K")
                assert probe.wait(timeout=8) == 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--client"]:
        client(sys.argv[2])
    else:
        for scenario in ("delayed-reply", "congested", "idle", "duplex"):
            verify(*sys.argv[1:], scenario)
            print(scenario, "passed", flush=True)
