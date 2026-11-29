"""Probe a PID-specific socket filter against one local unconnected UDP send."""
import ctypes
import json
import pathlib
import socket
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
DLL = ROOT / "vendor/windivert/WinDivert-2.2.2-A/x64/WinDivert.dll"


def send_child(port):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as baseline:
        baseline.sendto(b"baseline", ("127.0.0.1", port))
    if sys.stdin.readline().strip() != "go":
        return
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        try:
            client.sendto(b"subject", ("127.0.0.1", port))
            print("sent")
        except OSError as exc:
            print(f"error {exc.winerror}")


def probe():
    dll = ctypes.WinDLL(str(DLL), use_last_error=True)
    dll.WinDivertOpen.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_short, ctypes.c_uint64]
    dll.WinDivertOpen.restype = ctypes.c_void_p
    dll.WinDivertClose.argtypes = [ctypes.c_void_p]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.bind(("127.0.0.1", 0))
        receiver.settimeout(5)
        destination = receiver.getsockname()
        args = [sys.executable, "-I", __file__, "--child", str(destination[1])]
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
            if receiver.recv(64) != b"baseline":
                raise RuntimeError("Baseline datagram missing")
            receiver.settimeout(1)
            expression = f"event == CONNECT and processId == {child.pid} and remotePort == {destination[1]}"
            handle = dll.WinDivertOpen(expression.encode(), 3, 0, 2 | 4)
            if handle in (None, ctypes.c_void_p(-1).value):
                error = ctypes.get_last_error()
                child.communicate("", timeout=5)
                raise ctypes.WinError(error)
            try:
                outcome = child.communicate("go\n", timeout=5)[0].strip()
                if child.returncode:
                    raise RuntimeError("Probe process failed")
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as control:
                    control.sendto(b"control", destination)
                seen = []
                while True:
                    try:
                        seen.append(receiver.recv(64).decode("ascii"))
                    except socket.timeout:
                        break
                return {"baseline_received": True, "child": outcome, "subject_received": "subject" in seen,
                        "control_received": "control" in seen}
            finally:
                dll.WinDivertClose(handle)


if __name__ == "__main__":
    if sys.argv[1] == "--child":
        send_child(int(sys.argv[2]))
    else:
        try:
            result = probe()
        except Exception as error:
            result = {"error": str(error)}
        pathlib.Path(sys.argv[1]).write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(result)
        passed = (result.get("baseline_received") is True
                  and result.get("subject_received") is False
                  and result.get("control_received") is True)
        sys.exit(0 if passed else 1)
