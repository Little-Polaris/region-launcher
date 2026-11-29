param([switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
$workspace = (Resolve-Path (Join-Path $PSScriptRoot '../../../..')).Path
$base = Join-Path $workspace 'outputs/lan-udp-test'
$sender = (Resolve-Path (Join-Path $base 'portable/bin/iperf.exe')).Path
$wpr = (Get-Command wpr.exe).Source
function AssertIdle {
    $service = Get-CimInstance Win32_Service -Filter "Name='RegionLauncherNetwork'"
    if ($service.State -ne 'Running') { throw 'Expected the installed network service to remain running.' }
    if (Get-Process RegionSession,RegionLauncher -ErrorAction SilentlyContinue) { throw 'Exit Region Launcher from the tray first.' }
    if (Get-Process RegionNetworkService | Where-Object Id -ne $service.ProcessId) { throw 'Network worker is still running.' }
}
if ($CheckOnly) { Write-Output "Located $sender and $wpr"; return }
AssertIdle
$out = New-Item -ItemType Directory -Path (Join-Path $base ('idle-cpu-' + (Get-Date -Format yyyyMMdd-HHmmss)))
$report = Join-Path $out.FullName 'upload.txt'
$instance = 'RegionLauncherIdleUDP'
& $wpr -start CPU -instancename $instance
if ($LASTEXITCODE) { throw 'CPU recording could not start.' }
try {
    $probe = Start-Process $sender -ArgumentList @('-c','192.168.211.3','-B','192.168.211.209','-p','50178','-u','-b','1200M','-l','1400','-t','6','-f','m','-o',('"' + $report + '"')) -PassThru -WindowStyle Hidden
    $probe.Id | Set-Content (Join-Path $out.FullName 'sender.pid')
    if (!$probe.WaitForExit(20000)) { $probe.Kill(); throw 'Sender timed out.' }
    AssertIdle
    if ($probe.ExitCode -or !(Select-String -LiteralPath $report -SimpleMatch 'Server Report:' -Quiet)) { throw 'Missing Debian receiver report.' }
} finally {
    & $wpr -stop (Join-Path $out.FullName 'udp.etl') -instancename $instance
    if ($LASTEXITCODE) { throw 'Unable to save CPU trace.' }
}
Get-Content $report -Tail 5
Write-Output "DONE: $($out.FullName)"
