param([Parameter(Mandatory)][string]$ResultDirectory)
$ErrorActionPreference = 'Stop'
$id = 'RL-Ndis-' + (Split-Path -Leaf $ResultDirectory)
$win = "$env:SystemRoot/System32/WindowsPowerShell/v1.0/powershell.exe"
$registered = @()
try {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    if (!([Security.Principal.WindowsPrincipal]$identity).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Administrator token required' }
    $user = New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType Interactive -RunLevel Highest
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 12) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $watch = "& '$PSScriptRoot/Restore-TestAdapter.ps1' -InterfaceGuid '2445bf8f-048d-4b1b-a828-bbdd4955e14d' -ResultDirectory '$ResultDirectory'"
    $test = "try { & '$PSScriptRoot/Compare-NdisPolling.ps1'; 'complete' | Set-Content '$ResultDirectory/test-ended.txt' } catch { " + '$_.Exception.Message' + " | Set-Content '$ResultDirectory/error.txt'; 'failed' | Set-Content '$ResultDirectory/test-ended.txt'; exit 1 }"
    foreach ($entry in @(@('restore',$watch),@('probe',$test))) {
        $command = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($entry[1]))
        $action = New-ScheduledTaskAction -Execute $win -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -EncodedCommand $command"
        $name = "$id-$($entry[0])"
        Register-ScheduledTask -TaskName $name -Action $action -Principal $user -Settings $settings | Out-Null
        $registered += $name
    }
    Start-ScheduledTask -TaskName "$id-restore"
    for ($i = 0; $i -lt 30; $i++) {
        if (Test-Path "$ResultDirectory/armed.txt") { break }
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
