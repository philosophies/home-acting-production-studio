#Requires -Version 5.1
#Requires -RunAsAdministrator
<#
Lets the ROG open this Ryzen's ComfyUI page (http://192.0.2.10:8188). Run once, as administrator, on the Ryzen.

ComfyUI has no password, so only the computers named in -Peers may connect:
  - an Allow rule for TCP 8188 on this PC's home address, from those computers only (Private network)
  - a Block rule for TCP 8188 from every other address, on every network. Block beats Allow in Windows Firewall, so
    this also overrides any "allow Python" rule Windows may have made for ComfyUI's python.exe earlier
Then it writes comfy-lan.json, which tells the render worker to listen on the home address as well. The worker only
does that once this file exists, so the port is never reachable without the rules above.

Re-running it is safe. Undo with:  .\Open-ComfyForROG.ps1 -Remove
Tip: reserve the ROG's address (192.0.2.20) in the router, or the rule stops matching if it changes.
#>
param(
 [string]$Bind = '192.0.2.10',          # this Ryzen's home address
 [string[]]$Peers = @('192.0.2.20'),    # the ROG
 [int]$Port = 8188,
 [switch]$Remove
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$lanPath = Join-Path $root 'comfy-lan.json'
$allow = 'HomeActingStudio ComfyUI - allowed computers'
$block = 'HomeActingStudio ComfyUI - everyone else'

function Remove-Rules {
 foreach ($n in $allow, $block) { Get-NetFirewallRule -Name $n -ErrorAction SilentlyContinue | Remove-NetFirewallRule }
}

if ($Remove) {
 Remove-Item -LiteralPath $lanPath -ErrorAction SilentlyContinue      # the worker goes back to this-PC-only first
 Remove-Rules
 Write-Host "Removed. The render worker's ComfyUI listens on this PC only again (from its next start)."
 return
}

if (-not (Get-NetIPAddress -IPAddress $Bind -ErrorAction SilentlyContinue)) {
 throw "This PC does not have the address $Bind. Run it with -Bind <this PC's home address>."
}
foreach ($p in $Peers) { if ($p -notmatch '^\d{1,3}(\.\d{1,3}){3}$') { throw "Not an IPv4 address: $p" } }
foreach ($prof in Get-NetFirewallProfile -PolicyStore ActiveStore) {
 if ([string]$prof.Enabled -eq 'False' -or [string]$prof.DefaultInboundAction -eq 'Allow') {
  throw "Windows Firewall must be on and block incoming connections by default ($($prof.Name) profile). Nothing was changed."
 }
}

# every IPv4 address except the peers, as ranges, for the Block rule
function ConvertTo-Num([string]$ip) { $b = ([Net.IPAddress]::Parse($ip)).GetAddressBytes(); [uint32](([uint32]$b[0] -shl 24) -bor ([uint32]$b[1] -shl 16) -bor ([uint32]$b[2] -shl 8) -bor $b[3]) }
function ConvertFrom-Num([uint32]$n) { '{0}.{1}.{2}.{3}' -f (($n -shr 24) -band 255), (($n -shr 16) -band 255), (($n -shr 8) -band 255), ($n -band 255) }
$others = @()
$first = [uint32]0
foreach ($n in ($Peers | ForEach-Object { ConvertTo-Num $_ } | Sort-Object -Unique)) {
 if ($n -gt $first) { $others += "$(ConvertFrom-Num $first)-$(ConvertFrom-Num ($n - 1))" }
 $first = [uint32]($n + 1)
}
$others += "$(ConvertFrom-Num $first)-255.255.255.255"

# the rules the old setup kit (Install-Performer.ps1) made for this port are retired, so only these two apply
Get-NetFirewallRule -Name 'HomeActingStudio-ServerComfy*' -ErrorAction SilentlyContinue | Disable-NetFirewallRule

Remove-Rules
New-NetFirewallRule -Name $block -DisplayName $block -Direction Inbound -Action Block -Profile Any -Protocol TCP `
 -LocalPort $Port -RemoteAddress $others -EdgeTraversalPolicy Block `
 -Description 'ComfyUI has no password: only the allowed computers may connect (Open-ComfyForROG.ps1)' | Out-Null
New-NetFirewallRule -Name $allow -DisplayName $allow -Direction Inbound -Action Allow -Profile Private -Protocol TCP `
 -LocalPort $Port -LocalAddress $Bind -RemoteAddress $Peers -EdgeTraversalPolicy Block `
 -Description "ComfyUI page for $($Peers -join ', ') (Open-ComfyForROG.ps1)" | Out-Null
foreach ($n in $allow, $block) {
 $r = Get-NetFirewallRule -Name $n -PolicyStore ActiveStore -ErrorAction SilentlyContinue
 if (-not $r -or [string]$r.Enabled -ne 'True') { throw "The firewall rule '$n' is not in effect (a group policy may override it). comfy-lan.json was not written." }
}

@{ Bind = $Bind; Port = $Port; Peers = $Peers; Set = (Get-Date -Format s) } | ConvertTo-Json |
 Set-Content -LiteralPath $lanPath -Encoding UTF8

$public = Get-NetConnectionProfile | Where-Object NetworkCategory -eq 'Public'
if ($public) { Write-Warning ("Marked Public, so the Allow rule does not apply there: " + (($public | ForEach-Object InterfaceAlias) -join ', ') + ". Set your home network to Private.") }

Write-Host ''
Write-Host "Done. Allowed: $($Peers -join ', '). Everyone else is blocked from port $Port."
Write-Host "On the ROG, open the 'Ryzen ComfyUI' shortcut (pipeline\Open-RyzenComfy.cmd): it asks the render worker to"
Write-Host "start ComfyUI if it is off, then opens http://${Bind}:$Port"
