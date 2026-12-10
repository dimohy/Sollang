[CmdletBinding()]
param(
    [string]$Suite,
    [switch]$Run,
    [switch]$Json,
    [string]$Index = 'artifacts/verification/current/index.json'
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$catalog = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'contracts/verification-suites.json') -Raw | ConvertFrom-Json
if ($catalog.schemaVersion -ne 1) { throw 'VERIFICATION_CATALOG_VERSION' }
$ids = @($catalog.suites.id)
if (@($ids | Select-Object -Unique).Count -ne $ids.Count) { throw 'VERIFICATION_DUPLICATE_SUITE_ID' }
foreach ($item in $catalog.suites) {
    foreach ($relative in @($item.entryPoints) + @($item.definitions)) {
        $path = [IO.Path]::GetFullPath(($relative -split '#', 2)[0], $repo)
        if (-not $path.StartsWith($repo + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase) -or
            -not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "VERIFICATION_CATALOG_PATH: $relative" }
    }
}
if (-not $Suite) {
    if ($Run) { throw 'VERIFICATION_SUITE_REQUIRED' }
    if ($Json) { $catalog | ConvertTo-Json -Depth 12 }
    else { $catalog.suites | Select-Object id, name, grouping, entryPoints | Format-Table -AutoSize -Wrap }
    return
}
$selected = @($catalog.suites | Where-Object id -CEQ $Suite)
if ($selected.Count -ne 1) { throw "VERIFICATION_UNKNOWN_SUITE: $Suite" }
if (-not $Run) { $selected[0] | ConvertTo-Json -Depth 12; return }
if ($selected[0].execution -cne 'workflow') { throw 'VERIFICATION_SCOPE_NOT_READY' }
$artifactRoot = [IO.Path]::GetFullPath((Join-Path $repo 'artifacts')) + [IO.Path]::DirectorySeparatorChar
function Resolve-OwnedRecord([string]$Name) {
    $path = [IO.Path]::GetFullPath($Name, $repo)
    if (-not $path.StartsWith($artifactRoot, [StringComparison]::OrdinalIgnoreCase)) { throw 'VERIFICATION_RECORD_OUTSIDE_ARTIFACTS' }
    $parent = [IO.DirectoryInfo]::new((Split-Path -Parent $path))
    if ((Test-Path -LiteralPath $path) -and ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'VERIFICATION_RECORD_REPARSE_POINT'
    }
    while ($parent -and $parent.FullName.StartsWith($repo + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        if ($parent.Exists -and ($parent.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'VERIFICATION_RECORD_REPARSE_POINT' }
        $parent = $parent.Parent
    }
    return $path
}
$indexPath = Resolve-OwnedRecord $Index
$current = Get-Content -LiteralPath $indexPath -Raw | ConvertFrom-Json
if ($current.schemaVersion -ne 1) { throw 'VERIFICATION_INDEX_VERSION' }
$bindings = @($current.suites | Where-Object id -CEQ $Suite)
if ($bindings.Count -ne 1) { throw 'VERIFICATION_SUITE_NOT_PREPARED' }
$binding = $bindings[0]
$planPath = Resolve-OwnedRecord $binding.plan.path
$statePath = Resolve-OwnedRecord $binding.state
if ((Get-FileHash -LiteralPath $planPath -Algorithm SHA256).Hash -cne $binding.plan.sha256) { throw 'VERIFICATION_PLAN_CHANGED' }
$plan = Get-Content -LiteralPath $planPath -Raw | ConvertFrom-Json
if (Test-Path -LiteralPath $statePath) {
    $state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
    if ($state.runId -cne $plan.runId -or $state.planSha256 -ine $binding.plan.sha256) { throw 'VERIFICATION_STATE_PLAN_MISMATCH' }
    # Display an existing run. Never repeat a completed, active, or failed run.
    [ordered]@{suite=$Suite; action='existing-run'; status=$state.status; state=$statePath; runId=$state.runId} | ConvertTo-Json
    return
}
if (-not $binding.approvedForExecution) { throw 'VERIFICATION_PLAN_NOT_APPROVED' }
$workflowRunner = [IO.Path]::GetFullPath($catalog.workflowRunner, $repo)
if (-not (Test-Path -LiteralPath $workflowRunner -PathType Leaf)) { throw 'VERIFICATION_WORKFLOW_RUNNER_MISSING' }
& node $workflowRunner $planPath $statePath
if ($LASTEXITCODE -ne 0) { throw "VERIFICATION_WORKFLOW_FAILED: $LASTEXITCODE" }
