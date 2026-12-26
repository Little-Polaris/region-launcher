"""Run a local SOCKS fixture in isolation, or set REGION_TEST_LIVE_SERVICE=1 for a guarded build."""
import os
from pathlib import Path
import subprocess
import tempfile
import uuid

BUILD = Path(__file__).resolve().parents[1] / 'build'
BIN = BUILD / 'service-bin'


def run_broker(app, args, port, timeout, env=None):
    if os.getenv('REGION_LAUNCHER_NETWORK'):
        raise RuntimeError('Run broker tests outside an existing Region Launcher process group')
    if os.getenv('REGION_TEST_LIVE_SERVICE') != '1':
        return subprocess.run([BUILD / 'ConnectHarness.exe', BIN / 'RegionHook.dll', app, args, str(port)],
                              capture_output=True, timeout=timeout, env=env)
    # The guarded build registers new children against the service's active job.
    # ConnectHarness owns a separate job, so use the shipping session host here.
    with tempfile.TemporaryDirectory() as folder:
        config = Path(folder) / 'session.ini'
        dns = (env if env is not None else os.environ).get('REGION_LAUNCHER_DNS_ADDRESS', '')
        # GetPrivateProfileString strips one pair of enclosing quotes.
        config.write_text(f'[session]\nJob=Local\\RegionLauncher.{uuid.uuid4().hex}\n'
                          f'Application={app}\nArguments="{args}"\nProxyPort={port}\nDnsAddress={dns}\n',
                          encoding='utf-16')
        return subprocess.run([BIN / 'RegionSession.exe', '--run', config],
                              capture_output=True, timeout=timeout + 15, env=env)
