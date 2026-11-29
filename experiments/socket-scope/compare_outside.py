"""Compare outside transfers with the socket guard idle and serving a live session."""
import ctypes
from ctypes import wintypes
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import os
import re
from pathlib import Path
import secrets
import socket
import struct
import subprocess
import sys
import tempfile
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_session import receive
from measure_transfer import lan, public_upload


def api(name, result, *args):
    fn = getattr(ctypes.WinDLL("kernel32", use_last_error=True), name)
    fn.argtypes, fn.restype = args, result
    return fn


close = api("CloseHandle", wintypes.BOOL, wintypes.HANDLE)
open_job = api("OpenJobObjectW", wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
open_process = api("OpenProcess", wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
in_job = api("IsProcessInJob", wintypes.BOOL, wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL))


def member(pid, job):
    handle = open_process(0x1000, False, pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        answer = wintypes.BOOL()
        if not in_job(handle, job, ctypes.byref(answer)):
            raise ctypes.WinError(ctypes.get_last_error())
        return bool(answer.value)
    finally:
        close(handle)


def service_state():
    cmd = """$ErrorActionPreference='Stop'
$s=Get-CimInstance Win32_Service -Filter "Name='RegionLauncherNetwork'"
if ($s.State -ne 'Running') { throw 'Network service is not running' }
@{service=[int]$s.ProcessId; sessions=@((Get-Process RegionSession -ErrorAction SilentlyContinue).Id | Where-Object {$_}); workers=@((Get-Process RegionNetworkService -ErrorAction SilentlyContinue).Id | Where-Object {$_ -and $_ -ne $s.ProcessId})} | ConvertTo-Json -Compress"""
    return json.loads(subprocess.check_output(["powershell.exe", "-NoProfile", "-Command", cmd], text=True, timeout=20))


def echo_child():
    with socket.socket() as stream:
        stream.connect(("192.0.2.1", 443))
        stream.sendall(struct.pack("!I", os.getpid()))
        while True:
            token = stream.recv(32)
            if not token:
                return
            stream.sendall(token)


@contextmanager
def managed(app):
    name = "Local\\RegionLauncher." + uuid.uuid4().hex
    with tempfile.TemporaryDirectory() as temp, socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(40)
        args = subprocess.list2cmdline(["-I", str(Path(__file__).resolve()), "--echo"])
        ini = Path(temp) / "session.ini"
        ini.write_text(f"[session]\nJob={name}\nOwnerPid={os.getpid()}\nApplication={sys.executable}\n"
                       f"Arguments={args}\nProxyHost=127.0.0.1\nProxyPort={listener.getsockname()[1]}\n"
                       "Locale=en-US\nRegion=US\nGeo=244\nTimeZone=Pacific Standard Time\nAutoDst=1\n", encoding="utf-16")
        with subprocess.Popen([app / "RegionSession.exe", "--run", ini], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT) as session:
            try:
                conn, _ = listener.accept()
                with conn:
                    conn.settimeout(8)
                    if receive(conn, 3) != bytes.fromhex("050100"):
                        raise RuntimeError("Unexpected SOCKS greeting")
                    conn.sendall(bytes.fromhex("0500"))
                    if receive(conn, 10) != bytes.fromhex("05010001c000020101bb"):
                        raise RuntimeError("Unexpected SOCKS destination")
                    conn.sendall(bytes.fromhex("050000017f0000010000"))
                    child, = struct.unpack("!I", receive(conn, 4))
                    job = open_job(4, False, name)
                    if not job:
                        raise ctypes.WinError(ctypes.get_last_error())
                    try:
                        def verify(pid):
                            token = secrets.token_bytes(32)
                            conn.sendall(token)
                            if receive(conn, 32) != token or not member(child, job) or member(pid, job):
                                raise RuntimeError(f"Managed connection or outside PID {pid} failed verification")
                        verify(os.getpid())
                        yield session.pid, verify
                    finally:
                        close(job)
            finally:
                # Setting only this fixture's stop event also handles a startup timeout.
                open_event = api("OpenEventW", wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
                event = open_event(2, False, name + ".stop")
                if event:
                    api("SetEvent", wintypes.BOOL, wintypes.HANDLE)(event)
                    close(event)
                try:
                    log = session.communicate(timeout=16)[0]
                except subprocess.TimeoutExpired:
                    session.kill()
                    log = session.communicate()[0]
                if session.returncode:
                    print(log.decode(errors="replace"), file=sys.stderr)


def compare(package, results):
    results.mkdir(parents=True, exist_ok=True)
    receipt = results / ("outside-pair-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json")
    data = {"samples": []}

    def save():
        staging = receipt.with_suffix(".tmp")
        staging.write_text(json.dumps(data, indent=2), encoding="utf-8")
        staging.replace(receipt)

    try:
        manifest = json.loads((package / "install/package/manifest.json").read_text(encoding="utf-8-sig"))
        for name, digest in manifest["files"].items():
            installed = Path(os.environ["ProgramFiles"]) / "RegionLauncherNetwork" / name
            if hashlib.sha256(installed.read_bytes()).hexdigest().upper() != digest.upper():
                raise RuntimeError(f"Different backend installed: {name}")
        data["backend"] = manifest["files"]
        idle = service_state()
        if idle["sessions"] or idle["workers"]:
            raise RuntimeError("Idle baseline requires no active Region Launcher session")

        def phase(label, session=None, verify=None):
            for test in ("tcp-upload", "tcp-download", "udp-upload", "udp-download", "https-upload"):
                row = {"phase": label, "test": test, "start": datetime.now().isoformat()}
                data["samples"].append(row)
                save()
                print(label, test, flush=True)
                for side in ("before", "after"):
                    state = row[side] = service_state()
                    expected = [session] if session else []
                    if (state["service"] != idle["service"] or state["sessions"] != expected
                            or len(state["workers"]) != len(expected)):
                        raise RuntimeError(f"Service/session changed: {state}")
                    if verify:
                        verify(os.getpid())
                    if side == "before":
                        try:
                            if test == "https-upload":
                                row["result"] = public_upload(8 * 1024 * 1024)
                            else:
                                row["result"] = lan(package.parents[1], "debian_l", "192.168.211.3",
                                                    test.startswith("udp"), test.endswith("download"), verify)
                                if re.search(r"\blocal 127\.", row["result"]["client"]):
                                    raise RuntimeError("iperf reported a loopback source for the Debian transfer")
                                row["above_900_mbps"] = row["result"]["receiver_mbps"] > 900
                        except Exception as exc:
                            row["error"] = repr(exc)
                save()
        phase("idle")
        with managed(package / "app") as (pid, verify):
            phase("active", pid, verify)
        active_lan = [r for r in data["samples"] if r["phase"] == "active" and r["test"] != "https-upload"]
        data["active_lan_all_above_900_mbps"] = all(r.get("above_900_mbps", False) for r in active_lan)
    except Exception as exc:
        data["error"] = repr(exc)
    finally:
        save()
        print(receipt, data.get("error", ""), flush=True)
    return int("error" in data or any("error" in row for row in data["samples"]))


if __name__ == "__main__":
    if sys.argv[1:] == ["--echo"]:
        echo_child()
    else:
        sys.exit(compare(*map(Path, sys.argv[1:])))
