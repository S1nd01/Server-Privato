# Run on Windows from a different network, with Tailscale active.
# Read-only diagnostic: no DNS or networking settings are changed.
[CmdletBinding()]
param(
    [ValidateSet('Online', 'Outage')][string]$Mode = 'Online',
    [string]$Homeserver,
    [string]$PiHole = '10.89.29.2',
    [string]$Fallback = '94.140.14.14'
)
$ErrorActionPreference = 'Stop'
if ($Mode -eq 'Online' -and [string]::IsNullOrWhiteSpace($Homeserver)) {
    throw 'Specify -Homeserver with the full .ts.net hostname (without https://).'
}

function Check-Dns {
    param([string]$Name, [string]$Server, [switch]$Tcp, [string]$Label)
    $arguments = @{ Name = $Name; Type = 'A'; DnsOnly = $true; NoHostsFile = $true; ErrorAction = 'Stop' }
    if ($Server) { $arguments.Server = $Server }
    if ($Tcp) { $arguments.TcpOnly = $true }
    $answers = @(Resolve-DnsName @arguments | Where-Object { $_.Type -eq 'A' -and $_.IPAddress })
    if ($answers.Count -eq 0) { throw "$Label returned no IPv4 answer for $Name" }
    Write-Host "OK: $Label ($Name)"
}

try {
    Check-Dns -Name 'example.com' -Server $Fallback -Label 'Independent filtered DNS'
    if ($Mode -eq 'Online') {
        Check-Dns -Name 'example.com' -Server $PiHole -Label 'Pi-hole UDP (default transport)'
        Check-Dns -Name 'example.com' -Server $PiHole -Tcp -Label 'Pi-hole TCP'
        $health = Invoke-WebRequest -Uri "https://$Homeserver/api/health" -UseBasicParsing -TimeoutSec 15
        if ($health.StatusCode -ne 200) { throw 'Homeserver API health did not return 200' }
        Write-Host 'OK: HTTPS and backend API'
        if (Test-NetConnection -ComputerName $PiHole -Port 80 -InformationLevel Quiet -WarningAction SilentlyContinue) {
            throw 'Direct HTTP to Pi-hole is reachable: restrict the Tailscale access policy to DNS TCP/UDP 53.'
        }
        Write-Host 'OK: direct Pi-hole HTTP port is not reachable'
    }
    else {
        Write-Host 'Outage mode: run with the server really unavailable; HTTPS on the server is expected to be down.'
    }
    Check-Dns -Name 'iana.org' -Label 'System DNS (not explicitly selecting a server)'
    $web = Invoke-WebRequest -Uri 'https://example.com/' -UseBasicParsing -TimeoutSec 20
    if ($web.StatusCode -ne 200) { throw 'Public HTTPS connectivity check failed' }
    Write-Host 'OK: public HTTPS'
    Write-Host 'Checks passed. Also verify the actual browser and Pi-hole Query Log; this test cannot prove every app uses Pi-hole.'
    exit 0
}
catch {
    Write-Error "Remote DNS diagnostic failed: $_" -ErrorAction Continue
    exit 1
}
