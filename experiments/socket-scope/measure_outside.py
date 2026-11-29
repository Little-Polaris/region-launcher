"""Measure an unaffected process while a PID-only SOCKET guard is live."""
import ctypes
import json
import pathlib
import subprocess
import sys
from datetime import datetime

import runpy

HERE = pathlib.Path(__file__).resolve().parent


def main(results, baseline_script):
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
            before = set(results.glob("iperf-idle-*.json"))
            subprocess.run([sys.executable, "-I", str(baseline_script)], check=True, timeout=90)
            new = set(results.glob("iperf-idle-*.json")) - before
            if len(new) != 1 or target.poll() is not None:
                raise RuntimeError("Expected one new receipt and the same live guarded process")
            receipt = new.pop()
            measurement = json.loads(receipt.read_text())
            if "error" in measurement or not all(measurement.get(k) for k in ("forward", "reverse")):
                raise RuntimeError("Incomplete throughput receipt")
            return {"guard_pid": target.pid, "measurement": measurement, "source": receipt.name}
        finally:
            driver.WinDivertClose(handle)
            target.stdin.close()


if __name__ == "__main__":
    results = pathlib.Path(sys.argv[1])
    try:
        outcome = main(results, pathlib.Path(sys.argv[2]))
    except Exception as error:
        outcome = {"error": str(error)}
    path = results / ("socket-only-" + datetime.now().strftime("%Y%m%d-%H%M%S") + ".json")
    path.write_text(json.dumps(outcome, indent=2), encoding="utf-8")
    print(outcome.get("error", "Done. See " + path.name))
    sys.exit(int("error" in outcome))
