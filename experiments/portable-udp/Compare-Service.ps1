param([Parameter(Mandatory)][string]$ToolsFolder,[Parameter(Mandatory)][string]$ResultFolder)
$ErrorActionPreference = 'Stop'
$svc = 'RegionLauncherNetwork'
$exe = Join-Path $ToolsFolder 'bin\iperf.exe'
$dest = (Get-Content -LiteralPath (Join-Path $ToolsFolder 'target.txt') -TotalCount 1)
$log = Join-Path $ResultFolder ("comparison-{0:yyyyMMdd-HHmmss}.txt" -f (Get-Date))
function Record($line) { $line | Tee-Object -FilePath $log -Append }
function Check-Idle {
    if (Get-Process -Name RegionLauncher,RegionSession -ErrorAction SilentlyContinue) { throw 'Exit Region Launcher from its tray before starting.' }
}
function Measure($phase,$expected) {
    Check-Idle
    if ((Get-Service $svc).Status -ne $expected) { throw "Unexpected service state: $phase" }
    Record "$phase $(Get-Date -Format o)"
    $report = & $exe -c $dest -p 50178 -u -b 1200M -l 1400 -t 6 -f m 2>&1
    $code = $LASTEXITCODE
    $report | ForEach-Object { Record "$_" }
    if ($code -ne 0 -or $report -match 'local 127\.' -or !($report -match 'Server Report:')) { throw 'Invalid LAN run; inspect log.' }
    Check-Idle
    if ((Get-Service $svc).Status -ne $expected) { throw 'Service state changed during measurement.' }
}
Check-Idle
if ((Get-Service $svc).Status -ne 'Running') { throw 'Initial service state must be Running.' }
Measure 'idle-before' 'Running'
try {
    Stop-Service $svc
    Measure 'stopped-1' 'Stopped'
    Measure 'stopped-2' 'Stopped'
} finally {
    Start-Service $svc
}
Measure 'idle-after' 'Running'
Record 'Finished; service restored.'

