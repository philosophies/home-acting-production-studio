#Requires -Version 5.1
<#
One-time setup on the Ryzen. Run it as your normal Windows user (not as administrator):

    powershell -ExecutionPolicy Bypass -File D:\HomeActingStudio\Install-RenderWorker.ps1

It checks that Blender 5.2 is installed and sees the RTX 2070 Super, then registers a scheduled task that starts the
render worker (Start-RenderWorker.ps1) hidden at each logon, and starts it now. It opens no network ports: the ROG
hands over jobs through the existing D share. Remove with:  -Uninstall
#>
param([switch]$Uninstall)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$name = 'Studio Render Worker'

if ($Uninstall) {
 Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
 Unregister-ScheduledTask -TaskName $name -Confirm:$false
 Write-Host 'Render worker removed.'
 return
}
if (([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
 throw 'Run this as your normal Windows user, not as administrator.'
}

$blender = Get-ChildItem -Path "$env:ProgramFiles\Blender Foundation\Blender 5.*\blender.exe" -ErrorAction SilentlyContinue |
 Sort-Object FullName -Descending | Select-Object -First 1
if (-not $blender) {
 Write-Host 'Blender 5.2 is not installed. Install the same version as the ROG (5.2 LTS) from'
 Write-Host '  https://www.blender.org/download/lts/5-2/   (Windows installer, default folder)'
 Write-Host 'then run this script again.'
 return
}
Write-Host "Blender: $($blender.FullName)"
$probe = & $blender.FullName -b --factory-startup --python-expr "import bpy;p=bpy.context.preferences.addons['cycles'].preferences;p.compute_device_type='OPTIX';p.get_devices();print('VPDEV',[d.name for d in p.devices if d.type=='OPTIX'])" 2>&1 |
 Select-String 'VPDEV'
Write-Host "OptiX devices: $probe"
if ("$probe" -notmatch 'NVIDIA') { Write-Warning 'Blender does not see the NVIDIA GPU through OptiX; renders will fall back to CUDA or CPU. Update the NVIDIA driver.' }

$worker = Join-Path $PSScriptRoot 'Start-RenderWorker.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$worker`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) `
 -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings `
 -Description 'Renders Blender sets for the Home Acting and Production Studio pipeline (jobs from the ROG via render-queue).' -Force | Out-Null
Start-ScheduledTask -TaskName $name
Start-Sleep -Seconds 5
$beat = Join-Path $PSScriptRoot 'render-queue\worker.json'
if (Test-Path $beat) { Write-Host "Worker running: $(Get-Content $beat -Raw)" } else { Write-Warning "Worker did not start; run $worker by hand to see the error." }
