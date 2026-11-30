"""Collect receiver rates for one Windows/Debian flow and an HTTPS upload."""
import http.client
import ipaddress
import os
import re
import secrets
import subprocess
import threading
import time


def lan(tools, host, address, udp, reverse, observe_client=None):
    port = str(49152 + secrets.randbelow(8000))
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "-o", "ConnectionAttempts=2", "-o",
           "StrictHostKeyChecking=yes", "-o", "HostKeyAlgorithms=ssh-ed25519",
           "-o", "GlobalKnownHostsFile=NUL", "-o",
           "UserKnownHostsFile=" + str(tools / "ssh/known_hosts"), host]
    address = str(ipaddress.IPv4Address(address))
    server = ('timeout 20 stdbuf -oL "$HOME/.cache/region-launcher-tests/iperf2/package/usr/bin/iperf"'
              + (" -u" if udp else "") + f" -s -B {address} -p {port} -f m")
    ready = threading.Event()
    lines = []
    with subprocess.Popen(ssh + [server], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors="replace") as peer:
        def collect():
            for line in peer.stdout:
                lines.append(line)
                if f"port {port}" in line and "Server listening" in line:
                    ready.set()
        reader = threading.Thread(target=collect)
        reader.start()
        try:
            if not ready.wait(9):
                raise RuntimeError("Debian listener did not start: " + "".join(lines)[-400:])
            args = [tools / "iperf2/iperf-2.2.2-win64.exe", "-c", address, "-p", port,
                    "-t", "6", "-f", "m"]
            if udp:
                args += ["-u", "-b", "1200M", "-l", "1400"]
            if reverse:
                args.append("--reverse")
                if udp:
                    args += ["-i", "1"]
            with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as client:
                try:
                    if observe_client:
                        observe_client(client.pid)
                    output, errors = client.communicate(timeout=15)
                    if client.returncode:
                        raise RuntimeError(f"iperf exited {client.returncode}: {output} {errors}")
                finally:
                    if client.poll() is None:
                        client.kill()
            peer.wait(timeout=22)
        finally:
            if peer.poll() is None:
                peer.kill()
            reader.join(5)
    remote = "".join(lines)
    receiver = output if reverse else remote
    rates = re.findall(r"\]\s*0\.0+\s*-\s*([\d.]+)\s+sec\s+[\d.]+\s+\w+Bytes\s+([\d.]+) Mbits/sec", receiver)
    full = [(float(duration), float(rate)) for duration, rate in rates if float(duration) >= 5]
    if len(full) != 1:
        raise ValueError("No unique receiver summary: " + receiver[-1000:])
    # iperf2 can include its shutdown wait in a reverse UDP receiver summary.
    if udp and reverse and abs(full[0][0] - 6) > 0.25:
        raise ValueError(f"Receiver interval {full[0][0]}s differs from the 6s UDP test:\n{receiver}")
    return {"receiver_seconds": full[0][0], "receiver_mbps": full[0][1],
            "client": output, "client_pid": client.pid, "debian": remote}


def public_upload(size=16 * 1024 * 1024):
    payload = os.urandom(size)
    conn = http.client.HTTPSConnection("speed.cloudflare.com", timeout=45)
    peer = "unknown"
    sent = 0
    stage = "connect"
    attempt = time.monotonic()
    try:
        conn.connect()
        peer = conn.sock.getpeername()[0]
        start = time.monotonic()
        stage = "headers"
        conn.putrequest("POST", "/__up")
        conn.putheader("Content-Type", "application/octet-stream")
        conn.putheader("Content-Length", str(size))
        conn.endheaders()
        stage = "body"
        view = memoryview(payload)
        while sent < size:
            remaining = 120 - (time.monotonic() - attempt)
            if remaining <= 0:
                raise TimeoutError("Upload deadline exceeded")
            conn.sock.settimeout(min(45, remaining))
            chunk = view[sent:sent + 65536]
            conn.send(chunk)
            sent += len(chunk)
        stage = "response"
        response = conn.getresponse()
        response.read()
        elapsed = time.monotonic() - start
        if response.status != 200:
            raise ValueError(f"Upload returned HTTP {response.status}")
        return {"bytes": size, "seconds": elapsed, "mbps": 8 * size / elapsed / 1e6,
                "peer": peer, "colo": response.getheader("cf-ray", "").split("-")[-1]}
    except OSError as exc:
        raise RuntimeError(f"HTTPS {stage} failed at {peer} after {time.monotonic()-attempt:.1f}s; "
                           f"completed local writes {sent}/{size} bytes: {exc}") from exc
    finally:
        conn.close()
