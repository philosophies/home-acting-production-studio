$ErrorActionPreference='Stop'
$ff=(Get-Command ffmpeg.exe).Source
$source=Get-Content "$PSScriptRoot\..\Test-RyzenStudio.ps1" -Raw
$start=$source.IndexOf('$info = New-Object System.Diagnostics.ProcessStartInfo')
$end=$source.IndexOf('if (-not $p.WaitForExit',$start)
if ($start -lt 0 -or $end -lt 0){throw 'Encoder missing'}
$block=$source.Substring($start,$end-$start)
& ([scriptblock]::Create($block+'if (-not $p.WaitForExit(90000)){ $p.Kill();throw "Timed out" }
if ($p.ExitCode){throw $errorsRead.Result}
$p.Dispose()'))
'450 frames passed'
