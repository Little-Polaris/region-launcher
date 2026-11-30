param([switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot/../../../..").Path
$tools = Join-Path $root 'work/region-launcher/build/verification-outside-throughput'
$python = (Get-Command python.exe).Source
$clientIP = '192.168.211.209'
$nic = Get-NetAdapter -InterfaceIndex (Get-NetIPAddress -IPAddress $clientIP).InterfaceIndex
if ($nic.InterfaceDescription -ne 'Red Hat VirtIO Ethernet Adapter') { throw 'Unexpected adapter' }
$key = '*NdisPoll'
function ReadMode {
    [string](Get-NetAdapterAdvancedProperty -Name $nic.Name -RegistryKeyword $key).RegistryValue[0]
}
function WaitForAddress {
    $end = (Get-Date).AddSeconds(65)
    do {
        $ip = Get-NetIPAddress -InterfaceIndex $nic.ifIndex -IPAddress $clientIP -ErrorAction SilentlyContinue
        if ($ip.AddressState -eq 'Preferred' -and (Get-NetAdapter -InterfaceIndex $nic.ifIndex).Status -eq 'Up') { return }
        Start-Sleep -Seconds 1
    } while ((Get-Date) -lt $end)
    throw 'The expected adapter address did not return'
}
function Sample($label) {
    if (Get-Process RegionLauncher,RegionSession -ErrorAction SilentlyContinue) { throw 'Launcher is active' }
    $result = & $python -c "import json,sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);from measure_transfer import lan;r=lan(Path(sys.argv[2]),'debian_l','192.168.211.3',True,False);assert 'local 192.168.211.209 port' in r['client'];print(json.dumps(r))" $PSScriptRoot $tools
    if ($LASTEXITCODE) { throw "Receiver measurement failed: $label" }
    $result | Set-Content -LiteralPath (Join-Path $out "$label.json")
}
$original = ReadMode
if ($original -ne '1') { throw "Expected the normal polling setting to be 1, found $original" }
WaitForAddress
if (!(Test-Path "$tools/ssh/known_hosts") -or !(Test-Path "$tools/iperf2/iperf-2.2.2-win64.exe")) { throw 'Missing fixture' }
if ($CheckOnly) { Write-Output "READY adapter=$($nic.InterfaceGuid) polling=$original"; return }
$out = Join-Path $root ('outputs/lan-udp-test/ndis-poll-' + (Get-Date -Format yyyyMMdd-HHmmss))
New-Item -Path $out -ItemType Directory -ErrorAction Stop | Out-Null
Sample 'enabled-before'
try {
    Set-NetAdapterAdvancedProperty -Name $nic.Name -RegistryKeyword $key -RegistryValue '0'
    WaitForAddress
    if ((ReadMode) -ne '0') { throw 'Polling change not applied' }
    Sample 'disabled-1'
    Sample 'disabled-2'
} finally {
    Set-NetAdapterAdvancedProperty -Name $nic.Name -RegistryKeyword $key -RegistryValue $original
    WaitForAddress
    if ((ReadMode) -ne $original) { throw 'Polling restoration failed' }
    "Restored $key=$original on $($nic.InterfaceGuid)" | Set-Content -LiteralPath "$out/restore.txt"
}
Sample 'enabled-after'
