[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Compiler,
    [Parameter(Mandatory)][string]$Label,
    [ValidateSet("windows", "linux")][string]$Platform = "windows",
    [string]$Distribution = "Ubuntu",
    [Parameter(Mandatory)][string]$LlvmRoot,
    [Parameter(Mandatory)][string]$StdlibRoot,
    [Parameter(Mandatory)][string]$RepositoryRoot,
    [Parameter(Mandatory)][string]$OutputDirectory,
    [ValidateRange(1, 64)][int]$Jobs = 4
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot "verification-process.ps1")

$repoRoot = [System.IO.Path]::GetFullPath($RepositoryRoot)
$compilerPath = [System.IO.Path]::GetFullPath($Compiler)
$stdlibPath = [System.IO.Path]::GetFullPath($StdlibRoot)
$outputRoot = [System.IO.Path]::GetFullPath($OutputDirectory)
$fixture = "1158-member-array-indexed-member-reference"
$sourcePath = Join-Path $repoRoot "examples\regression\$fixture.slg"
$expectedRoot = Join-Path $repoRoot "examples\regression\expected"
$expectedPath = Join-Path $expectedRoot "$fixture.stdout.txt"
$orderedRegexPath = Join-Path $expectedRoot "$fixture.selfhost.llvm.ordered-regex.txt"
$notContainsPath = Join-Path $expectedRoot "$fixture.selfhost.llvm.not-contains.txt"
$llvmAsPath = Join-Path ([System.IO.Path]::GetFullPath($LlvmRoot)) "bin\llvm-as.exe"

foreach ($requiredPath in @(
    $compilerPath,
    $stdlibPath,
    $sourcePath,
    $expectedPath,
    $orderedRegexPath,
    $notContainsPath,
    $llvmAsPath
)) {
    if (-not (Test-Path -LiteralPath $requiredPath)) {
        throw "$Label projected-reference verifier input is missing: $requiredPath"
    }
}
[System.IO.Directory]::CreateDirectory($outputRoot) | Out-Null

function Convert-ToWslPath {
    param([Parameter(Mandatory)][string]$Path)

    $absolute = [System.IO.Path]::GetFullPath($Path)
    $drive = $absolute.Substring(0, 1).ToLowerInvariant()
    $tail = $absolute.Substring(3).Replace('\', '/')
    "/mnt/$drive/$tail"
}

$artifactBase = Join-Path $outputRoot "$Label-check-$fixture"
$executablePath = if ($Platform -eq "windows") { "$artifactBase.exe" } else { $artifactBase }
$llvmPath = $executablePath + ".ll"
$bitcodePath = $executablePath + ".bc"
Remove-Item -LiteralPath $executablePath, $llvmPath, $bitcodePath -ErrorAction SilentlyContinue

if ($Platform -eq "windows") {
    $build = Invoke-VerificationProcessCapture `
        -FilePath $compilerPath `
        -ArgumentList @(
            "build", $sourcePath,
            "-o", $executablePath,
            "--target", "windows-x64",
            "--llvm", ([System.IO.Path]::GetFullPath($LlvmRoot)),
            "--stdlib", $stdlibPath,
            "--jobs", $Jobs.ToString([System.Globalization.CultureInfo]::InvariantCulture),
            "-O1", "--keep-temps") `
        -Description "$Label projected-reference build"
} else {
    $build = Invoke-VerificationProcessCapture `
        -FilePath "wsl.exe" `
        -ArgumentList @(
            "-d", $Distribution, "--", (Convert-ToWslPath $compilerPath),
            "build", (Convert-ToWslPath $sourcePath),
            "-o", (Convert-ToWslPath $executablePath),
            "--target", "linux-x64",
            "--stdlib", (Convert-ToWslPath $stdlibPath),
            "--jobs", $Jobs.ToString([System.Globalization.CultureInfo]::InvariantCulture),
            "-O1", "--keep-temps") `
        -Description "$Label projected-reference build"
}
if ($build.ExitCode -ne 0) {
    throw "$Label projected-reference build failed.`n$($build.Stdout)$($build.Stderr)"
}
if (-not (Test-Path -LiteralPath $executablePath -PathType Leaf) -or
    -not (Test-Path -LiteralPath $llvmPath -PathType Leaf) -or
    (Get-Item -LiteralPath $llvmPath).Length -eq 0) {
    throw "$Label projected-reference build did not retain executable and LLVM artifacts"
}

$llvm = [System.IO.File]::ReadAllText($llvmPath)
# The first indexed hop can carry a step prefix in the current emitter.
# Compare the same member/index/member chain under both spellings.
$llvm = [regex]::Replace($llvm, '(%callref[0-9]+_arg0)_step1_(?=(?:array|data|index)\b)', '$1_')
$cursor = 0
foreach ($pattern in ([System.IO.File]::ReadAllLines($orderedRegexPath) |
    Where-Object { -not [string]::IsNullOrWhiteSpace($_) })) {
    $nominalPattern = $pattern.Replace('\.m[0-9]+_s[0-9]+', '\.(?:m[0-9]+_s[0-9]+|x[0-9A-F]+)')
    $match = ([regex]::new($nominalPattern)).Match($llvm, $cursor)
    if (-not $match.Success) {
        throw "$Label projected-reference LLVM did not match ordered regex '$pattern' after byte $cursor"
    }
    $cursor = $match.Index + $match.Length
}
foreach ($forbidden in ([System.IO.File]::ReadAllLines($notContainsPath) |
    Where-Object { -not [string]::IsNullOrWhiteSpace($_) })) {
    if ($llvm.Contains($forbidden)) {
        throw "$Label projected-reference LLVM retained forbidden root-array load '$forbidden'"
    }
}

& (Join-Path $PSScriptRoot "verify-llvm-direct-call-closure.ps1") -LlvmPath $llvmPath
& $llvmAsPath $llvmPath -o $bitcodePath
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

if ($Platform -eq "windows") {
    $run = Invoke-VerificationProcessCapture `
        -FilePath $executablePath `
        -Description "$Label projected-reference executable"
} else {
    $run = Invoke-VerificationProcessCapture `
        -FilePath "wsl.exe" `
        -ArgumentList @("-d", $Distribution, "--", (Convert-ToWslPath $executablePath)) `
        -Description "$Label projected-reference executable"
}
$actual = $run.Stdout.Replace("`r`n", "`n").TrimEnd("`n")
$expected = [System.IO.File]::ReadAllText($expectedPath).Replace("`r`n", "`n").TrimEnd("`n")
if ($run.ExitCode -ne 0 -or $actual -cne $expected) {
    throw "$Label projected-reference execution differed.`nExpected:`n$expected`nActual:`n$actual`n$($run.Stderr)"
}
Write-Host "[projected reference] PASS $Label $Platform member/index/member place chain, assembly, and exact execution."
