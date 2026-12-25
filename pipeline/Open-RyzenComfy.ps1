#Requires -Version 5.1
<#
Opens the Ryzen's ComfyUI page on this computer (the ROG). If ComfyUI is off - the Ryzen's render worker stops it
after 20 idle minutes - this asks the worker to start it, by dropping a "gui" job into its queue over the D share,
and waits until the page answers. The worker keeps it running while the page is open here.

Needs Open-ComfyForROG.ps1 to have been run once (as administrator) on the Ryzen.
#>
param([string]$Ryzen = 'STUDIO-HOST', [string]$Address = '192.0.2.10', [int]$Port = 8188)
$ErrorActionPreference = 'Stop'
$url = "http://${Address}:$Port"
$share = "\\$Ryzen\D\HomeActingStudio"

function Test-Page { try { Invoke-RestMethod -Uri "$url/system_stats" -TimeoutSec 3 | Out-Null; $true } catch { $false } }

if (-not (Test-Page)) {
 if (-not (Test-Path -LiteralPath "$share\comfy-lan.json")) {
  throw "The Ryzen isn't set up for this yet: on the Ryzen, run D:\HomeActingStudio\Open-ComfyForROG.ps1 as administrator."
 }
 $beat = $null
 try { $beat = Get-Content -LiteralPath "$share\render-queue\worker.json" -Raw | ConvertFrom-Json } catch {}
 if (-not $beat -or ((Get-Date).ToUniversalTime() - ([datetime]$beat.time).ToUniversalTime()).TotalMinutes -gt 2) {
  Write-Warning 'The Ryzen render worker has not checked in for a while; the studio page restarts it, or log on to the Ryzen.'
 }
 $id = 'gui-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
 $jobs = "$share\render-queue\jobs"
 '{"type": "gui"}' | Set-Content -LiteralPath "$jobs\$id.tmp" -Encoding ASCII
 Rename-Item -LiteralPath "$jobs\$id.tmp" -NewName "$id.json"      # the worker only picks up whole .json files
 Write-Host 'Starting ComfyUI on the Ryzen (up to a few minutes; it waits for any render job in progress)...'
 $t = Get-Date
 while (-not (Test-Page)) {
  if (((Get-Date) - $t).TotalMinutes -gt 15) { throw "ComfyUI did not answer at $url. Check $share\render-queue\failed\$id.json and done\$id.log." }
  Start-Sleep -Seconds 3
 }
}
Write-Host "Opening $url"
Start-Process $url
