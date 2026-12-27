[CmdletBinding()]
param(
    [string]$RepositoryRoot = (Split-Path -Parent $PSScriptRoot)
)

# Compares the public types and functions of the HTTPS, HTTP/2, QUIC and HTTP/3
# modules with the contracts below in scripts/contracts, and checks that the
# programs and runners which test them are present.
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
$root = [System.IO.Path]::GetFullPath($RepositoryRoot)
$contracts = Join-Path $root "scripts\contracts"
$schemas = [ordered]@{
    "http-secure" = "network-surface.schema.json"
    "http2" = "network-protocol.schema.json"
    "http3-server" = "network-surface.schema.json"
    "http3-client" = "network-protocol.schema.json"
    "quic-client" = "network-protocol.schema.json"
}

function Get-PublicSurface([string]$Path) {
    $owner = $null
    foreach ($line in [System.IO.File]::ReadAllLines($Path)) {
        if ($line -cmatch '^impl (.+?) \{$') { $owner = $Matches[1] }
        elseif ($line.StartsWith('}', [System.StringComparison]::Ordinal)) { $owner = $null }
        elseif ($null -ne $owner) {
            if ($line -cmatch '^    public ([A-Za-z][A-Za-z0-9]*):') { "$owner.$($Matches[1])" }
        }
        elseif ($line -cmatch '^public (?:struct|enum) ([A-Za-z0-9]+)') { $Matches[1] }
        elseif ($line -cmatch '^public ([a-z][A-Za-z0-9]*)[ :]') { $Matches[1] }
    }
}

foreach ($name in $schemas.Keys) {
    $text = [System.IO.File]::ReadAllText((Join-Path $contracts "$name.json"))
    if (-not (Test-Json -Json $text -SchemaFile (Join-Path $contracts $schemas[$name]))) {
        throw "$name contract does not satisfy its schema"
    }
    $contract = $text | ConvertFrom-Json
    if ($contract.contract -cne $name) { throw "$name contract has the name $($contract.contract)" }

    $count = 0
    foreach ($module in $contract.modules) {
        $path = Join-Path $root $module.source
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "$name source is missing: $($module.source)" }
        if (-not [System.IO.File]::ReadAllText($path).Contains("namespace $($module.module)", [System.StringComparison]::Ordinal)) {
            throw "$($module.source) does not hold $($module.module)"
        }
        $present = @(Get-PublicSurface $path)
        $recorded = @($module.surfaces)
        $added = @($present | Where-Object { $recorded -cnotcontains $_ })
        $missing = @($recorded | Where-Object { $present -cnotcontains $_ })
        if ($added.Count -gt 0) { throw "$($module.module) has public names that its contract does not record: $($added -join ', ')" }
        if ($missing.Count -gt 0) { throw "$($module.module) lacks public names of its contract: $($missing -join ', ')" }
        $count += $recorded.Count
    }

    foreach ($probe in $contract.probes) {
        $paths = @($probe.programs)
        foreach ($field in @("runner", "expected")) {
            if ($probe.PSObject.Properties.Name -ccontains $field) { $paths += $probe.$field }
        }
        foreach ($path in $paths) {
            if (-not (Test-Path -LiteralPath (Join-Path $root $path) -PathType Leaf)) { throw "$name probe is missing: $path" }
        }
    }
    Write-Host "[$name contract] PASS $($contract.modules.Count) modules, $count surfaces, $($contract.invariants.Count) invariants"
}

foreach ($gateName in @(
    "verify-selfhost-stage2.ps1",
    "verify-selfhost-stage3.ps1",
    "verify-selfhost-stage2-linux.ps1",
    "verify-selfhost-stage3-linux.ps1"
)) {
    $gate = [System.IO.File]::ReadAllText((Join-Path $root "scripts\$gateName"))
    if (-not $gate.Contains("verify-network-surface-contract.ps1", [System.StringComparison]::Ordinal)) {
        throw "$gateName does not run the network surface contract"
    }
}
