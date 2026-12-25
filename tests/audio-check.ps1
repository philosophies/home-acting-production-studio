$ErrorActionPreference='Stop'
$s=Get-Content "$PSScriptRoot\..\Test-RyzenStudio.ps1" -Raw
$i=$s.IndexOf('     try {',$s.IndexOf('$tag-$i.wav.part'))
$publish=[scriptblock]::Create($s.Substring($i,$s.IndexOf('     Add-Content',$i)-$i))
$i=$s.IndexOf(' foreach ($kind in ''reader''')
$report=[scriptblock]::Create($s.Substring($i,$s.IndexOf(' S ''''; S ("Problems',$i)-$i))
$tag='fixture'
$i=1
$out=Join-Path $env:TEMP ([guid]::NewGuid().ToString())
$folder=New-Item -ItemType Directory -Path "$out\tts" -Force
$p=@{OutFile="$out\tts\$tag-$i.wav.part"}
function Invoke-WebRequest($OutFile){
 [IO.File]::WriteAllText($OutFile,'partial')
 if(Get-ChildItem "$out\tts\*.wav"){throw 'Exposed partial file'}
 if($interrupt){throw 'Interrupted'}
 [IO.File]::AppendAllText($OutFile,' complete')
}
try {
 $interrupt=$true
 try { & $publish;throw 'Missed failure' } catch { if($_.Exception.Message -ne 'Interrupted'){throw} }
 if(Get-ChildItem "$out\tts"){throw 'Left temporary file'}
 $interrupt=$false
 & $publish
 if([IO.File]::ReadAllText("$out\tts\fixture-1.wav") -ne 'partial complete'){throw 'Bad handoff'}
 $hc='reader','describe','whisper','encode15s'|ForEach-Object {[pscustomobject]@{what=$_}}
 $errors=New-Object System.Collections.ArrayList
 & $report
 if($errors.Count){throw 'False failure'}
 $hc+=[pscustomobject]@{what='whisper-error'}
 & $report
 if($errors.Count -ne 1){throw 'Missed failure'}
 'PASS interrupted and complete audio handoff and helper summary'
} finally {
 Remove-Item -LiteralPath "$out\tts\fixture-1.wav" -ErrorAction SilentlyContinue
 [IO.Directory]::Delete($folder.FullName)
 [IO.Directory]::Delete($out)
}
