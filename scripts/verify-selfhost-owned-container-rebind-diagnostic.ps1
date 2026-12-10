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
$source = Join-Path $diagnostics "mutable-owned-container-rebind.slg"
$expected = (Get-Content -LiteralPath (Join-Path $diagnostics "mutable-owned-container-rebind.stderr.contains.txt") -Raw).Trim()
$result = Invoke-VerificationProcessCapture `
    -FilePath $compilerPath `
    -ArgumentList @("windows-stdlib", $stdlib, $source) `
    -Description "owned container rebind diagnostic"
$text = $result.Stdout + $result.Stderr
if ($result.ExitCode -ne 1 -or
    -not $text.Contains($expected) -or
    [regex]::Matches($text, '(?m)^sollang: semantic error at ').Count -ne 1 -or
    $text -match '(?m)^(target (datalayout|triple)|define )') {
    throw "Owned container rebind did not fail before LLVM with its diagnostic under $compilerPath. Exit=$($result.ExitCode)`n$text"
}
Write-Host "[selfhost E28] PASS owned mutable container rebind is rejected."
