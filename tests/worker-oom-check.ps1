#Requires -Version 5.1
# The render worker runs a ComfyUI job once more after a GPU out-of-memory error, and only then.
# Loads Test-GpuOom and Invoke-ComfyJob from the real script and stubs ComfyUI. Run with Windows PowerShell 5.1:
#   powershell.exe -NoProfile -File tests\worker-oom-check.ps1
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$file = Join-Path $root 'pipeline\ryzen\Start-RenderWorker.ps1'
$tokens = $null; $errors = $null
$tree = [System.Management.Automation.Language.Parser]::ParseFile($file, [ref]$tokens, [ref]$errors)
if ($errors) { throw $errors[0] }
foreach ($name in 'Test-GpuOom', 'Invoke-ComfyJob') {
 $fn = $tree.Find({ param($x) $x -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $x.Name -eq $name }, $true)
 if (-not $fn) { throw "missing $name" }
 . ([scriptblock]::Create($fn.Extent.Text))
}
$pat = $tree.Find({ param($x) $x -is [System.Management.Automation.Language.AssignmentStatementAst] -and $x.Left.Extent.Text -eq '$gpuOomPattern' }, $true)
. ([scriptblock]::Create($pat.Extent.Text))

function New-TestHistory([string]$id, [string]$message, [string]$type = 'execution_error') {
 $o = @{ $id = @{ status = @{ status_str = 'error'; completed = $false
     messages = @(, @('execution_start', @{ prompt_id = $id }), @($type, @{ node_id = '6'; exception_message = $message })) } } }
 return ($o | ConvertTo-Json -Depth 8)
}
$oom = 'Allocation on device 0 would exceed allowed memory. (out of memory)'
$checks = 0
function Assert-Check($cond, $what) { if (-not $cond) { throw "FAIL $what" }; $script:checks++ }

Assert-Check (Test-GpuOom (New-TestHistory 'p1' $oom) 'p1') 'recognises the out-of-memory message'
Assert-Check (Test-GpuOom (New-TestHistory 'p1' 'torch.OutOfMemoryError: CUDA') 'p1') 'recognises OutOfMemoryError'
Assert-Check (-not (Test-GpuOom (New-TestHistory 'p1' 'Value not in list: ckpt_name') 'p1')) 'ignores other errors'
Assert-Check (-not (Test-GpuOom (New-TestHistory 'p1' $oom 'execution_interrupted') 'p1')) 'ignores other message types'
Assert-Check (-not (Test-GpuOom (New-TestHistory 'p1' $oom) 'p2')) 'needs the same prompt id'
Assert-Check (-not (Test-GpuOom '{"p1": {"outputs": {}}}' 'p1')) 'history without status'
Assert-Check (-not (Test-GpuOom 'not json' 'p1')) 'malformed history'

# Invoke-ComfyJob with ComfyUI stubbed: each element of $plan is one attempt's outcome
$tmp = Join-Path ([IO.Path]::GetTempPath()) ('vp-oom-' + [guid]::NewGuid().ToString('N'))
$running = Join-Path $tmp 'running'; $done = Join-Path $tmp 'done'
New-Item -ItemType Directory -Force -Path $running, $done | Out-Null
function Test-Comfy { return $true }
function Start-Comfy([string]$id) {}
function Start-Sleep { param([int]$Seconds) }
function Clear-ComfyVram { $script:freed++ }
function Invoke-ComfyPrompt([string]$id, [string]$log, [string]$body) {
 $script:calls++
 $outcome = $script:plan[$script:calls - 1]
 $p = "prompt$($script:calls)"
 if ($outcome -eq 'ok') { [IO.File]::WriteAllText((Join-Path $done "$id.history.json"), '{"ok":1}'); return 'done' }
 return , @((New-TestHistory $p $outcome), $p)
}
function Invoke-TestJob($plan) {
 $script:plan = $plan; $script:calls = 0; $script:freed = 0
 Get-ChildItem $done | Remove-Item
 $log = Join-Path $done 'job.log'
 Set-Content -LiteralPath (Join-Path $running 'job.prompt') -Value '{}'
 try { Invoke-ComfyJob 'job' $log; $r = 'done' } catch { $r = "$_" }
 return [pscustomobject]@{ result = $r; calls = $script:calls; freed = $script:freed
  log = (Get-Content -LiteralPath $log -Raw -ErrorAction SilentlyContinue)
  history = (Get-Content -LiteralPath (Join-Path $done 'job.history.json') -Raw -ErrorAction SilentlyContinue)
  first = (Test-Path -LiteralPath (Join-Path $done 'job.attempt1.history.json')) }
}
try {
 $r = Invoke-TestJob @('ok')
 Assert-Check ($r.result -eq 'done' -and $r.calls -eq 1 -and $r.freed -eq 0) 'a good job runs once'
 $r = Invoke-TestJob @($oom, 'ok')
 Assert-Check ($r.result -eq 'done' -and $r.calls -eq 2 -and $r.freed -eq 1) 'out of memory is freed and run again'
 Assert-Check ($r.log -match 'WORKER GPU out of memory' -and $r.first -and $r.history -match '"ok"') 'retry is logged, both histories kept'
 $r = Invoke-TestJob @($oom, $oom)
 Assert-Check ($r.result -match 'ComfyUI reported an error' -and $r.calls -eq 2 -and $r.freed -eq 1) 'a second out of memory fails'
 Assert-Check ($r.history -match 'prompt2') 'the failed retry history is the one the ROG reads'
 $r = Invoke-TestJob @('bad node input')
 Assert-Check ($r.result -match 'ComfyUI reported an error' -and $r.calls -eq 1 -and $r.freed -eq 0) 'other errors fail at once'
 Assert-Check ($r.history -match 'bad node input') 'other errors keep their history'
} finally { Remove-Item -LiteralPath $tmp -Recurse -Force }
"PASS render worker out-of-memory retry ($checks checks)"
