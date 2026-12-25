$ErrorActionPreference='Stop'
$tokens=$null
$errors=$null
$tree=[System.Management.Automation.Language.Parser]::ParseFile("$PSScriptRoot\..\Test-RyzenStudio.ps1",[ref]$tokens,[ref]$errors)
if($errors){throw $errors[0]}
foreach ($name in 'Med','PhaseOf'){
 $cmd=$tree.Find({param($x) $x -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $x.Name -eq $name},$true)
 . ([scriptblock]::Create($cmd.Extent.Text))
}
$phases=@('time,phase','23:59:11,setup','23:59:20,idle','00:01:00,voices') | ConvertFrom-Csv
if((PhaseOf '23:59:21') -ne 'idle' -or (PhaseOf '00:00:30') -ne 'idle' -or (PhaseOf '00:01:01') -ne 'voices'){throw 'Midnight attribution'}
if((Med @(2,3,7,21)) -ne 5 -or (Med @(3,2,11)) -ne 3 -or (Med @()) -ne '-'){throw 'Median'}
'PASS midnight rollover and odd/even/empty medians'
