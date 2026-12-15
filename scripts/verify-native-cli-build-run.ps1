[CmdletBinding()]
param(
    [string]$Compiler,
    [string]$LlvmHome,
    [string]$StdlibRoot
)

$ErrorActionPreference = "Stop"
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Text.UTF8Encoding]::new($false)
$repoRoot = Split-Path -Parent $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($Compiler)) {
    $Compiler = Join-Path $repoRoot "artifacts\example-tests\selfhost-stage3.exe"
}
if ([string]::IsNullOrWhiteSpace($LlvmHome)) {
    $LlvmHome = Join-Path $repoRoot ".tools\llvm-22.1.8"
}
if ([string]::IsNullOrWhiteSpace($StdlibRoot)) {
    $StdlibRoot = Join-Path $repoRoot "stdlib"
}
$Compiler = [IO.Path]::GetFullPath($Compiler)
$LlvmHome = [IO.Path]::GetFullPath($LlvmHome)
$StdlibRoot = [IO.Path]::GetFullPath($StdlibRoot)
$managedCompiler = Get-ChildItem -LiteralPath (Join-Path $repoRoot "src\Sollang.Compiler\bin\Release") `
    -Recurse -Filter "Sollang.Compiler.dll" | Sort-Object LastWriteTimeUtc -Descending | `
    Select-Object -First 1 -ExpandProperty FullName
$expectedVersion = (& dotnet $managedCompiler --version | Out-String).Trim()
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($expectedVersion)) {
    throw "managed compiler version contract is unavailable"
}
$artifacts = Join-Path $repoRoot "artifacts\native-cli-build-run"
New-Item -ItemType Directory -Path $artifacts -Force | Out-Null

function Assert-ExitCode {
    param([int]$Expected, [string]$Step)
    if ($LASTEXITCODE -ne $Expected) {
        throw "$Step exited with $LASTEXITCODE; expected $Expected"
    }
}

function Assert-Output {
    param([string]$Actual, [string]$Expected, [string]$Step)
    $normalizedActual = $Actual.Replace("`r`n", "`n").Replace("`r", "`n").Trim()
    $normalizedExpected = $Expected.Replace("`r`n", "`n").Replace("`r", "`n").Trim()
    if ($normalizedActual -ne $normalizedExpected) {
        throw "$Step output mismatch.`nExpected:`n$Expected`nActual:`n$Actual"
    }
}

Write-Host "[native CLI 1/11] Version."
$version = (& $Compiler --version | Out-String)
Assert-ExitCode 0 "version"
Assert-Output $version $expectedVersion "version"

Write-Host "[native CLI 2/11] Help and empty invocation status."
$help = (& $Compiler --help | Out-String)
Assert-ExitCode 0 "help"
if ($help -notmatch "usage: sollang <command> \[options\]") {
    throw "help did not contain the public usage line"
}
$emptyProcess = Start-Process -FilePath $Compiler -Wait -PassThru -NoNewWindow `
    -RedirectStandardOutput (Join-Path $artifacts "empty.stdout.txt") `
    -RedirectStandardError (Join-Path $artifacts "empty.stderr.txt")
if ($emptyProcess.ExitCode -ne 1) {
    throw "empty invocation exited with $($emptyProcess.ExitCode); expected 1"
}

