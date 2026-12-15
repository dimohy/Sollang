[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string[]]$CompilerCommand,
    [Parameter(Mandatory)] [string]$GraphRoot,
    [Parameter(Mandatory)] [string]$LlvmHome,
    [string]$StdlibRoot,
    [string]$TargetGraphRoot = $GraphRoot
)

# Share the CLI suite's 682 dependency graph. Each project has its own lock
# directory. An undeclared import stops the build immediately after resolution,
# so the diagnostic and the write policy can be checked without linking.
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$regression = Join-Path $repo "examples/regression"
$manifest = Join-Path $GraphRoot "app/sollang.project"
$source = Join-Path $regression "diagnostics/projects/undeclared-transitive/main.slg"
$expected = [IO.File]::ReadAllText(
    (Join-Path $regression "expected/682-native-dependency-graph.lock.txt")
).Replace("`r`n", "`n")
$stale = "stale lock`n"
$importError = "project 'app' imports undeclared dependency 'base'"
$staleError = "package lock is missing or out of date:"
$missingError = "package lock is missing:"
$absentPath = if ($TargetGraphRoot -eq $GraphRoot) { Join-Path $GraphRoot "absent" } else { "$TargetGraphRoot/absent" }
$manifestError = "project manifest not found: $absentPath"
$launcher = $CompilerCommand[0]
$prefix = @($CompilerCommand | Select-Object -Skip 1)
$failures = [Collections.Generic.List[string]]::new()

function Assert-ProjectLockCase {
    param(
        [string]$Id,
        [string]$FileName,
        [string]$Initial,
        [string]$Final,
        [string]$Diagnostic = $importError,
        [switch]$Locked,
        [switch]$MissingDependency,
        [switch]$Directory,
        [switch]$Resolve
    )
    $folder = Join-Path $GraphRoot $Id
    New-Item -ItemType Directory -Path $folder | Out-Null
    New-Item -ItemType Directory -Path (Join-Path $folder "src") | Out-Null
    $projectText = [IO.File]::ReadAllText($manifest)
    if ($MissingDependency) {
        if (-not $projectText.Contains('"../left"')) { throw "Missing dependency control is unavailable" }
        $projectText = $projectText.Replace('"../left"', '"../absent"')
    }
    [IO.File]::WriteAllText((Join-Path $folder $FileName), $projectText, [Text.UTF8Encoding]::new($false))
    Copy-Item -LiteralPath $source -Destination (Join-Path $folder "src/main.slg")
    $lock = Join-Path $folder "sollang.lock"
    if ($Initial.Length) {
        [IO.File]::WriteAllText($lock, $Initial, [Text.UTF8Encoding]::new($false))
        [IO.File]::SetLastWriteTimeUtc($lock, [datetime]::UnixEpoch.AddDays(10000))
        $before = [IO.File]::GetLastWriteTimeUtc($lock)
    }
    $project = "$TargetGraphRoot/$Id"
    if (-not $Directory) { $project += "/$FileName" }
    $operation = if ($Resolve) { "resolve" } else { "build" }
    $options = @($operation, "--project", $project)
    if (-not $Resolve) {
        $options += @("--llvm", $LlvmHome)
        if ($StdlibRoot) { $options += @("--stdlib", $StdlibRoot) }
    }
    if ($Locked) { $options += "--locked" }
    $output = (& $launcher @prefix @options 2>&1 | Out-String)
    $exitCode = $LASTEXITCODE
    $expectedExit = if ($Resolve) { 0 } else { 1 }
    $previousFailures = $failures.Count
    if ($exitCode -ne $expectedExit -or (-not $Resolve -and -not $output.Contains($Diagnostic))) {
        $failures.Add("$Id exited with $exitCode. Expected $expectedExit and '$Diagnostic'. $output")
    }
    if ($Final.Length) {
        $bytes = [IO.File]::ReadAllBytes($lock)
        if (-not [string]::Equals([Text.Encoding]::UTF8.GetString($bytes), $Final, [StringComparison]::Ordinal)) {
            $failures.Add("$Id produced unexpected lock bytes")
        }
        elseif ($Initial -ceq $Final -and [IO.File]::GetLastWriteTimeUtc($lock) -ne $before) {
            $failures.Add("$Id rewrote an unchanged lock")
        }
    }
    elseif (Test-Path -LiteralPath $lock) { $failures.Add("$Id created a lock") }
    if (Test-Path -LiteralPath "$lock.tmp") { $failures.Add("$Id left a temporary lock") }
    $status = if ($failures.Count -eq $previousFailures) { "passed" } else { "failed" }
    Write-Host "[project lock] $Id $status"
}

$default = "sollang.project"
$custom = "alternate.sollang.project"
$crlf = $expected.Replace("`n", "`r`n")
Assert-ProjectLockCase alternate-absent $custom "" ""
Assert-ProjectLockCase default-absent $default "" ""
Assert-ProjectLockCase default-stale $default $stale $expected
Assert-ProjectLockCase mixed-case "Sollang.Project" $stale $expected
Assert-ProjectLockCase directory-stale $default $stale $expected -Directory
Assert-ProjectLockCase alternate-locked $custom $stale $stale $staleError -Locked
Assert-ProjectLockCase alternate-missing $custom "" "" $missingError -Locked
Assert-ProjectLockCase missing-before-traversal $default "" "" $missingError -Locked -MissingDependency
Assert-ProjectLockCase missing-manifest $default "" "" $manifestError -MissingDependency
Assert-ProjectLockCase traversal-before-stale $custom $stale $stale $manifestError -Locked -MissingDependency
Assert-ProjectLockCase default-locked $default $stale $stale $staleError -Locked
Assert-ProjectLockCase matching-crlf $default $crlf $crlf -Locked
Assert-ProjectLockCase alternate-resolve $custom "" $expected -Resolve
Assert-ProjectLockCase alternate-stale $custom $stale $stale
if ($failures.Count) { throw ($failures -join [Environment]::NewLine) }
