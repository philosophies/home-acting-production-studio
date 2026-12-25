#Requires -Version 5.1
<#
Home Acting and Production Studio render worker (runs on the Ryzen, started at logon by Install-RenderWorker.ps1).

The ROG drops job files into render-queue\jobs\ over the D share. This worker takes one at a time and leaves the
result in render-queue\done\ for the ROG to collect. It writes a heartbeat to render-queue\worker.json every few
seconds so the ROG knows it is alive and what it is doing. Two kinds of job:

  blender  render a set script from sets\ with Blender (only the known render options are accepted)
  comfy    run a ComfyUI graph on this machine's ComfyUI. The worker starts ComfyUI (Start-StudioComfy.ps1) when
           the first such job arrives, talks to it locally, saves ComfyUI's history record for the ROG, and stops it
           again after $IdleStopMinutes without ComfyUI jobs. Inputs/outputs live in ComfyUI's own input/output
           folders, which the ROG reaches over the D share.
  gui      start ComfyUI so someone can use its page (dropped by the ROG's "Ryzen ComfyUI" shortcut).

ComfyUI listens on this machine only, unless Open-ComfyForROG.ps1 (run once as administrator) has added firewall
rules that let only the named computers in and written comfy-lan.json: then it also listens on this PC's home
address. It is not stopped for being idle while one of those computers has its page open.

Before a Blender job the worker asks ComfyUI to unload its models, so the two never fight over the 8 GB of VRAM.
#>
param(
 [string]$Root = $PSScriptRoot,     # folder holding sets\, render-queue\ and the ComfyUI runtime
 [switch]$Once,                     # process the queue once and exit (testing)
 [int]$IdleStopMinutes = 20,
 [switch]$AdoptComfy,              # set by a self-update restart: a running ComfyUI was started by the previous worker
 [switch]$HandOver                  # set by a self-update restart: wait for the previous worker to let go of the lock
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$queue = Join-Path $Root 'render-queue'
$dirs = 'jobs', 'running', 'done', 'failed' | ForEach-Object { Join-Path $queue $_ }
$dirs | ForEach-Object { New-Item -ItemType Directory -Force -Path $_ | Out-Null }
$jobs, $running, $done, $failed = $dirs

# One worker per root. A self-update starts the new worker itself, outside Task Scheduler, so the task's "don't start
# a new instance" rule can't see it: on 2026-12-18 the logon task started a second worker beside the one handed over
# at 04:49, and both polled the queue and held ComfyUI open. The lock is byte 0 of render-queue\render-worker.lock;
# Windows releases it when the process exits. A worker that can't get it exits before it touches the queue.
function Get-WorkerLock([string]$folder, [int]$waitSeconds) {
 $path = Join-Path $folder 'render-worker.lock'
 $t = Get-Date
 while ($true) {
  $h = [IO.File]::Open($path, 'OpenOrCreate', 'ReadWrite', 'ReadWrite')
  try { $h.Lock(0, 1); return $h }
  catch {
   $h.Dispose()
   if (($_.Exception.GetBaseException().HResult -band 65535) -ne 33) { throw }   # 33: another process holds it
  }
  if (((Get-Date) - $t).TotalSeconds -ge $waitSeconds) { return $null }
  Start-Sleep -Milliseconds 500
 }
}
# a self-update hands over first and then exits, so the new worker waits for that; any other start gives up at once
$script:workerLock = Get-WorkerLock $queue $(if ($HandOver -or $AdoptComfy) { 60 } else { 0 })
if (-not $script:workerLock) {
 try { Add-Content -LiteralPath (Join-Path $queue 'worker-errors.log') -Value "$(Get-Date -Format o) another render worker already runs for $Root; this one (pid $PID) exits" } catch {}
 exit 0
}
$sets = Join-Path $Root 'sets'
$beat = Join-Path $queue 'worker.json'

function Find-Blender {
 if ($env:VP_BLENDER -and (Test-Path -LiteralPath $env:VP_BLENDER)) { return $env:VP_BLENDER }
 $hits = @(Get-ChildItem -Path "$env:ProgramFiles\Blender Foundation\Blender 5.*\blender.exe" -ErrorAction SilentlyContinue |
  Sort-Object FullName -Descending)
 if ($hits.Count) { return $hits[0].FullName }
 return $null
}
$blender = Find-Blender
$gpu = (Get-CimInstance Win32_VideoController | Where-Object Name -like '*NVIDIA*' | Select-Object -First 1).Name

# ---------------------------------------------------------------- ComfyUI
# The worker starts its own ComfyUI (same install as Start-StudioComfy.ps1) with ComfyUI's default dynamic VRAM
# management, listening on this machine only. The launcher's "Server" role adds --lowvram --disable-dynamic-vram,
# which puts text encoders - and BiRefNet, which borrows their device - on the CPU: the asset step's matte then took
# ~14 s per frame (measured 2026-12-10). If a launcher-started ComfyUI is already running, the worker uses that.
$comfyCfgPath = Join-Path $Root 'comfy-runtime.json'
$cc = $null
$comfyUrls = @()
if (Test-Path -LiteralPath $comfyCfgPath) {
 $cc = Get-Content -LiteralPath $comfyCfgPath -Raw | ConvertFrom-Json
 $comfyUrls = @("http://127.0.0.1:$($cc.Port)", "http://$($cc.Bind):$($cc.Port)") | Select-Object -Unique
}
$lan = $null                        # set by Open-ComfyForROG.ps1 after it made the firewall rules
$lanPath = Join-Path $Root 'comfy-lan.json'
function Read-Lan {
 $script:lan = $null
 if (Test-Path -LiteralPath $lanPath) {
  try { $l = Get-Content -LiteralPath $lanPath -Raw | ConvertFrom-Json; if ($l.Bind -match '^\d{1,3}(\.\d{1,3}){3}$') { $script:lan = $l } } catch {}
 }
}
Read-Lan
$script:comfyBase = $null            # URL of the ComfyUI in use
$script:comfyStartedByMe = $null     # the python process, when this worker started ComfyUI
$script:lastComfyJob = Get-Date
$script:adopted = [bool]$AdoptComfy

function Test-Comfy {
 foreach ($u in $comfyUrls) {
  try { Invoke-RestMethod -Uri "$u/system_stats" -TimeoutSec 3 | Out-Null; $script:comfyBase = $u; return $true } catch {}
 }
 return $false
}

function Test-ComfyLan {
 if (-not $script:lan) { return $true }
 try { Invoke-RestMethod -Uri "http://$($script:lan.Bind):$($cc.Port)/system_stats" -TimeoutSec 3 | Out-Null; return $true } catch { return $false }
}

function Get-OwnAddresses {
 $own = @('127.0.0.1', '::1')
 try { $own += @(Get-NetIPAddress -ErrorAction Stop | ForEach-Object { $_.IPAddress -replace '%\d+$', '' }) } catch {}
 if ($script:lan) { $own += [string]$script:lan.Bind }
 if ($cc -and $cc.PSObject.Properties['Bind']) { $own += [string]$cc.Bind }
 return $own
}

function Test-ComfyInUse {
 # someone's ComfyUI page is open: its websocket stays connected from another computer. Connections from this PC's
 # own addresses don't count: the worker also reaches ComfyUI through the home address, and on 2026-12-18 those
 # kept-alive connections made ComfyUI look in use, so it was never stopped for being idle.
 if (-not $cc) { return $false }
 $own = Get-OwnAddresses
 return [bool](Get-NetTCPConnection -LocalPort $cc.Port -State Established -ErrorAction SilentlyContinue |
  Where-Object { ([string]$_.RemoteAddress -replace '^::ffff:', '') -notin $own })
}

function Start-Comfy([string]$id) {
 Read-Lan
 if ((Test-Comfy) -and -not (Test-ComfyLan) -and ($script:comfyStartedByMe -or $script:adopted)) {
  Stop-ComfyIfMine      # ours, but started before the home-network setting: start it again listening there too
  Start-Sleep -Seconds 3
 }
 if (Test-Comfy) { return }
 if (-not $cc) { throw "no ComfyUI runtime config at $comfyCfgPath" }
 $python = Join-Path $cc.Directory 'python_embeded\python.exe'
 $logs = Join-Path $Root 'Logs'
 New-Item -ItemType Directory -Force -Path $logs | Out-Null
 $stem = Join-Path $logs ("comfy-worker-{0}" -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
 $listen = if ($script:lan) { "127.0.0.1,$($script:lan.Bind)" } else { '127.0.0.1' }
 # --disable-pinned-memory: otherwise ComfyUI page-locks 40% of RAM (6.5 GB of this PC's 16 GB). The 2026-12-14 stress
 # test showed free RAM at 7 MB and the model files being paged back in from the D: hard disk (same fix as the ROG).
 # Measured again 2026-12-18 with the models on the C: SSD: pinning made Wan takes 104-139 s but held free RAM near
 # 2 GB (lowest 1.3 GB) with nothing else running.
 # --fast-disk: load weights straight from the model files instead of staging them through RAM. ComfyUI only turns it
 # on by itself for drives it recognises as fast NVMe; this PC's C: is a SATA SSD. Same Wan takes: 132-138 s against
 # 145-151 s, with 5 GB of RAM still free. Keep every model this PC uses on C: (Move-RyzenModels.ps1): a model left
 # on the D: hard disk would be read from the hard disk while it runs.
 $args3 = @('-s', 'ComfyUI\main.py', '--listen', $listen, '--port', "$($cc.Port)", '--disable-all-custom-nodes', '--offline',
  '--disable-pinned-memory', '--fast-disk')
 $script:comfyStartedByMe = Start-Process -FilePath $python -ArgumentList $args3 -WorkingDirectory $cc.Directory `
  -WindowStyle Hidden -PassThru -RedirectStandardOutput "$stem.stdout.log" -RedirectStandardError "$stem.stderr.log"
 $t = Get-Date
 while (-not (Test-Comfy)) {
  if ($script:comfyStartedByMe.HasExited) { throw "ComfyUI exited during start-up; see $stem.stderr.log" }
  if (((Get-Date) - $t).TotalSeconds -gt 240) { throw 'ComfyUI did not come up within 4 minutes' }
  Write-Beat 'busy' $id 'starting ComfyUI'
  Start-Sleep -Seconds 3
 }
}

function Stop-ComfyIfMine {
 if ($script:comfyStartedByMe) {
  Stop-Process -Id $script:comfyStartedByMe.Id -Force -ErrorAction SilentlyContinue
 } elseif ($script:adopted -and $cc) {
  # started by the previous worker before a self-update: stop whatever listens on the port
  Get-NetTCPConnection -LocalPort $cc.Port -State Listen -ErrorAction SilentlyContinue |
   ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
 }
 $script:comfyStartedByMe = $null
 $script:adopted = $false
}

function Clear-ComfyVram {
 if (Test-Comfy) {
  try { Invoke-RestMethod -Uri "$($script:comfyBase)/free" -Method Post -ContentType 'application/json' `
   -Body '{"unload_models": true, "free_memory": true}' -TimeoutSec 10 | Out-Null } catch {}
 }
}

# ---------------------------------------------------------------- heartbeat
function Write-Beat([string]$state, [string]$job = '', [string]$note = '') {
 $o = [ordered]@{ host = $env:COMPUTERNAME; state = $state; job = $job; note = $note; comfy_lan = [bool]$script:lan
  time = (Get-Date).ToUniversalTime().ToString('o'); blender = $blender; gpu = $gpu; pid = $PID
  comfy = (Test-Comfy); queued = @(Get-ChildItem -LiteralPath $jobs -Filter *.json).Count }
 # overwrite in place, sharing the file with readers: the ROG reads it over the share at any moment (a swap or a
 # plain Set-Content fails while it is open there). The ROG retries a read that lands mid-write. A heartbeat that
 # still fails is skipped; it must never stop the worker.
 try {
  $bytes = [Text.Encoding]::UTF8.GetBytes(($o | ConvertTo-Json -Compress))
  $fs = [IO.File]::Open($beat, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::Write, [IO.FileShare]::ReadWrite)
  try { $fs.SetLength(0); $fs.Write($bytes, 0, $bytes.Length) } finally { $fs.Dispose() }
 } catch {}
}

# allowed Blender options: name -> value pattern
$allowed = @{
 '--width' = '^\d{2,5}$'; '--height' = '^\d{2,5}$'; '--scale' = '^[1-4]$'; '--samples' = '^\d{1,5}$'
 '--light' = '^[a-z0-9_]{1,24}$'; '--seed' = '^\d{1,9}$'
 '--cam-height' = '^-?\d+(\.\d+)?$'; '--focal' = '^\d+(\.\d+)?$'; '--tilt' = '^-?\d+(\.\d+)?$'
 '--focus' = '^\d+(\.\d+)?$'; '--fstop' = '^\d+(\.\d+)?$'; '--exposure' = '^-?\d+(\.\d+)?$'
}

function Invoke-Blender($job, [string]$id, [string]$log) {
 if (-not $blender) { throw 'Blender 5.x is not installed on this machine' }
 if ($job.script -notmatch '^[a-z0-9_]{1,40}\.py$' -or $job.script.StartsWith('_')) { throw "bad script name $($job.script)" }
 $script = Join-Path $sets $job.script
 if (-not (Test-Path -LiteralPath $script)) { throw "no set script $script" }
 $args2 = @()
 $opts = @($job.args)
 if ($opts.Count % 2) { throw 'options must come in name/value pairs' }
 for ($i = 0; $i -lt $opts.Count; $i += 2) {
  $k = [string]$opts[$i]; $v = [string]$opts[$i + 1]
  if (-not $allowed.ContainsKey($k) -or $v -notmatch $allowed[$k]) { throw "option not allowed: $k $v" }
  $args2 += $k, $v
 }
 Clear-ComfyVram
 $png = Join-Path $done "$id.png"
 $all = @('-b', '--factory-startup', '--python', $script, '--', '--out', $png) + $args2
 $p = Start-Process -FilePath $blender -ArgumentList ($all | ForEach-Object { '"' + $_ + '"' }) -NoNewWindow -PassThru `
  -RedirectStandardOutput $log -RedirectStandardError "$log.err"
 $null = $p.Handle   # PowerShell 5.1: without this ExitCode stays empty for a process started without -Wait
 try { $p.PriorityClass = 'BelowNormal' } catch {}   # a background render: the studio's helpers get the processor first
 while (-not $p.WaitForExit(3000)) { Write-Beat 'busy' $id 'blender' }
 $p.WaitForExit()
 if ($p.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $png)) { throw "blender exit $($p.ExitCode), see $log" }
}

# The 8 GB card can refuse a step that fits on its own when an earlier job's models or cache still hold memory
# (measured 2026-12-18: masking straight after video generation, and a second masking segment straight after the
# first, while CUDA still reported 3.2 GiB free). After Clear-ComfyVram the same segment ran in 64 s. So a job that
# fails with a GPU out-of-memory error is run once more after unloading; any other error fails the job as before.
$gpuOomPattern = 'out of memory|OutOfMemoryError|Allocation on device|CUBLAS_STATUS_ALLOC_FAILED'

function Test-GpuOom([string]$historyJson, [string]$promptId) {
 try {
  $rec = ($historyJson | ConvertFrom-Json).PSObject.Properties[$promptId]
  if (-not $rec) { return $false }
  $st = $rec.Value.PSObject.Properties['status']
  if (-not $st -or -not $st.Value.PSObject.Properties['messages']) { return $false }
  foreach ($m in @($st.Value.messages)) {
   $parts = @($m)
   if ($parts.Count -lt 2 -or [string]$parts[0] -ne 'execution_error' -or -not $parts[1]) { continue }
   $msg = $parts[1].PSObject.Properties['exception_message']
   if ($msg -and [string]$msg.Value -match $gpuOomPattern) { return $true }
  }
 } catch {}
 return $false
}

function Invoke-ComfyJob([string]$id, [string]$log) {
 $body = Join-Path $running "$id.prompt"
 if (-not (Test-Path -LiteralPath $body)) { throw "missing $id.prompt" }
 $ts = Get-Date
 $wasUp = Test-Comfy
 Start-Comfy $id
 if (-not $wasUp) { Add-Content -LiteralPath $log -Value ("WORKER started ComfyUI in {0:n0} s" -f ((Get-Date) - $ts).TotalSeconds) }
 for ($attempt = 1; ; $attempt++) {
  $content = Invoke-ComfyPrompt $id $log $body
  if ($content -is [string]) { break }        # finished: history already saved
  $hist, $pidC = $content
  if ($attempt -eq 1 -and (Test-GpuOom $hist $pidC)) {
   [IO.File]::WriteAllText((Join-Path $done "$id.attempt1.history.json"), $hist)
   Add-Content -LiteralPath $log -Value 'WORKER GPU out of memory: unloaded ComfyUI models, running the job once more'
   Clear-ComfyVram
   Start-Sleep -Seconds 5                      # ComfyUI applies the unload between prompts
   continue
  }
  [IO.File]::WriteAllText((Join-Path $done "$id.history.json"), $hist)
  throw 'ComfyUI reported an error; see the history file'
 }
}

# Queue one prompt and wait for it. Returns 'done' after saving the history, or @(historyJson, promptId) on a ComfyUI
# error so the caller can decide whether to run it again.
function Invoke-ComfyPrompt([string]$id, [string]$log, [string]$body) {
 $script:lastComfyJob = Get-Date
 $r = Invoke-WebRequest -Uri "$($script:comfyBase)/prompt" -Method Post -ContentType 'application/json' -UseBasicParsing `
  -Body ([IO.File]::ReadAllBytes($body)) -TimeoutSec 180
 $pidC = ($r.Content | ConvertFrom-Json).prompt_id
 Add-Content -LiteralPath $log -Value "WORKER queued on ComfyUI as $pidC"
 $quietSince = $null
 while ($true) {
  Start-Sleep -Seconds 2
  # ComfyUI can be too busy to answer while it loads a model (the Ryzen's first matting job took over 30 s), so a
  # slow answer is waited out; only ten minutes without any answer, or ComfyUI exiting, fails the job.
  try { $h = Invoke-WebRequest -Uri "$($script:comfyBase)/history/$pidC" -UseBasicParsing -TimeoutSec 60; $quietSince = $null }
  catch {
   if (-not $quietSince) { $quietSince = Get-Date }
   if ($script:comfyStartedByMe -and $script:comfyStartedByMe.HasExited) { throw "ComfyUI exited while running the job" }
   if (((Get-Date) - $quietSince).TotalMinutes -ge 10) { throw "ComfyUI has not answered for 10 minutes: $($_.Exception.Message)" }
   Write-Beat 'busy' $id 'comfy (busy loading)'
   continue
  }
  $o = $h.Content | ConvertFrom-Json
  $rec = $o.PSObject.Properties[$pidC]
  if (-not $rec) { Write-Beat 'busy' $id 'comfy'; continue }
  $st = $rec.Value.status
  if ($st.status_str -eq 'error') { $script:lastComfyJob = Get-Date; return , @($h.Content, $pidC) }
  if ($st.completed) {
   [IO.File]::WriteAllText((Join-Path $done "$id.history.json"), $h.Content)
   $script:lastComfyJob = Get-Date
   return 'done'
  }
  Write-Beat 'busy' $id 'comfy'
 }
}

# Retry Windows sharing violations, never the render itself.
function Move-QueueRecord([string]$source, [string]$destination) {
 for ($attempt = 0; $attempt -lt 8; $attempt++) {
  try {
   [IO.File]::Move($source,$destination)
   return
  } catch {
   $reason = $_.Exception.GetBaseException()
   if (($reason.HResult -band 65535) -notin 32,33 -or $attempt -eq 7) { throw }
   Start-Sleep -Milliseconds (100 * ($attempt + 1))
  }
 }
}

function Get-StudioGpuLease($folder) {
 $handle = [IO.File]::Open((Join-Path $folder 'studio-gpu.lock'), 'OpenOrCreate', 'ReadWrite', 'ReadWrite')
 try { $handle.Lock(0,1); return $handle }
 catch {
  $handle.Dispose()
  if (($_.Exception.GetBaseException().HResult -band 65535) -ne 33) { throw }
  return $null
 }
}

function Invoke-Job([IO.FileInfo]$file) {
 $id = $file.BaseName
 if ($id -notmatch '^[A-Za-z0-9_.-]{1,100}$') { throw "bad job id $id" }
 $mine = Join-Path $running $file.Name
 try { Move-QueueRecord $file.FullName $mine } catch { return }   # someone else took it
 $prompt = Join-Path $jobs "$id.prompt"
 $log = Join-Path $done "$id.log"
 $t = Get-Date
 try {
  if (Test-Path -LiteralPath $prompt) { Move-QueueRecord $prompt (Join-Path $running "$id.prompt") }
  $job = Get-Content -LiteralPath $mine -Raw | ConvertFrom-Json
  $kind = if ($job.PSObject.Properties['type']) { $job.type } else { 'blender' }
  Write-Beat 'busy' $id $kind
  switch ($kind) {
   'blender' { Invoke-Blender $job $id $log }
   'comfy' { Invoke-ComfyJob $id $log }
   'gui' { Start-Comfy $id; $script:lastComfyJob = Get-Date; Add-Content -LiteralPath $log -Value "WORKER ComfyUI is up at $($script:comfyBase)" }
   default { throw "unknown job type $kind" }
  }
  Add-Content -LiteralPath $log -Value ("WORKER {0} done in {1:n0} s on {2}" -f $kind, ((Get-Date) - $t).TotalSeconds, $env:COMPUTERNAME)
  Move-QueueRecord $mine (Join-Path $done $file.Name)
 } catch {
  Add-Content -LiteralPath $log -Value "WORKER FAILED: $_"
  Move-QueueRecord $mine (Join-Path $failed $file.Name)
 } finally {
  Remove-Item -LiteralPath (Join-Path $running "$id.prompt") -ErrorAction SilentlyContinue
 }
}

# after a self-update, restart the ComfyUI the previous worker started: the new version may launch it differently
if ($AdoptComfy) { Stop-ComfyIfMine }

# a job left in running\ by a crash or reboot goes back in the queue
Get-ChildItem -LiteralPath $running -File | ForEach-Object { Move-Item -LiteralPath $_.FullName -Destination $jobs -Force }

$errLog = Join-Path $queue 'worker-errors.log'
$myFile = $PSCommandPath
$myStamp = (Get-Item -LiteralPath $myFile).LastWriteTimeUtc

while ($true) {
 try {
 # self-update: when the ROG deploys a new version of this script, hand over to it between jobs
 if (-not $Once -and (Get-Item -LiteralPath $myFile).LastWriteTimeUtc -ne $myStamp) {
  $a = @('-NoProfile', '-WindowStyle', 'Hidden', '-ExecutionPolicy', 'Bypass', '-File', "`"$myFile`"", '-Root', "`"$Root`"", '-HandOver')
  if ($script:comfyStartedByMe -or $script:adopted) { $a += '-AdoptComfy' }
  Start-Process -FilePath 'powershell.exe' -WindowStyle Hidden -ArgumentList $a
  Write-Beat 'restarting'
  exit 0
 }
 $next = Get-ChildItem -LiteralPath $jobs -Filter *.json | Sort-Object LastWriteTime | Select-Object -First 1
 if ($next) {
  $lease = Get-StudioGpuLease $queue
  if (!$lease) {
   Write-Beat 'busy' '' 'waiting for natural voices'
   if ($Once) { break }
   Start-Sleep -Seconds 2
   continue
  }
  try { Invoke-Job $next } finally { $lease.Dispose() }
  continue
 }
 Write-Beat 'idle'
 if ($Once) { break }
 if (($script:comfyStartedByMe -or $script:adopted) -and ((Get-Date) - $script:lastComfyJob).TotalMinutes -ge $IdleStopMinutes) {
  if (Test-ComfyInUse) { $script:lastComfyJob = Get-Date } else { Stop-ComfyIfMine }
 }
 # clean results older than 2 days so the queue folder doesn't grow forever
 Get-ChildItem -LiteralPath $done, $failed -File | Where-Object LastWriteTime -lt (Get-Date).AddDays(-2) | Remove-Item -Force -ErrorAction SilentlyContinue
 } catch {
  # nothing in the loop may stop the worker: log it and carry on
  try { Add-Content -LiteralPath $errLog -Value "$(Get-Date -Format o) $_" } catch {}
  if ($Once) { break }
 }
 Start-Sleep -Seconds 3
}
