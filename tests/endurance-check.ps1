$ErrorActionPreference='Stop'
$s=Get-Content "$PSScriptRoot\..\Test-RyzenStudio.ps1" -Raw
$i=$s.IndexOf('   $ram = $s.CounterSamples')
$j=$s.IndexOf('   if ($pressure -ge 30',$i)
$check=[scriptblock]::Create($s.Substring($i,$j-$i))
$base=Join-Path $env:TEMP ([guid]::NewGuid().ToString())
$runId='fixture'
$guard=Join-Path $base 'cancel.flag'
$jobs=New-Item -ItemType Directory -Path "$base\render-queue\jobs" -Force
try {
 Set-Content "$jobs\stress_fixture_1.json" '{}'
 $low=0
 $s=[pscustomobject]@{CounterSamples=@([pscustomobject]@{Path='\memory\available mbytes';CookedValue=511},
 [pscustomobject]@{Path='committed bytes';CookedValue=20GB},
 [pscustomobject]@{Path='commit limit';CookedValue=26GB})}
 for($n=0;$n -lt 9;$n++){. $check}
 if(Test-Path $guard){throw 'Stopped too soon'}
 $s.CounterSamples[0].CookedValue=512
 . $check
 if($low -ne 0){throw 'Did not reset'}
 $s.CounterSamples[0].CookedValue=300
 for($n=0;$n -lt 10;$n++){. $check}
 if((Get-Content $guard) -notlike 'Available RAM*'){throw 'Did not stop at threshold'}
 Remove-Item -LiteralPath $guard
 $s.CounterSamples[0].CookedValue=6144
 $s.CounterSamples[2].CookedValue=20GB+400MB
 for($n=0;$n -lt 10;$n++){. $check}
 if(!(Test-Path $guard)){throw 'Missed commit pressure'}
 Remove-Item -LiteralPath $guard
 $s.CounterSamples[2].CookedValue=26GB
 Set-Content "$jobs\another-job.json" '{}'
 . $check
 if((Get-Content $guard) -ne 'Other studio work detected'){throw 'Missed second user'}
 'PASS guard hysteresis, simultaneous jobs and synthetic isolation'
} finally {
 foreach($name in 'cancel.flag','render-queue\jobs\stress_fixture_1.json','render-queue\jobs\another-job.json'){
  Remove-Item -LiteralPath (Join-Path $base $name) -ErrorAction SilentlyContinue
 }
 [IO.Directory]::Delete($jobs.FullName)
 [IO.Directory]::Delete("$base\render-queue")
 [IO.Directory]::Delete($base)
}
