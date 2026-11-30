param(
    [Parameter(Mandatory)][guid]$InterfaceGuid,
    [Parameter(Mandatory)][string]$ResultDirectory,
    [switch]$CheckOnly
)
$ErrorActionPreference = 'Stop'
$ip = '192.168.211.209'
function Adapter {
    $adapter = @(Get-NetAdapter -IncludeHidden | Where-Object { $_.InterfaceGuid -and [guid]$_.InterfaceGuid -eq $InterfaceGuid })
    if ($adapter.Count -ne 1 -or $adapter[0].InterfaceDescription -ne 'Red Hat VirtIO Ethernet Adapter') {
        throw 'Cannot identify the test adapter'
    }
    $adapter[0]
}
function Connected($nic) {
    $addr = Get-NetIPAddress -InterfaceIndex $nic.ifIndex -IPAddress $ip -ErrorAction SilentlyContinue
    if ($nic.Status -ne 'Up' -or $addr.AddressState -ne 'Preferred') { return $false }
    & "$env:SystemRoot/System32/ping.exe" -4 -S $ip -n 1 -w 1000 192.168.211.3 | Out-Null
    return ($LASTEXITCODE -eq 0)
}
function Mode($nic) {
    [string](Get-NetAdapterAdvancedProperty -Name $nic.Name -RegistryKeyword '*NdisPoll').RegistryValue[0]
}
$nic = Adapter
if ((Mode $nic) -ne '1' -or !(Connected $nic)) { throw 'Baseline adapter check failed' }
if ($CheckOnly) { 'Recovery preflight passed'; return }
$ready = Join-Path $ResultDirectory 'armed.txt'
$done = Join-Path $ResultDirectory 'test-ended.txt'
$receipt = Join-Path $ResultDirectory 'recovery.txt'
'Watching' | Set-Content -LiteralPath $ready
$limit = (Get-Date).AddMinutes(5)
$lastGood = Get-Date
while ((Get-Date) -lt $limit -and !(Test-Path -LiteralPath $done)) {
    try { if (Connected (Adapter)) { $lastGood = Get-Date } } catch {}
    if (((Get-Date) - $lastGood).TotalSeconds -ge 25) { break }
    Start-Sleep -Seconds 2
}
for ($attempt = 1; $attempt -le 3; $attempt++) {
    try {
        $nic = Adapter
        if ($nic.Status -eq 'Disabled') { Enable-NetAdapter -Name $nic.Name -Confirm:$false }
        if ((Mode $nic) -ne '1') {
            Set-NetAdapterAdvancedProperty -Name $nic.Name -RegistryKeyword '*NdisPoll' -RegistryValue '1'
        } elseif (!(Connected $nic)) {
            Restart-NetAdapter -Name $nic.Name -Confirm:$false
        }
        for ($i = 0; $i -lt 15; $i++) {
            $nic = Adapter
            if ((Connected $nic) -and (Mode $nic) -eq '1') {
                "Verified $InterfaceGuid polling=1 address=$ip Debian reachable" | Set-Content -LiteralPath $receipt
                return
            }
            Start-Sleep -Seconds 2
        }
    } catch { $_.Exception.Message | Add-Content -LiteralPath $receipt }
}
throw 'Adapter recovery could not be verified'
