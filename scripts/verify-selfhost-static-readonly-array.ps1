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
$fixture = Join-Path $repoRoot "examples\regression\1227-static-readonly-array-storage.slg"
$expectedPath = Join-Path $repoRoot "examples\regression\expected\1227-static-readonly-array-storage.stdout.txt"
foreach ($required in @($Compiler, $llvmAs, $fixture, $expectedPath)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "static readonly-array dependency is missing: $required"
    }
}

$artifacts = Join-Path $repoRoot "artifacts\static-readonly-array"
New-Item -ItemType Directory -Path $artifacts -Force | Out-Null
$llvmPath = Join-Path $artifacts "$Label.ll"
$bitcodePath = Join-Path $artifacts "$Label.bc"
$stderrPath = Join-Path $artifacts "$Label.stderr.log"
$executablePath = Join-Path $artifacts "$Label.exe"

Invoke-VerificationProcessToFile `
    -FilePath $Compiler `
    -ArgumentList @("windows-stdlib", ('"{0}"' -f $stdlibRoot), ('"{0}"' -f $fixture)) `
    -Description "$Label static readonly-array compiler emission" `
    -OutputPath $llvmPath `
    -ErrorPath $stderrPath
$compileErrors = [System.IO.File]::ReadAllText($stderrPath)
if (-not [string]::IsNullOrWhiteSpace($compileErrors)) {
    throw "$Label static readonly-array emission produced diagnostics.`n$compileErrors"
}

$llvm = [System.IO.File]::ReadAllText($llvmPath)
$global = [regex]::Match(
    $llvm,
    '(?m)^(?<symbol>@sollang_static_array_m\d+_s\d+_v\d+) = private unnamed_addr constant \[8 x i8\] \[i8 3, i8 5, i8 7, i8 11, i8 13, i8 17, i8 19, i8 23\], align 1\r?$')
if (-not $global.Success) {
    throw "$Label omitted the exact immutable static table"
}
$staticGlobals = [regex]::Matches($llvm, '(?m)^@sollang_static_array_\S+ =')
if ($staticGlobals.Count -ne 1) {
    throw "$Label emitted $($staticGlobals.Count) static array globals; computed fixed values, literal fixed values, and growable owners must not be promoted"
}
$symbol = [regex]::Escape($global.Groups['symbol'].Value)
$function = [regex]::Match(
    $llvm,
    '(?m)^define [^\r\n]+ @sollang_fn_table\([^\r\n]*\) \{(?<body>.*?)\r?\n\}',
    [System.Text.RegularExpressions.RegexOptions]::Singleline)
$body = if ($function.Success) { $function.Groups['body'].Value } else { "" }
if (-not $function.Success -or
    $body -notmatch "getelementptr \[8 x i8\], ptr $symbol, i64 0, i64 0" -or
    $body -match '@(?:malloc|sollang_alloc)\(') {
    throw "$Label static table function omitted the global reference or retained a call-time allocation"
}

& (Join-Path $PSScriptRoot "verify-llvm-direct-call-closure.ps1") -LlvmPath $llvmPath
& $llvmAs $llvmPath -o $bitcodePath
if ($LASTEXITCODE -ne 0) { throw "$Label static readonly-array LLVM failed to assemble" }
Invoke-SelfhostWindowsLlvmLink -LinkPlan $LinkPlan -LlvmPath $llvmPath -ExecutablePath $executablePath -Optimization '-O1'
$run = Invoke-VerificationProcessCapture -FilePath $executablePath -Description "$Label static readonly-array executable"
$actual = $run.Stdout.Replace("`r`n", "`n").TrimEnd("`n")
$expected = [System.IO.File]::ReadAllText($expectedPath).Replace("`r`n", "`n").TrimEnd("`n")
if ($run.ExitCode -ne 0 -or $actual -ne $expected) {
    throw "$Label static readonly-array output mismatch.`nExpected:`n$expected`nActual:`n$actual`n$($run.Stderr)"
}

Write-Host "[selfhost static readonly array] PASS ${Label}: immutable global, zero call-time allocation, fixed/owned negative controls, exact execution."
