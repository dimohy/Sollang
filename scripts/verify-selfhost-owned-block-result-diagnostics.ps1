[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$Compiler,
    [string]$RepositoryRoot = (Split-Path -Parent $PSScriptRoot)
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot "verification-process.ps1")

$compilerPath = (Resolve-Path -LiteralPath $Compiler).Path
$repoRoot = (Resolve-Path -LiteralPath $RepositoryRoot).Path
$stdlib = Join-Path $repoRoot "stdlib"
$diagnostics = Join-Path $repoRoot "examples/regression/diagnostics"
$tests = @(
    "block-owned-result-unbound",
    "parallel-owned-result-must-bind",
    "try-parallel-owned-result-must-bind"
)

foreach ($name in $tests) {
    $source = Join-Path $diagnostics "$name.slg"
    $expected = (Get-Content -LiteralPath (Join-Path $diagnostics "$name.stderr.contains.txt") -Raw).Trim()
    $result = Invoke-VerificationProcessCapture `
        -FilePath $compilerPath `
        -ArgumentList @("windows-stdlib", $stdlib, $source) `
        -Description "$name owned-result diagnostic"
    $text = $result.Stdout + $result.Stderr
    if ($result.ExitCode -ne 1 -or
        -not $text.Contains($expected) -or
        [regex]::Matches($text, '(?m)^sollang: semantic error at ').Count -ne 1 -or
        $text -match '(?m)^(target (datalayout|triple)|define )') {
        throw "$name did not fail before LLVM with its owned-result diagnostic under $compilerPath. Exit=$($result.ExitCode)`n$text"
    }
    Write-Host "[selfhost E27] PASS $name."
}
