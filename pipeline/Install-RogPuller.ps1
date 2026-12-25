#Requires -Version 5.1
<#
Installs the ROG puller (rog_puller.py) as a sign-in task for the current user, on the ROG. No admin needed.

  powershell -ExecutionPolicy Bypass -File Install-RogPuller.ps1            install (or update) and start it now
  powershell -ExecutionPolicy Bypass -File Install-RogPuller.ps1 -Remove    remove the task and stop the puller

The puller itself decides when to work (plugged in, 10 idle minutes, nothing full-screen), so the task just keeps it
running: it starts at sign-in, runs without a window, and restarts if it stops.

It also disables the old "Home Acting and Production Studio Overnight Worker" task (11 PM daily). That task only started ComfyUI
and never fetched work; the puller starts ComfyUI itself when a job needs it. The old task is disabled, not
deleted: Enable-ScheduledTask -TaskName "Home Acting and Production Studio Overnight Worker" brings it back.
#>
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$name = 'Home Acting and Production Studio ROG Puller'
$old = 'Home Acting and Production Studio Overnight Worker'
$here = $PSScriptRoot
$pyw = Join-Path (Split-Path $here) 'tools\eval-venv\Scripts\pythonw.exe'
$script = Join-Path $here 'rog_puller.py'

function Stop-Puller {
 Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
  Where-Object { $_.CommandLine -like '*rog_puller.py*' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

if ($Remove) {
 Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
 Stop-Puller
 Write-Host "Removed '$name'. (The old overnight task stays disabled; enable it again with Enable-ScheduledTask if wanted.)"
 return
}
if (-not (Test-Path $pyw)) { throw "pythonw not found at $pyw" }
$me = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute $pyw -Argument "`"$script`"" -WorkingDirectory $here
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $me
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) `
 -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive -RunLevel Limited
Stop-Puller
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
 -Description 'Runs heavy Home Acting and Production Studio jobs from the Ryzen queue when the ROG is plugged in and idle (pipeline\rog_puller.py).' -Force | Out-Null
Start-ScheduledTask -TaskName $name
Write-Host "Installed and started '$name'. Log: $(Split-Path $here)\Logs\rog-puller.log"

$t = Get-ScheduledTask -TaskName $old -ErrorAction SilentlyContinue
if ($t -and $t.State -ne 'Disabled') {
 try {
  Disable-ScheduledTask -TaskName $old -ErrorAction Stop | Out-Null
  Write-Host "Disabled the old '$old' task (11 PM ComfyUI start). Enable-ScheduledTask brings it back."
 } catch {
  # it was registered from an elevated window, so only an admin can disable it. Harmless if left: when its
  # ComfyUI is running, the puller simply uses it.
  Write-Host "The old '$old' task needs an admin to disable it. In Terminal (Admin):"
  Write-Host "  Disable-ScheduledTask -TaskName '$old'"
 }
}
