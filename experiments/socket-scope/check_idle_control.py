"""Measure the same Windows host with its socket-guard service running idle."""
import hashlib
import http.client
import json
import os
from datetime import datetime
from pathlib import Path
import socket
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_outside import service_state
from measure_transfer import lan


def upload():
    endpoint = "172.66.0.218"
    conn = http.client.HTTPSConnection("speed.cloudflare.com", timeout=12)
    conn._create_connection = lambda *args, **kwargs: socket.create_connection((endpoint, 443), timeout=12)
    payload = os.urandom(8 * 1024 * 1024)
    result = {"local_written": 0}
    start = time.monotonic()
    stage = "connect"
    try:
        conn.connect()
        result["peer"] = conn.sock.getpeername()[0]
        result["source"] = conn.sock.getsockname()[0]
        stage = "headers"
        conn.putrequest("POST", "/__up")
        conn.putheader("Content-Length", str(len(payload)))
        conn.putheader("Content-Type", "application/octet-stream")
        conn.endheaders()
        stage = "body"
        for pos in range(0, len(payload), 65536):
            if time.monotonic() - start > 40:
                raise TimeoutError("overall timeout")
            chunk = payload[pos:pos + 65536]
            conn.send(chunk)
            result["local_written"] += len(chunk)
        stage = "response"
        response = conn.getresponse()
        response.read()
        result.update(status=response.status, colo=response.getheader("cf-ray", "").split("-")[-1])
    except OSError as exc:
        result.update(stage=stage, error=repr(exc))
    finally:
        conn.close()
    result["elapsed"] = time.monotonic() - start
    return result


def require_idle(expected=None):
    state = service_state()
    if state["sessions"] or state["workers"]:
        raise RuntimeError("Launcher session still active")
    if expected and state != expected:
        raise RuntimeError("Backend changed during comparison")
    return state


def run(folder):
    tools = Path(__file__).resolve().parents[2] / "build/verification-outside-throughput"
    manifest = tools / "socket-worker/candidate/install/package/manifest.json"
    expected = json.loads(manifest.read_text(encoding="utf-8-sig"))["files"]
    for name, digest in expected.items():
        file = Path(os.environ["ProgramFiles"]) / "RegionLauncherNetwork" / name
        if hashlib.sha256(file.read_bytes()).hexdigest().lower() != digest.lower():
            raise RuntimeError(f"Different backend installed: {name}")
    idle = require_idle()
    data = {"backend": expected, "idle": idle, "samples": []}
    path = folder / ("idle-control-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json")
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("udp", "https", "https", "udp"):
        row = {"test": name, "start": datetime.now().isoformat()}
        data["samples"].append(row)
        try:
            require_idle(idle)
            print(name, flush=True)
            row["result"] = upload() if name == "https" else lan(tools, "debian_l", "192.168.211.3", True, False)
            require_idle(idle)
        except Exception as exc:
            row["error"] = repr(exc)
        finally:
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            tmp.replace(path)
    print(path)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
