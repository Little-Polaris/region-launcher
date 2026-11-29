"""Measure an unaffected process while a PID-only SOCKET guard is live."""
import ctypes
import json
import pathlib
import runpy
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime

HERE = pathlib.Path(__file__).resolve().parent


def main(baseline_script):
    policy = runpy.run_path(str(HERE / "check_policy.py"))
    policy["main"]()
    driver = ctypes.WinDLL(str(policy["ROOT"] / "vendor/windivert/WinDivert-2.2.2-A/x64/WinDivert.dll"),
                           use_last_error=True)
    driver.WinDivertOpen.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_short, ctypes.c_uint64]
    driver.WinDivertOpen.restype = ctypes.c_void_p
    driver.WinDivertClose.argtypes = [ctypes.c_void_p]
    with subprocess.Popen([sys.executable, "-I", "-c", "import sys; sys.stdin.read()"],
                          stdin=subprocess.PIPE) as target:
        handle = driver.WinDivertOpen(policy["guard"](target.pid), policy["SOCKET"], 0, 2 | 4)
        if handle in (None, ctypes.c_void_p(-1).value):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            with tempfile.TemporaryDirectory(prefix="region-socket-throughput-") as temp:
                work = pathlib.Path(temp)
                output = work / "results"
                output.mkdir()
                script = shutil.copy2(baseline_script, work)
                completed = subprocess.run([sys.executable, "-I", script], timeout=90)
                receipts = list(output.glob("iperf-idle-*.json"))
                if len(receipts) != 1 or target.poll() is not None:
                    raise RuntimeError("Missing unique measurement or guarded process exited")
                measurement = json.loads(receipts[0].read_text())
                if completed.returncode or "error" in measurement:
                    raise RuntimeError(measurement.get("error", "Throughput measurement failed"))
                if not all(measurement.get(k) for k in ("forward", "reverse")):
                    raise RuntimeError("Incomplete throughput receipt")
                return {"guard_pid": target.pid, "measurement": measurement}
        finally:
            driver.WinDivertClose(handle)
            target.stdin.close()


if __name__ == "__main__":
    results = pathlib.Path(sys.argv[1])
    try:
        outcome = main(pathlib.Path(sys.argv[2]))
    except Exception as error:
        outcome = {"error": str(error)}
    path = results / ("socket-only-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".json")
    path.write_text(json.dumps(outcome, indent=2), encoding="utf-8")
    print(outcome.get("error", "Done. See " + path.name))
    sys.exit(int("error" in outcome))
