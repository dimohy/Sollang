function Read-LinuxStage2RecoveryRecord {
    param(
        [Parameter(Mandatory)][string]$ArtifactRoot,
        [Parameter(Mandatory)][string]$Path,
        [string]$ExpectedSha256,
        [switch]$BytesOnly
    )

    $pathRoot = [IO.Path]::TrimEndingDirectorySeparator([IO.Path]::GetFullPath($ArtifactRoot))
    $fullPath = [IO.Path]::GetFullPath($Path, $pathRoot)
    if (-not $fullPath.StartsWith($pathRoot + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Linux Stage2 recovery record escaped the repository artifact directory.'
    }
    for ($entry = Get-Item -LiteralPath $fullPath -ErrorAction Stop; $null -ne $entry; ) {
        if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Linux Stage2 recovery record crosses a reparse point: $($entry.FullName)"
        }
        if ($entry.FullName -ieq $pathRoot) { break }
        $entry = Get-Item -LiteralPath ([IO.Path]::GetDirectoryName($entry.FullName)) -ErrorAction Stop
    }
    $bytes = [IO.File]::ReadAllBytes($fullPath)
    $sha256 = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($bytes))
    if ($ExpectedSha256 -and $sha256 -cne $ExpectedSha256) {
        throw "Linux Stage2 recovery record changed: $fullPath"
    }
    $data = if (-not $BytesOnly) {
        [Text.Encoding]::UTF8.GetString($bytes).TrimStart([char]0xFEFF) | ConvertFrom-Json -AsHashtable -ErrorAction Stop
    }
    [pscustomobject]@{
        Path = $fullPath
        Sha256 = $sha256
        Bytes = $bytes
        Data = $data
    }
}

