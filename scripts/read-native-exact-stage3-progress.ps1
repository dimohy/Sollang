[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$OutputDirectory,
    [ValidateRange(1, 100000)][int]$ExpectedPerGeneration = 357
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = [IO.Path]::GetFullPath($OutputDirectory)
$labels = @('stage2', 'stage3')
$stage2SharesStage3Execution = $false
$planStarted = [datetimeoffset]::MinValue
$plannedCompilerHashes = @{}
$planPath = Join-Path $root 'stage3-execution-plan.json'
if (Test-Path -LiteralPath $planPath -PathType Leaf) {
    $plan = [IO.File]::ReadAllText($planPath) | ConvertFrom-Json
    $stage2SharesStage3Execution = $plan.stage2SharesStage3Execution
    if ($stage2SharesStage3Execution) { $labels = @('stage3') }
    if ($plan.schemaVersion -ne 1 -or $stage2SharesStage3Execution -isnot [bool] -or
        $plan.fixturesPerGeneration -lt 1 -or $plan.fixturesPerGeneration -gt 100000 -or
        (@($plan.generations.Name) -join ',') -cne ($labels -join ',')) {
        throw "invalid native-exact execution plan: $planPath"
    }
    if ($PSBoundParameters.ContainsKey('ExpectedPerGeneration') -and $ExpectedPerGeneration -ne $plan.fixturesPerGeneration) {
        throw "unexpected native-exact fixture count: $planPath"
    }
    $ExpectedPerGeneration = [int]$plan.fixturesPerGeneration
    $planStarted = [datetimeoffset]$plan.startedAtUtc
    foreach ($generation in $plan.generations) {
        if ($generation.CompilerSha256 -cnotmatch '^[A-F0-9]{64}$') {
            throw "invalid native-exact compiler identity: $planPath"
        }
        $plannedCompilerHashes[$generation.Name] = $generation.CompilerSha256
    }
}

function Read-GenerationProgress([string]$Label) {
    $path = Join-Path $root "$Label-batch-results.json"
    $pending = [pscustomobject]@{ label = $Label; state = 'pending'; completed = 0; passed = 0; failed = 0; missing = $ExpectedPerGeneration; total = $ExpectedPerGeneration }
    if (-not (Test-Path -LiteralPath $path -PathType Leaf) -or
        [IO.File]::GetLastWriteTimeUtc($path) -lt $planStarted.UtcDateTime) {
        return $pending
    }
    $report = [IO.File]::ReadAllText($path) | ConvertFrom-Json
    $identity = $report.PSObject.Properties['compilerSha256']
    if ($plannedCompilerHashes.ContainsKey($Label) -and
        ($null -eq $identity -or $identity.Value -cne $plannedCompilerHashes[$Label])) {
        return $pending
    }
    if ($report.schemaVersion -ne 1 -or $report.label -cne $Label -or $report.platform -cne 'windows' -or
        $report.total -ne $ExpectedPerGeneration -or $report.completed -lt 0 -or $report.completed -gt $report.total -or
        $report.passed -lt 0 -or $report.failed -lt 0 -or $report.missing -lt 0 -or
        $report.completed -ne ($report.passed + $report.failed) -or $report.missing -ne ($report.total - $report.completed) -or
        @($report.results).Count -ne $report.completed) {
        throw "invalid native-exact progress report: $path"
    }
    [pscustomobject]@{ label = $Label; state = $report.state; completed = [int]$report.completed; passed = [int]$report.passed; failed = [int]$report.failed; missing = [int]$report.missing; total = [int]$report.total }
}

$generations = @($labels | ForEach-Object { Read-GenerationProgress $_ })
$completed = [int](($generations | Measure-Object completed -Sum).Sum)
$total = $ExpectedPerGeneration * $labels.Count
[pscustomobject]@{
    schemaVersion = 1
    completed = $completed
    total = $total
    percent = [Math]::Round(($completed * 100.0) / $total, 1)
    failed = [int](($generations | Measure-Object failed -Sum).Sum)
    stage2SharesStage3Execution = $stage2SharesStage3Execution
    generations = $generations
} | ConvertTo-Json -Depth 5

