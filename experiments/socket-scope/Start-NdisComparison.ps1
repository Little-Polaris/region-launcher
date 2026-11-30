param([Parameter(Mandatory)][string]$ResultDirectory, [ValidateSet('restore','probe')][string]$Worker)
$ErrorActionPreference = 'Stop'
if ($Worker) {
    "Started $(Get-Date -Format o)" | Set-Content "$ResultDirectory/$Worker-start.txt"
    try {
        if ($Worker -eq 'restore') {
            & "$PSScriptRoot/Restore-TestAdapter.ps1" -InterfaceGuid '2445bf8f-048d-4b1b-a828-bbdd4955e14d' -ResultDirectory $ResultDirectory
        } else {
            & "$PSScriptRoot/Compare-NdisPolling.ps1"
            'complete' | Set-Content "$ResultDirectory/test-ended.txt"
        }
    } catch {
        $_.Exception.Message | Set-Content "$ResultDirectory/$Worker-error.txt"
        if ($Worker -eq 'probe') { 'failed' | Set-Content "$ResultDirectory/test-ended.txt" }
        exit 1
    }
    return
}
$id = 'RL-Ndis-' + (Split-Path -Leaf $ResultDirectory)
$win = "$env:SystemRoot/System32/WindowsPowerShell/v1.0/powershell.exe"
$registered = @()
try {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    if (!([Security.Principal.WindowsPrincipal]$identity).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Administrator token required' }
    $user = New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType Interactive -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 12) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    foreach ($kind in 'restore','probe') {
        $argsText = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "{0}" -ResultDirectory "{1}" -Worker {2}' -f $PSCommandPath,$ResultDirectory,$kind
        $action = New-ScheduledTaskAction -Execute $win -Argument $argsText
        $name = "$id-$kind"
        Register-ScheduledTask -TaskName $name -Action $action -Principal $user -Settings $settings | Out-Null
        $registered += $name
    }
    Start-ScheduledTask -TaskName "$id-restore"
    for ($i = 0; $i -lt 60; $i++) {
        if (Test-Path "$ResultDirectory/armed.txt") { break }
        if (Test-Path "$ResultDirectory/restore-error.txt") { throw (Get-Content "$ResultDirectory/restore-error.txt" -Raw) }
        Start-Sleep -Seconds 1
    }
    if (!(Test-Path "$ResultDirectory/armed.txt") -or (Get-ScheduledTask -TaskName "$id-restore").State -ne 'Running') { throw 'Recovery task not armed' }
    Start-ScheduledTask -TaskName "$id-probe"
    Start-Sleep -Seconds 4
    while (@($registered | Where-Object { (Get-ScheduledTask -TaskName $_).State -eq 'Running' }).Count) { Start-Sleep -Seconds 3 }
} catch {
    $_.Exception.Message | Set-Content "$ResultDirectory/bootstrap-error.txt"
    throw
} finally {
    foreach ($name in $registered) {
        if ((Get-ScheduledTask -TaskName $name).State -ne 'Running') {
            Unregister-ScheduledTask -TaskName $name -Confirm:$false
        }
    }
}