function Get-LinuxStage2RecoveredExactBatch {
    param(
        [Parameter(Mandatory)][string]$ArtifactRoot,
        [Parameter(Mandatory)][string]$RetryRecordPath,
        [Parameter(Mandatory)][string]$CompilerPath,
        [Parameter(Mandatory)][string]$ExactInputSha256,
        [Parameter(Mandatory)][string[]]$Fixtures,
        [Parameter(Mandatory)][string]$Distribution
    )

    $retryFile = Read-LinuxStage2RecoveryRecord -ArtifactRoot $ArtifactRoot -Path $RetryRecordPath
    $retry = $retryFile.Data
    if ($retry.schemaVersion -ne 1 -or $retry.status -cne 'passed' -or
        $retry.plannedWholeCaseBudgetMs -ne 180000 -or
        $retry.compilerSha256 -cne (Get-FileHash -LiteralPath $CompilerPath -Algorithm SHA256).Hash -or
        $retry.exactInputSha256 -cne $ExactInputSha256) {
        throw 'Linux Stage2 retry record does not match the compiler, inputs, and exact timeout.'
    }
    $terminal = (Read-LinuxStage2RecoveryRecord -ArtifactRoot $ArtifactRoot -Path $retry.originalTerminal.path -ExpectedSha256 $retry.originalTerminal.sha256).Data
    if ($terminal.verification -cne 'Stage2Linux' -or $terminal.status -cne 'failed' -or
        $terminal.exitCode -ne 1 -or $terminal.targetExitCode -ne 1 -or
        $terminal.supervisorPid -ne $retry.stage2SupervisorPid -or $terminal.cancellationDisposition -cne 'none' -or
        @($terminal.orphanProcessIds).Count -ne 0 -or $terminal.processAudit.completed -ne $true) {
        throw 'Linux Stage2 recovery requires a failed, closed original stage.'
    }
    $archivePath = Join-Path (Split-Path -Parent $retryFile.Path) 'linux-stage2-exact-original-batch.json'
    $originalPath = if ([IO.File]::Exists($archivePath)) { $archivePath } else { $retry.originalBatch.path }
    $batchFile = Read-LinuxStage2RecoveryRecord -ArtifactRoot $ArtifactRoot -Path $originalPath -ExpectedSha256 $retry.originalBatch.sha256
    $batch = $batchFile.Data
    $failed = @($batch.results | Where-Object { $_.Success -eq $false })
    $actualNames = @($batch.results | ForEach-Object Fixture | Sort-Object -Unique -CaseSensitive)
    if ($batch.schemaVersion -ne 1 -or $batch.label -cne 'linux-stage2' -or $batch.platform -cne 'linux' -or
        $batch.state -cne 'failed' -or $batch.compilerSha256 -cne $retry.compilerSha256 -or
        $batch.completed -ne $Fixtures.Count -or $batch.total -ne $Fixtures.Count -or $batch.missing -ne 0 -or
        $batch.passed -ne ($Fixtures.Count - 1) -or $batch.failed -ne 1 -or $failed.Count -ne 1 -or
        $failed[0].Fixture -cne $retry.fixture -or $failed[0].Error -cnotlike '*180000 ms*' -or
        @($batch.results).Count -ne $Fixtures.Count -or
        @($batch.results | Where-Object { $_.Success -isnot [bool] }).Count -ne 0 -or
        ($batch.phaseFixturePlan -join "`n") -cne ($Fixtures -join "`n") -or
        ($actualNames -join "`n") -cne (($Fixtures | Sort-Object -CaseSensitive) -join "`n")) {
        throw 'Linux Stage2 recovery requires the original full batch with exactly the retried timeout.'
    }
    $executionFile = Read-LinuxStage2RecoveryRecord -ArtifactRoot $ArtifactRoot -Path $retry.retryExecution.path -ExpectedSha256 $retry.retryExecution.sha256
    $execution = $executionFile.Data
    $started = [DateTimeOffset]$execution.startedAtUtc
    $ended = [DateTimeOffset]$execution.finishedAtUtc
    if ($execution.status -cne 'passed' -or $execution.exit -ne 0 -or $execution.processesStopped -ne $true -or
        $started -lt [DateTimeOffset]$terminal.completedAtUtc -or $ended -lt $started -or
        ($ended - $started).TotalMilliseconds -gt 180100) {
        throw 'Linux Stage2 retry did not finish successfully under the original time limit.'
    }
    $command = @($execution.command)
    $repositoryRoot = Split-Path -Parent $ArtifactRoot
    if ($command.Count -lt 4 -or $command[1] -cne '-NoProfile' -or $command[2] -cne '-File' -or
        $command[3] -cne (Join-Path $repositoryRoot 'scripts/verify-native-exact-fixture.ps1')) {
        throw 'Linux Stage2 retry used a different exact verifier.'
    }
    $expectedOptions = [ordered]@{
        '-Compiler' = $CompilerPath
        '-Label' = 'linux-stage2'
        '-Fixture' = $retry.fixture
        '-Platform' = 'linux'
        '-Distribution' = $Distribution
        '-LlvmRoot' = Join-Path $repositoryRoot '.tools/llvm-22.1.8'
        '-StdlibRoot' = Join-Path $repositoryRoot 'stdlib'
        '-RepositoryRoot' = $repositoryRoot
        '-OutputDirectory' = Join-Path $ArtifactRoot 'example-tests'
        '-Jobs' = [string]$retry.plannedCompilerJobs
        '-TimeoutMilliseconds' = '180000'
    }
    $pathOptions = @('-Compiler', '-LlvmRoot', '-StdlibRoot', '-RepositoryRoot', '-OutputDirectory')
    foreach ($option in $expectedOptions.Keys) {
        $index = [Array]::IndexOf($command, $option)
        if ($index -lt 0 -or $index + 1 -ge $command.Count) {
            throw "Linux Stage2 exact retry omitted a required setting: $option"
        }
        $actual = $command[$index + 1]
        $expected = $expectedOptions[$option]
        $matches = if ($option -cin $pathOptions) {
            [IO.Path]::GetFullPath($actual).Equals([IO.Path]::GetFullPath($expected), [StringComparison]::OrdinalIgnoreCase)
        } else {
            $actual -ceq $expected
        }
        if (-not $matches) {
            throw "Linux Stage2 exact retry ran with different settings: $option"
        }
    }
    $prefix = $executionFile.Path
    $expectedPass = "[native exact] PASS linux-stage2 linux $($retry.fixture) direct closure, LLVM contracts, assembly, and execution."
    if ($execution.stdoutPath -cne "$prefix.stdout.log" -or $execution.stderrPath -cne "$prefix.stderr.log" -or
        $expectedPass -cnotin [IO.File]::ReadAllLines($execution.stdoutPath) -or
        [IO.File]::ReadAllText($execution.stderrPath).Length -ne 0) {
        throw 'Linux Stage2 exact retry does not have its runtime and LLVM result.'
    }

    $failed[0].Success = $true
    $failed[0].Error = ''
    $batch.passed = $Fixtures.Count
    $batch.failed = 0
    $batch.state = 'passed'
    $batch.recoveredExecution = [ordered]@{
        fixture = $retry.fixture
        retry = [ordered]@{ path = $retryFile.Path; sha256 = $retryFile.Sha256 }
        originalBatchSha256 = $batchFile.Sha256
        originalBatchArchive = $archivePath
        originalTerminal = $retry.originalTerminal
    }
    [pscustomobject]@{
        Report = $batch
        OriginalBatch = $batchFile
        ArchivePath = $archivePath
        Stage2SupervisorPid = $retry.stage2SupervisorPid
    }
}

