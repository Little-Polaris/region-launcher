"""Measure outside LAN transfers with a live ChatGPT process in the candidate job."""
from contextlib import contextmanager
import configparser
import hashlib
import json
import os
from pathlib import Path
import sys
from datetime import datetime

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_outside import close, member, open_job, service_state
from measure_transfer import lan


@contextmanager
def live_chat(app, state):
    for pid in state["sessions"]:
        session = psutil.Process(pid)
        if Path(session.exe()) != app / "RegionSession.exe":
            continue
        args = session.cmdline()
        if len(args) != 3 or args[1] != "--run":
            continue
        cfg = configparser.ConfigParser(interpolation=None)
        cfg.read(args[2], encoding="utf-16")
        name = cfg["session"]["Job"]
        job = open_job(4, False, name)
        if not job:
            continue
        try:
            for proc in psutil.process_iter(["name"]):
                if (proc.info["name"] or "").lower() != "chatgpt.exe":
                    continue
                try:
                    found = member(proc.pid, job)
                except (OSError, psutil.NoSuchProcess):
                    continue
                if found:
                    yield job, proc, name
                    return
        finally:
            close(job)
    raise RuntimeError("No active ChatGPT in the matching launcher session")


def run(app, manifest, output, preflight=False):
    state = service_state()
    with live_chat(app, state) as (job, chat, name):
        if preflight:
            print("Found live ChatGPT", chat.pid, "tester inside:", member(os.getpid(), job))
            return
        def outside(pid):
            if not chat.is_running() or not member(chat.pid, job) or member(pid, job):
                raise RuntimeError("Process group no longer matches")
        outside(os.getpid())
        expected = json.loads(manifest.read_text(encoding="utf-8-sig"))["files"]
        for filename, digest in expected.items():
            installed = Path(os.environ["ProgramFiles"]) / "RegionLauncherNetwork" / filename
            if hashlib.sha256(installed.read_bytes()).hexdigest().lower() != digest.lower():
                raise RuntimeError("Installed package differs: " + filename)
        tools = Path(__file__).resolve().parents[2] / "build/verification-outside-throughput"
        output.mkdir(parents=True, exist_ok=True)
        path = output / ("chat-lan-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json")
        record = dict(backend=expected, job=name, chat=chat.pid, tester=os.getpid(), service=state, samples=[])
        for proto, reverse in [("tcp", False), ("tcp", True), ("udp", False), ("udp", True)]:
            row = dict(protocol=proto, reverse=reverse)
            record["samples"].append(row)
            try:
                outside(os.getpid())
                row["result"] = lan(tools, "debian_l", "192.168.211.3", proto == "udp", reverse, outside)
                outside(os.getpid())
                if service_state() != state:
                    raise RuntimeError("Service or session changed during measurement")
            except Exception as exc:
                row["error"] = repr(exc)
                raise
            finally:
                temp = path.with_suffix(".tmp")
                temp.write_text(json.dumps(record, indent=2), encoding="utf-8")
                temp.replace(path)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:4]), preflight=sys.argv[4:] == ["--preflight"])
