"""Check the distributable, not the live app folder, for required service files and leaks."""
import argparse
import hashlib
import json
import struct
import zipfile
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('archive', type=Path)
args = parser.parse_args()
with zipfile.ZipFile(args.archive) as archive:
    names = archive.namelist()
    for required in (
        'app/RegionLauncher.exe', 'app/RegionLauncher.dll',
        'app/RegionLauncher.deps.json', 'app/RegionLauncher.runtimeconfig.json',
        'app/coreclr.dll', 'app/hostfxr.dll', 'app/hostpolicy.dll', 'app/System.Windows.Forms.dll',
        'app/PresentationFramework.dll', 'app/YamlDotNet.dll', 'app/licenses/YamlDotNet-MIT.txt',
        'app/AntdUI.dll', 'app/licenses/AntdUI-Apache-2.0.txt',
        'app/proxy/mihomo.exe', 'app/proxy/LICENSE', 'docs/quick-start.md',
        'docs/validation-lifecycle-20261109.md',
        'docs/proxy-settings.md',
        'docs/subscriptions.md',
        'docs/applications.md',
        'docs/connectivity.md',
        'app/RegionSession.exe', 'app/RegionHook.dll', 'install/request_install.ps1',
        'app/RegionHook32.dll', 'app/RegionInject32.exe', 'app/RegionInject64.exe',
        'install/package/install_service.ps1', 'install/package/RegionNetworkService.exe',
        'install/package/ProxyBridgeCore.dll', 'install/package/WinDivert.dll',
        'install/package/WinDivert64.sys', '安装或更新后台服务.cmd', '卸载后台服务.cmd',
    ):
        assert required in names, f'Missing runtime dependency: {required}'
    assert archive.testzip() is None, 'Corrupt ZIP member'
    assert 'CHANGELOG.md' in names and 'LICENSE' in names, 'Missing public release documentation'
    assert 'docs/launcher.png' not in names, 'Local UI test screenshot included'
    source_docs = {p.name for p in (Path(__file__).resolve().parents[1] / 'docs').glob('*.md')}
    assert {n[5:] for n in names if n.startswith('docs/') and not n.endswith('/')} == source_docs | {'build-commit.txt'}, 'Unexpected documentation payload'
    for filename, machine in [('RegionHook.dll', 0x8664), ('RegionHook32.dll', 0x14c),
                              ('RegionInject64.exe', 0x8664), ('RegionInject32.exe', 0x14c),
                              ('RegionProbe32.exe', 0x14c), ('DnsProbe32.exe', 0x14c)]:
        image = archive.read('app/'+filename)
        pe = struct.unpack_from('<I', image, 0x3c)[0]
        assert image[pe:pe+4] == b'PE\0\0' and struct.unpack_from('<H', image, pe+4)[0] == machine, filename
    assert not any('/data/' in '/'+name or '/private/' in '/'+name or name.endswith('/proxy.json') for name in names), 'Private runtime configuration included'
    manifest = json.loads(archive.read('install/package/manifest.json'))
    for name, expected in manifest['files'].items():
        assert hashlib.sha256(archive.read('install/package/'+name)).hexdigest().upper() == expected, name
    for line in archive.read('SHA256SUMS.txt').decode('utf-8-sig').splitlines():
        digest, name = line.split('  ', 1)
        assert hashlib.sha256(archive.read(name)).hexdigest() == digest, name
print('PASS: packaged client, service installer, backend hashes; no private runtime configuration')
