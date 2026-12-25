#Requires -Version 5.1
#Requires -RunAsAdministrator
<#
Host Self-Tape Studio for the whole home network (run once, as administrator, on the host PC).
  - installs it (setup.ps1) if needed
  - asks for a studio PIN and makes the HTTPS certificates (network.py enable), and checks they were saved
  - opens TCP 8650 in Windows Firewall for Private (home) networks, devices on the local subnet only
  - starts the studio, hidden, whenever this user logs on
  - tests itself before it says Done
Re-running it is safe. -KeepPin reuses the existing PIN and certificates. Undo with:  .\host-setup.ps1 -Remove

Why the firewall rule is by port, not by program: a venv's python.exe/pythonw.exe is only a launcher that starts
the real interpreter (e.g. ...\Python313\pythonw.exe), and that real process owns the listening socket. A rule for
the venv's pythonw.exe never matches it (found on the Ryzen, 2026-12-12).
#>
param([switch]$Remove, [switch]$KeepPin)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$rule = 'Self-Tape Studio (home network)'
$task = 'Self-Tape Studio'
$port = 8650

function Stop-Studio {
  # Whatever is listening on the studio's port (e.g. a copy started by "Start Self-Tape Studio.cmd", which only
  # listens on 127.0.0.1) is stopped. Its venv launcher exits by itself once the real interpreter is gone.
  Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique |
    ForEach-Object { Write-Host "Stopping the studio copy already running (process $_)"; Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }
  Start-Sleep -Seconds 2
}

if ($Remove) {
  Get-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue | Remove-NetFirewallRule
  Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction SilentlyContinue
  & .\venv\Scripts\python.exe network.py disable
  Stop-Studio
  Write-Host 'Removed the firewall rule and auto-start. The studio is back to this-computer-only.'
  return
}

# 1. install
if (-not (Test-Path .\venv\Scripts\python.exe) -or -not (Test-Path .\models\kokoro-v1.0.onnx)) { & .\setup.ps1 }

# 2. PIN + certificates, and make sure they were really saved
$cfgOk = { (Test-Path .\server.json) -and (Test-Path .\certs\server.crt) -and
           ((Get-Content .\server.json -Raw | ConvertFrom-Json).host -eq '0.0.0.0') }
if (-not ($KeepPin -and (& $cfgOk))) {
  & .\venv\Scripts\python.exe network.py enable
  if ($LASTEXITCODE -ne 0) { throw 'PIN setup did not finish (see the message above); nothing else was changed. Run this again.' }
}
if (-not (& $cfgOk)) { throw "Home-network settings were not saved in $PSScriptRoot\server.json / certs. Nothing else was changed." }
Write-Host 'Home-network settings saved (HTTPS on, PIN set).'

# 3. firewall: TCP 8650 from this home network only
Get-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName $rule -Direction Inbound -Protocol TCP -LocalPort $port -Profile Private `
  -RemoteAddress LocalSubnet -Action Allow -Description 'Self-Tape Studio on the home network (host-setup.ps1)' | Out-Null
# A "Cancel" on Windows' "allow Python?" prompt leaves Block rules for the interpreter, and Block beats Allow.
$real = (Get-Content .\venv\pyvenv.cfg | Where-Object { $_ -match '^home\s*=' }) -replace '^home\s*=\s*', ''
if ($real) {
  Get-NetFirewallApplicationFilter | Where-Object { $_.Program -like "$real\python*.exe" -or $_.Program -like "$PSScriptRoot\venv\*" } |
    Get-NetFirewallRule | Where-Object { $_.Direction -eq 'Inbound' -and $_.Action -eq 'Block' } | ForEach-Object {
      Write-Host "Removing a firewall rule that blocked the studio's Python: '$($_.DisplayName)'"
      $_ | Remove-NetFirewallRule
    }
}
$public = Get-NetConnectionProfile | Where-Object NetworkCategory -eq 'Public'
if ($public) {
  Write-Warning ("These connections are marked Public, so other devices cannot reach the studio through them: " + (($public | ForEach-Object InterfaceAlias) -join ', ') +
    ". If that is your home network, set it to Private: Settings > Network & internet > (your connection) > Network profile type > Private.")
}

# 4. start at logon (and now), with only one copy running
$python = (Resolve-Path .\venv\Scripts\pythonw.exe).Path
$action = New-ScheduledTaskAction -Execute $python -Argument 'app.py' -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
Stop-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue
Stop-Studio
Start-ScheduledTask -TaskName $task

# 5. self-test: listening on all addresses, and answering HTTPS on this PC's home address
$ips = @(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -match '^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)' -and $_.AddressState -eq 'Preferred' } | ForEach-Object IPAddress)
$listen = $null
for ($i = 0; $i -lt 30 -and -not $listen; $i++) {
  Start-Sleep -Seconds 2
  $listen = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
}
if (-not $listen) { throw "The studio did not start listening on port $port. Try 'Start Self-Tape Studio.cmd' to see its error." }
if (@($listen | Where-Object LocalAddress -in '0.0.0.0', '::').Count -eq 0) {
  throw "The studio is listening only on $(($listen.LocalAddress) -join ', '), not on the home network. Another copy may still be running: restart the PC and run this again."
}
$ok = $false
foreach ($ip in $ips) {
  try {
    $tcp = New-Object Net.Sockets.TcpClient; $tcp.Connect($ip, $port)
    $ssl = New-Object Net.Security.SslStream($tcp.GetStream(), $false, { $true })
    $ssl.AuthenticateAsClient($ip, $null, [Security.Authentication.SslProtocols]::Tls12, $false); $ssl.Dispose(); $tcp.Dispose()
    Write-Host "Self-test OK: https://${ip}:$port answers."
    $ok = $true
  } catch { Write-Warning "Self-test: https://${ip}:$port did not answer ($($_.Exception.Message))" }
}
if (-not $ok) { throw 'The studio is running but did not answer HTTPS on the home address.' }

$name = $env:COMPUTERNAME.ToLower()
Write-Host ''
Write-Host 'Done. The studio starts by itself when you log on to this PC. Open it from other devices at:'
Write-Host "   https://$name.local:$port"
foreach ($ip in $ips) { Write-Host "   https://${ip}:$port" }
Write-Host 'Each device trusts it once: open the address, continue past the warning, tap "Set up this device".'
Write-Host 'Tip: in your router, reserve this PC''s IP address so the https:// address never changes.'
