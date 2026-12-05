# Registers the "e2a queue" scheduled task: every 15 minutes, only while you are logged on (no stored password).
# Safe to run again: it replaces any existing task of the same name.
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo ".venv\Scripts\pythonw.exe"   # pythonw: no console window every 15 minutes
$name = "e2a queue"

if (-not (Test-Path $python)) { throw "Python not found at $python; create the .venv first." }
Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue

$action = New-ScheduledTaskAction -Execute $python -Argument "-m e2a queue" -WorkingDirectory $repo
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 15)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal | Out-Null

Get-ScheduledTask -TaskName $name | Select-Object TaskName, State

# The status page with Pause/Resume on http://localhost:8765/ (this PC only), started at logon.
$web = "e2a status page"
Unregister-ScheduledTask -TaskName $web -Confirm:$false -ErrorAction SilentlyContinue
$action = New-ScheduledTaskAction -Execute $python -Argument "-m e2a serve" -WorkingDirectory $repo
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $web -Action $action -Trigger $trigger -Settings $settings -Principal $principal | Out-Null
Start-ScheduledTask -TaskName $web
Get-ScheduledTask -TaskName $web | Select-Object TaskName, State
