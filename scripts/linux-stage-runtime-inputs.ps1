function Test-LinuxStageExactBatchRoute {
    param(
        [Parameter(Mandatory)][string]$StageSource,
        [Parameter(Mandatory)][string]$RunnerSource,
        [Parameter(Mandatory)][ValidateSet('linux-stage2', 'linux-stage3')][string]$Label
    )

    $compiler = if ($Label -ceq 'linux-stage2') { '\$stage2Path' } else { '\$stage3Path' }
    $stageCall = '(?m)^& \(Join-Path \$PSScriptRoot "linux-stage-exact-fixtures\.ps1"\) `\s*-Compiler ' +
        $compiler + ' `\s*-Label "' + [regex]::Escape($Label) + '"'
    return $StageSource -cmatch $stageCall -and
        $RunnerSource -cmatch '(?m)^\$batch = Join-Path \$PSScriptRoot ''verify-native-exact-fixture-batch\.ps1''' -and
        $RunnerSource -cmatch '(?m)^[ \t]*& \$batch -Compiler \$Compiler -Label \$Label -Platform linux[^\r\n]*\r?\n[^\r\n]*\r?\n[^\r\n]*-Fixture \$fixtures'
}

function Get-LinuxStageRuntimeFingerprint {
    param([string]$CompilerHash, [string]$RepositoryRoot, [string]$OutputDirectory,
        [string]$Distribution, [string]$LlvmRoot, [string]$StdlibRoot, [int]$Jobs,
        [string[]]$Fixtures, [switch]$Supplemental, [hashtable]$ArchivedInputPaths = @{}, [ref]$Evidence)

    . (Join-Path $PSScriptRoot 'native-exact-fixture-receipt.ps1')
    . (Join-Path $PSScriptRoot 'verification-process.ps1')
    $batch = Join-Path $PSScriptRoot 'verify-native-exact-fixture-batch.ps1'

    $probeCommand = @'
set -eu
uname -mrs
getconf GNU_LIBC_VERSION
stat -c '%d:%i' /
printf '%s\n' "$PATH" "${LD_LIBRARY_PATH-}" "${LD_PRELOAD-}" "${LIBRARY_PATH-}" "${SOLLANG_LLVM_HOME-}" "${SOLLANG_NATIVE_JOBS-}"
sha256sum /etc/os-release /etc/machine-id
for tool in clang cc as ld; do
    path=$(command -v "$tool")
    test -f "$path"
    sha256sum "$path"
done
if test -n "${SOLLANG_LLVM_HOME-}"; then
    sha256sum "$SOLLANG_LLVM_HOME/bin/clang"
fi
for input in crt1.o Scrt1.o crti.o crtn.o libc.so libgcc.a libdl.a; do
    path=$(cc -print-file-name="$input")
    test -f "$path"
    sha256sum "$path"
done
cc -print-search-dirs
'@
    $probePath = Join-Path $OutputDirectory ('.linux-toolchain-' + [guid]::NewGuid().ToString('N'))
    [IO.Directory]::CreateDirectory($OutputDirectory) | Out-Null
    try {
        [IO.File]::WriteAllText($probePath, $probeCommand.Replace("`r`n", "`n") + "`n")
        $platform = Invoke-VerificationProcessCapture -FilePath 'wsl.exe' `
            -ArgumentList @('-d', $Distribution, '--exec', '/bin/sh', '-s') `
            -StandardInputPath $probePath -Description 'Linux exact fixture toolchain identity' -TimeoutMilliseconds 15000
    } finally {
        [IO.File]::Delete($probePath)
    }
    if ($platform.ExitCode -ne 0) { return '' }

    $regression = Join-Path $RepositoryRoot 'examples/regression'
    $expected = Join-Path $regression 'expected'
    $paths = [System.Collections.Generic.List[string]]::new()
    $paths.AddRange([string[]](Get-NativeExactOrderedSourceClosure -Root $StdlibRoot))
    foreach ($fixture in $fixtures) {
        $paths.Add((Join-Path $regression "$fixture.slg"))
        $contracts = [string[]][IO.Directory]::GetFiles($expected, "$fixture.*.txt")
        [Array]::Sort($contracts, [StringComparer]::Ordinal)
        $paths.AddRange($contracts)
        $manifest = Join-Path $expected "$fixture.sources.txt"
        if ([IO.File]::Exists($manifest)) {
            foreach ($file in [IO.File]::ReadAllLines($manifest)) {
                if ($file.Trim()) { $paths.Add((Join-Path $RepositoryRoot $file.Trim())) }
            }
        }
    }
    $paths.AddRange([string[]]@($batch,
        (Join-Path $PSScriptRoot 'linux-stage-runtime-inputs.ps1'),
        (Join-Path $PSScriptRoot 'linux-stage-exact-fixtures.ps1'),
        (Join-Path $PSScriptRoot 'verify-native-exact-fixture.ps1'),
        (Join-Path $PSScriptRoot 'native-exact-fixture-receipt.ps1'),
        (Join-Path $PSScriptRoot 'native-exact-batch-allocation.ps1'),
        (Join-Path $PSScriptRoot 'native-exact-source-closure.ps1'),
        (Join-Path $PSScriptRoot 'stage2-artifact-receipt.ps1'),
        (Join-Path $PSScriptRoot 'verification-process.ps1'),
        (Join-Path $PSScriptRoot 'verify-llvm-direct-call-closure.ps1'),
        (Join-Path $PSScriptRoot 'contracts/native-exact-fixture-receipt.json'),
        (Join-Path $LlvmRoot 'bin/llvm-as.exe'), (Join-Path $LlvmRoot 'bin/clang.exe')))
    if ($Supplemental) {
        $verifiers = @(
            'verify-selfhost-stage2-linux.ps1', 'verify-selfhost-stage3-linux.ps1',
            'verify-native-socket-timeouts.ps1', 'verify-native-mutable-parameter-indexing-batch.ps1',
            'verify-native-mutable-parameter-indexing.ps1', 'verify-native-interpolation-reference-arguments.ps1',
            'verify-native-projected-reference-places.ps1', 'verify-linux-process-child-lifecycle.ps1',
            'verify-process-child-drop-once.ps1', 'verify-native-quic-endpoint-ownership-linux.ps1',
            'verify-selfhost-unresolved-call-diagnostic.ps1', 'verify-selfhost-result-propagation-diagnostics.ps1',
            'verify-selfhost-trait-ownership-diagnostics.ps1', 'verify-selfhost-private-field-diagnostics.ps1',
            'contracts/trait-ownership-diagnostics.json'
        ) | ForEach-Object { Join-Path $PSScriptRoot $_ }
        $roots = @($regression, (Join-Path $RepositoryRoot 'tests/Sollang.ExampleTests/Fixtures'))
        $testInputs = @(Get-ChildItem -LiteralPath $roots -Recurse -File | Where-Object {
            $_.Extension -in @('.slg', '.txt') -and $_.FullName -notmatch '[\\/](?:\.sollang-cache|[^\\/]+\.slg-tmp)[\\/]'
        } | ForEach-Object FullName)
        $manifestInputs = @($testInputs | Where-Object { $_.EndsWith('.sources.txt', [StringComparison]::Ordinal) } |
            ForEach-Object { Get-Content -LiteralPath $_ } | Where-Object { $_.Trim() -and -not $_.Trim().StartsWith('#') } |
            ForEach-Object { Join-Path $RepositoryRoot $_.Trim() } | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf })
        $paths.AddRange([string[]]($verifiers + $testInputs + $manifestInputs))
    }
    $orderedPaths = [string[]]@($paths | Select-Object -Unique)
    [Array]::Sort($orderedPaths, [StringComparer]::Ordinal)
    $settings = [ordered]@{
        compiler = $CompilerHash; distribution = $Distribution; platformTools = $platform.Stdout
        jobs = $Jobs; fixturePlan = $fixtures -join "`n"; nativeJobLimit = [string]$env:SOLLANG_NATIVE_JOBS
        repository = [IO.Path]::GetFullPath($RepositoryRoot); workingDirectory = [string](Get-Location)
        outputDirectory = [IO.Path]::GetFullPath($OutputDirectory); supplemental = [bool]$Supplemental
    }
    if ($null -ne $Evidence) {
        $settingHashes = [ordered]@{}
        foreach ($key in $settings.Keys) {
            $bytes = [Text.Encoding]::UTF8.GetBytes([string]$settings[$key])
            $settingHashes[$key] = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($bytes))
        }
        $sourceHashes = [ordered]@{}
        foreach ($input in $orderedPaths) {
            $fullPath = [IO.Path]::GetFullPath($input)
            $readPath = if ($ArchivedInputPaths.ContainsKey($fullPath)) { $ArchivedInputPaths[$fullPath] } else { $fullPath }
            $sourceHashes[$fullPath] = (Get-FileHash -LiteralPath $readPath -Algorithm SHA256).Hash
        }
        $toolchainLines = foreach ($line in $platform.Stdout -split "\r?\n") {
            [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($line)))
        }
        $Evidence.Value = [ordered]@{ settings = $settingHashes; sourceFiles = $sourceHashes; toolchainLines = @($toolchainLines) }
    }
    Get-NativeExactFixtureInputFingerprint -RepositoryRoot $RepositoryRoot -InputPath $orderedPaths -ArchivedInputPaths $ArchivedInputPaths -Settings $settings
}

function Get-LinuxStageSharedRuntimeReuse {
    param([string]$ReceiptPath, [string]$CompilerHash, [string]$InputHash)

    if (-not $InputHash -or -not [IO.File]::Exists($ReceiptPath)) { return $null }
    $receiptBytes = [IO.File]::ReadAllBytes($ReceiptPath)
    try { $receipt = [Text.Encoding]::UTF8.GetString($receiptBytes) | ConvertFrom-Json -AsHashtable }
    catch [System.ArgumentException] { return $null }
    $reportPath = Join-Path (Split-Path -Parent $ReceiptPath) 'linux-stage2-batch-results.json'
    if ($receipt -isnot [Collections.IDictionary] -or $receipt['schemaVersion'] -ne 1 -or
        $receipt['status'] -cne 'passed' -or $receipt['compilerSha256'] -cne $CompilerHash -or
        $receipt['inputSha256'] -cne $InputHash -or -not [IO.File]::Exists($reportPath) -or
        $receipt['exactResultSha256'] -cne (Get-FileHash -LiteralPath $reportPath -Algorithm SHA256).Hash) { return $null }
    return [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($receiptBytes))
}
