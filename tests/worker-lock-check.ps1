#Requires -Version 5.1
# The render worker runs once per root, still hands over on a self-update, ignores its own connections when it
# decides whether ComfyUI is idle, and starts ComfyUI with --disable-pinned-memory --fast-disk.
# Run with Windows PowerShell 5.1:
#   powershell.exe -NoProfile -ExecutionPolicy Bypass -File tests\worker-lock-check.ps1
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$file = Join-Path $root 'pipeline\ryzen\Start-RenderWorker.ps1'
$tokens = $null; $errors = $null
$tree = [System.Management.Automation.Language.Parser]::ParseFile($file, [ref]$tokens, [ref]$errors)
if ($errors) { throw $errors[0] }
foreach ($name in 'Get-WorkerLock', 'Get-OwnAddresses', 'Test-ComfyInUse') {
 $fn = $tree.Find({ param($x) $x -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $x.Name -eq $name }, $true)
 if (-not $fn) { throw "missing $name" }
 . ([scriptblock]::Create($fn.Extent.Text))
}
$checks = 0
function Assert-Check($cond, $what) { if (-not $cond) { throw "FAIL $what" }; $script:checks++ }
$ps = Join-Path $PSHOME 'powershell.exe'
$tmp = Join-Path ([IO.Path]::GetTempPath()) ('vp-lock-' + [guid]::NewGuid().ToString('N'))
$queue = Join-Path $tmp 'render-queue'
New-Item -ItemType Directory -Force -Path $queue | Out-Null

