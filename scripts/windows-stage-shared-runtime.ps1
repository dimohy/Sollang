function Resolve-WindowsStageRecoveryProduct {
    param(
        [Parameter(Mandatory)][System.Collections.IDictionary]$Proof,
        [Parameter(Mandatory)][string]$BuildDirectory
    )

    # Match SelfHostCompilerProduct.Validate. Single-command builds omit phaseMode.
    # A separated build must identify its own product, even if compiler.exe exists.
    if ($Proof['phaseMode'] -ceq 'explicit-separated-emission-and-production-link') {
        $product = $Proof['compilerProduct']
        if ($product -isnot [string] -or -not [IO.Path]::IsPathFullyQualified($product)) {
            throw 'Separated managed recovery build requires an absolute compilerProduct'
        }
        return [IO.Path]::GetFullPath($product)
    }
    return Join-Path $BuildDirectory 'compiler.exe'
}

function Get-WindowsStageExternalArtifactRoot {
    if (-not $env:LOCALAPPDATA) { return }
    $local = Get-Item -LiteralPath (Join-Path $env:LOCALAPPDATA 'Sollang') -ErrorAction SilentlyContinue
    if ($local -and ($local.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        $local = $local.ResolveLinkTarget($true)
    }
    if ($local -is [IO.DirectoryInfo] -and $local.Name -ieq 'Sollang') { return $local.FullName }
}

function Resolve-WindowsStageExactArtifactRoot {
    param(
        [Parameter(Mandatory)][string]$RepositoryRoot,
        [Parameter(Mandatory)][string]$DefaultRoot,
        [string]$ExplicitRoot
    )

    if (-not $ExplicitRoot) { return $DefaultRoot }

    $allowedRoots = @(Join-Path $RepositoryRoot 'artifacts')
    $allowedRoots += @(Get-WindowsStageExternalArtifactRoot)

    $fullPath = [IO.Path]::GetFullPath($ExplicitRoot, $RepositoryRoot)
    $owner = $allowedRoots | Where-Object {
        $fullPath.StartsWith([IO.Path]::TrimEndingDirectorySeparator($_) + [IO.Path]::DirectorySeparatorChar,
            [StringComparison]::OrdinalIgnoreCase)
    } | Select-Object -First 1
    if (-not $owner) { throw 'Windows Stage exact output must be inside a Sollang artifact root' }
    for ($path = $fullPath; $path; $path = [IO.Path]::GetDirectoryName($path)) {
        $existing = Get-Item -LiteralPath $path -ErrorAction SilentlyContinue
        if ($existing -and (-not $existing.PSIsContainer -or ($existing.Attributes -band [IO.FileAttributes]::ReparsePoint))) {
            throw "Windows Stage exact output crosses a file or reparse point: $path"
        }
    }
    return $fullPath
}

function Get-WindowsStageManagedExactFixtures {
    param([Parameter(Mandatory)][string]$Stage2Script)

    $source = [IO.File]::ReadAllText($Stage2Script)
    $start = $source.IndexOf('[stage2 7/7] Compare C# reference and native Sollang compiler runtime behavior.', [StringComparison]::Ordinal)
    if ($start -lt 0) { throw "The Windows Stage2 managed verification command is missing." }
    $command = $source.Substring($start)
    $fixtures = @([regex]::Matches($command, '(?m)^\s*--exact\s+(?<fixture>\S+)') |
        ForEach-Object { $_.Groups['fixture'].Value })
    if (-not $fixtures.Count -or ($fixtures | Select-Object -Unique).Count -ne $fixtures.Count) {
        throw "Invalid Windows Stage2 managed fixture selection."
    }
    return $fixtures
}

function Get-WindowsStageManagedRunnerInputs {
    param([Parameter(Mandatory)][string]$RepositoryRoot)

    $paths = @(Get-ChildItem -LiteralPath @(
        (Join-Path $RepositoryRoot 'tests/Sollang.ExampleTests/bin/Release/net11.0'),
        (Join-Path $RepositoryRoot 'src/Sollang.Compiler/bin/Release/net11.0')
    ) -File | Where-Object Extension -in @('.exe', '.dll', '.json') | ForEach-Object FullName)
    $paths += @('scripts/verify-managed-owned-call-cleanup.ps1', 'scripts/verify-quic-frame-consumers.ps1',
        'scripts/contracts/quic-stream-api.json') | ForEach-Object { Join-Path $RepositoryRoot $_ }
    $paths += (Get-Command dotnet -CommandType Application | Select-Object -First 1).Source
    $hashes = [ordered]@{}
    foreach ($path in $paths) { $hashes[$path] = (Get-FileHash -LiteralPath $path).Hash }
    return $hashes
}

function Test-WindowsStageManagedRunnerInputs {
    param([System.Collections.IDictionary]$Expected, [System.Collections.IDictionary]$Current)

    if ($null -eq $Expected -or $Expected.Count -eq 0 -or $Expected.Count -ne $Current.Count) { return $false }
    foreach ($path in $Expected.Keys) {
        if ($Expected[$path] -cne $Current[$path]) { return $false }
    }
    return $true
}

function Get-WindowsStageSharedRuntimeInputs {
    param([string]$RepositoryRoot, [string]$Compiler, [string]$StdlibRoot,
        [string]$LlvmRoot, [int]$Jobs, [string[]]$LinkInputs, [hashtable]$ArchivedInputPaths = @{})

    . (Join-Path $PSScriptRoot 'native-exact-fixture-receipt.ps1')
    $batch = Join-Path $PSScriptRoot 'verify-native-exact-fixture-batch.ps1'
    $fixtureParameter = (Get-Command $batch).ScriptBlock.Ast.ParamBlock.Parameters |
        Where-Object { $_.Name.VariablePath.UserPath -ceq 'Fixture' }
    $fixtures = @($fixtureParameter.DefaultValue.SafeGetValue())
    $identity = Get-WindowsStageExecutionIdentity -ExecutablePath $Compiler
    $executionHash = if ($identity.ExecutionSha256) { $identity.ExecutionSha256 } else { $identity.ArtifactSha256 }
    $verifiers = @(
        'windows-stage-shared-runtime.ps1', 'verify-selfhost-stage2.ps1', 'verify-selfhost-stage3.ps1',
        'verify-native-exact-fixture-batch.ps1', 'verify-native-exact-fixture.ps1',
        'native-exact-batch-allocation.ps1', 'native-exact-fixture-receipt.ps1',
        'native-exact-source-closure.ps1', 'source-module-header.ps1', 'stage2-artifact-receipt.ps1',
        'verification-process.ps1', 'verify-llvm-direct-call-closure.ps1',
        'verification_llvm_allocation.py', 'verify-selfhost-private-field-diagnostics.ps1',
        'verify-selfhost-trait-ownership-diagnostics.ps1', 'verify-selfhost-interpolation-capacity-diagnostics.ps1',
        'verify-selfhost-owned-array-cleanup.ps1', 'verify-selfhost-arguments-runtime.ps1',
        'verify-native-set-intrinsics.ps1', 'verify-managed-cpu-aes-dispatch.ps1', 'verify-cpu-aes-dispatch.py',
        'verify-selfhost-cpu-aes-dispatch.ps1', 'verify-cpu-aes-dispatch-differential.ps1',
        'verify-selfhost-static-readonly-array.ps1', 'verify-selfhost-late-type-sealing.ps1',
        'verify-native-process-child-lifecycle.ps1', 'verify-native-quic-endpoint-ownership.ps1',
        'verify-selfhost-owned-block-result-diagnostics.ps1', 'verify-selfhost-owned-container-rebind-diagnostic.ps1',
        'verify-selfhost-semantic-parity-diagnostics.ps1', 'verify-selfhost-unresolved-call-diagnostic.ps1',
        'verify-selfhost-result-propagation-diagnostics.ps1', 'verify-native-socket-timeouts.ps1',
        'verify-native-mutable-parameter-indexing-batch.ps1', 'verify-native-interpolation-reference-arguments.ps1',
        'verify-native-projected-reference-places.ps1', 'verify-native-source-style.ps1',
        'verify-native-cli-format.ps1', 'verify-native-binary-codecs.ps1',
        'contracts/native-exact-fixture-receipt.json', 'contracts/trait-ownership-diagnostics.json',
        'contracts/arguments-runtime.json', 'contracts/late-type-sealing.sources.txt'
    ) | ForEach-Object { Join-Path $PSScriptRoot $_ }
    $toolNames = (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'contracts/native-exact-fixture-receipt.json') -Raw |
        ConvertFrom-Json).platformEnvironment.windows.contentHashedTools
    $tools = @($toolNames | ForEach-Object { Join-Path $LlvmRoot "bin/$_" })
    $testRoots = @('examples/regression', 'tests/native-interop', 'tests/Sollang.ExampleTests/Fixtures') |
        ForEach-Object { Join-Path $RepositoryRoot $_ }
    $testInputs = @(Get-ChildItem -LiteralPath $testRoots -Recurse -File | Where-Object {
        $_.FullName -notmatch '[\\/](?:\.sollang-cache|[^\\/]+\.slg-tmp)[\\/]' -and
        $_.Extension -notin @('.ll', '.bc', '.obj', '.o', '.exe', '.dll', '.pdb', '.lib', '.a', '.wasm')
    } | ForEach-Object FullName)
    $manifests = @($testInputs | Where-Object { $_.EndsWith('.sources.txt', [StringComparison]::Ordinal) -or
        $_.EndsWith('.runtime-inputs.txt', [StringComparison]::Ordinal) } |
        ForEach-Object { Get-Content -LiteralPath $_ } | Where-Object { $_.Trim() -and -not $_.Trim().StartsWith('#') } |
        ForEach-Object { Join-Path $RepositoryRoot $_.Trim() } | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf })
    if ($ArchivedInputPaths.Count -eq 0) {
        $portableContract = Join-Path $RepositoryRoot 'scripts/contracts/portable-memory-io.json'
        $portableProbes = (Get-Content -LiteralPath $portableContract -Raw | ConvertFrom-Json).focusedProbes
        $testInputs += @(
            'scripts/verify-portable-memory-io-contract.ps1', 'scripts/contracts/portable-memory-io.json',
            'scripts/contracts/portable-memory-io.schema.json', 'scripts/build-stage2-browser.ps1',
            'scripts/verify-selfhost-stage2-linux.ps1', 'scripts/verify-selfhost-stage3-linux.ps1',
            'src/Sollang.Compiler/CodeGen/LlvmEmitter.Structs.cs', 'src/Sollang.Compiler/CodeGen/LlvmEmitter.Utilities.cs',
            'docs/SPEC.md', 'docs/STDLIB_EVOLUTION.md'
        ) + @($portableProbes | ForEach-Object source) | ForEach-Object { Join-Path $RepositoryRoot $_ }
    }
    $python = (Get-Command python -CommandType Application | Select-Object -First 1).Source
    $paths = [string[]]@($verifiers + $tools + $manifests + $testInputs + @($python) + $LinkInputs +
        @(Get-NativeExactOrderedSourceClosure -Root $StdlibRoot) | Select-Object -Unique)
    [Array]::Sort($paths, [StringComparer]::Ordinal)
    $fingerprint = Get-NativeExactFixtureInputFingerprint -RepositoryRoot $RepositoryRoot -InputPath $paths -ArchivedInputPaths $ArchivedInputPaths -Settings ([ordered]@{
        compilerExecutionSha256 = $executionHash; jobs = $Jobs; fixtures = $fixtures -join "`n"
        platform = 'windows-x64'; windowsVersion = [Environment]::OSVersion.VersionString
        nativeJobLimit = [string]$env:SOLLANG_NATIVE_JOBS; processorCount = [Environment]::ProcessorCount
        path = [string]$env:PATH; workingDirectory = (Get-Location).Path
    })
    return [pscustomobject]@{ CompilerSha256 = $identity.ArtifactSha256; InputSha256 = $fingerprint; Fixtures = $fixtures }
}