function Get-LinuxStage2RecoveryInputs {
    param(
        [Parameter(Mandatory)][string]$ArtifactRoot,
        [Parameter(Mandatory)][string]$InputMapPath
    )

    $repositoryRoot = Split-Path -Parent $ArtifactRoot
    $map = (Read-LinuxStage2RecoveryRecord -ArtifactRoot $ArtifactRoot -Path $InputMapPath).Data
    $allowed = @('scripts/verify-selfhost-stage2-linux.ps1', 'scripts/linux-stage-runtime-inputs.ps1')
    if ($map.schemaVersion -ne 1 -or $map.status -cne 'retained-original-verifiers' -or
        $map.sources.Count -ne $allowed.Count -or @($map.sources.Keys | Where-Object { $_ -cnotin $allowed }).Count) {
        throw 'Linux Stage2 recovery may substitute only its original orchestration scripts.'
    }
    $snapshotPath = [IO.Path]::GetFullPath($map.liveSnapshot.path, $repositoryRoot)
    $snapshot = (Read-LinuxStage2RecoveryRecord -ArtifactRoot $ArtifactRoot -Path $snapshotPath -ExpectedSha256 $map.liveSnapshot.sha256).Data
    if ($snapshot.status -cne 'verified-live-only' -or
        $snapshot.wholeExactInputSha256 -cne $map.exactInputSha256 -or
        $snapshot.supplementalRuntimeInputSha256 -cne $map.supplementalInputSha256) {
        throw 'Linux Stage2 recovery input map differs from the live original run.'
    }
    $archives = @{}
    foreach ($relativePath in $allowed) {
        $source = $map.sources[$relativePath]
        $archivedPath = [IO.Path]::GetFullPath($source.path, $repositoryRoot)
        $saved = Read-LinuxStage2RecoveryRecord -ArtifactRoot $ArtifactRoot -Path $archivedPath -ExpectedSha256 $source.sha256 -BytesOnly
        $archives[[IO.Path]::GetFullPath($relativePath, $repositoryRoot)] = $saved.Path
    }
    [pscustomobject]@{ Snapshot = $snapshot; ArchivedInputPaths = $archives }
}