try {
 # --- the lock itself
 $a = Get-WorkerLock $queue 0
 Assert-Check ($null -ne $a) 'first worker gets the lock'
 Assert-Check ($null -eq (Get-WorkerLock $queue 0)) 'a second worker does not, and gives up at once'
 $t = [Diagnostics.Stopwatch]::StartNew()
 Assert-Check ($null -eq (Get-WorkerLock $queue 2)) 'a waiting worker gives up after its wait'
 Assert-Check ($t.Elapsed.TotalSeconds -ge 1.9) 'it really waited'
 $a.Dispose()
 $b = Get-WorkerLock $queue 0
 Assert-Check ($null -ne $b) 'the lock is free again once the first worker lets go'
 $b.Dispose()

 # a hand-over: the old worker (another process) holds the lock for 3 s, then exits; the new one waits for it
 $holder = "`$h=[IO.File]::Open('$queue\render-worker.lock','OpenOrCreate','ReadWrite','ReadWrite'); `$h.Lock(0,1); Start-Sleep -Seconds 3; exit 0"
 $p = Start-Process $ps -ArgumentList '-NoProfile', '-Command', $holder -PassThru -WindowStyle Hidden
 Start-Sleep -Milliseconds 1500
 Assert-Check ($null -eq (Get-WorkerLock $queue 0)) 'the lock is held by the other process'
 $t = [Diagnostics.Stopwatch]::StartNew()
 $c = Get-WorkerLock $queue 30
 Assert-Check ($null -ne $c) 'the new worker gets the lock when the old process exits'
 Assert-Check ($t.Elapsed.TotalSeconds -lt 20) 'without waiting the whole time'
 $p.WaitForExit()

 # --- the real script: a second worker exits before it touches the queue or the heartbeat
 $jobsDir = Join-Path $queue 'jobs'; $runDir = Join-Path $queue 'running'
 New-Item -ItemType Directory -Force -Path $jobsDir, $runDir | Out-Null
 Set-Content -LiteralPath (Join-Path $runDir 'busy.json') -Value '{"type":"blender"}'
 $w = Start-Process $ps -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$file`"", '-Root', "`"$tmp`"", '-Once' `
  -PassThru -WindowStyle Hidden
 $w.WaitForExit(60000) | Out-Null
 Assert-Check ($w.HasExited -and $w.ExitCode -eq 0) 'the second worker exits cleanly'
 Assert-Check (Test-Path -LiteralPath (Join-Path $runDir 'busy.json')) "it leaves the first worker's running job alone"
 Assert-Check (-not (Test-Path -LiteralPath (Join-Path $queue 'worker.json'))) "it doesn't write the heartbeat"
 $err = Get-Content -LiteralPath (Join-Path $queue 'worker-errors.log') -Raw
 Assert-Check ($err -match 'another render worker already runs') 'it says why it stopped'
 $c.Dispose()

 # with the lock free, the same run works as before: the interrupted job goes back in the queue
 Remove-Item -LiteralPath (Join-Path $queue 'worker-errors.log')
 $w = Start-Process $ps -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$file`"", '-Root', "`"$tmp`"", '-Once' `
  -PassThru -WindowStyle Hidden
 $w.WaitForExit(120000) | Out-Null
 Assert-Check ($w.HasExited -and $w.ExitCode -eq 0) 'a single worker runs and exits'
 Assert-Check (Test-Path -LiteralPath (Join-Path $queue 'worker.json')) 'it writes the heartbeat'
 Assert-Check (-not (Test-Path -LiteralPath (Join-Path $runDir 'busy.json'))) 'it takes the interrupted job back'
 $d = Get-WorkerLock $queue 0
 Assert-Check ($null -ne $d) 'it let go of the lock when it exited'
 $d.Dispose()

 # --- a real self-update, then a Task Scheduler start: still one worker (the December 18 sequence)
 $copy = Join-Path $tmp 'Start-RenderWorker.ps1'
 Copy-Item -LiteralPath $file -Destination $copy
 $beatFile = Join-Path $queue 'worker.json'
 Remove-Item -LiteralPath $beatFile -ErrorAction SilentlyContinue
 function Read-BeatPid { try { return [int](Get-Content -LiteralPath $beatFile -Raw | ConvertFrom-Json).pid } catch { return 0 } }
 function Wait-For([scriptblock]$cond, [int]$seconds) { $t = Get-Date; while (-not (& $cond)) { if (((Get-Date) - $t).TotalSeconds -gt $seconds) { return $false }; Start-Sleep -Milliseconds 500 }; return $true }
 $first = Start-Process $ps -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$copy`"", '-Root', "`"$tmp`"" -PassThru -WindowStyle Hidden
 $workers = @($first.Id)
 try {
  Assert-Check (Wait-For { (Read-BeatPid) -eq $first.Id } 60) 'the first worker is running'
  (Get-Item -LiteralPath $copy).LastWriteTimeUtc = (Get-Date).ToUniversalTime().AddMinutes(1)   # "a new version"
  Assert-Check (Wait-For { $first.HasExited } 30) 'it hands over and exits'
  Assert-Check (Wait-For { $n = Read-BeatPid; $n -and $n -ne $first.Id } 60) 'the new worker takes over the heartbeat'
  $second = Read-BeatPid; $workers += $second
  $third = Start-Process $ps -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$copy`"", '-Root', "`"$tmp`"" -PassThru -WindowStyle Hidden
  $workers += $third.Id
  Assert-Check (Wait-For { $third.HasExited } 60) 'a start from Task Scheduler after the hand-over exits at once'
  Start-Sleep -Seconds 4
  Assert-Check ((Read-BeatPid) -eq $second -and (Get-Process -Id $second -ErrorAction SilentlyContinue)) 'the handed-over worker keeps running'
 } finally {
  $workers | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }
 }

 # --- idle check: only other computers keep ComfyUI up
 $cc = [pscustomobject]@{ Port = 8188; Bind = '127.0.0.1' }
 $script:lan = [pscustomobject]@{ Bind = '192.168.1.50' }
 function Get-NetIPAddress { param($ErrorAction) @([pscustomobject]@{ IPAddress = '192.168.1.50' }, [pscustomobject]@{ IPAddress = 'fe80::1%7' }, [pscustomobject]@{ IPAddress = '10.0.0.5' }) }
 function Get-NetTCPConnection { param($LocalPort, $State, $ErrorAction) $script:conns | ForEach-Object { [pscustomobject]@{ RemoteAddress = $_ } } }
 $script:conns = @()
 Assert-Check (-not (Test-ComfyInUse)) 'no connections: idle'
 $script:conns = @('127.0.0.1', '::1', '192.168.1.50', '::ffff:192.168.1.50', '10.0.0.5', 'fe80::1')
 Assert-Check (-not (Test-ComfyInUse)) "the worker's own connections, through any of this PC's addresses, don't count"
 $script:conns = @('192.168.1.50', '192.168.1.60')
 Assert-Check (Test-ComfyInUse) "another computer's open page still counts"
 $script:conns = @('::ffff:192.168.1.60')
 Assert-Check (Test-ComfyInUse) 'also when Windows reports it as an IPv6-mapped address'
 $script:lan = $null
 $script:conns = @('192.168.1.50')
 Assert-Check (-not (Test-ComfyInUse)) "this PC's own address is recognised without the home-network setting"

 # --- ComfyUI arguments and the hand-over flag
 $args3 = $tree.Find({ param($x) $x -is [System.Management.Automation.Language.AssignmentStatementAst] -and $x.Left.Extent.Text -eq '$args3' }, $true)
 Assert-Check ($args3.Extent.Text -match "'--disable-pinned-memory'" -and $args3.Extent.Text -match "'--fast-disk'") 'ComfyUI starts with --disable-pinned-memory --fast-disk'
 $handover = $tree.Find({ param($x) $x -is [System.Management.Automation.Language.AssignmentStatementAst] -and $x.Left.Extent.Text -eq '$a' -and $x.Extent.Text -match "'-Root'" }, $true)
 Assert-Check ($handover -and $handover.Extent.Text -match "'-HandOver'") 'a self-update passes -HandOver'
 "PASS worker lock, hand-over, idle check and ComfyUI arguments ($checks checks)"
} finally {
 Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
