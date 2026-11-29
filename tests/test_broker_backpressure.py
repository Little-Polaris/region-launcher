"""Check that a congested upload cannot block responses on the same broker stream."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time


def client():
    with socket.create_connection(("203.0.113.42", 443), timeout=5) as stream:
        def flood():
            try:
                stream.sendall(bytes(32 * 1024 * 1024))
            except OSError:
                pass
        threading.Thread(target=flood, daemon=True).start()
        stream.settimeout(4)
        assert stream.recv(1) == b"K"


def verify(harness, hook):
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8192)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(8)
        args = subprocess.list2cmdline([str(Path(__file__).resolve()), "--client"])
        with subprocess.Popen([harness, hook, sys.executable, args, str(listener.getsockname()[1])]) as probe:
            with listener.accept()[0] as stream, stream.makefile("rb") as reader:
                stream.settimeout(5)
                assert reader.read(3) == bytes([5, 1, 0])
                stream.sendall(bytes([5, 0]))
                assert reader.read(10) == bytes([5, 1, 0, 1, 203, 0, 113, 42, 1, 187])
                stream.sendall(bytes([5, 0, 0, 1, 127, 0, 0, 1, 0, 1]))
                assert reader.read(1) == bytes(1)
                time.sleep(1)
                stream.sendall(b"K")
                assert probe.wait(timeout=8) == 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--client"]:
        client()
    else:
        verify(*sys.argv[1:])
