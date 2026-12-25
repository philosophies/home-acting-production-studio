#Requires -Version 5.1
<#
Home Acting and Production Studio: Ryzen stress test (written 2026-12-14).

Run it ON THE RYZEN, in an administrator PowerShell, with the studio idle (nobody making pictures or rehearsing):

    powershell -ExecutionPolicy Bypass -File D:\HomeActingStudio\Test-RyzenStudio.ps1

It takes about 30 minutes and changes no settings. It:
  1. records the hardware and Windows setup (memory sticks and free slots, disks and their type, page file, power
     plan, graphics driver, what is running in the background, how ComfyUI was started)
  2. measures how fast the C: and D: drives read (winsat, needs administrator)
  3. runs real studio work through the studio's own paths, in phases:
       idle           nothing running, to see what Windows and the studio use at rest
       voices         prepare natural lines before other loads
       library        "make 3 designs + cut-out" rounds, like the Library page (shows when models get reloaded)
       sustained      pictures back to back for about 5 minutes (graphics card heat and clock speed)
       helpers        rehearsal reader voices, line checker (speech to text), describe helper and a video encode,
                      with no pictures
       everything     the helpers and picture rounds after natural voice preparation (memory and page file)
       recovery       nothing running again
  4. logs graphics card temperature, clock, power and throttle reasons, memory, page file, CPU and disk every 2 s
  5. removes the test pictures, test voices and queue records it made, and writes summary.txt

Everything stays on this computer. Results: D:\HomeActingStudio\Logs\stress-<date-time>\

Options: -Quick (a 5-minute version, for checking the script), -StudioUrl, -Root.
#>
param(
 [string]$Root = $PSScriptRoot,
 [string]$StudioUrl = 'https://127.0.0.1:8650',
 [switch]$Quick,
 [switch]$SkipDisk,
 [string]$Python = ''
)
$ErrorActionPreference = 'Continue'
$stamp = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0,8)
if ($env:COMPUTERNAME -ne 'STUDIO-HOST' -or $Root -ne 'D:\HomeActingStudio' -or $StudioUrl -ne 'https://127.0.0.1:8650') { throw 'Run on the Ryzen using the production root and local studio.' }
$out = Join-Path $Root "Logs\stress-$stamp"
New-Item -ItemType Directory -Force -Path $out, "$out\tts" | Out-Null
$t0 = Get-Date
$queue = Join-Path $Root 'render-queue'
$comfyDir = Join-Path $Root 'ComfyUI-v0.46.0\ComfyUI'
$wf = Join-Path $Root 'pipeline\workflows\vp_02_generate_image.api.json'
$stopFile = Join-Path $out 'stop.flag'
$errors = New-Object System.Collections.ArrayList
$jobRows = New-Object System.Collections.ArrayList

function Say($msg) { $line = '{0} {1}' -f (Get-Date -Format 'HH:mm:ss'), $msg; Write-Host $line; Add-Content -Path "$out\run.log" -Value $line }
function Oops($msg) { Say "PROBLEM: $msg"; [void]$errors.Add($msg) }
function Mark($phase) { Add-Content -Path "$out\phases.csv" -Value ('{0},{1}' -f (Get-Date -Format 'HH:mm:ss'), $phase); Say "---- phase: $phase" }
function Q($fullValue, $quickValue) { if ($Quick) { return $quickValue } else { return $fullValue } }   # (PowerShell names ignore case: a parameter called $quick would hide -Quick)
Set-Content -Path "$out\phases.csv" -Value 'time,phase'

