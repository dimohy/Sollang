[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Compiler,
    [Parameter(Mandatory)][ValidateSet('windows', 'linux')][string]$Target,
    [Parameter(Mandatory)][ValidatePattern('^[a-z0-9-]+$')][string]$RunId,
    [switch]$Selfhost
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$compilerPath = (Resolve-Path -LiteralPath $Compiler).Path
$dir = Join-Path $repo "artifacts/scratch/$RunId-links-$Target"
$src = Join-Path $PSScriptRoot 'probes/text-data-paths/query-beneath-links.slg'
$expected = [IO.Path]::ChangeExtension($src, '.stdout.txt')
$llvm = Join-Path $repo '.tools/llvm-22.1.8'
$inputs = @($compilerPath, $src, $expected, $PSCommandPath)
if (!$Selfhost) { $inputs += [IO.Path]::ChangeExtension($compilerPath, '.dll') }
$inputs += (Get-ChildItem -LiteralPath (Join-Path $repo 'stdlib') -Recurse -File -Filter '*.slg').FullName
$hashes = [ordered]@{}
foreach ($item in $inputs) { $hashes[$item] = (Get-FileHash -LiteralPath $item).Hash }
if (Test-Path -LiteralPath $dir) { throw "Choose a new test run id for $dir" }
New-Item -ItemType Directory -Path $dir | Out-Null
$product = Join-Path $dir $(if ($Target -eq 'windows') { 'probe.exe' } else { 'probe.elf' })
$build = @('build', $src, '-o', $product, '--target', "$Target-x64", '--keep-temps', '--llvm', $llvm, '-O0')
if ($Selfhost) { $build += @('--stdlib', (Join-Path $repo 'stdlib')) }
& $compilerPath @build 1> "$dir/build.stdout" 2> "$dir/build.stderr"
if ($LASTEXITCODE -or (Get-Item "$dir/build.stderr").Length) { throw "Build failed in $dir" }
& "$llvm/bin/llvm-as.exe" "$product.ll" -o "$dir/probe.bc"
if ($LASTEXITCODE) { throw 'LLVM assembly failed' }
& "$PSScriptRoot/verify-llvm-direct-call-closure.ps1" -LlvmPath "$product.ll"
Push-Location -LiteralPath $dir
try {
    New-Item -ItemType Directory -Path 'root/folder', 'other' | Out-Null
    [IO.File]::WriteAllText("$dir/root/folder/leaf", 'local')
    [IO.File]::WriteAllText("$dir/other/leaf", 'outside')
    if ($Target -eq 'windows') {
        New-Item -ItemType Junction -Path 'root/linked' -Target "$dir/other" | Out-Null
        New-Item -ItemType Junction -Path 'root/inside' -Target "$dir/root/folder" | Out-Null
        & $product 1> run.stdout 2> run.stderr
    } else {
        & wsl.exe -d Ubuntu --exec ln -s ../other root/linked
        if ($LASTEXITCODE) { throw 'Linux external symlink creation failed' }
        & wsl.exe -d Ubuntu --exec ln -s folder root/inside
        if ($LASTEXITCODE) { throw 'Linux internal symlink creation failed' }
        & wsl.exe -d Ubuntu --exec ./probe.elf 1> run.stdout 2> run.stderr
    }
    if ($LASTEXITCODE -or (Get-Item 'run.stderr').Length) { throw "Execution failed in $dir" }
    $stdout = [IO.File]::ReadAllText("$dir/run.stdout").Replace("`r`n", "`n")
    if ($stdout -cne [IO.File]::ReadAllText($expected).Replace("`r`n", "`n")) {
        throw "Unexpected $Target traversal result in $dir`n$stdout"
    }
    foreach ($item in $inputs) {
        if ((Get-FileHash -LiteralPath $item).Hash -cne $hashes[$item]) { throw "Changed input $item" }
    }
    [ordered]@{
        status = 'passed'
        inputsStable = $true
        inputHashes = $hashes
        target = $Target
        selfhost = [bool]$Selfhost
        completed = 6
        total = 6
        stdout = $stdout
        llvmSha256 = (Get-FileHash -LiteralPath "$product.ll").Hash
        productSha256 = (Get-FileHash -LiteralPath $product).Hash
    } | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath 'result.json' -Encoding utf8
    Write-Host "[path links] PASS $Target 6/6"
} finally {
    Pop-Location
}
