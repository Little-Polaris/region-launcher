"""Exercise the benchmark's controller on Windows without replacing its live service."""
import configparser
import ctypes
from pathlib import Path
import socket
import struct
import subprocess
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare_outside as bench


def simulate_session(ini):
    config = configparser.ConfigParser(interpolation=None)
    config.read(ini, encoding="utf-16")
    cfg = config["session"]
    w = bench.wintypes
    create = bench.api("CreateJobObjectW", w.HANDLE, w.LPVOID, w.LPCWSTR)
    assign = bench.api("AssignProcessToJobObject", w.BOOL, w.HANDLE, w.HANDLE)
    job = create(None, cfg["Job"])
    if not job or not assign(job, bench.api("GetCurrentProcess", w.HANDLE)()):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        with socket.create_connection(("127.0.0.1", cfg.getint("ProxyPort"))) as conn:
            conn.sendall(bytes.fromhex("050100"))
            assert bench.receive(conn, 2) == bytes.fromhex("0500")
            conn.sendall(bytes.fromhex("05010001c000020101bb"))
            bench.receive(conn, 10)
            conn.sendall(struct.pack("!I", bench.os.getpid()))
            while data := conn.recv(32):
                conn.sendall(data)
    finally:
        bench.close(job)


def test_controller():
    popen = subprocess.Popen
    def start(args, **kw):
        assert Path(args[0]).name == "RegionSession.exe"
        return popen([sys.executable, "-I", __file__, "--simulate", args[-1]], **kw)
    with patch.object(subprocess, "Popen", start), bench.managed(Path.cwd()) as (pid, verify):
        verify(bench.os.getpid())
        try:
            verify(pid)
        except RuntimeError:
            return
        raise AssertionError("Controller accepted its managed process as an outside process")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--simulate"]:
        simulate_session(sys.argv[2])
    else:
        test_controller()
        print("External PID accepted and managed PID rejected over the live loopback fixture")