Write-Host "[native CLI 3/11] Named-input source build."
$namedOutput = Join-Path $artifacts "named.exe"
$savedLlvmHome = $env:SOLLANG_LLVM_HOME
try {
    $env:SOLLANG_LLVM_HOME = $LlvmHome
    & $Compiler build (Join-Path $repoRoot "examples\regression\02-function-named-input.slg") `
        -o $namedOutput --target windows-x64 --stdlib $StdlibRoot -O1
}
finally {
    $env:SOLLANG_LLVM_HOME = $savedLlvmHome
}
Assert-ExitCode 0 "named build"
$namedRun = (& $namedOutput | Out-String)
Assert-ExitCode 0 "named executable"
Assert-Output $namedRun "Hello, dimohy. square = 49" "named executable"

Write-Host "[native CLI 4/11] Contextual-it source build."
$implicitOutput = Join-Path $artifacts "implicit.exe"
& $Compiler build (Join-Path $repoRoot "examples\regression\03-flow-call-parens.slg") `
    -o $implicitOutput --target windows-x64 --llvm $LlvmHome --stdlib $StdlibRoot -O1 --keep-temps
Assert-ExitCode 0 "contextual-it build"
$implicitRun = (& $implicitOutput | Out-String)
Assert-ExitCode 0 "contextual-it executable"
Assert-Output $implicitRun "Hello, dimohy. square = 49" "contextual-it executable"

Write-Host "[native CLI 5/11] Project-directory and explicit alternate-product builds."
$projectOutput = Join-Path $artifacts "project.exe"
& $Compiler build --project (Join-Path $repoRoot "examples\regression\projects\272-project-manifest") `
    -o $projectOutput --target windows-x64 --llvm $LlvmHome --stdlib $StdlibRoot -O1
Assert-ExitCode 0 "project build"
$projectRun = (& $projectOutput | Out-String)
Assert-ExitCode 0 "project executable"
Assert-Output $projectRun "42" "project executable"
$multiProductProject = Join-Path $repoRoot "examples\regression\projects\273-package-graph\app"
$productOutput = Join-Path $artifacts "alternate-product.exe"
& $Compiler build --project $multiProductProject --product alternate `
    -o $productOutput --target windows-x64 --llvm $LlvmHome --stdlib $StdlibRoot -O1
Assert-ExitCode 0 "multi-product build"
$productRun = (& $productOutput | Out-String)
Assert-ExitCode 0 "multi-product executable"
Assert-Output $productRun "alternate" "multi-product executable"

Write-Host "[native CLI 6/11] Transitive path-dependency product build."
$dependencyOutput = Join-Path $artifacts "package-demo.exe"
& $Compiler build --project $multiProductProject --product package_demo `
    -o $dependencyOutput --target windows-x64 --llvm $LlvmHome --stdlib $StdlibRoot -O1
Assert-ExitCode 0 "path-dependency product build"
$dependencyRun = (& $dependencyOutput | Out-String)
Assert-ExitCode 0 "path-dependency product executable"
Assert-Output $dependencyRun "42" "path-dependency product executable"

Write-Host "[native CLI 7/11] Workspace package build."
$workspaceOutput = Join-Path $artifacts "workspace.exe"
& $Compiler build --workspace (Join-Path $repoRoot "examples\regression\projects\437-workspace") `
    --package app -o $workspaceOutput --target windows-x64 --llvm $LlvmHome --stdlib $StdlibRoot -O1
Assert-ExitCode 0 "workspace build"
$workspaceRun = (& $workspaceOutput | Out-String)
Assert-ExitCode 0 "workspace executable"
Assert-Output $workspaceRun "42" "workspace executable"

Write-Host "[native CLI 8/11] Run and literal argv forwarding."
$runProgram = Join-Path $artifacts "run-arguments.exe"
$runOutput = (& $Compiler run (Join-Path $repoRoot "examples\regression\83-process-arguments.slg") `
    -o $runProgram --target windows-x64 --llvm $LlvmHome --stdlib $StdlibRoot -O1 -- `
    "hello world" "한글 인자" | Out-String)
Assert-ExitCode 0 "run"
Assert-Output $runOutput @"
argument count = 3
first argument = hello world
second argument = 한글 인자
"@ "run"

Write-Host "[native CLI 9/11] Resolve, canonical lock, and locked-mode enforcement."
$lockGraphRoot = Join-Path $artifacts ("lock-graph-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $lockGraphRoot -Force | Out-Null
$lockFixtureRoot = Join-Path $repoRoot "examples\regression\projects\682-native-dependency-graph\valid"
foreach ($package in @("app", "base", "left", "right")) {
    Copy-Item -LiteralPath (Join-Path $lockFixtureRoot $package) -Destination $lockGraphRoot -Recurse -Force
}
$lockProject = Join-Path $lockGraphRoot "app"
$lockPath = Join-Path $lockProject "sollang.lock"
if (Test-Path -LiteralPath $lockPath -PathType Leaf) {
    Remove-Item -LiteralPath $lockPath -Force
}
& $Compiler resolve --project $lockProject
Assert-ExitCode 0 "resolve"
$expectedLock = [IO.File]::ReadAllText(
    (Join-Path $repoRoot "examples\regression\expected\682-native-dependency-graph.lock.txt")
).Replace("`r`n", "`n").Replace("`r", "`n")
$actualLock = [IO.File]::ReadAllText($lockPath).Replace("`r`n", "`n").Replace("`r", "`n")
if ($actualLock -ne $expectedLock) {
    throw "resolve produced a non-canonical lock file"
}
$lockedOutput = Join-Path $artifacts "locked-graph.exe"
& $Compiler build --project $lockProject --locked `
    -o $lockedOutput --target windows-x64 --llvm $LlvmHome --stdlib $StdlibRoot -O1
Assert-ExitCode 0 "locked build"
[IO.File]::WriteAllText($lockPath, "stale lock`n")
& $Compiler build --project $lockProject --locked `
    -o $lockedOutput --target windows-x64 --llvm $LlvmHome --stdlib $StdlibRoot -O1 *> $null
Assert-ExitCode 1 "stale locked build"
& $Compiler resolve --project $lockProject *> $null
Assert-ExitCode 0 "lock repair"
$repairedLock = [IO.File]::ReadAllText($lockPath).Replace("`r`n", "`n").Replace("`r", "`n")
if ($repairedLock -ne $expectedLock) {
    throw "resolve did not restore the canonical lock file"
}
& (Join-Path $PSScriptRoot "verify-project-lock-selection.ps1") `
    -CompilerCommand @($Compiler) -GraphRoot $lockGraphRoot -LlvmHome $LlvmHome -StdlibRoot $StdlibRoot

Write-Host "[native CLI 10/11] Grammar compiler output, diagnostic, and exit-code parity."
& (Join-Path $PSScriptRoot "verify-native-grammar-build.ps1") `
    -ManagedCompiler $managedCompiler `
    -NativeCompiler $Compiler
Assert-ExitCode 0 "grammar build parity"

Write-Host "[native CLI 11/11] Complete standard-library linkage."
$llvmPath = "$implicitOutput.ll"
if (-not (Test-Path -LiteralPath $llvmPath -PathType Leaf)) {
    throw "native build did not retain its LLVM input for audit: $llvmPath"
}
if (-not (Select-String -LiteralPath $llvmPath -SimpleMatch "@sollang_stage2_random_state" -Quiet)) {
    throw "native build did not compile the complete standard-library runtime"
}

$proofRoot = Join-Path $repoRoot "artifacts\native-cli-build-run"
New-Item -ItemType Directory -Path $proofRoot -Force | Out-Null
$compilerHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $Compiler).Hash
$proofPath = Join-Path $proofRoot "win-x64-$compilerHash.verified"
[IO.File]::WriteAllText($proofPath, $version.Trim())
Write-Host "Native source/project/dependency/workspace/lock/grammar build/run CLI verification passed (11/11)."
