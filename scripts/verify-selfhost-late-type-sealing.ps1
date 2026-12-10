[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Compiler,
    [ValidatePattern('^[a-z0-9-]+$')]
    [string]$Label = "stage2",
    [Parameter(Mandatory)][hashtable]$LinkPlan
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot "verification-process.ps1")
. (Join-Path $PSScriptRoot "selfhost-windows-llvm-link.ps1")

$repoRoot = Split-Path -Parent $PSScriptRoot
$Compiler = [System.IO.Path]::GetFullPath($Compiler)
$llvmAs = Join-Path $LinkPlan.LlvmRoot "bin\llvm-as.exe"
$stdlibRoot = Join-Path $repoRoot "stdlib"
$runtimeManifest = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-compiler-runtime.sources.txt"
$focusedManifest = Join-Path $repoRoot "scripts\contracts\late-type-sealing.sources.txt"
$fixture = Join-Path $repoRoot "examples\regression\888-stdlib-aes128.slg"
$expectedPath = Join-Path $repoRoot "examples\regression\expected\888-stdlib-aes128.stdout.txt"
foreach ($required in @($Compiler, $llvmAs, $runtimeManifest, $focusedManifest, $fixture, $expectedPath)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "late type sealing dependency is missing: $required"
    }
}

& (Join-Path $PSScriptRoot "verify-source-manifest-closure.ps1") `
    -Manifest $focusedManifest, $runtimeManifest `
    -RepositoryRoot $repoRoot
if (-not $?) { throw "late type sealing source manifest closure failed" }

$artifacts = Join-Path $repoRoot "artifacts\late-type-sealing"
New-Item -ItemType Directory -Path $artifacts -Force | Out-Null
$llvmPath = Join-Path $artifacts "$Label.ll"
$bitcodePath = Join-Path $artifacts "$Label.bc"
$executablePath = Join-Path $artifacts "$Label.exe"
$stderrPath = Join-Path $artifacts "$Label.stderr.log"

# Check the focused manifest's imports above, then compile its library modules
# through the canonical standard-library root. This includes the full sys.file
# implementation in place of the bootstrap projection.
Invoke-VerificationProcessToFile `
    -FilePath $Compiler `
    -ArgumentList @("windows-stdlib", ('"{0}"' -f $stdlibRoot), ('"{0}"' -f $fixture)) `
    -Description "$Label late type sealing compiler emission" `
    -OutputPath $llvmPath `
    -ErrorPath $stderrPath
$compileErrors = [System.IO.File]::ReadAllText($stderrPath)
if (-not [string]::IsNullOrWhiteSpace($compileErrors)) {
    throw "$Label late type sealing emitted diagnostics for the valid focused closure.`n$compileErrors"
}

$llvm = [System.IO.File]::ReadAllText($llvmPath)
if ([string]::IsNullOrWhiteSpace($llvm)) {
    throw "$Label late type sealing compiler omitted LLVM"
}
if ($llvm -match 'sollang compiler error S008' -or $llvm -match 'sollang compiler error S017') {
    throw "$Label late type sealing allowed a width or nominal-owner invariant failure into LLVM"
}

& (Join-Path $PSScriptRoot "verify-llvm-direct-call-closure.ps1") -LlvmPath $llvmPath
& $llvmAs $llvmPath -o $bitcodePath
if ($LASTEXITCODE -ne 0) { throw "$Label late type sealing LLVM failed to assemble" }
Invoke-SelfhostWindowsLlvmLink -LinkPlan $LinkPlan -LlvmPath $llvmPath -ExecutablePath $executablePath

$run = Invoke-VerificationProcessCapture `
    -FilePath $executablePath `
    -Description "$Label late type sealing executable"
if ($run.ExitCode -ne 0) {
    throw "$Label late type sealing executable exited with $($run.ExitCode).`n$($run.Stderr)"
}
$actual = $run.Stdout.Replace("`r`n", "`n").TrimEnd("`n")
$expected = [System.IO.File]::ReadAllText($expectedPath).Replace("`r`n", "`n").TrimEnd("`n")
if ($actual -ne $expected) {
    throw "$Label late type sealing output mismatch.`nExpected:`n$expected`nActual:`n$actual"
}

Write-Host "[selfhost late type sealing] PASS ${Label}: gzip/zstd size arithmetic, QUIC UInt64 stream IDs, exact nominal members, and fixture 888 output."
