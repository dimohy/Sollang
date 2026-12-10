[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Compiler,
    [string]$Label = "selfhost",
    [string]$RepositoryRoot = (Split-Path -Parent $PSScriptRoot)
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot "verification-process.ps1")
$compilerPath = (Resolve-Path -LiteralPath $Compiler).Path
$repoRoot = (Resolve-Path -LiteralPath $RepositoryRoot).Path
$stdlib = Join-Path $repoRoot "stdlib"
$fixtures = @(
    "1487-interpolation-capacity-fixed",
    "1488-interpolation-capacity-slice",
    "1489-interpolation-capacity-text"
)
foreach ($fixture in $fixtures) {
    $source = (Resolve-Path -LiteralPath (Join-Path $repoRoot "examples/regression/diagnostics/$fixture.slg")).Path
    $expected = (Get-Content -LiteralPath ([IO.Path]::ChangeExtension($source, ".stderr.contains.txt")) -Raw).Trim()
    $result = Invoke-VerificationProcessCapture `
        -FilePath $compilerPath `
        -ArgumentList @("windows-stdlib", $stdlib, $source) `
        -Description "$Label $fixture"
    $text = $result.Stdout + $result.Stderr
    if ($result.ExitCode -ne 1 -or
        -not $text.Contains($expected) -or
        [regex]::Matches($text, '(?m)^sollang: semantic error at ').Count -ne 1 -or
        $text -match '(?m)^(target (datalayout|triple)|define )') {
        throw "$fixture must fail once with its capacity receiver diagnostic before LLVM under $Label. Exit=$($result.ExitCode)`n$text"
    }
}
Write-Host "[selfhost interpolation capacity] PASS $Label 3/3 unsupported receiver diagnostics before LLVM."
