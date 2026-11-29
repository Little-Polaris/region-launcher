"""Measure a tray-exit UDP upload with simultaneous sender and hypervisor CPU samples."""

import base64
import json
import subprocess
import sys
import time
import traceback
from pathlib import Path

import psutil

BASE = Path(__file__).resolve().parents[4] / "outputs" / "lan-udp-test"
SSH = ["ssh", "-nT", "-b", "192.168.211.209", "-oBatchMode=yes",
       "-oConnectTimeout=4", "-oStrictHostKeyChecking=yes", "pve_l"]
REMOTE = """
import json, time
from pathlib import Path
pid = Path('/var/run/qemu-server/101.pid').read_text().strip()
tasks = []
for proc in Path('/proc').glob('[0-9]*'):
    try:
        if (proc/'comm').read_text().strip() == 'vhost-'+pid:
            tasks.append(proc)
    except FileNotFoundError:
        pass
tasks.extend(p for p in Path('/proc',pid,'task').iterdir()
             if (p/'comm').read_text().startswith('CPU '))
for _ in range(24):
    print(json.dumps({p.name: [(p/'comm').read_text().strip(),
                              *(map(int,(p/'schedstat').read_text().split()))]
                      for p in tasks}),flush=True)
    time.sleep(.5)
"""


def idle():
    service = psutil.win_service_get("RegionLauncherNetwork").as_dict()
    names = {p.pid: p.info["name"].lower() for p in psutil.process_iter(["name"])
             if p.info["name"]}
    return (service["status"] == "running"
            and names.get(service["pid"]) == "regionnetworkservice.exe"
            and not any(name in {"regionlauncher.exe", "regionsession.exe",
                                 "regionnetworkservice.exe"}
                        for pid, name in names.items() if pid != service["pid"]))


def measure(out):
    sender = BASE / "portable/bin/iperf.exe"
    assert sender.is_file()
    subprocess.run([*SSH, "test -r /var/run/qemu-server/101.pid"], check=True, timeout=8)
    status = out / "status.txt"
    status.write_text("READY")
    deadline = time.monotonic() + 3600
    while time.monotonic() < deadline:
        if idle():
            time.sleep(3)
            if idle():
                break
        time.sleep(1)
    else:
        raise TimeoutError("Launcher remained active")
    code = base64.b64encode(REMOTE.encode()).decode()
    command = f"""python3 -u -c "import base64;exec(base64.b64decode('{code}'))" """
    report = out / "upload.txt"
    samples = out / "samples.jsonl"
    with subprocess.Popen([*SSH, command], stdout=subprocess.PIPE, text=True) as host:
        probe = None
        try:
            with samples.open("w") as log:
                for index, line in enumerate(host.stdout):
                    record = {"time": time.monotonic(), "host": json.loads(line)}
                    if index == 3:
                        probe = psutil.Popen([str(sender), "-c", "192.168.211.3", "-B",
                            "192.168.211.209", "-p", "50178", "-u", "-b", "1200M",
                            "-l", "1400", "-t", "6", "-f", "m", "-o", str(report)])
                    if probe and probe.poll() is None:
                        record["sender_cpu"] = list(probe.cpu_times())[:2]
                    print(json.dumps(record), file=log, flush=True)
            if host.wait(timeout=5) or not probe or probe.wait(timeout=5):
                raise RuntimeError("Sampler or sender failed")
        finally:
            if probe and probe.poll() is None:
                probe.kill()
            if host.poll() is None:
                host.kill()
    if not idle() or "Server Report:" not in report.read_text():
        raise RuntimeError("Incomplete receiver report or launcher restarted during run")
    status.write_text("DONE")


if __name__ == "__main__":
    out = BASE / sys.argv[1]
    out.mkdir(exist_ok=False)
    try:
        measure(out)
    except Exception:
        (out / "status.txt").write_text(traceback.format_exc())
        raise
