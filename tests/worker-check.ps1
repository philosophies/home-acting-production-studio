$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
foreach ($file in 'pipeline\ryzen\Start-RenderWorker.ps1','Test-RyzenStudio.ps1') {
 $tokens=$null
 $errors=$null
 $tree=[System.Management.Automation.Language.Parser]::ParseFile((Join-Path $root $file),[ref]$tokens,[ref]$errors)
 if ($errors) { throw $errors[0] }
 if ($file -like '*Start-RenderWorker*') {
  $cmd=$tree.Find({param($x) $x -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $x.Name -eq 'Move-QueueRecord'},$true)
  . ([scriptblock]::Create($cmd.Extent.Text))
 }
}
$source=[IO.Path]::GetTempFileName()
$dest=$source+'.done'
try {
 $hold=[IO.File]::Open($source,'Open','ReadWrite','None')
 try {
  $timer=[Diagnostics.Stopwatch]::StartNew()
  try {Move-QueueRecord $source $dest; throw 'Moved locked file'} catch {
   if ($timer.Elapsed.TotalSeconds -lt 2.6) {throw 'Did not retry'}
  }
 } finally {$hold.Dispose()}
 Move-QueueRecord $source $dest
 if (-not (Test-Path -LiteralPath $dest)) {throw 'Missing destination'}
 'PASS Windows PowerShell syntax and bounded sharing retries'
} finally {
 foreach($p in $source,$dest) {if(Test-Path -LiteralPath $p){Remove-Item -LiteralPath $p}}
}