function Get-WindowsStageSharedRuntimeReports {
    param([string]$RepositoryRoot, [string]$ExactDirectory, [string]$CompilerSha256, [string[]]$Fixtures)

    $paths = [ordered]@{
        exact = Join-Path $ExactDirectory 'stage2-batch-results.json'
        arguments = Join-Path $RepositoryRoot "artifacts/arguments-runtime/$CompilerSha256/results.json"
        ownedArray = Join-Path $RepositoryRoot "artifacts/owned-array-cleanup/$CompilerSha256/results.json"
    }
    $reports = [ordered]@{}
    foreach ($name in $paths.Keys) {
        $path = $paths[$name]
        if (-not [IO.File]::Exists($path)) { return $null }
        $bytes = [IO.File]::ReadAllBytes($path)
        try { $record = [Text.Encoding]::UTF8.GetString($bytes).TrimStart([char]0xfeff) | ConvertFrom-Json -AsHashtable }
        catch [System.ArgumentException] { return $null }
        if ($record -isnot [Collections.IDictionary] -or $record.compilerSha256 -cne $CompilerSha256 -or
            $record.total -lt 1 -or $record.passed -ne $record.total) { return $null }
        if ($name -eq 'exact') {
            $results = @($record.results)
            $passed = @($results | Where-Object { $_.Success -eq $true -and $_.Fixture -cin $Fixtures } |
                ForEach-Object Fixture | Sort-Object -Unique -CaseSensitive)
            if ($record.schemaVersion -ne 1 -or $record.state -cne 'passed' -or $record.label -cne 'stage2' -or
                $record.platform -cne 'windows' -or $record.total -ne $Fixtures.Count -or
                $record.completed -ne $Fixtures.Count -or $record.failed -ne 0 -or $record.missing -ne 0 -or
                ($record.phaseFixturePlan -join "`n") -cne ($Fixtures -join "`n") -or
                $results.Count -ne $Fixtures.Count -or $passed.Count -ne $Fixtures.Count) { return $null }
        } elseif ($record.inputsStable -ne $true -or @($record.cases).Count -ne $record.total -or
            @($record.cases | Where-Object { $_.passed -ne $true }).Count -ne 0 -or
            ($name -eq 'ownedArray' -and ($record.status -cne 'passed' -or $record.processesStopped -ne $true))) {
            return $null
        }
        $reports[$name] = [pscustomobject]@{ Path = $path; Sha256 = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($bytes)); Record = $record }
    }
    return $reports
}