# The studio on this PC uses its own certificate; trust it for 127.0.0.1/localhost only (this script's process only).
$trust = @'
using System.Net; using System.Net.Security; using System.Security.Cryptography.X509Certificates;
public static class VPTrustLoopback {
  public static bool Check(object s, X509Certificate c, X509Chain ch, SslPolicyErrors e) {
    if (e == SslPolicyErrors.None) return true;
    var r = s as HttpWebRequest;
    return r != null && (r.RequestUri.Host == "127.0.0.1" || r.RequestUri.Host == "localhost");
  }
}
'@
$studioInit = {
 param($trust)
 if ($PSVersionTable.PSVersion.Major -lt 6) {
  if (-not ('VPTrustLoopback' -as [type])) { Add-Type -TypeDefinition $trust }
  [Net.ServicePointManager]::ServerCertificateValidationCallback =
   [Delegate]::CreateDelegate([Net.Security.RemoteCertificateValidationCallback], [VPTrustLoopback].GetMethod('Check'))
  [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
 }
}
& $studioInit $trust
function Invoke-Studio($path, $body, $outFile, $timeout = 300) {
 $p = @{ Uri = "$StudioUrl$path"; Method = 'Post'; Body = ($body | ConvertTo-Json -Depth 6 -Compress); ContentType = 'application/json'; TimeoutSec = $timeout; UseBasicParsing = $true }
 if ($PSVersionTable.PSVersion.Major -ge 6) { $p.SkipCertificateCheck = $true }
 if ($outFile) { $p.OutFile = $outFile }
 Invoke-WebRequest @p
}

# ---------------------------------------------------------------- 0. preflight
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Say "Ryzen stress test -> $out  (administrator: $admin, quick: $Quick)"
if (-not $admin) { Say 'Not running as administrator: the disk speed test and a few settings will be skipped.' }
if (-not (Test-Path $wf)) { Oops "workflow not found: $wf"; return }
$beat = $null
try { $beat = Get-Content (Join-Path $queue 'worker.json') -Raw | ConvertFrom-Json } catch {}
if (-not $beat -or ((Get-Date) - [datetime]$beat.time).TotalSeconds -gt 60) { Oops 'the render worker is not running (no fresh render-queue\worker.json); start it or sign in again, then rerun'; return }
for ($i = 0; $i -lt 60; $i++) {
 $busy = @(Get-ChildItem (Join-Path $queue 'jobs'), (Join-Path $queue 'running') -File -ErrorAction SilentlyContinue).Count
 $busy += @(Get-ChildItem (Join-Path $Root 'studio-jobs\running') -File -ErrorAction SilentlyContinue).Count
 if (-not $busy) { break }
 if ($i -eq 0) { Say 'Waiting for studio jobs that are already running to finish...' }
 Start-Sleep 10
}
if ($busy) { Oops 'the studio stayed busy for 10 minutes; run the test when it is idle'; return }
$comfyWarm = [bool]$beat.comfy
try {
 $p = @{ Uri = "$StudioUrl/api/jobs"; UseBasicParsing = $true; TimeoutSec = 15 }
 if ($PSVersionTable.PSVersion.Major -ge 6) { $p.SkipCertificateCheck = $true }
 [void](Invoke-WebRequest @p); $studioOk = $true
}
catch { $studioOk = $false; Oops "the studio page did not answer at $StudioUrl ($($_.Exception.Message)); the reader/helper phases will be skipped" }

# ---------------------------------------------------------------- 1. telemetry (every 2 s, until stop.flag)
Mark 'setup'
$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($smi) {
 $gpuLog = Start-Process -FilePath $smi.Source -WindowStyle Hidden -PassThru -ArgumentList @(
  '--query-gpu=timestamp,temperature.gpu,utilization.gpu,memory.used,memory.total,clocks.sm,clocks.max.sm,power.draw,power.limit,clocks_throttle_reasons.active,pstate,fan.speed',
  '--format=csv,nounits', '-l', '2', '-f', "$out\gpu.csv")
} else { Oops 'nvidia-smi not found: no graphics card temperatures' }
$tele = Start-Job -ArgumentList "$out\counters.csv", $stopFile, $Root, $stamp -ScriptBlock {
 param($file, $stop, $base, $runId)
 $low=0
 $guard = Join-Path (Split-Path $file) 'cancel.flag'
 $pressure = 0
 $ctr = '\Memory\Available MBytes', '\Memory\Committed Bytes', '\Memory\Commit Limit', '\Memory\Pages Input/sec',
        '\Memory\Pages/sec', '\Paging File(_Total)\% Usage', '\Processor(_Total)\% Processor Time',
        '\Processor Information(_Total)\% Processor Performance', '\PhysicalDisk(*)\Disk Read Bytes/sec',
        '\PhysicalDisk(*)\% Idle Time'
 Set-Content -Path $file -Value 'time,counter,value'
 while (-not (Test-Path $stop)) {
  try {
   $s = Get-Counter -Counter $ctr -SampleInterval 2 -MaxSamples 1 -ErrorAction SilentlyContinue
   $t = Get-Date -Format 'HH:mm:ss'
   $rows = foreach ($x in $s.CounterSamples) { '{0},"{1}",{2}' -f $t, ($x.Path -replace '^\\\\[^\\]+', ''), [math]::Round($x.CookedValue, 2) }
   $rows += Get-Process python, pythonw, llama-server, blender, ffmpeg -ErrorAction SilentlyContinue | Group-Object Name |
    ForEach-Object { '{0},"proc:{1} MB",{2}' -f $t, $_.Name, [math]::Round(($_.Group | Measure-Object WorkingSet64 -Sum).Sum / 1MB) }
   Add-Content -Path $file -Value $rows
   $idle = $s.CounterSamples | Where-Object Path -match 'physicaldisk\(\d+ c:\)\\% idle time$' | Select-Object -First 1
   $cpu = $s.CounterSamples | Where-Object Path -match 'processor\(_total\)\\% processor time$' | Select-Object -First 1
   $reads = $s.CounterSamples | Where-Object Path -match 'physicaldisk\(\d+ c:\)\\disk read bytes/sec$' | Select-Object -First 1
   if ($idle -and $cpu -and $reads -and $idle.CookedValue -lt 3 -and $cpu.CookedValue -lt 20 -and $reads.CookedValue -lt 20MB) {
    $pressure++
   } else { $pressure = 0 }
   $ram = $s.CounterSamples | Where-Object Path -match 'available mbytes$' | Select-Object -First 1
   $used = $s.CounterSamples | Where-Object Path -match 'committed bytes$' | Select-Object -First 1
   $limit = $s.CounterSamples | Where-Object Path -match 'commit limit$' | Select-Object -First 1
   if (!$ram -or !$used -or !$limit -or $ram.CookedValue -lt 512 -or ($limit.CookedValue - $used.CookedValue) -lt 512MB) { $low++ } else { $low=0 }
   if ($low -ge 10 -and !(Test-Path $guard)) {
    Set-Content -LiteralPath $guard -Value 'Available RAM or commit headroom below 512 MB or unavailable for ten samples'
   }
   foreach ($dir in 'studio-jobs\waiting','studio-jobs\running','rog-queue\waiting','rog-queue\running','render-queue\jobs','render-queue\running') {
    if ((Get-ChildItem -LiteralPath (Join-Path $base $dir) -ErrorAction SilentlyContinue | Where-Object { $_.Name -notlike "stress_$($runId)_*" } | Select-Object -First 1) -and !(Test-Path $guard)) {
     Set-Content -LiteralPath $guard -Value 'Other studio work detected'
    }
   }
   if ($pressure -ge 30 -and -not (Test-Path $guard)) {
    Set-Content -LiteralPath $guard -Value 'C drive busy with low throughput and CPU for 30 samples'
   }
   if (Test-Path $guard) { Set-Content -LiteralPath "$stop.helpers" -Value 'stop' }
  } catch { Start-Sleep 2 }
 }
}

# ---------------------------------------------------------------- 2. setup snapshot
Say 'Recording the hardware and Windows setup...'
$cfg = [ordered]@{}
function Try-Get($name, [scriptblock]$sb) { try { $cfg[$name] = & $sb } catch { $cfg[$name] = "error: $($_.Exception.Message)" } }
Try-Get 'os' { Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber, InstallDate, LastBootUpTime, @{n='TotalGB';e={[math]::Round($_.TotalVisibleMemorySize/1MB,1)}}, @{n='FreeGB';e={[math]::Round($_.FreePhysicalMemory/1MB,1)}} }
Try-Get 'cpu' { Get-CimInstance Win32_Processor | Select-Object Name, NumberOfCores, NumberOfLogicalProcessors, MaxClockSpeed, CurrentClockSpeed }
Try-Get 'ram_sticks' { Get-CimInstance Win32_PhysicalMemory | Select-Object BankLabel, DeviceLocator, @{n='GB';e={$_.Capacity/1GB}}, Speed, ConfiguredClockSpeed, Manufacturer, PartNumber }
Try-Get 'ram_slots' { Get-CimInstance Win32_PhysicalMemoryArray | Select-Object MemoryDevices, @{n='MaxGB';e={[math]::Round($_.MaxCapacityEx/1MB)}} }
Try-Get 'board' { Get-CimInstance Win32_BaseBoard | Select-Object Manufacturer, Product }
Try-Get 'disks' { Get-PhysicalDisk | Select-Object DeviceId, FriendlyName, MediaType, BusType, @{n='GB';e={[math]::Round($_.Size/1GB)}}, HealthStatus, SpindleSpeed }
Try-Get 'volumes' { Get-Partition | Where-Object DriveLetter | ForEach-Object { $v = Get-Volume -DriveLetter $_.DriveLetter; [pscustomobject]@{ Drive = $_.DriveLetter; Disk = $_.DiskNumber; SizeGB = [math]::Round($v.Size/1GB); FreeGB = [math]::Round($v.SizeRemaining/1GB); FS = $v.FileSystem } } }
Try-Get 'pagefile_auto' { (Get-CimInstance Win32_ComputerSystem).AutomaticManagedPagefile }
Try-Get 'pagefile_settings' { Get-CimInstance Win32_PageFileSetting | Select-Object Name, InitialSize, MaximumSize }
Try-Get 'pagefile_usage' { Get-CimInstance Win32_PageFileUsage | Select-Object Name, AllocatedBaseSize, CurrentUsage, PeakUsage }
Try-Get 'power_plan' { (powercfg /getactivescheme) -join ' ' }
Try-Get 'gpu' { if ($smi) { (& $smi.Source --query-gpu=name,driver_version,vbios_version,pcie.link.gen.current,pcie.link.gen.max,pcie.link.width.current,pcie.link.width.max,power.limit,power.max_limit,temperature.gpu,clocks.max.sm,memory.total --format=csv) -join ' | ' } }
Try-Get 'gpu_scheduling_HwSchMode' { (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\GraphicsDrivers' -Name HwSchMode -ErrorAction Stop).HwSchMode }
Try-Get 'game_mode' { (Get-ItemProperty 'HKCU:\Software\Microsoft\GameBar' -Name AutoGameModeEnabled -ErrorAction Stop).AutoGameModeEnabled }
Try-Get 'memory_compression' { if ($admin) { (Get-MMAgent).MemoryCompression } else { 'needs administrator' } }
Try-Get 'network' { Get-NetAdapter | Where-Object Status -eq 'Up' | Select-Object Name, InterfaceDescription, LinkSpeed }
Try-Get 'comfyui_running_at_start' { $comfyWarm }
Try-Get 'process_count' { (Get-Process).Count }
Try-Get 'running_services' { (Get-Service | Where-Object Status -eq 'Running').Count }
Try-Get 'scheduled_tasks_ours' { Get-ScheduledTask | Where-Object TaskName -match 'Performer|Studio|Comfy' | Select-Object TaskName, State }
$cfg | ConvertTo-Json -Depth 5 | Set-Content -Path "$out\setup.json" -Encoding UTF8

# ---------------------------------------------------------------- 3. disk speed
if ($admin -and -not $SkipDisk) {
 Mark 'disk'
 foreach ($d in 'c', 'd') {
  foreach ($mode in '-seq -read', '-ran -read') {
   Say "winsat disk $d $mode"
   $r = & winsat disk -drive $d ($mode -split ' ') 2>&1 | Out-String
   Add-Content -Path "$out\disk.txt" -Value "== drive $d $mode`r`n$r"
  }
 }
}

# ---------------------------------------------------------------- 4. picture jobs through the render worker
$graphText = (Get-Content -Raw $wf) -replace 'z_image_turbo_bf16\.safetensors', 'z_image_turbo_int8_convrot.safetensors' -replace 'qwen_3_4b\.safetensors', 'qwen_3_4b_fp8_mixed.safetensors'
$looks = 'a friendly baker with a flour-dusted apron and round glasses', 'a tall park ranger with a green hat and a walking stick',
         'a cheerful mail carrier with a blue cap and a big satchel', 'a young inventor with goggles and a toolbelt',
         'a calm librarian with a cardigan and a stack of books', 'a street musician with a red scarf and a guitar'
$script:n = 0
$script:look = 0
function Next-Look { $script:look++ }
function New-Picture {
 $script:n++
 $g = $graphText | ConvertFrom-Json
 $g.'57:27'.inputs.text = "Flat 2D cartoon character, full body, plain light background, $($looks[$script:look % $looks.Count]), test $stamp-$($script:look)"
 $g.'57:3'.inputs.seed = 7000 + $script:n
 $g.'57:13'.inputs.width = 768; $g.'57:13'.inputs.height = 1344
 $g.'9'.inputs.filename_prefix = "stress-$stamp/pic$($script:n)"
 return $g
}
function New-Cutout($file) {
 return [ordered]@{
  '1' = @{ class_type = 'LoadImage'; inputs = @{ image = $file } }
  '2' = @{ class_type = 'LoadBackgroundRemovalModel'; inputs = @{ bg_removal_name = 'birefnet.safetensors' } }
  '3' = @{ class_type = 'RemoveBackground'; inputs = @{ bg_removal_model = @('2', 0); image = @('1', 0) } }
  '4' = @{ class_type = 'MaskToImage'; inputs = @{ mask = @('3', 0) } }
  '5' = @{ class_type = 'SaveImage'; inputs = @{ images = @('4', 0); filename_prefix = "stress-$stamp/cut" } }
 }
}
function Run-Comfy($graph, $kind, $phase) {
 if (Test-Path -LiteralPath "$out\cancel.flag") { throw 'Owner stopped the diagnostic between jobs.' }
 $jid = 'stress_{0}_{1}' -f $stamp, ([guid]::NewGuid().ToString('N').Substring(0, 6))
 $jobs = Join-Path $queue 'jobs'
 $body = @{ prompt = $graph; client_id = [guid]::NewGuid().ToString('N') } | ConvertTo-Json -Depth 30 -Compress
 [IO.File]::WriteAllText((Join-Path $jobs "$jid.prompt"), $body)
 [IO.File]::WriteAllText((Join-Path $jobs "$jid.tmp"), (@{ type = 'comfy'; label = "stress test $kind"; from = 'STRESS-TEST' } | ConvertTo-Json -Compress))
 Move-Item (Join-Path $jobs "$jid.tmp") (Join-Path $jobs "$jid.json")
 $start = Get-Date
 $row = [ordered]@{ phase = $phase; kind = $kind; id = $jid; wall_s = $null; exec_s = $null; models_kept = $null; text_reused = $null; ok = $false; file = ''; startup_s = $null }
 while (((Get-Date) - $start).TotalSeconds -lt 1200) {
  if (Test-Path (Join-Path $queue "done\$jid.json")) { $row.ok = $true; break }
  if (Test-Path (Join-Path $queue "failed\$jid.json")) { break }
  Start-Sleep -Milliseconds 500
 }
 $row.wall_s = [math]::Round(((Get-Date) - $start).TotalSeconds, 1)
 $launch = Select-String -LiteralPath (Join-Path $queue "done\$jid.log") -Pattern '^WORKER started ComfyUI in ([0-9,]+) s' -ErrorAction SilentlyContinue | Select-Object -First 1
 if ($launch) { $row.startup_s = [int]($launch.Matches[0].Groups[1].Value -replace ',','') }
 try {
  $h = Get-Content -Raw (Join-Path $queue "done\$jid.history.json") | ConvertFrom-Json
  $rec = @($h.PSObject.Properties)[0].Value
  $msg = @{}; foreach ($m in $rec.status.messages) { $msg[$m[0]] = $m[1] }
  if ($msg['execution_start'] -and $msg['execution_success']) { $row.exec_s = [math]::Round(($msg['execution_success'].timestamp - $msg['execution_start'].timestamp) / 1000, 1) }
  $cached = @(); if ($msg['execution_cached']) { $cached = @($msg['execution_cached'].nodes) }
  $row.models_kept = if ($kind -eq 'picture') { ($cached -contains '57:28') -and ($cached -contains '57:30') } else { $cached -contains '2' }
  if ($kind -eq 'picture') { $row.text_reused = $cached -contains '57:27' }
  $outNode = if ($kind -eq 'picture') { '9' } else { '5' }
  $img = @($rec.outputs.$outNode.images)[0]
  if ($img) { $row.file = Join-Path $comfyDir ("output\{0}\{1}" -f $img.subfolder, $img.filename) }
 } catch {}
 if (-not $row.ok) { Oops "$kind job $jid failed or timed out: $((Get-Content (Join-Path $queue "done\$jid.log") -Tail 5 -ErrorAction SilentlyContinue) -join ' / ')" }
 Say ('{0,-10} {1,-8} exec {2,6}s  wall {3,6}s  models kept: {4,-5}  same description: {5}' -f $phase, $kind, $row.exec_s, $row.wall_s, $row.models_kept, $row.text_reused)
 [void]$jobRows.Add([pscustomobject]$row)
 return [pscustomobject]$row
}
function Library-Round($phase, $pictures) {
 Next-Look
 $first = $null
 for ($k = 0; $k -lt $pictures; $k++) { $r = Run-Comfy (New-Picture) 'picture' $phase; if (-not $first -and $r.file) { $first = $r.file } }
 if ($first -and (Test-Path $first)) {
  $name = "stress_cut_$($stamp)_$($script:n).png"
  Copy-Item $first (Join-Path $comfyDir "input\$name") -Force
  [void](Run-Comfy (New-Cutout $name) 'cutout' $phase)
 }
}

# ---------------------------------------------------------------- 5. helper loads (reader, line checker, describe helper, encode)
$ffmpeg = (Get-Command ffmpeg -ErrorAction SilentlyContinue).Source
$py = if ($Python) { $Python } else { Join-Path $Root 'selftape\venv\Scripts\python.exe' }
$whisperPy = @'
import glob, os, subprocess, sys, time
import numpy as np
from faster_whisper import WhisperModel
folder, stop, models, log, ffmpeg = sys.argv[1:6]
m = WhisperModel("small.en", device="cpu", compute_type="int8", download_root=os.path.join(models, "whisper"))
done = set()
with open(log, "a") as f:
    while not os.path.exists(stop):
        todo = [p for p in sorted(glob.glob(os.path.join(folder, "*.wav"))) if p not in done]
        if not todo:
            time.sleep(1); continue
        p = todo[0]; done.add(p); t = time.time()
        try:
            raw = subprocess.run([ffmpeg, "-v", "error", "-i", p, "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
                                 capture_output=True, check=True).stdout          # as the studio's line checker does
            segs, _ = m.transcribe(np.frombuffer(raw, np.float32), word_timestamps=True, vad_filter=True, language="en")
            text = " ".join(s.text for s in segs)
            f.write(f"{time.strftime('%H:%M:%S')},whisper,{time.time() - t:.2f},{len(text)}\n")
        except Exception as e:
            f.write(f"{time.strftime('%H:%M:%S')},whisper-error,{time.time() - t:.2f},\"{type(e).__name__}: {str(e)[:80]}\"\n")
        f.flush()
'@
Set-Content -Path "$out\whisper_loop.py" -Value $whisperPy -Encoding ASCII
$script:helperJobs = @()
$script:ttsTexts = New-Object System.Collections.ArrayList
function Start-Helpers($tag) {
 if (Test-Path -LiteralPath "$out\cancel.flag") { throw "Cancelled" }
 $hs = @()
 if ($studioOk) {
  $hs += Start-Job -Name "reader-$tag" -ArgumentList $StudioUrl, $out, $stopFile, $trust, $studioInit.ToString(), $tag -ScriptBlock {
   param($url, $out, $stop, $trust, $init, $tag)
   & ([scriptblock]::Create($init)) $trust
   $i = 0
   while (-not (Test-Path $stop) -and -not (Test-Path "$stop.helpers")) {
    $i++; $text = "Stress test line $tag $i at $(Get-Date -Format 'HHmmss.fff'). I told you the bakery opens at nine, but you never listen to me, do you?"
    $t = Get-Date
    try {
     $p = @{ Uri = "$url/api/tts"; Method = 'Post'; ContentType = 'application/json'; UseBasicParsing = $true; TimeoutSec = 120
             Body = (@{ text = $text; voice = 'af_heart' } | ConvertTo-Json -Compress); OutFile = "$out\tts\$tag-$i.wav.part" }
     if ($PSVersionTable.PSVersion.Major -ge 6) { $p.SkipCertificateCheck = $true }
     try {
      Invoke-WebRequest @p | Out-Null
      [IO.File]::Move($p.OutFile, "$out\tts\$tag-$i.wav")
     } finally {
      if (Test-Path -LiteralPath $p.OutFile) { Remove-Item -LiteralPath $p.OutFile -Force }
     }
     Add-Content "$out\helpers-reader.csv" ('{0},reader,{1:n2},{2}' -f (Get-Date -Format 'HH:mm:ss'), ((Get-Date) - $t).TotalSeconds, $text.Length)
     Add-Content "$out\tts-texts.txt" $text
    } catch { Add-Content "$out\helpers-reader.csv" ('{0},reader-error,{1:n2},"{2}"' -f (Get-Date -Format 'HH:mm:ss'), ((Get-Date) - $t).TotalSeconds, ("$($_.ErrorDetails.Message) $($_.Exception.Message)" -replace '"', "'")) }
    Start-Sleep -Milliseconds 1500
   }
  }
  $hs += Start-Job -Name "describe-$tag" -ArgumentList $StudioUrl, $out, $stopFile, $trust, $studioInit.ToString(), $tag -ScriptBlock {
   param($url, $out, $stop, $trust, $init, $tag)
   & ([scriptblock]::Create($init)) $trust
   $i = 0
   while (-not (Test-Path $stop) -and -not (Test-Path "$stop.helpers")) {
    $i++; $t = Get-Date
    try {
     $p = @{ Uri = "$url/api/library/rewrite"; Method = 'Post'; ContentType = 'application/json'; UseBasicParsing = $true; TimeoutSec = 720
             Body = (@{ kind = 'character'; text = "a cheerful old sailor with a striped shirt and a parrot, version $tag $i" } | ConvertTo-Json -Compress) }
     if ($PSVersionTable.PSVersion.Major -ge 6) { $p.SkipCertificateCheck = $true }
     Invoke-WebRequest @p | Out-Null
     Add-Content "$out\helpers-describe.csv" ('{0},describe,{1:n2},' -f (Get-Date -Format 'HH:mm:ss'), ((Get-Date) - $t).TotalSeconds)
    } catch { Add-Content "$out\helpers-describe.csv" ('{0},describe-error,{1:n2},"{2}"' -f (Get-Date -Format 'HH:mm:ss'), ((Get-Date) - $t).TotalSeconds, ("$($_.ErrorDetails.Message) $($_.Exception.Message)" -replace '"', "'")) }
    Start-Sleep 3
   }
  }
 }
 if ((Test-Path $py) -and $ffmpeg) {
  $hs += Start-Job -Name "whisper-$tag" -ArgumentList $py, "$out\whisper_loop.py", "$out\tts", "$stopFile.helpers", (Join-Path $Root 'selftape\models'), "$out\helpers-whisper.csv", $ffmpeg -ScriptBlock {
   param($py, $script, $folder, $stop, $models, $log, $ff)
   & $py $script $folder $stop $models $log $ff 2>&1 | Select-Object -Last 5
  }
 }
 if ($ffmpeg) {
  $hs += Start-Job -Name "encode-$tag" -ArgumentList $ffmpeg, $out, $stopFile -ScriptBlock {
   param($ff, $out, $stop)
   while (-not (Test-Path $stop) -and -not (Test-Path "$stop.helpers")) {
    $t = Get-Date
    # below normal, like the studio's own background jobs since 2026-12-14
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $ff
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardInput = $true
    $info.RedirectStandardError = $true
    $info.Arguments = '-nostdin -nostats -v error -f lavfi -i testsrc2=size=1080x1920:rate=30 -frames:v 450 -c:v libx264 -threads 8 -preset medium -f null NUL'
    $p = [Diagnostics.Process]::Start($info)
    $p.StandardInput.Close()
    $errorsRead = $p.StandardError.ReadToEndAsync()
    try { $p.PriorityClass = 'BelowNormal' } catch {}
    if (-not $p.WaitForExit(90000)) {
     if (-not $p.HasExited) { $p.Kill() }
     Add-Content "$out\helpers-encode.csv" ('{0},encode-error,90,timeout' -f (Get-Date -Format 'HH:mm:ss'))
     $p.Dispose()
     break
    }
    $code = $p.ExitCode
    $p.Dispose()
    if ($code -ne 0) {
     Add-Content "$out\helpers-encode.csv" ('{0},encode-error,0,exit {1}' -f (Get-Date -Format 'HH:mm:ss'), $code)
     Set-Content "$out\encoder-error.txt" $errorsRead.Result
     break
    }
    Add-Content "$out\helpers-encode.csv" ('{0},encode15s,{1:n2},' -f (Get-Date -Format 'HH:mm:ss'), ((Get-Date) - $t).TotalSeconds)
   }
  }
 }
 $script:helperJobs = $hs
 Say ("helpers started: {0}" -f (($hs | ForEach-Object Name) -join ', '))
}
function Stop-Helpers {
 Set-Content -Path "$stopFile.helpers" -Value 'stop'
 $script:helperJobs | Wait-Job -Timeout 750 | Out-Null
 $script:helperJobs | ForEach-Object { $o = Receive-Job $_ -ErrorAction SilentlyContinue; if ($o) { Add-Content "$out\run.log" "$($_.Name): $($o -join ' / ')" } }
 $script:helperJobs | Remove-Job -Force
 Remove-Item "$stopFile.helpers" -ErrorAction SilentlyContinue
 $script:helperJobs = @()
}
$natTexts = New-Object System.Collections.ArrayList
function Start-NaturalVoices($count) {
 if (-not $studioOk) { return $null }
 $lines = @()
 for ($k = 1; $k -le $count; $k++) {
  $t = "Stress test natural line $k at $(Get-Date -Format 'HHmmss'). Wait, you mean the whole cake is gone already?"
  $sp = @('q:serena', 'q:aiden')[$k % 2]
  $lines += @{ text = $t; voice = $sp }; [void]$natTexts.Add(@($sp.Substring(2), $t))
 }
 try {
  $r = (Invoke-Studio '/api/prepare' @{ lines = $lines } $null 60).Content | ConvertFrom-Json
  if ($r.available -eq $false) { Say 'natural reader voices are not installed here: skipped'; return $null }
  Say "natural reader voices asked for: $($r.total) lines (state $($r.state))"
 } catch { Oops "natural reader voices: $($_.Exception.Message)"; return $null }
 return @{ lines = $lines; start = Get-Date; done = $null }
}
function Check-NaturalVoices($nat) {
 if (-not $nat -or $nat.done) { return }
 try {
  $r = (Invoke-Studio '/api/prepare' @{ lines = $nat.lines } $null 60).Content | ConvertFrom-Json
  if ($r.ready + $r.failed -ge $r.total) {
   $nat.done = Get-Date
   if ($r.failed) { Oops "Natural reader failed on $($r.failed) lines" }
   $s = ($nat.done - $nat.start).TotalSeconds
   Add-Content "$out\helpers-natural.csv" ('{0},natural-{1}-lines,{2:n1},failed={3}' -f (Get-Date -Format 'HH:mm:ss'), $r.total, $s, $r.failed)
   Say ("natural reader voices: {0} lines ready in {1:n0} s" -f $r.ready, $s)
  }
 } catch {}
}

# ---------------------------------------------------------------- 6. the phases
try {
 Mark 'idle'; Start-Sleep (Q 90 15)

 if (Test-Path "$out\cancel.flag") { throw 'Stopped before voices' }
 Mark 'voices'
 $nat = Start-NaturalVoices (Q 10 3)
 if (!$nat) { throw 'Natural preparation unavailable' }
 while (-not $nat.done -and ((Get-Date) - $nat.start).TotalSeconds -lt (Q 600 300)) {
  Start-Sleep 5
  Check-NaturalVoices $nat
 }
 if (-not $nat.done) { throw 'Natural reader did not finish within the test window' }
 if ($errors.Count -or (Test-Path "$out\cancel.flag")) { throw 'Stopped after voice preparation' }
 Mark 'library'
 for ($round = 1; $round -le (Q 4 1); $round++) { Library-Round 'library' (Q 3 2) }

 Mark 'sustained'
 Next-Look
 $until = (Get-Date).AddSeconds((Q 300 40))
 while ((Get-Date) -lt $until) { [void](Run-Comfy (New-Picture) 'picture' 'sustained') }

 Mark 'helpers'
 Start-Helpers 'alone'; Start-Sleep (Q 120 30); Stop-Helpers

 if (Test-Path -LiteralPath "$out\cancel.flag") { throw 'Stopped before concurrent load. See cancel.flag.' }
 Mark 'everything'
 Start-Helpers 'all'
 $until = (Get-Date).AddSeconds((Q 360 60))
 while ((Get-Date) -lt $until) { Library-Round 'everything' 3 }
 Stop-Helpers

 Mark 'recovery'; Start-Sleep (Q 90 15)
} catch { Oops "test stopped early: $($_.Exception.Message)" }
finally {
 Mark 'end'
 Set-Content -Path $stopFile -Value 'stop'
 if ($script:helperJobs) { Stop-Helpers }
 Wait-Job $tele -Timeout 20 | Out-Null; Remove-Job $tele -Force -ErrorAction SilentlyContinue
 if ($gpuLog -and -not $gpuLog.HasExited) { Stop-Process -Id $gpuLog.Id -Force -ErrorAction SilentlyContinue }   # the nvidia-smi this script started
 $jobRows | Export-Csv -Path "$out\jobs.csv" -NoTypeInformation

 # ---------------------------------------------------------------- 7. clean up what the test made
 Say 'Removing the test pictures, voices and queue records...'
 $runImages = Join-Path $comfyDir "output\stress-$stamp"
 if (Test-Path -LiteralPath $runImages) {
  Get-ChildItem -LiteralPath $runImages -File -Filter '*.png' | Remove-Item -Force
  if (-not (Get-ChildItem -LiteralPath $runImages -Force)) { Remove-Item -LiteralPath $runImages -Force }
 }
 Get-ChildItem (Join-Path $comfyDir 'input') -File -Filter "stress_cut_$($stamp)_*.png" -ErrorAction SilentlyContinue | Remove-Item -Force
 foreach ($d in 'done', 'failed') { Get-ChildItem (Join-Path $queue $d) -File -Filter "stress_$($stamp)_*" -ErrorAction SilentlyContinue | Remove-Item -Force }
 $sha = [Security.Cryptography.SHA1]::Create()
 function Key20($s) { (($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($s)) | ForEach-Object { $_.ToString('x2') }) -join '').Substring(0, 20) }
 $cache = Join-Path $Root 'selftape\cache'
 $gone = 0
 if (Test-Path "$out\tts-texts.txt") {
  foreach ($t in Get-Content "$out\tts-texts.txt") { $f = Join-Path $cache ((Key20 "af_heart|1.0|$t") + '.wav'); if (Test-Path $f) { Remove-Item $f; $gone++ } }
 }
 foreach ($pair in $natTexts) {
  $f = Join-Path $cache ('natural\' + (Key20 ("q|{0}|An actor talking naturally to a scene partner, like a real conversation, not narrating|{1}" -f $pair[0], $pair[1].Trim())) + '.wav')
  if (Test-Path $f) { Remove-Item $f; $gone++ }
 }
 Get-ChildItem -LiteralPath "$out\tts" -File -Filter '*.wav' | Remove-Item -Force
 if (-not (Get-ChildItem -LiteralPath "$out\tts" -Force)) { Remove-Item -LiteralPath "$out\tts" -Force }
 Say "removed $gone cached test voices"

 # ---------------------------------------------------------------- 8. summary
 $sum = New-Object System.Collections.ArrayList
 function S($line) { [void]$sum.Add($line) }
 function Med($xs) {
  $a = @($xs | Where-Object { $null -ne $_ } | ForEach-Object { [double]$_ } | Sort-Object)
  if (-not $a.Count) { return '-' }
  $mid = [int][math]::Floor($a.Count / 2)
  if ($a.Count % 2) { return $a[$mid] }
  return [math]::Round(($a[$mid-1] + $a[$mid]) / 2, 3)
 }
 S "Ryzen stress test $stamp  (quick: $Quick, administrator: $admin, ComfyUI already running at start: $comfyWarm)"
 S ("took {0:n0} min" -f ((Get-Date) - $t0).TotalMinutes)
 S ''
 S 'Pictures and cut-outs (seconds of ComfyUI work):'
 foreach ($g in $jobRows | Group-Object phase, kind, { if ($_.kind -eq 'picture') { if ($_.text_reused) { 'same description' } else { 'new description' } } else { '' } }) {
  $kept = @($g.Group | Where-Object models_kept); $re = @($g.Group | Where-Object { $_.models_kept -eq $false })
  S ("  {0,-42} n={1,3}  models kept: median {2}s (n={3})   models reloaded: median {4}s (n={5})   failed={6}" -f $g.Name, $g.Count,
     (Med ($kept | ForEach-Object exec_s)), $kept.Count, (Med ($re | ForEach-Object exec_s)), $re.Count, @($g.Group | Where-Object { -not $_.ok }).Count)
 }
 $phases = @(Import-Csv "$out\phases.csv")
 foreach ($job in $jobRows) {
  if ($null -ne $job.startup_s) { S ("ComfyUI startup measured by worker {0}s" -f $job.startup_s) }
 }
 # Runs last less than a day. Times earlier than the start are after midnight.
 function PhaseOf($hms) {
  $p = 'setup'
  $when = if ($hms -lt $phases[0].time) { '1'+$hms } else { '0'+$hms }
  foreach ($r in $phases) {
   $point = if ($r.time -lt $phases[0].time) { '1'+$r.time } else { '0'+$r.time }
   if ($point -le $when) { $p = $r.phase }
  }
  return $p
 }
 if (Test-Path "$out\gpu.csv") {
  S ''; S 'Graphics card by phase (temperature C, SM clock MHz, power W, VRAM MiB):'
  $gpu = @(Import-Csv "$out\gpu.csv")
  $cols = $gpu[0].PSObject.Properties.Name
  $cT = $cols | Where-Object { $_ -match 'temperature' } | Select-Object -First 1; $cC = $cols | Where-Object { $_ -match 'clocks.current.sm|clocks.sm' } | Select-Object -First 1
  $cP = $cols | Where-Object { $_ -match 'power.draw' } | Select-Object -First 1; $cM = $cols | Where-Object { $_ -match 'memory.used' } | Select-Object -First 1
  $cR = $cols | Where-Object { $_ -match 'reasons' } | Select-Object -First 1; $cU = $cols | Where-Object { $_ -match 'utilization' } | Select-Object -First 1
  foreach ($g in $gpu | Group-Object { PhaseOf ([datetime]($_.timestamp -replace '\.\d+$', '')).ToString('HH:mm:ss') }) {
   $busy = @($g.Group | Where-Object { [double]$_.$cU -ge 50 })
   S ("  {0,-11} max temp {1,3}  busy clock median {2,5} min {3,5}  max power {4,6}  max VRAM {5,5}  throttle codes: {6}" -f $g.Name,
      ($g.Group | ForEach-Object { [double]$_.$cT } | Measure-Object -Maximum).Maximum, (Med ($busy | ForEach-Object { [double]$_.$cC })),
      ($busy | ForEach-Object { [double]$_.$cC } | Measure-Object -Minimum).Minimum, ($g.Group | ForEach-Object { [double]$_.$cP } | Measure-Object -Maximum).Maximum,
      ($g.Group | ForEach-Object { [double]$_.$cM } | Measure-Object -Maximum).Maximum, ((@($busy | ForEach-Object { $_.$cR.Trim() }) | Sort-Object -Unique) -join ' '))
  }
 }
 if (Test-Path "$out\counters.csv") {
  S ''; S 'Memory, page file, CPU and disk by phase:'
  $ctr = @(Import-Csv "$out\counters.csv")
  foreach ($g in $ctr | Group-Object { PhaseOf $_.time }) {
   $v = { param($pat) @($g.Group | Where-Object { $_.counter -match $pat } | ForEach-Object { [double]$_.value }) }
   $avail = & $v 'available mbytes'; $commit = & $v 'committed bytes'; $limit = & $v 'commit limit'; $pf = & $v 'paging file'
   $cpu = & $v 'processor\(_total\)\\% processor time'; $perf = & $v 'processor performance'; $pin = & $v 'pages input/sec'
   $rd = @($g.Group | Where-Object { $_.counter -match 'disk read bytes' -and $_.counter -notmatch '_total' } | Group-Object counter | ForEach-Object { '{0}={1:n0}MB/s' -f ($_.Name -replace '.*physicaldisk\(([^)]*)\).*', '$1'), (($_.Group | ForEach-Object { [double]$_.value } | Measure-Object -Maximum).Maximum / 1MB) })
   S ("  {0,-11} free RAM min {1,5} MB  commit max {2,5:n1} of {3,5:n1} GB  page file max {4,4:n0}%  hard faults max {5,6:n0}/s  CPU median {6,3:n0}%  CPU perf min {7,3:n0}%  disk read peak {8}" -f $g.Name,
      ($avail | Measure-Object -Minimum).Minimum, (($commit | Measure-Object -Maximum).Maximum / 1GB), (($limit | Measure-Object -Maximum).Maximum / 1GB),
      ($pf | Measure-Object -Maximum).Maximum, ($pin | Measure-Object -Maximum).Maximum, (Med $cpu), ($perf | Measure-Object -Minimum).Minimum, ($rd -join ' '))
  }
 }
 $hfiles = @(Get-ChildItem "$out\helpers-*.csv" -ErrorAction SilentlyContinue)
 if ($hfiles) {
  S ''; S 'Helpers (seconds per request), alone vs with pictures running:'
  $hc = @($hfiles | ForEach-Object { Import-Csv $_.FullName -Header time, what, seconds, detail })
  foreach ($g in $hc | Group-Object { '{0} during {1}' -f $_.what, (PhaseOf $_.time) }) { S ("  {0,-34} n={1,3}  median {2}" -f $g.Name, $g.Count, (Med ($g.Group | ForEach-Object { [double]$_.seconds }))) }
  $hc | Where-Object what -match 'error' | Select-Object -First 5 | ForEach-Object { S "  example error: $($_.what) $($_.detail)" }
 }
 if (Test-Path "$out\disk.txt") { S ''; S 'Disk speed (winsat):'; Get-Content "$out\disk.txt" | Where-Object { $_ -match '^==|Disk\s+(Sequential|Random)' } | ForEach-Object { S "  $($_.Trim())" } }
 foreach ($kind in 'reader','describe','whisper','encode15s') {
  if (-not ($hc | Where-Object what -eq $kind)) { [void]$errors.Add("No successful $kind sample") }
 }
 if ($hc | Where-Object what -match 'error') { [void]$errors.Add('Helper failures recorded above') }
 S ''; S ("Problems: {0}" -f $(if ($errors.Count) { '' } else { 'none' })); $errors | ForEach-Object { S "  $_" }
 $sum | Set-Content -Path "$out\summary.txt" -Encoding UTF8
 Write-Host ''; $sum | ForEach-Object { Write-Host $_ }
 Write-Host ''; Write-Host "Done. See the report in $out."
}
if ($errors.Count -gt 0 -or (Test-Path -LiteralPath "$out\cancel.flag")) { exit 2 }
if (-not (Test-Path "$out\helpers-encode.csv") -or -not (Test-Path "$out\helpers-describe.csv")) { exit 3 }
if (Select-String -Path "$out\summary.txt" -Pattern 'describe-error|reader-error|whisper-error|encode-error|failed=[1-9]' -Quiet) { exit 3 }
