$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot
$tokens=$null
$errors=$null
$tree=[System.Management.Automation.Language.Parser]::ParseFile("$root\pipeline\ryzen\Start-RenderWorker.ps1",[ref]$tokens,[ref]$errors)
$cmd=$tree.Find({param($x) $x -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $x.Name -eq 'Get-StudioGpuLease'},$true)
. ([scriptblock]::Create($cmd.Extent.Text))
$folder=Join-Path $env:TEMP ([guid]::NewGuid().ToString())
$null=New-Item -ItemType Directory -Path "$folder\jobs"
$lease=$null
try {
 $lease=Get-StudioGpuLease $folder
 python -B "$PSScriptRoot\gpu_fixture.py" $folder blocked
 if($LASTEXITCODE){throw 'Voice acquired during render'}
 $lease.Dispose()
 $p=Start-Process python -ArgumentList "-B `"$PSScriptRoot\gpu_fixture.py`" `"$folder`" hold" -PassThru -WindowStyle Hidden
 $until=(Get-Date).AddSeconds(10)
 while(!(Test-Path "$folder\ready") -and !$p.HasExited -and (Get-Date) -lt $until){Start-Sleep -Milliseconds 100}
 if(!(Test-Path "$folder\ready")){throw 'Voice worker not ready'}
 if(Get-StudioGpuLease $folder){throw 'Render acquired during voice work'}
 Set-Content "$folder\jobs\fixture.json" '{}'
 if(!$p.WaitForExit(5000) -or $p.ExitCode -ne 0){throw 'Voice did not yield'}
 $lease=Get-StudioGpuLease $folder
 if(!$lease){throw 'Lease leaked'}
 'PASS mutual exclusion, queued render detection and process exit recovery'
} finally {
 if($lease){$lease.Dispose()}
 foreach($name in 'jobs\fixture.json','ready','studio-gpu.lock'){Remove-Item -LiteralPath (Join-Path $folder $name) -ErrorAction SilentlyContinue}
 [IO.Directory]::Delete("$folder\jobs")
 [IO.Directory]::Delete($folder)
}
