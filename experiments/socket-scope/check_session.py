"""Verify a scoped root and child using a loopback SOCKS server with no upstream."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import uuid
from datetime import datetime


def receive(stream, size):
    data = bytearray()
    while len(data) < size:
        part = stream.recv(size - len(data))
        if not part:
            raise EOFError("SOCKS stream closed")
        data.extend(part)
    return bytes(data)


def check(package):
    manifest = json.loads((package / "install/package/manifest.json").read_text(encoding="utf-8-sig"))
    installed = Path(os.environ["ProgramFiles"]) / "RegionLauncherNetwork"
    for name, digest in manifest["files"].items():
        if hashlib.sha256((installed / name).read_bytes()).hexdigest().upper() != digest.upper():
            raise RuntimeError("Installed backend differs from verification package: " + name)
    app = package / "app"
    result = {}
    with tempfile.TemporaryDirectory() as temp:
        for mode in ("--network", "--spawn-network"):
            challenge = secrets.token_hex(16).encode("ascii")
            errors = []
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                listener.listen(1)
                listener.settimeout(15)

                def respond():
                    try:
                        conn, _ = listener.accept()
                        with conn:
                            conn.settimeout(5)
                            if receive(conn, 3) != bytes.fromhex("050100"):
                                raise ValueError("Unexpected SOCKS greeting")
                            conn.sendall(bytes.fromhex("0500"))
                            if receive(conn, 10) != bytes.fromhex("05010001c000020101bb"):
                                raise ValueError("Expected a connection to 192.0.2.1:443")
                            conn.sendall(bytes.fromhex("050000017f0000010000"))
                            if receive(conn, 5) != b"probe":
                                raise ValueError("Unexpected probe payload")
                            conn.sendall(challenge)
                    except Exception as exc:
                        errors.append(repr(exc))

                ini = Path(temp) / "session.ini"
                ini.write_text(
                    f"[session]\nJob=Local\\RegionLauncher.{uuid.uuid4().hex}\n"
                    f"Application={app / 'RegionProbe.exe'}\nArguments={mode} 192.0.2.1 443\n"
                    f"ProxyHost=127.0.0.1\nProxyPort={listener.getsockname()[1]}\n"
                    "Locale=en-US\nRegion=US\nGeo=244\nTimeZone=Pacific Standard Time\nAutoDst=1\n",
                    encoding="utf-16",
                )
                worker = threading.Thread(target=respond, daemon=True)
                worker.start()
                proc = subprocess.run([app / "RegionSession.exe", "--run", ini],
                                      capture_output=True, timeout=35)
                worker.join(21)
                if (proc.returncode or worker.is_alive() or errors
                        or b"NETWORK=" + challenge not in proc.stdout):
                    raise RuntimeError(f"{mode}: {proc.returncode}, {errors}, "
                                       + (proc.stdout + proc.stderr).decode(errors="replace"))
                result[mode] = "received unique reply via local proxy"
    return result


if __name__ == "__main__":
    package, results = map(Path, sys.argv[1:])
    try:
        outcome = check(package)
    except Exception as exc:
        outcome = {"error": str(exc)}
    results.mkdir(parents=True, exist_ok=True)
    receipt = results / ("socket-session-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json")
    receipt.write_text(json.dumps(outcome, indent=2), encoding="utf-8")
    print(outcome, receipt)
    sys.exit(int("error" in outcome))