function Assert-LinuxStage2RecoveryReachedExactBatch {
    param(
        [Parameter(Mandatory)][string]$ArtifactRoot,
        [Parameter(Mandatory)]$Recovery,
        [Parameter(Mandatory)][string]$SeedSha256,
        [Parameter(Mandatory)][int]$Jobs
    )

    $ref = $Recovery.Report.recoveredExecution.originalTerminal
    $terminal = (Read-LinuxStage2RecoveryRecord -ArtifactRoot $ArtifactRoot -Path $ref.path -ExpectedSha256 $ref.sha256).Data
    $logEntry = Get-Item -LiteralPath $terminal.logPath -ErrorAction Stop
    $root = [IO.Path]::TrimEndingDirectorySeparator([IO.Path]::GetFullPath($ArtifactRoot))
    if (-not $logEntry.FullName.StartsWith($root + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase) -or
        $logEntry.Attributes -band [IO.FileAttributes]::ReparsePoint -or
        (Split-Path -Parent $logEntry.FullName) -cne (Split-Path -Parent $ref.path)) {
        throw 'Linux Stage2 original log is outside its verification records.'
    }
    $log = [IO.File]::ReadAllText($logEntry.FullName)
    $markers = @(
        "[linux-stage2 1/6] PASS SLG-first seed $SeedSha256.",
        '[linux-stage2 1/6] PASS character-literal seed capability.',
        '[linux-stage2 1/6] PASS late indexed-array semantic seed gate.',
        '[linux-stage2 1/6] PASS directory creation and existing-directory idempotence.',
        '[linux-stage2 1/6] PASS owned Result nested-return path normalization.',
        '[linux-stage2 2/6] PASS reference-argument allocas are hoisted to function entry.',
        '[linux-stage2 3/6] PASS ',
        '[linux-stage2 4/6] PASS ',
        '[socket timeout] PASS linux-stage2 linux',
        '[checked index batch] PASS linux-stage2 linux 3 fixtures.',
        '[interpolation reference] PASS linux-stage2 linux',
        '[projected reference] PASS linux-stage2 linux',
        'PASS linux-stage2 Linux process Child spawn/wait/drop lifecycle.',
        '[native QUIC Endpoint ownership] PASS linux-stage2 Linux 5/5',
        "[native exact batch] linux-stage2 linux runs $($Recovery.Report.total) fixtures with a $Jobs-job shared budget."
    )
    $cursor = 0
    foreach ($marker in $markers) {
        $index = $log.IndexOf($marker, $cursor, [StringComparison]::Ordinal)
        if ($index -lt 0) { throw "Linux Stage2 original verification did not reach: $marker" }
        $cursor = $index + $marker.Length
    }
}

function Write-LinuxStage2RecoveredExactBatch {
    param(
        [Parameter(Mandatory)]$Recovery,
        [Parameter(Mandatory)][string]$OutputDirectory,
        [Parameter(Mandatory)][string]$ExactInputSha256
    )

    $reportPath = Join-Path $OutputDirectory 'linux-stage2-batch-results.json'
    $inputPath = Join-Path $OutputDirectory 'linux-stage2-exact-input.json'
    if (-not [IO.File]::Exists($Recovery.ArchivePath)) {
        $archive = [IO.File]::Open($Recovery.ArchivePath, 'CreateNew', 'Write', 'None')
        try {
            $archive.Write($Recovery.OriginalBatch.Bytes, 0, $Recovery.OriginalBatch.Bytes.Length)
        } finally {
            $archive.Dispose()
        }
    }
    if ((Get-FileHash -LiteralPath $Recovery.ArchivePath -Algorithm SHA256).Hash -cne $Recovery.OriginalBatch.Sha256) {
        throw 'The archived original Linux Stage2 exact result changed.'
    }
    $currentHash = (Get-FileHash -LiteralPath $reportPath -Algorithm SHA256).Hash
    if ($currentHash -cne $Recovery.OriginalBatch.Sha256) {
        $current = Get-Content -LiteralPath $reportPath -Raw | ConvertFrom-Json -AsHashtable
        if (($current | ConvertTo-Json -Depth 8 -Compress) -cne ($Recovery.Report | ConvertTo-Json -Depth 8 -Compress)) {
            throw 'The Linux Stage2 exact result changed before recovery publication.'
        }
    } else {
        Write-VerificationExecutionRecord -Path $reportPath -Record $Recovery.Report
    }
    Write-VerificationExecutionRecord -Path $inputPath -Record ([ordered]@{
        schemaVersion = 1
        inputSha256 = $ExactInputSha256
        reportSha256 = (Get-FileHash -LiteralPath $reportPath -Algorithm SHA256).Hash
    })
}