function Get-WindowsStageSharedRuntimeReuse {
    param([string]$RepositoryRoot, [string]$ExactDirectory, [string]$Stage2CompilerSha256, $CurrentInputs)

    $proofPath = Join-Path $ExactDirectory 'shared-runtime.json'
    if (-not [IO.File]::Exists($proofPath)) { return $null }
    try { $proof = Get-Content -LiteralPath $proofPath -Raw | ConvertFrom-Json -AsHashtable }
    catch [System.ArgumentException] { return $null }
    if ($proof -isnot [Collections.IDictionary] -or $proof.schemaVersion -ne 1 -or
        $proof.status -cne 'passed' -or $proof.compilerSha256 -cne $Stage2CompilerSha256 -or
        $proof.inputSha256 -cne $CurrentInputs.InputSha256 -or $proof.reportSha256 -isnot [Collections.IDictionary]) { return $null }
    $reports = Get-WindowsStageSharedRuntimeReports -RepositoryRoot $RepositoryRoot -ExactDirectory $ExactDirectory `
        -CompilerSha256 $Stage2CompilerSha256 -Fixtures $CurrentInputs.Fixtures
    if ($null -eq $reports -or $proof.reportSha256.Count -ne $reports.Count) { return $null }
    foreach ($name in $reports.Keys) {
        if ($reports[$name].Sha256 -cne $proof.reportSha256[$name]) { return $null }
    }
    return [pscustomobject]@{ ProofPath = $proofPath; Reports = $reports; ManagedExact = $proof['managedExact'] }
}
