param(
    [switch]$Rebuild,
    [ValidateSet("Slg", "Stage2Bridge", "ManagedRecovery")]
    [string]$SeedMode = "Slg",
    [string]$SlgSeedCompiler = "",
    [string]$ManagedRecoveryBuildDirectory = "",
    [string]$ManagedRecoverySourceRoot = "",
    [ValidateRange(1, 64)]
    [int]$Stage2BuildJobs = 8,
    [switch]$ResumeCandidate,
    [string]$CancellationRequestPath = "",
    [string]$CancellationRunId = "",
    [string]$CancellationAcknowledgementPath = "",
    [string]$CompilerLinkBridgeProof = "",
    [string]$ManagedLinkCompiler = "",
    [string]$ExactArtifactRoot = "",
    [string]$StageArtifactRoot = "",
    [switch]$ValidateCheckpointInputsOnly
)

$ErrorActionPreference = "Stop"
if ($Rebuild -and $ResumeCandidate) {
    throw "-Rebuild and -ResumeCandidate are mutually exclusive"
}
if (($ManagedRecoveryBuildDirectory -or $ManagedRecoverySourceRoot) -and $SeedMode -ne 'ManagedRecovery') {
    throw 'A prebuilt managed recovery product requires -SeedMode ManagedRecovery'
}
if ($ManagedRecoverySourceRoot -and -not $ManagedRecoveryBuildDirectory) {
    throw '-ManagedRecoverySourceRoot requires -ManagedRecoveryBuildDirectory'
}

. (Join-Path $PSScriptRoot "selfhost-verification-lock.ps1")
. (Join-Path $PSScriptRoot "stage2-artifact-receipt.ps1")
. (Join-Path $PSScriptRoot "stage3-seed-provenance.ps1")
. (Join-Path $PSScriptRoot "input-fingerprint-stability.ps1")
. (Join-Path $PSScriptRoot "verification-process.ps1")
. (Join-Path $PSScriptRoot "selfhost-stage-inputs.ps1")
. (Join-Path $PSScriptRoot "selfhost-windows-llvm-link.ps1")
. (Join-Path $PSScriptRoot "windows-stage-shared-runtime.ps1")
. (Join-Path $PSScriptRoot "windows-stage2-checkpoint.ps1")
$cancellationValues = @($CancellationRequestPath, $CancellationRunId, $CancellationAcknowledgementPath)
if (@($cancellationValues | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }).Count -notin @(0, 3)) {
    throw 'CancellationRequestPath, CancellationRunId, and CancellationAcknowledgementPath must be supplied together'
}
if (-not [string]::IsNullOrWhiteSpace($CancellationRequestPath)) {
    Initialize-VerificationCancellation -RequestPath $CancellationRequestPath `
        -RunId $CancellationRunId -AcknowledgementPath $CancellationAcknowledgementPath
}
trap [OperationCanceledException] { exit 130 }
Assert-VerificationCancellationNotRequested
if ([string]::IsNullOrWhiteSpace($CompilerLinkBridgeProof)) { throw 'CPU_AES_LINK_BRIDGE_PROOF_REQUIRED' }
$bridgePython = (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$bridgePreflightJson = & $bridgePython (Join-Path $PSScriptRoot 'verify-cpu-aes-dispatch.py') --bridge-proof $CompilerLinkBridgeProof --validate-bridge-only
if ($LASTEXITCODE -ne 0) { throw 'STAGE_AES_LINK_BRIDGE_PREFLIGHT_FAILED' }
$bridgePreflight = $bridgePreflightJson | ConvertFrom-Json
$aesVerificationInputs = @($bridgePreflight.inputPaths) + @(
    (Join-Path $PSScriptRoot 'verify-selfhost-stage2.ps1'),
    (Join-Path $PSScriptRoot 'verify-selfhost-stage3.ps1'),
    (Join-Path $PSScriptRoot 'verify-selfhost-static-readonly-array.ps1'),
    (Join-Path $PSScriptRoot 'verify-selfhost-late-type-sealing.ps1'),
    (Join-Path $PSScriptRoot 'verify-selfhost-parallel-callback-llvm.ps1'),
    (Join-Path $PSScriptRoot 'contracts/late-type-sealing.sources.txt'),
    (Join-Path $PSScriptRoot 'invoke-detached-selfhost-verification.ps1'))
$selfHostVerificationLock = Enter-SelfHostVerificationLock
try {

$repoRoot = Split-Path -Parent $PSScriptRoot
$defaultArtifactRoot = Join-Path $repoRoot "artifacts\example-tests"
$artifactsDir = Resolve-WindowsStageExactArtifactRoot -RepositoryRoot $repoRoot -DefaultRoot $defaultArtifactRoot -ExplicitRoot $StageArtifactRoot
$exactRoot = Resolve-WindowsStageExactArtifactRoot -RepositoryRoot $repoRoot -DefaultRoot $artifactsDir -ExplicitRoot $ExactArtifactRoot
$runnerProject = Join-Path $repoRoot "tests\Sollang.ExampleTests\Sollang.ExampleTests.csproj"
$manifestPath = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-sollangc-driver.sources.txt"
$managedOraclePath = Join-Path $defaultArtifactRoot "selfhost-sollangc-driver.exe"
$stage1Path = Join-Path $artifactsDir "selfhost-stage1-verification.exe"
$defaultSlgSeedCompiler = Join-Path $repoRoot "artifacts\incremental-selfhost\selfhost-slg-seed.exe"
$stage2LlvmPath = Join-Path $artifactsDir "selfhost-stage2.ll"
$stage2BitcodePath = Join-Path $artifactsDir "selfhost-stage2.bc"
$stage2Path = Join-Path $artifactsDir "selfhost-stage2.exe"
$stage2FingerprintPath = Join-Path $artifactsDir "selfhost-stage2.inputs.sha256"
$stage2ArtifactReceiptPath = Join-Path $artifactsDir "selfhost-stage2.outputs.sha256"
$publishedStage2LlvmPath = $stage2LlvmPath
$publishedStage2BitcodePath = $stage2BitcodePath
$publishedStage2Path = $stage2Path
$stage2WasRebuilt = $false
$stdlibRoot = Join-Path $repoRoot "stdlib"
$llvmDir = Join-Path $repoRoot ".tools\llvm-22.1.8"
$llvmAsPath = Join-Path $llvmDir "bin\llvm-as.exe"
$clangPath = Join-Path $llvmDir "bin\clang.exe"
$singleSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-single-smoke.slg"
$mouseEventSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-mouse-source.slg"
$multiLibrarySource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-library-smoke.slg"
$multiMainSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-main-smoke.slg"
$groupedNotSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-grouped-not-smoke.slg"
$fileIntrinsicsControlSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-file-intrinsics-control.slg"
$directoryCreateSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-directory-create.slg"
$pathNormalizeResultSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-path-normalize-result.slg"
$runtimeEprintlnSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\runtime-eprintln.slg"
$runtimeEprintlnInterpolationSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\runtime-eprintln-interpolation.slg"
$runtimeEprintlnSourceTextSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\runtime-eprintln-source-text.slg"
$runtimeIntrinsicAbiSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-runtime-intrinsic-abi-separation.slg"
$interpolationLengthSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-interpolation-len.slg"
$nestedUInt8IfSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-if-uint8-value.slg"
$unusedIfAssignmentSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-unused-if-assignment.slg"
$unusedMatchAssignmentSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-unused-match-assignment.slg"
$mutableResetAfterWhileSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-mutable-reset-after-while.slg"
$directPatternSecondArgumentSource = Join-Path $repoRoot "examples\regression\1016-selfhost-direct-pattern-second-argument.slg"
$directPatternSecondArgumentFixture = Join-Path $repoRoot "examples\regression\fixtures\1016-pattern-call-frame.slg"
$resultPropagationControlSource = Join-Path $repoRoot "examples\regression\1017-quic-friendly-ipv4-endpoints.slg"
$socketEndpointObservationSource = Join-Path $repoRoot "examples\regression\1117-socket-endpoint-observation.slg"
$socketNoDelaySource = Join-Path $repoRoot "examples\regression\1141-socket-no-delay-instance.slg"
$socketNoDelayExpected = Join-Path $repoRoot "examples\regression\expected\1141-socket-no-delay-instance.stdout.txt"
$subjectWhenDirectResultSource = Join-Path $repoRoot "examples\user\670-inclusive-and-half-open-ranges.slg"
$streamTableSource = Join-Path $repoRoot "examples\regression\576-linq-multiplication-table.slg"
$streamDeferredTextSource = Join-Path $repoRoot "examples\regression\580-deferred-text-evaluation.slg"
$streamSensorSource = Join-Path $repoRoot "examples\regression\582-billion-sensor-alerts.slg"
$streamStateSource = Join-Path $repoRoot "examples\regression\583-stream-state-take-skip.slg"
$streamRiskSource = Join-Path $repoRoot "examples\regression\585-stream-transaction-risk-scan.slg"
$streamPartitionSource = Join-Path $repoRoot "examples\user\797-partition-first-match-direct-dispatch.slg"
$borrowConflictSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-borrow-conflict.slg"
$borrowUnionConflictSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-borrow-union-conflict.slg"
$borrowAliasConflictSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-borrow-alias-conflict.slg"
$borrowAggregateConflictSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-borrow-aggregate-conflict.slg"
$borrowProjectionConflictSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-borrow-projection-conflict.slg"
$partialMoveConflictSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-partial-move-conflict.slg"
$branchPartialMoveConflictSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-branch-partial-move-conflict.slg"
$parallelMutableCaptureSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-parallel-mutable-capture.slg"
$parallelNonSendableCaptureSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-parallel-nonsendable-capture.slg"
$referenceTemporarySource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-reference-temporary.slg"
$referenceLivenessSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-reference-liveness.slg"
$referenceOwnerMoveSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-reference-owner-move.slg"
$referenceLoopContinueSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-reference-loop-continue.slg"
$referenceStoredStructSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-reference-stored-struct.slg"
$referenceAggregateEscapeSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-reference-aggregate-escape.slg"
$referenceStoredEnumSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-reference-stored-enum.slg"
$referenceStoredArraySource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-reference-stored-array.slg"
$referenceEnumEscapeSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-reference-enum-escape.slg"
$referenceArrayEscapeSource = Join-Path $repoRoot "tests\Sollang.ExampleTests\Fixtures\selfhost-stage2-reference-array-escape.slg"
$fingerprintSources = @(
    (Join-Path $repoRoot "examples\regression\fixtures\429-selfhost-root\Alpha.slg")
    (Join-Path $repoRoot "examples\regression\fixtures\429-selfhost-root\Zeta.slg")
    (Join-Path $repoRoot "examples\regression\fixtures\429-selfhost-root\nested\Beta.slg")
)
$semanticContextSource = Join-Path $repoRoot "selfhost\semantic\context.slg"
$compilerSources = Get-Content $manifestPath |
    Where-Object { -not [string]::IsNullOrWhiteSpace($_) } |
    ForEach-Object { (Resolve-Path (Join-Path $repoRoot $_.Trim())).Path }
$stageCompilationInputs = Get-SelfhostStageCompilationInputs -RepositoryRoot $repoRoot -Jobs $Stage2BuildJobs
$expectedStage2Bytes = if (Test-Stage2ArtifactReceipt `
        -LlvmPath $stage2LlvmPath `
        -BitcodePath $stage2BitcodePath `
        -ExecutablePath $stage2Path `
        -ReceiptPath $stage2ArtifactReceiptPath) {
    (Get-Item -LiteralPath $stage2LlvmPath).Length
} else {
    29656847L
}
$expectedStage2Definitions = if (Test-Path -LiteralPath $stage2LlvmPath) {
    @((Select-String -LiteralPath $stage2LlvmPath -Pattern '^define\s')).Count
} else {
    0
}

function Invoke-ProcessToFile {
    param(
        [string]$FilePath,
        [string[]]$ArgumentList,
        [string]$OutputPath,
        [string]$ErrorPath
    )

    Remove-Item -LiteralPath $OutputPath, $ErrorPath -ErrorAction SilentlyContinue
    $startParameters = @{
        FilePath = $FilePath
        RedirectStandardOutput = $OutputPath
        RedirectStandardError = $ErrorPath
        PassThru = $true
        WindowStyle = "Hidden"
    }
    if ($ArgumentList.Count -gt 0) {
        $startParameters.ArgumentList = $ArgumentList
    }
    $process = Start-Process @startParameters
    $null = $process.Handle
    return $process
}

function Assert-ProcessSucceeded {
    param(
        [System.Diagnostics.Process]$Process,
        [string]$ErrorPath,
        [string]$Description
    )

    Wait-VerificationProcess $Process $Description
    $Process.Refresh()
    if ($Process.ExitCode -ne 0) {
        $details = if (Test-Path $ErrorPath) { Get-Content $ErrorPath -Raw } else { "" }
        throw "$Description failed with exit code $($Process.ExitCode).`n$details"
    }
}

function Get-NormalizedHash {
    param([string]$Path)

    $content = [System.IO.File]::ReadAllText($Path).Replace("`r`n", "`n")
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($content)
    return [Convert]::ToHexString([System.Security.Cryptography.SHA256]::HashData($bytes))
}

function Get-ContentFingerprint {
    param([string[]]$Paths)

    $hash = [System.Security.Cryptography.IncrementalHash]::CreateHash(
        [System.Security.Cryptography.HashAlgorithmName]::SHA256)
    foreach ($path in $Paths) {
        $relative = [System.IO.Path]::GetRelativePath($repoRoot, $path).Replace("\", "/")
        $hash.AppendData([System.Text.Encoding]::UTF8.GetBytes("$relative`0"))
        $hash.AppendData([System.IO.File]::ReadAllBytes($path))
    }
    return [Convert]::ToHexString($hash.GetHashAndReset())
}

function Get-Stage2InputFingerprint {
    $paths = @($stage1Path) + $stageCompilationInputs.FingerprintPaths + $aesVerificationInputs
    return Get-ContentFingerprint $paths
}

function Test-Stage2IsCurrent {
    if ($Rebuild -or
        -not (Test-Stage2ArtifactReceipt `
            -LlvmPath $stage2LlvmPath `
            -BitcodePath $stage2BitcodePath `
            -ExecutablePath $stage2Path `
            -ReceiptPath $stage2ArtifactReceiptPath)) {
        return $false
    }

    $current = Get-Stage2InputFingerprint
    return (Test-Path -LiteralPath $stage2FingerprintPath) -and
        [System.IO.File]::ReadAllText($stage2FingerprintPath).Trim() -ceq $current
}

$stage2CandidateLlvmPath = Get-CandidateArtifactPath $stage2LlvmPath
$stage2CandidateBitcodePath = Get-CandidateArtifactPath $stage2BitcodePath
$stage2CandidatePath = Get-CandidateArtifactPath $stage2Path
$stage2CandidateFingerprintPath = Get-CandidateArtifactPath $stage2FingerprintPath
$stage2CandidateArtifactReceiptPath = Get-CandidateArtifactPath $stage2ArtifactReceiptPath
$stage2ExactDirectory = Join-Path $exactRoot 'stage2-exact'
$singleStage2Llvm = Join-Path $artifactsDir "stage2-check-single-stage2.ll"
$multiStage2Llvm = Join-Path $artifactsDir "stage2-check-multi-stage2.ll"
$groupedStage2Llvm = Join-Path $artifactsDir "stage2-check-grouped-not-stage2.ll"
$interpolationLengthStage2Llvm = Join-Path $artifactsDir "stage2-check-interpolation-len-stage2.ll"
$nestedUInt8IfStage2Llvm = Join-Path $artifactsDir "stage2-check-if-uint8-stage2.ll"
$unusedIfStage2Llvm = Join-Path $artifactsDir "stage2-check-unused-if-stage2.ll"
$unusedMatchStage2Llvm = Join-Path $artifactsDir "stage2-check-unused-match-stage2.ll"
$mutableResetAfterWhileStage2Llvm = Join-Path $artifactsDir "stage2-check-mutable-reset-after-while-stage2.ll"
$directPatternStage2Llvm = Join-Path $artifactsDir "stage2-check-direct-pattern-second-argument-stage2.ll"
$subjectWhenStage2Llvm = Join-Path $artifactsDir "stage2-check-subject-when-direct-result-stage2.ll"
$preNativeControlFiles = @($stage1Path, $singleStage2Llvm, $multiStage2Llvm, $groupedStage2Llvm,
    $interpolationLengthStage2Llvm, $nestedUInt8IfStage2Llvm, $unusedIfStage2Llvm, $unusedMatchStage2Llvm,
    $mutableResetAfterWhileStage2Llvm, $directPatternStage2Llvm, $subjectWhenStage2Llvm)
$preNativeCandidateFiles = @($stage2CandidateLlvmPath, $stage2CandidateBitcodePath, $stage2CandidatePath,
    $stage2CandidateFingerprintPath, $stage2CandidateArtifactReceiptPath)
$preNativeCheckpoint = Join-Path $artifactsDir 'stage2-pre-native-checkpoint.json'
$preOwnedArrayCheckpoint = Join-Path $artifactsDir 'stage2-pre-owned-array-checkpoint.json'
$checkpointSettings = [ordered]@{
    seedMode = $SeedMode
    slgSeed = $SlgSeedCompiler
    managedRecovery = $ManagedRecoveryBuildDirectory
    managedRecoverySource = $ManagedRecoverySourceRoot
    managedLinkCompiler = $ManagedLinkCompiler
    jobs = $Stage2BuildJobs
    nativeJobs = [string]$env:SOLLANG_NATIVE_JOBS
    processorCount = [Environment]::ProcessorCount
    os = [Environment]::OSVersion.VersionString
    path = [string]$env:PATH
    workingDirectory = (Get-Location).Path
    artifactRoot = $artifactsDir
    exactRoot = $exactRoot
}
$checkpointInputs = @($CompilerLinkBridgeProof) + $aesVerificationInputs + @($llvmAsPath, $clangPath)
$checkpointInputs += @('dotnet', 'python', 'pwsh') | ForEach-Object {
    (Get-Command $_ -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
}
if ($SeedMode -eq 'Slg') {
    $checkpointSeed = if ($SlgSeedCompiler) { $SlgSeedCompiler } else { $defaultSlgSeedCompiler }
    $checkpointInputs += $checkpointSeed, ([IO.Path]::ChangeExtension($checkpointSeed, '.sha256')),
        ([IO.Path]::ChangeExtension($checkpointSeed, '.stage3-seed.json'))
} elseif ($SeedMode -eq 'Stage2Bridge') {
    $checkpointInputs += $stage2Path, $stage2ArtifactReceiptPath, $stage2FingerprintPath
} elseif ($ManagedRecoveryBuildDirectory) {
    $recoveryInput = Join-Path $ManagedRecoveryBuildDirectory 'result.json'
    $recoveryProof = Get-Content -LiteralPath $recoveryInput -Raw | ConvertFrom-Json -AsHashtable
    $checkpointInputs += $recoveryInput
    $checkpointInputs += Resolve-WindowsStageRecoveryProduct $recoveryProof $ManagedRecoveryBuildDirectory
}
$preNativeOutputs = $preNativeControlFiles + $preNativeCandidateFiles
$preNativeFingerprint = Get-WindowsStage2CheckpointFingerprint -RepositoryRoot $repoRoot -Settings $checkpointSettings -InputPath $checkpointInputs
$reusePreNative = $ResumeCandidate -and (Test-WindowsStage2Checkpoint -Path $preNativeCheckpoint `
    -InputFingerprint $preNativeFingerprint -OutputPath $preNativeOutputs)
if ($ResumeCandidate -and -not $reusePreNative -and [IO.File]::Exists($preNativeCheckpoint)) {
    Write-Host "[stage2 checkpoint] Earlier controls could not be reused with the current input fingerprint $preNativeFingerprint."
}
if ($ValidateCheckpointInputsOnly) {
    $exactCheckpointPath = Join-Path $stage2ExactDirectory 'stage2-native-checkpoint.json'
    $exactCheckpointOutputs = @($stage2CandidatePath, (Join-Path $stage2ExactDirectory 'stage2-batch-results.json'))
    $settingFingerprints = [ordered]@{}
    foreach ($field in $checkpointSettings.Keys) {
        $bytes = [Text.Encoding]::UTF8.GetBytes([string]$checkpointSettings[$field])
        $settingFingerprints[$field] = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($bytes))
    }
    [ordered]@{
        inputFingerprint = $preNativeFingerprint
        settingFingerprints = $settingFingerprints
        preNativeCheckpoint = $preNativeCheckpoint
        preNativeOutputs = $preNativeOutputs
        reusesPreNative = $reusePreNative
        exactCheckpoint = $exactCheckpointPath
        exactOutputs = $exactCheckpointOutputs
        reusesExact = $ResumeCandidate -and (Test-WindowsStage2Checkpoint -Path $exactCheckpointPath `
            -InputFingerprint $preNativeFingerprint -OutputPath $exactCheckpointOutputs)
        preOwnedArrayCheckpoint = $preOwnedArrayCheckpoint
        preOwnedArrayOutputs = @($stage1Path, $stage2CandidatePath)
        reusesPreOwnedArray = $ResumeCandidate -and (Test-WindowsStage2Checkpoint -Path $preOwnedArrayCheckpoint `
            -InputFingerprint $preNativeFingerprint -OutputPath @($stage1Path, $stage2CandidatePath))
    } | ConvertTo-Json -Compress
    return
}
if ($env:SOLLANG_WINDOWS_STAGE2_EXPECT_REUSE -eq '1' -and -not $reusePreNative) {
    throw 'Expected Windows Stage2 checkpoint reuse. Stopped before repeating the controls.'
}
# Preflight probes load the default Release compiler. A recovery build with
# a custom output directory need not have refreshed it or the example runner.
Assert-VerificationCancellationNotRequested
& dotnet build $runnerProject -c Release --nologo --disable-build-servers -warnaserror
if ($LASTEXITCODE -ne 0) { throw 'Failed to build the Stage2 managed reference and example runner.' }
Assert-VerificationCancellationNotRequested
if ($reusePreNative) {
    if ($SeedMode -eq 'Slg') {
        Assert-VerifiedStage3SeedProvenance -RepositoryRoot $repoRoot -SeedPath $checkpointSeed -Target windows | Out-Null
    }
    $windowsLlvmLink = New-SelfhostWindowsLlvmLinkPlan -RepositoryRoot $repoRoot -BridgePath $bridgePreflight.bridge -LlvmRoot $llvmDir -ManagedCompilerPath $ManagedLinkCompiler
    $aesVerificationInputs += $windowsLlvmLink.Inputs
    if ([IO.File]::ReadAllText($stage2CandidateFingerprintPath).Trim() -cne (Get-Stage2InputFingerprint)) {
        throw 'The Windows Stage2 candidate inputs used by the checkpoint changed.'
    }
    $stage2LlvmPath = $stage2CandidateLlvmPath
    $stage2BitcodePath = $stage2CandidateBitcodePath
    $stage2Path = $stage2CandidatePath
    $stage2WasRebuilt = $true
    $sharedRuntimeInputs = @($bridgePreflight.inputPaths) + @($windowsLlvmLink.Inputs)
    $sharedRuntimeStart = Get-WindowsStageSharedRuntimeInputs -RepositoryRoot $repoRoot -Compiler $stage2Path `
        -StdlibRoot $stdlibRoot -LlvmRoot $llvmDir -Jobs $Stage2BuildJobs -LinkInputs $sharedRuntimeInputs
    Write-Host '[stage2 checkpoint] Reused completed seed and candidate controls before native exact verification.'
} else {
& (Join-Path $PSScriptRoot "verify-source-manifest-closure.ps1") `
    -Manifest @($manifestPath) `
    -SourcePath $stageCompilationInputs.StandardLibrarySources `
    -RepositoryRoot $repoRoot
& (Join-Path $PSScriptRoot "verify-selfhost-compiler-contracts.ps1") -RepositoryRoot $repoRoot -CompilerStagePreflight
& (Join-Path $PSScriptRoot "verify-quic-frame-consumers.ps1") -RepositoryRoot $repoRoot -Jobs 3
& (Join-Path $PSScriptRoot "verify-gzip-stream-api-contract.ps1") -RepositoryRoot $repoRoot
& (Join-Path $PSScriptRoot "verify-zstd-foundation-contract.ps1") -RepositoryRoot $repoRoot
& (Join-Path $PSScriptRoot "verify-brotli-foundation-contract.ps1") -RepositoryRoot $repoRoot
& (Join-Path $PSScriptRoot "verify-http-body-framing-contract.ps1") -RepositoryRoot $repoRoot
& (Join-Path $PSScriptRoot "verify-portable-memory-io-contract.ps1") -RepositoryRoot $repoRoot
& (Join-Path $PSScriptRoot "verify-http-response-writing-contract.ps1") -RepositoryRoot $repoRoot
& (Join-Path $PSScriptRoot "verify-http-request-writing-contract.ps1") -RepositoryRoot $repoRoot
& (Join-Path $PSScriptRoot "verify-http-client-contract.ps1") -RepositoryRoot $repoRoot
& (Join-Path $PSScriptRoot "verify-http-server-contract.ps1") -RepositoryRoot $repoRoot
& (Join-Path $PSScriptRoot "verify-network-surface-contract.ps1") -RepositoryRoot $repoRoot
& (Join-Path $PSScriptRoot "show-project-progress.ps1") -RepositoryRoot $repoRoot
& (Join-Path $PSScriptRoot "format-authoritative-slg.ps1") -Check

New-Item -ItemType Directory -Force -Path $artifactsDir | Out-Null
& (Join-Path $PSScriptRoot "verify-stage2-artifact-receipt.ps1")

$semanticContextText = [System.IO.File]::ReadAllText($semanticContextSource)
if (-not $semanticContextText.Contains("public struct SemanticSnapshot") -or
    $semanticContextText.Contains("public struct CompilationContext")) {
    throw "semantic workers are not separated from construction by SemanticSnapshot"
}

if ($SeedMode -eq "Slg") {
    if ([string]::IsNullOrWhiteSpace($SlgSeedCompiler)) {
        $SlgSeedCompiler = $defaultSlgSeedCompiler
    }
    $SlgSeedCompiler = [System.IO.Path]::GetFullPath($SlgSeedCompiler)
    $slgSeedReceipt = [System.IO.Path]::ChangeExtension($SlgSeedCompiler, ".sha256")
    if (-not (Test-Path -LiteralPath $SlgSeedCompiler) -or
        (Get-Item -LiteralPath $SlgSeedCompiler).Length -eq 0) {
        throw "verified Stage 3 SLG seed is missing: $SlgSeedCompiler. Use -SeedMode ManagedRecovery only for an explicit bootstrap bridge."
    }
    if (-not (Test-Path -LiteralPath $slgSeedReceipt)) {
        throw "Stage 3 SLG seed has no completed verification receipt: $slgSeedReceipt"
    }
    $recordedSlgSeedHash = [System.IO.File]::ReadAllText($slgSeedReceipt).Trim()
    $actualSlgSeedHash = (Get-FileHash -LiteralPath $SlgSeedCompiler -Algorithm SHA256).Hash
    if ($recordedSlgSeedHash -ne $actualSlgSeedHash) {
        throw "Stage 3 SLG seed does not match its verification receipt: $SlgSeedCompiler"
    }
    Assert-VerifiedStage3SeedProvenance `
        -RepositoryRoot $repoRoot `
        -SeedPath $SlgSeedCompiler `
        -Target windows | Out-Null
    Write-Host "[stage2 1/7] Seed the new Stage 2 with verified Stage 3 $actualSlgSeedHash."
    Copy-Item -LiteralPath $SlgSeedCompiler -Destination $stage1Path -Force
} elseif ($SeedMode -eq "Stage2Bridge") {
    if (-not (Test-Stage2ArtifactReceipt `
            -LlvmPath $stage2LlvmPath `
            -BitcodePath $stage2BitcodePath `
            -ExecutablePath $stage2Path `
            -ReceiptPath $stage2ArtifactReceiptPath) -or
        -not (Test-Path -LiteralPath $stage2FingerprintPath) -or
        [string]::IsNullOrWhiteSpace([System.IO.File]::ReadAllText($stage2FingerprintPath))) {
        throw "Stage2Bridge requires the complete prior Stage2 artifact and input receipts"
    }
    $stage2BridgeHash = (Get-FileHash -LiteralPath $stage2Path -Algorithm SHA256).Hash
    Write-Host "[stage2 1/7] Seed the next SLG generation with receipt-bound Stage2 bridge $stage2BridgeHash."
    Copy-Item -LiteralPath $stage2Path -Destination $stage1Path -Force
} else {
    Write-Warning "ManagedRecovery is an explicit C# bootstrap bridge; publish a fixed-point Stage 3 and return to -SeedMode Slg."
    $seedChecks = @('--exact', '365-selfhost-llvm-stage2-single-smoke',
        '--exact', '366-selfhost-llvm-stage2-multi-file-smoke', '--jobs', '2')
    $recoveryCompiler = $managedOraclePath
    if ($ManagedRecoveryBuildDirectory) {
        $buildDirectory = (Resolve-Path -LiteralPath $ManagedRecoveryBuildDirectory).Path
        $productionRoot = if ($ManagedRecoverySourceRoot) {
            (Resolve-Path -LiteralPath $ManagedRecoverySourceRoot).Path
        } else { $repoRoot }
        $production = Get-SelfhostStageCompilationInputs -RepositoryRoot $productionRoot -Jobs $Stage2BuildJobs
        $sourceRoots = @($stageCompilationInputs, $production)
        $roots = @($repoRoot, $productionRoot)
        $sourceMaps = for ($i = 0; $i -lt $roots.Count; $i++) {
            $inputs = $sourceRoots[$i]
            $hashes = @{}
            foreach ($path in @($inputs.CompilerSources) + @($inputs.StandardLibrarySources)) {
                $relative = [IO.Path]::GetRelativePath($roots[$i], $path)
                $hashes[$relative] = (Get-FileHash -LiteralPath $path).Hash
            }
            $manifest = 'tests/Sollang.ExampleTests/Fixtures/selfhost-sollangc-driver.sources.txt'
            $hashes[$manifest] = (Get-FileHash -LiteralPath (Join-Path $roots[$i] $manifest)).Hash
            $hashes
        }
        if ($sourceMaps[0].Count -ne $sourceMaps[1].Count) { throw 'Managed recovery compiler source closure differs from Stage2' }
        foreach ($relative in $sourceMaps[0].Keys) {
            if ($sourceMaps[0][$relative] -cne $sourceMaps[1][$relative]) { throw "Managed recovery compiler source differs from Stage2: $relative" }
        }
        $recoveryProofPath = Join-Path $buildDirectory 'result.json'
        $recoveryOutput = Join-Path $artifactsDir "managed-recovery-$([Guid]::NewGuid().ToString('N'))"
        $seedChecks += @('--skip-bootstrap', '--selfhost-driver-build', $buildDirectory,
            '--selfhost-production-root', $productionRoot, '--output-directory', $recoveryOutput)
    }
    & dotnet run --project $runnerProject -c Release --no-build -- @seedChecks
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }
    if ($ManagedRecoveryBuildDirectory) {
        $admissionFile = Join-Path $recoveryOutput 'result.json'
        $admission = Get-Content -LiteralPath $admissionFile -Raw | ConvertFrom-Json -AsHashtable
        $recoveryProofBytes = [IO.File]::ReadAllBytes($recoveryProofPath)
        $verifiedProofHash = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($recoveryProofBytes))
        if ($admission.inputHashes[$recoveryProofPath] -cne $verifiedProofHash) {
            throw 'Managed recovery build proof changed during Stage1 admission'
        }
        $recoveryProof = [Text.Encoding]::UTF8.GetString($recoveryProofBytes) | ConvertFrom-Json -AsHashtable
        $recoveryProduct = Resolve-WindowsStageRecoveryProduct $recoveryProof $buildDirectory
        $recoveryCompiler = (Resolve-Path -LiteralPath $recoveryProduct).Path
        $verifiedSeedHash = $admission.inputHashes[$recoveryCompiler]
        if ($admission.status -ne 'passed' -or $admission.completed -ne 2 -or $admission.total -ne 2 -or
            -not $admission.inputsStable -or -not $admission.processesStopped -or
            $verifiedSeedHash -cnotmatch '^[0-9A-F]{64}$' -or
            (Get-FileHash -LiteralPath $recoveryCompiler).Hash -cne $verifiedSeedHash) {
            throw 'Managed recovery product did not pass the current source and two execution checks'
        }
        Write-Host "[stage2 1/7] Reuse verified managed recovery product $verifiedSeedHash. Result: $admissionFile"
    }
    Copy-Item -LiteralPath $recoveryCompiler -Destination $stage1Path -Force
    if ($ManagedRecoveryBuildDirectory -and (Get-FileHash -LiteralPath $stage1Path).Hash -cne $verifiedSeedHash) {
        throw 'Managed recovery product changed during Stage1 copy'
    }
}

if (-not (Test-Path $stage1Path)) {
    throw "stage-1 compiler was not produced: $stage1Path"
}

# Managed preflight can regenerate the default linker assembly before Stage1 is ready.
$windowsLlvmLink = New-SelfhostWindowsLlvmLinkPlan -RepositoryRoot $repoRoot -BridgePath $bridgePreflight.bridge -LlvmRoot $llvmDir -ManagedCompilerPath $ManagedLinkCompiler
$aesVerificationInputs += $windowsLlvmLink.Inputs

& (Join-Path $PSScriptRoot "verify-selfhost-private-field-diagnostics.ps1") `
    -Compiler $stage1Path `
    -Label "stage1-seed" `
    -RepositoryRoot $repoRoot
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# A seed that still mislabels a referenced growable array as a slice or loses a
# control-region parallel parameter, rejects canonical multiline projected
# assignments, freezes a provisional indexed-element array type, loses a
# unary-Bool match result, names an enum parameter binding as undefined SSA, or
# drops a field projected directly from a resolved call result cannot generate
# the complete compiler. Prove all narrow capabilities before
# paying for the 100k-line Stage2 emission; the
# completed Stage2 is checked again below. A statement-position enum match must
# also remain Unit unless every continuing arm agrees on one value type, and a
# completed late match must seal an enclosing function-result if. Projected
# receivers must also select their lexical root before same-name global fallback.
$stage1SeedExactFixtures = @(
    "787-selfhost-file-write-match-subject-ir"
    "1196-selfhost-cross-fragment-ref-dynamic-array"
    "1208-multiline-projected-assignment"
    "1217-selfhost-late-indexed-array-type-contract"
    "1291-quic-unidirectional-stream-registry"
    "1292-selfhost-unary-not-enum-match-value"
    "1293-selfhost-call-result-member-enum-subject"
    "1357-selfhost-projected-enum-subject-call-plan"
    "1358-selfhost-take-control-wrapper-owner"
    "1359-selfhost-private-empty-slice-helper-reachability"
    "1361-selfhost-nested-all-return-control"
    "1362-selfhost-qualified-flow-after-builtin-conversion"
    "1294-selfhost-statement-match-complete-arm-result"
    "1295-selfhost-late-match-if-result"
    "1296-selfhost-projected-receiver-instance-precedence"
    "1308-selfhost-nested-result-many-argument-owner"
    "1309-selfhost-terminating-if-branch-result"
    "1320-parallel-role-two-reference-captures"
    "1321-parallel-additional-borrow-result"
    "1380-selfhost-final-binding-return-selection"
    "1381-selfhost-terminal-return-only-if"
    "1382-selfhost-terminal-flow-control-return"
    "1383-selfhost-inferred-receiver-method-owner"
    "1384-nested-result-logical-condition"
    "1385-http-request-head-writer"
    "1386-http-client-connection-reuse"
    "1388-selfhost-imported-ref-struct-value-receiver"
    "1389-selfhost-nested-aggregate-partial-move-cleanup"
    "1391-opaque-struct-instance-boundary"
    "1392-selfhost-opaque-struct-ast"
    "1394-selfhost-when-binding-reassignment"
    "1352-selfhost-consuming-call-owned-outcome"
)
# Every exact build loads and verifies the same current standard library. Give
# small ownership/control checks the shared worker budget first so an
# incompatible historical seed fails before heavy compilation. Borrowed and
# fresh enum payloads need opposite cleanup behavior; verify both generations.
# Generic closure construction also requires putIfAbsent; reject an older seed
# on the small dictionary contract before compiling compiler-as-input fixtures.
$stage1SeedCanaryFixtures = @(
    "1201-parallel-move-parameter"
    "1398-selfhost-borrowed-enum-payload-lifetime"
    "1403-selfhost-fresh-directory-payload-cleanup"
    "1451-dictionary-absent-instance-result"
    "1452-each-call-result-record-type"
    "1453-each-push-return-alias"
    "1480-direct-repeat-readonly-slice"
    "1481-resolved-call-early-return-cleanup"
    "1482-signed-unary-contexts"
    "1497-narrow-integer-parameter-print"
    "1496-wide-integer-array-flow-context"
)
$stage1SeedHeavyFixtures = @(
    "787-selfhost-file-write-match-subject-ir"
    "1217-selfhost-late-indexed-array-type-contract"
    "1383-selfhost-inferred-receiver-method-owner"
)
$stage1SeedLightFixtures = @($stage1SeedExactFixtures | Where-Object {
    $_ -notin $stage1SeedHeavyFixtures
})
if (@($stage1SeedHeavyFixtures | Select-Object -Unique).Count -ne $stage1SeedHeavyFixtures.Count -or
    @($stage1SeedHeavyFixtures | Where-Object { $_ -notin $stage1SeedExactFixtures }).Count -ne 0 -or
    $stage1SeedHeavyFixtures.Count + $stage1SeedLightFixtures.Count -ne $stage1SeedExactFixtures.Count) {
    throw "Stage2 seed heavy/light fixture partition is invalid; keep every heavy fixture unique and inside stage1SeedExactFixtures"
}
& (Join-Path $PSScriptRoot "verify-native-exact-fixture-batch.ps1") `
    -Compiler $stage1Path `
    -Label "stage1-seed-canary" `
    -Fixture $stage1SeedCanaryFixtures `
    -LlvmRoot $llvmDir `
    -StdlibRoot $stdlibRoot `
    -RepositoryRoot $repoRoot `
    -OutputDirectory (Join-Path $exactRoot "stage1-seed-canary-exact") `
    -Jobs $Stage2BuildJobs `
    -CancellationRequestPath $CancellationRequestPath `
    -CancellationRunId $CancellationRunId `
    -CancellationAcknowledgementPath $CancellationAcknowledgementPath
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $PSScriptRoot "verify-native-exact-fixture-batch.ps1") `
    -Compiler $stage1Path `
    -Label "stage1-seed-heavy" `
    -Fixture $stage1SeedHeavyFixtures `
    -LlvmRoot $llvmDir `
    -StdlibRoot $stdlibRoot `
    -RepositoryRoot $repoRoot `
    -OutputDirectory (Join-Path $exactRoot "stage1-seed-heavy-exact") `
    -Jobs $Stage2BuildJobs `
    -MinimumCompilerJobs $Stage2BuildJobs `
    -CancellationRequestPath $CancellationRequestPath `
    -CancellationRunId $CancellationRunId `
    -CancellationAcknowledgementPath $CancellationAcknowledgementPath
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $PSScriptRoot "verify-native-exact-fixture.ps1") `
    -Compiler $stage1Path `
    -Label "stage1-seed-heavy" `
    -Fixture "787-selfhost-file-write-match-subject-ir" `
    -LlvmRoot $llvmDir `
    -StdlibRoot $stdlibRoot `
    -RepositoryRoot $repoRoot `
    -OutputDirectory (Join-Path $exactRoot "stage1-seed-heavy-exact") `
    -Jobs $Stage2BuildJobs `
    -VerifySemanticCacheReuse `
    -CancellationRequestPath $CancellationRequestPath `
    -CancellationRunId $CancellationRunId `
    -CancellationAcknowledgementPath $CancellationAcknowledgementPath
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $PSScriptRoot "verify-native-exact-fixture-batch.ps1") `
    -Compiler $stage1Path `
    -Label "stage1-seed" `
    -Fixture $stage1SeedLightFixtures `
    -LlvmRoot $llvmDir `
    -StdlibRoot $stdlibRoot `
    -RepositoryRoot $repoRoot `
    -OutputDirectory (Join-Path $exactRoot "stage1-seed-exact") `
    -Jobs $Stage2BuildJobs `
    -CancellationRequestPath $CancellationRequestPath `
    -CancellationRunId $CancellationRunId `
    -CancellationAcknowledgementPath $CancellationAcknowledgementPath
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$fileIntrinsicsControlLlvm = Join-Path $artifactsDir "stage2-check-file-intrinsics-control.ll"
$fileIntrinsicsControlBitcode = Join-Path $artifactsDir "stage2-check-file-intrinsics-control.bc"
$fileIntrinsicsControlError = Join-Path $artifactsDir "stage2-check-file-intrinsics-control.err"
$fileIntrinsicsControlArguments = @("windows-stdlib", $stdlibRoot, $fileIntrinsicsControlSource)
$fileIntrinsicsControlProcess = Invoke-ProcessToFile `
    $stage1Path `
    $fileIntrinsicsControlArguments `
    $fileIntrinsicsControlLlvm `
    $fileIntrinsicsControlError
Assert-ProcessSucceeded $fileIntrinsicsControlProcess $fileIntrinsicsControlError "stage-1 control-region file intrinsic emission"
if (-not [string]::IsNullOrWhiteSpace([IO.File]::ReadAllText($fileIntrinsicsControlError))) {
    throw "stage-1 control-region file intrinsic emission produced diagnostics: $fileIntrinsicsControlError"
}
$fileIntrinsicsControlText = [System.IO.File]::ReadAllText($fileIntrinsicsControlLlvm)
if ($fileIntrinsicsControlText -match '@sollang_m-?\d+_s-1') {
    throw "compiler integrity S049: emitted LLVM contains an unresolved Sollang module symbol. Resolve the required function across every same-namespace sys.runtime fragment as a concrete (module, symbol), keep its source in the compiler runtime manifest, and rebuild before invoking llvm-as."
}
if (-not $fileIntrinsicsControlText.Contains("@sollang_runtime_read_standard_input()") -or
    -not $fileIntrinsicsControlText.Contains("insertvalue %sollang.source_text")) {
    throw "control-region SourceText intrinsics did not lower to their runtime ABI"
}
& $llvmAsPath $fileIntrinsicsControlLlvm -o $fileIntrinsicsControlBitcode
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "[stage2 1/7] PASS control-region SourceText intrinsic lowering."

$runtimeEprintlnLlvm = Join-Path $artifactsDir "stage2-check-runtime-eprintln.ll"
$runtimeEprintlnBitcode = Join-Path $artifactsDir "stage2-check-runtime-eprintln.bc"
$runtimeEprintlnExecutable = Join-Path $artifactsDir "stage2-check-runtime-eprintln.exe"
$runtimeEprintlnStdout = Join-Path $artifactsDir "stage2-check-runtime-eprintln.stdout.txt"
$runtimeEprintlnStderr = Join-Path $artifactsDir "stage2-check-runtime-eprintln.stderr.txt"
$runtimeEprintlnError = Join-Path $artifactsDir "stage2-check-runtime-eprintln.err"
$runtimeEprintlnProcess = Invoke-ProcessToFile `
    $stage1Path `
    @("windows-stdlib", $stdlibRoot, $runtimeEprintlnSource) `
    $runtimeEprintlnLlvm `
    $runtimeEprintlnError
Assert-ProcessSucceeded $runtimeEprintlnProcess $runtimeEprintlnError "stage-1 stderr runtime dependency emission"
$runtimeEprintlnText = [System.IO.File]::ReadAllText($runtimeEprintlnLlvm)
if (-not $runtimeEprintlnText.Contains("define internal void @sollang_runtime_eprintln(")) {
    throw "sys.runtime.eprintln did not retain its stderr runtime definition"
}
& $llvmAsPath $runtimeEprintlnLlvm -o $runtimeEprintlnBitcode
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Invoke-SelfhostWindowsLlvmLink -LinkPlan $windowsLlvmLink -LlvmPath $runtimeEprintlnLlvm -ExecutablePath $runtimeEprintlnExecutable
$runtimeEprintlnRun = Invoke-ProcessToFile `
    $runtimeEprintlnExecutable `
    @() `
    $runtimeEprintlnStdout `
    $runtimeEprintlnStderr
Assert-ProcessSucceeded $runtimeEprintlnRun $runtimeEprintlnStderr "stage-1 stderr runtime execution"
$runtimeEprintlnActual = [System.IO.File]::ReadAllText($runtimeEprintlnStderr).Replace("`r`n", "`n").TrimEnd("`n")
if ($runtimeEprintlnActual -ne "stderr contract") {
    throw "sys.runtime.eprintln did not preserve its Text argument: '$runtimeEprintlnActual'"
}
Write-Host "[stage2 1/7] PASS stderr runtime dependency lowering."

$runtimeEprintlnInterpolationLlvm = Join-Path $artifactsDir "stage2-check-runtime-eprintln-interpolation.ll"
$runtimeEprintlnInterpolationBitcode = Join-Path $artifactsDir "stage2-check-runtime-eprintln-interpolation.bc"
$runtimeEprintlnInterpolationExecutable = Join-Path $artifactsDir "stage2-check-runtime-eprintln-interpolation.exe"
$runtimeEprintlnInterpolationStdout = Join-Path $artifactsDir "stage2-check-runtime-eprintln-interpolation.stdout.txt"
$runtimeEprintlnInterpolationStderr = Join-Path $artifactsDir "stage2-check-runtime-eprintln-interpolation.stderr.txt"
$runtimeEprintlnInterpolationError = Join-Path $artifactsDir "stage2-check-runtime-eprintln-interpolation.err"
$runtimeEprintlnInterpolationProcess = Invoke-ProcessToFile `
    $stage1Path `
    @("windows-stdlib", $stdlibRoot, $runtimeEprintlnInterpolationSource) `
    $runtimeEprintlnInterpolationLlvm `
    $runtimeEprintlnInterpolationError
Assert-ProcessSucceeded $runtimeEprintlnInterpolationProcess $runtimeEprintlnInterpolationError "stage-1 stderr interpolation emission"
& $llvmAsPath $runtimeEprintlnInterpolationLlvm -o $runtimeEprintlnInterpolationBitcode
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Invoke-SelfhostWindowsLlvmLink -LinkPlan $windowsLlvmLink -LlvmPath $runtimeEprintlnInterpolationLlvm -ExecutablePath $runtimeEprintlnInterpolationExecutable
$runtimeEprintlnInterpolationRun = Invoke-ProcessToFile `
    $runtimeEprintlnInterpolationExecutable `
    @() `
    $runtimeEprintlnInterpolationStdout `
    $runtimeEprintlnInterpolationStderr
Assert-ProcessSucceeded $runtimeEprintlnInterpolationRun $runtimeEprintlnInterpolationStderr "stage-1 stderr interpolation execution"
$runtimeEprintlnInterpolationActual = [System.IO.File]::ReadAllText($runtimeEprintlnInterpolationStderr).Replace("`r`n", "`n").TrimEnd("`n")
$runtimeEprintlnInterpolationExpected = @(
    "entry int=42 bool=true text=entry",
    "function int=7 bool=true text=sample",
    "control int=8 bool=false text=sample"
) -join "`n"
if ($runtimeEprintlnInterpolationActual -ne $runtimeEprintlnInterpolationExpected) {
    throw "sys.runtime.eprintln interpolation mismatch:`n$runtimeEprintlnInterpolationActual"
}
Write-Host "[stage2 1/7] PASS stderr interpolation lowering in entry, function, and control regions."

$runtimeEprintlnSourceTextLlvm = Join-Path $artifactsDir "stage2-check-runtime-eprintln-source-text.ll"
$runtimeEprintlnSourceTextBitcode = Join-Path $artifactsDir "stage2-check-runtime-eprintln-source-text.bc"
$runtimeEprintlnSourceTextExecutable = Join-Path $artifactsDir "stage2-check-runtime-eprintln-source-text.exe"
$runtimeEprintlnSourceTextStdout = Join-Path $artifactsDir "stage2-check-runtime-eprintln-source-text.stdout.txt"
$runtimeEprintlnSourceTextStderr = Join-Path $artifactsDir "stage2-check-runtime-eprintln-source-text.stderr.txt"
$runtimeEprintlnSourceTextError = Join-Path $artifactsDir "stage2-check-runtime-eprintln-source-text.err"
$runtimeEprintlnSourceTextArguments = @("windows-stdlib", $stdlibRoot, $runtimeEprintlnSourceTextSource)
$runtimeEprintlnSourceTextProcess = Invoke-ProcessToFile `
    $stage1Path `
    $runtimeEprintlnSourceTextArguments `
    $runtimeEprintlnSourceTextLlvm `
    $runtimeEprintlnSourceTextError
Assert-ProcessSucceeded $runtimeEprintlnSourceTextProcess $runtimeEprintlnSourceTextError "stage-1 current mutable container readonly reference emission"
& $llvmAsPath $runtimeEprintlnSourceTextLlvm -o $runtimeEprintlnSourceTextBitcode
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Invoke-SelfhostWindowsLlvmLink -LinkPlan $windowsLlvmLink -LlvmPath $runtimeEprintlnSourceTextLlvm -ExecutablePath $runtimeEprintlnSourceTextExecutable
$runtimeEprintlnSourceTextRun = Invoke-ProcessToFile `
    $runtimeEprintlnSourceTextExecutable `
    @() `
    $runtimeEprintlnSourceTextStdout `
    $runtimeEprintlnSourceTextStderr
Assert-ProcessSucceeded $runtimeEprintlnSourceTextRun $runtimeEprintlnSourceTextStderr "stage-1 current mutable container readonly reference execution"
$runtimeEprintlnSourceTextActual = [System.IO.File]::ReadAllText($runtimeEprintlnSourceTextStderr).Replace("`r`n", "`n").TrimEnd("`n")
if ($runtimeEprintlnSourceTextActual -ne "stderr") {
    throw "readonly reference observed stale mutable container state: '$runtimeEprintlnSourceTextActual'"
}
Write-Host "[stage2 1/7] PASS current mutable container readonly reference lowering."

$directoryCreateLlvm = Join-Path $artifactsDir "stage2-check-directory-create.ll"
$directoryCreateBitcode = Join-Path $artifactsDir "stage2-check-directory-create.bc"
$directoryCreateExecutable = Join-Path $artifactsDir "stage2-check-directory-create.exe"
$directoryCreateStdout = Join-Path $artifactsDir "stage2-check-directory-create.stdout.txt"
$directoryCreateStderr = Join-Path $artifactsDir "stage2-check-directory-create.stderr.txt"
$directoryCreateError = Join-Path $artifactsDir "stage2-check-directory-create.err"
$directoryCreateTarget = Join-Path $artifactsDir "stage2-directory-create-$([Guid]::NewGuid().ToString('N'))"
$directoryCreateProcess = Invoke-ProcessToFile `
    $stage1Path `
    @("windows-stdlib", $stdlibRoot, $directoryCreateSource) `
    $directoryCreateLlvm `
    $directoryCreateError
Assert-ProcessSucceeded $directoryCreateProcess $directoryCreateError "stage-1 directory creation emission"
& $llvmAsPath $directoryCreateLlvm -o $directoryCreateBitcode
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Invoke-SelfhostWindowsLlvmLink -LinkPlan $windowsLlvmLink -LlvmPath $directoryCreateLlvm -ExecutablePath $directoryCreateExecutable
$directoryCreateRun = Invoke-VerificationProcessCapture -FilePath $directoryCreateExecutable `
    -ArgumentList @($directoryCreateTarget) -Description "stage-1 directory creation execution"
[IO.File]::WriteAllText($directoryCreateStdout, $directoryCreateRun.Stdout)
[IO.File]::WriteAllText($directoryCreateStderr, $directoryCreateRun.Stderr)
$directoryCreateActual = $directoryCreateRun.Stdout.Replace("`r`n", "`n").TrimEnd("`n")
if ($directoryCreateRun.ExitCode -ne 0 -or $directoryCreateActual -cne "created`nexists" -or
    -not (Test-Path -LiteralPath $directoryCreateTarget -PathType Container)) {
    throw "directory creation contract mismatch at '$directoryCreateTarget': exit $($directoryCreateRun.ExitCode), stdout '$directoryCreateActual', stderr '$($directoryCreateRun.Stderr)'"
}
[IO.Directory]::Delete($directoryCreateTarget)
Write-Host "[stage2 1/7] PASS directory creation and existing-directory idempotence."

$pathNormalizeResultLlvm = Join-Path $artifactsDir "stage2-check-path-normalize-result.ll"
$pathNormalizeResultBitcode = Join-Path $artifactsDir "stage2-check-path-normalize-result.bc"
$pathNormalizeResultExecutable = Join-Path $artifactsDir "stage2-check-path-normalize-result.exe"
$pathNormalizeResultStdout = Join-Path $artifactsDir "stage2-check-path-normalize-result.stdout.txt"
$pathNormalizeResultStderr = Join-Path $artifactsDir "stage2-check-path-normalize-result.stderr.txt"
$pathNormalizeResultError = Join-Path $artifactsDir "stage2-check-path-normalize-result.err"
$pathNormalizeResultProcess = Invoke-ProcessToFile `
    $stage1Path `
    @("windows-stdlib", $stdlibRoot, $pathNormalizeResultSource) `
    $pathNormalizeResultLlvm `
    $pathNormalizeResultError
Assert-ProcessSucceeded $pathNormalizeResultProcess $pathNormalizeResultError "stage-1 owned Result path normalization emission"
& $llvmAsPath $pathNormalizeResultLlvm -o $pathNormalizeResultBitcode
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Invoke-SelfhostWindowsLlvmLink -LinkPlan $windowsLlvmLink -LlvmPath $pathNormalizeResultLlvm -ExecutablePath $pathNormalizeResultExecutable
$pathNormalizeResultRun = Invoke-ProcessToFile `
    $pathNormalizeResultExecutable `
    @() `
    $pathNormalizeResultStdout `
    $pathNormalizeResultStderr
Assert-ProcessSucceeded $pathNormalizeResultRun $pathNormalizeResultStderr "stage-1 owned Result path normalization execution"
$pathNormalizeResultActual = [System.IO.File]::ReadAllText($pathNormalizeResultStdout).Replace("`r`n", "`n").TrimEnd("`n")
if ($pathNormalizeResultActual -ne "artifacts\native-grammar-build\probe\generated.slg`ntrue") {
    throw "owned Result path normalization contract mismatch: '$pathNormalizeResultActual'"
}
Write-Host "[stage2 1/7] PASS owned Result nested-return path normalization."

Write-Host "[stage2 2/7] Build or reuse the complete stage-2 compiler."
if (Test-Stage2IsCurrent) {
    Write-Host "[stage2 2/7] REUSE current stage-2 compiler."
} else {
    # A canceled or failed rebuild must not truncate or authenticate a partial
    # Stage2. Run every gate against candidates, then promote and publish fresh
    # output/input receipts only after the complete verification succeeds.
    if ($ResumeCandidate) {
        if (-not (Test-Stage2ArtifactReceipt `
                -LlvmPath $stage2CandidateLlvmPath `
                -BitcodePath $stage2CandidateBitcodePath `
                -ExecutablePath $stage2CandidatePath `
                -ReceiptPath $stage2CandidateArtifactReceiptPath) -or
            -not (Test-Path -LiteralPath $stage2CandidateFingerprintPath) -or
            [System.IO.File]::ReadAllText($stage2CandidateFingerprintPath).Trim() -cne (Get-Stage2InputFingerprint)) {
            throw "Stage2 candidate artifacts do not match their input/output receipts; rebuild without -ResumeCandidate"
        }
        Write-Host "[stage2 2/7] RESUME receipt-bound Stage2 candidate."
    } else {
        Remove-Item -LiteralPath $stage2CandidateLlvmPath, $stage2CandidateBitcodePath, $stage2CandidatePath, $stage2CandidateFingerprintPath, $stage2CandidateArtifactReceiptPath -ErrorAction SilentlyContinue
        $sourcePaths = @($stageCompilationInputs.CompilerSources + $stageCompilationInputs.StandardLibrarySources)
        $sourceLineCount = ($sourcePaths | ForEach-Object { [System.IO.File]::ReadAllLines($_).LongLength } | Measure-Object -Sum).Sum
        $stage2ErrorPath = Join-Path $artifactsDir "selfhost-stage2.err.log"
        $stage2TimeoutMilliseconds = 3600000
        $stage2Started = [DateTimeOffset]::Now
        $lastAnalysisHeartbeat = -1
        $lastLlvmHeartbeat = -1
        $lastReportedBytes = -1L
        $llvmProgressOffset = 0L
        $llvmProgressRemainder = ""
        $emittedDefinitionCount = 0
        Write-Host ("[stage2 2/7] phase 1/2 analyze {0:N0} source files / {1:N0} lines" -f $sourcePaths.Count, $sourceLineCount)
        $stage2Process = Invoke-ProcessToFile `
            -FilePath $stage1Path `
            -ArgumentList $stageCompilationInputs.EmissionArguments `
            -OutputPath $stage2CandidateLlvmPath `
            -ErrorPath $stage2ErrorPath

        while (-not $stage2Process.HasExited) {
            Start-Sleep -Seconds 2
            $stage2Process.Refresh()
            if (([DateTimeOffset]::Now - $stage2Started).TotalMilliseconds -gt $stage2TimeoutMilliseconds) {
                Wait-VerificationProcess `
                    -Process $stage2Process `
                    -Description "stage-2 LLVM emission" `
                    -TimeoutMilliseconds $stage2TimeoutMilliseconds `
                    -TimeoutStartedAt $stage2Started
            }
            $bytes = if (Test-Path $stage2CandidateLlvmPath) { (Get-Item $stage2CandidateLlvmPath).Length } else { 0L }
            $cpuSeconds = [int]$stage2Process.TotalProcessorTime.TotalSeconds
            $workingMiB = [int]($stage2Process.WorkingSet64 / 1MB)
            if ($bytes -eq 0L) {
                $elapsed = [int]([DateTimeOffset]::Now - $stage2Started).TotalSeconds
                $heartbeat = [Math]::Floor($elapsed / 60)
                if ($heartbeat -gt $lastAnalysisHeartbeat) {
                    Write-Host ("[stage2 2/7] phase 1/2 analyze active ({0:N0}s elapsed, {1:N0}s CPU, {2:N0} MiB)" -f $elapsed, $cpuSeconds, $workingMiB)
                    $lastAnalysisHeartbeat = $heartbeat
                }
            } else {
                if ($bytes -gt $llvmProgressOffset) {
                    $progressStream = [System.IO.File]::Open(
                        $stage2CandidateLlvmPath,
                        [System.IO.FileMode]::Open,
                        [System.IO.FileAccess]::Read,
                        [System.IO.FileShare]::ReadWrite -bor [System.IO.FileShare]::Delete)
                    try {
                        [void]$progressStream.Seek($llvmProgressOffset, [System.IO.SeekOrigin]::Begin)
                        $progressReader = [System.IO.StreamReader]::new(
                            $progressStream,
                            [System.Text.UTF8Encoding]::new($false),
                            $false,
                            65536,
                            $true)
                        try {
                            $newText = $progressReader.ReadToEnd()
                        } finally {
                            $progressReader.Dispose()
                        }
                        $llvmProgressOffset = $progressStream.Position
                    } finally {
                        $progressStream.Dispose()
                    }
                    $progressLines = ($llvmProgressRemainder + $newText).Replace("`r`n", "`n").Split("`n")
                    $llvmProgressRemainder = $progressLines[-1]
                    if ($progressLines.Count -gt 1) {
                        $emittedDefinitionCount += @($progressLines[0..($progressLines.Count - 2)] |
                            Where-Object { $_ -match '^define\s' }).Count
                    }
                }
                $elapsed = [int]([DateTimeOffset]::Now - $stage2Started).TotalSeconds
                $heartbeat = [Math]::Floor($elapsed / 60)
                $percent = [Math]::Min(100.0, 100.0 * $bytes / $expectedStage2Bytes)
                if ($bytes -ne $lastReportedBytes -or $heartbeat -gt $lastLlvmHeartbeat) {
                    $definitionProgress = if ($expectedStage2Definitions -gt 0) {
                        ", definitions $emittedDefinitionCount/$expectedStage2Definitions reference"
                    } else {
                        ", definitions $emittedDefinitionCount/reference unavailable"
                    }
                    Write-Host ("[stage2 2/7] phase 2/2 LLVM {0:N0} bytes ({1:N1}%{2}, {3:N0}s elapsed, {4:N0}s CPU, {5:N0} MiB)" -f $bytes, $percent, $definitionProgress, $elapsed, $cpuSeconds, $workingMiB)
                    $lastReportedBytes = $bytes
                    $lastLlvmHeartbeat = $heartbeat
                }
            }
        }
        Assert-ProcessSucceeded $stage2Process $stage2ErrorPath "stage-2 LLVM emission"

& (Join-Path $PSScriptRoot "verify-llvm-direct-call-closure.ps1") -LlvmPath $stage2CandidateLlvmPath
& $llvmAsPath $stage2CandidateLlvmPath -o $stage2CandidateBitcodePath
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        Invoke-SelfhostWindowsLlvmLink -LinkPlan $windowsLlvmLink -LlvmPath $stage2CandidateLlvmPath -ExecutablePath $stage2CandidatePath -Optimization '-O1' -Jobs $Stage2BuildJobs
        Write-Stage2ArtifactReceipt `
            -LlvmPath $stage2CandidateLlvmPath `
            -BitcodePath $stage2CandidateBitcodePath `
            -ExecutablePath $stage2CandidatePath `
            -ReceiptPath $stage2CandidateArtifactReceiptPath
        [System.IO.File]::WriteAllText($stage2CandidateFingerprintPath, (Get-Stage2InputFingerprint))
    }
    $stage2LlvmPath = $stage2CandidateLlvmPath
    $stage2BitcodePath = $stage2CandidateBitcodePath
    $stage2Path = $stage2CandidatePath
    $stage2WasRebuilt = $true
}
$sharedRuntimeInputs = @($bridgePreflight.inputPaths) + @($windowsLlvmLink.Inputs)
$sharedRuntimeStart = Get-WindowsStageSharedRuntimeInputs -RepositoryRoot $repoRoot -Compiler $stage2Path `
    -StdlibRoot $stdlibRoot -LlvmRoot $llvmDir -Jobs $Stage2BuildJobs -LinkInputs $sharedRuntimeInputs
& (Join-Path $PSScriptRoot "verify-native-set-intrinsics.ps1") `
    -Compiler $stage2Path `
    -Label "stage2-candidate" `
    -LinkPlan $windowsLlvmLink
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $PSScriptRoot "verify-managed-cpu-aes-dispatch.ps1") `
    -Label "stage2-managed" `
    -LlvmHome $llvmDir
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $PSScriptRoot "verify-selfhost-cpu-aes-dispatch.ps1") `
    -CompilerLinkBridgeProof $CompilerLinkBridgeProof `
    -Compiler $stage2Path `
    -Label "stage2-candidate" `
    -LlvmHome $llvmDir
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $PSScriptRoot "verify-cpu-aes-dispatch-differential.ps1") `
    -CompilerLinkBridgeProof $CompilerLinkBridgeProof `
    -SelfhostCompiler $stage2Path `
    -LlvmHome $llvmDir
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $PSScriptRoot "verify-selfhost-static-readonly-array.ps1") `
    -Compiler $stage2Path `
    -Label "stage2-candidate" `
    -LinkPlan $windowsLlvmLink
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $PSScriptRoot "verify-selfhost-late-type-sealing.ps1") `
    -Compiler $stage2Path `
    -Label "stage2-candidate" `
    -LinkPlan $windowsLlvmLink
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $PSScriptRoot "verify-native-process-child-lifecycle.ps1") `
    -Compiler $stage2Path `
    -Label "stage2-candidate" `
    -LlvmHome $llvmDir `
    -StdlibRoot $stdlibRoot `
    -RepositoryRoot $repoRoot `
    -OutputDirectory $artifactsDir `
    -Jobs $Stage2BuildJobs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $PSScriptRoot "verify-native-quic-endpoint-ownership.ps1") `
    -Compiler $stage2Path `
    -Label "stage2-candidate" `
    -LlvmHome $llvmDir `
    -StdlibRoot $stdlibRoot `
    -RepositoryRoot $repoRoot `
    -Jobs $Stage2BuildJobs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$runtimeIntrinsicAbiLlvm = Join-Path $artifactsDir "stage2-check-runtime-intrinsic-abi-separation.ll"
$runtimeIntrinsicAbiError = Join-Path $artifactsDir "stage2-check-runtime-intrinsic-abi-separation.err"
$runtimeIntrinsicAbiProcess = Invoke-ProcessToFile `
    $stage2Path `
    @("windows-stdlib", $stdlibRoot, $runtimeIntrinsicAbiSource) `
    $runtimeIntrinsicAbiLlvm `
    $runtimeIntrinsicAbiError
Assert-ProcessSucceeded $runtimeIntrinsicAbiProcess $runtimeIntrinsicAbiError "stage-2 runtime intrinsic and foreign ABI separation"
& (Join-Path $PSScriptRoot "verify-llvm-direct-call-closure.ps1") -LlvmPath $runtimeIntrinsicAbiLlvm
& $llvmAsPath $runtimeIntrinsicAbiLlvm -o (Join-Path $artifactsDir "stage2-check-runtime-intrinsic-abi-separation.bc")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$runtimeIntrinsicAbiText = [System.IO.File]::ReadAllText($runtimeIntrinsicAbiLlvm)
if ($runtimeIntrinsicAbiText.Contains("@sollang_native_function_", [System.StringComparison]::Ordinal) -or
    -not $runtimeIntrinsicAbiText.Contains("call void @sollang_runtime_flush_stdout()", [System.StringComparison]::Ordinal)) {
    throw "stage-2 classified a bodyless runtime intrinsic as a foreign native-library call target"
}
Write-Host "[stage2 2/7] PASS runtime intrinsic and foreign native-library ABI separation."

& (Join-Path $PSScriptRoot "verify-selfhost-parallel-callback-llvm.ps1") `
    -LlvmPath $stage2LlvmPath `
    -MinimumCallbackCount 4 `
    -RequireNominalTransfer `
    -RequiredCapturedNominalCallee 'sollang_fn_sollang_compiler_ir_typed_lowerFunctionRequest'
$currentLlvmBlock = ""
$lateReferenceAllocas = foreach ($line in [System.IO.File]::ReadLines($stage2LlvmPath)) {
    if ($line -match '^[A-Za-z0-9_.$-]+:$') {
        $currentLlvmBlock = $line.TrimEnd(':')
    }
    if ($line -match '^\s+%callref\d+_arg\d+ = alloca ' -and $currentLlvmBlock -ne 'entry') {
        "$currentLlvmBlock`: $($line.Trim())"
    }
}
if ($lateReferenceAllocas) {
    throw "stage-2 LLVM contains reference-argument allocas outside function entry:`n$($lateReferenceAllocas -join "`n")"
}
Write-Host "[stage2 2/7] PASS reference-argument allocas are hoisted to function entry."

Write-Host "[stage2 3/7] Compare stage-1 and stage-2 LLVM with an explicit worker limit."
$singleStage1Llvm = Join-Path $artifactsDir "stage2-check-single-stage1.ll"
$singleStage1Error = Join-Path $artifactsDir "stage2-check-single-stage1.err"
$singleStage2Error = Join-Path $artifactsDir "stage2-check-single-stage2.err"
$singleArguments = @("windows-stdlib", $stdlibRoot, "--jobs", "2", $singleSource)
$singleStage1Process = Invoke-ProcessToFile $stage1Path $singleArguments $singleStage1Llvm $singleStage1Error
$singleStage2Process = Invoke-ProcessToFile $stage2Path $singleArguments $singleStage2Llvm $singleStage2Error
Assert-ProcessSucceeded $singleStage1Process $singleStage1Error "stage-1 single-file emission"
Assert-ProcessSucceeded $singleStage2Process $singleStage2Error "stage-2 single-file emission"
$singleStage1Hash = Get-NormalizedHash $singleStage1Llvm
$singleStage2Hash = Get-NormalizedHash $singleStage2Llvm
if ($singleStage1Hash -ne $singleStage2Hash) {
    throw "single-file normalized LLVM differs: stage1=$singleStage1Hash stage2=$singleStage2Hash"
}
if (-not ([System.IO.File]::ReadAllText($singleStage2Llvm).StartsWith("; sollang workers = 2"))) {
    throw "stage-2 compiler did not report the effective --jobs worker count"
}
Write-Host "[stage2 3/7] PASS $singleStage2Hash"

$mouseEventLlvm = Join-Path $artifactsDir "stage2-check-mouse-source.ll"
$mouseEventBitcode = Join-Path $artifactsDir "stage2-check-mouse-source.bc"
$mouseEventError = Join-Path $artifactsDir "stage2-check-mouse-source.err"
$mouseEventArguments = @("windows-stdlib", $stdlibRoot, $mouseEventSource)
$mouseEventProcess = Invoke-ProcessToFile `
    $stage2Path `
    $mouseEventArguments `
    $mouseEventLlvm `
    $mouseEventError
Assert-ProcessSucceeded $mouseEventProcess $mouseEventError "stage-2 mouse Source instance emission"
if (-not [string]::IsNullOrWhiteSpace([System.IO.File]::ReadAllText($mouseEventError))) {
    throw "stage-2 mouse Source instance emission produced diagnostics"
}
$mouseEventText = [System.IO.File]::ReadAllText($mouseEventLlvm)
if ($mouseEventText -notmatch 'define internal %sollang\.event_stream @sollang_mouse_event_stream_make\(%sollang\.struct\.[^ ]+ %source\)' -or
    $mouseEventText -notmatch 'extractvalue %sollang\.struct\.[^ ]+ %source, 0' -or
    $mouseEventText -notmatch 'extractvalue %sollang\.struct\.[^ ]+ %source, 1' -or
    $mouseEventText -notmatch 'call ptr @sollang_mouse_event_stream_create\(i32 %capacity, i32 %overflow_tag\)') {
    throw "stage-2 mouse Source did not lower to the direct bounded EventStream runtime ABI"
}
& $llvmAsPath $mouseEventLlvm -o $mouseEventBitcode
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "[stage2 3/7] PASS mouse Source direct EventStream lowering."

$groupedStage1Llvm = Join-Path $artifactsDir "stage2-check-grouped-not-stage1.ll"
$groupedStage1Error = Join-Path $artifactsDir "stage2-check-grouped-not-stage1.err"
$groupedStage2Error = Join-Path $artifactsDir "stage2-check-grouped-not-stage2.err"
$groupedArguments = @("windows-stdlib", $stdlibRoot, $groupedNotSource)
$groupedStage1Process = Invoke-ProcessToFile $stage1Path $groupedArguments $groupedStage1Llvm $groupedStage1Error
$groupedStage2Process = Invoke-ProcessToFile $stage2Path $groupedArguments $groupedStage2Llvm $groupedStage2Error
Assert-ProcessSucceeded $groupedStage1Process $groupedStage1Error "stage-1 grouped-not emission"
Assert-ProcessSucceeded $groupedStage2Process $groupedStage2Error "stage-2 grouped-not emission"
$groupedStage1Hash = Get-NormalizedHash $groupedStage1Llvm
$groupedStage2Hash = Get-NormalizedHash $groupedStage2Llvm
if ($groupedStage1Hash -ne $groupedStage2Hash) {
    throw "grouped-not normalized LLVM differs: stage1=$groupedStage1Hash stage2=$groupedStage2Hash"
}
if (-not ([System.IO.File]::ReadAllText($groupedStage2Llvm).Contains("xor i1"))) {
    throw "grouped-not stage-2 LLVM does not contain unary Boolean lowering"
}
Write-Host "[stage2 3/7] PASS grouped-not $groupedStage2Hash"

$interpolationLengthStage1Llvm = Join-Path $artifactsDir "stage2-check-interpolation-len-stage1.ll"
$interpolationLengthStage1Error = Join-Path $artifactsDir "stage2-check-interpolation-len-stage1.err"
$interpolationLengthStage2Error = Join-Path $artifactsDir "stage2-check-interpolation-len-stage2.err"
$interpolationLengthArguments = @("windows-stdlib", $stdlibRoot, $interpolationLengthSource)
$interpolationLengthStage1Process = Invoke-ProcessToFile $stage1Path $interpolationLengthArguments $interpolationLengthStage1Llvm $interpolationLengthStage1Error
$interpolationLengthStage2Process = Invoke-ProcessToFile $stage2Path $interpolationLengthArguments $interpolationLengthStage2Llvm $interpolationLengthStage2Error
Assert-ProcessSucceeded $interpolationLengthStage1Process $interpolationLengthStage1Error "stage-1 interpolation length emission"
Assert-ProcessSucceeded $interpolationLengthStage2Process $interpolationLengthStage2Error "stage-2 interpolation length emission"
$interpolationLengthStage1Hash = Get-NormalizedHash $interpolationLengthStage1Llvm
$interpolationLengthStage2Hash = Get-NormalizedHash $interpolationLengthStage2Llvm
if ($interpolationLengthStage1Hash -ne $interpolationLengthStage2Hash) {
    throw "interpolation length normalized LLVM differs: stage1=$interpolationLengthStage1Hash stage2=$interpolationLengthStage2Hash"
}
Write-Host "[stage2 3/7] PASS interpolation-len $interpolationLengthStage2Hash"

$nestedUInt8IfStage1Llvm = Join-Path $artifactsDir "stage2-check-if-uint8-stage1.ll"
$nestedUInt8IfStage1Error = Join-Path $artifactsDir "stage2-check-if-uint8-stage1.err"
$nestedUInt8IfStage2Error = Join-Path $artifactsDir "stage2-check-if-uint8-stage2.err"
$nestedUInt8IfArguments = @("windows-stdlib", $stdlibRoot, $nestedUInt8IfSource)
$nestedUInt8IfStage1Process = Invoke-ProcessToFile $stage1Path $nestedUInt8IfArguments $nestedUInt8IfStage1Llvm $nestedUInt8IfStage1Error
$nestedUInt8IfStage2Process = Invoke-ProcessToFile $stage2Path $nestedUInt8IfArguments $nestedUInt8IfStage2Llvm $nestedUInt8IfStage2Error
Assert-ProcessSucceeded $nestedUInt8IfStage1Process $nestedUInt8IfStage1Error "stage-1 nested UInt8 if emission"
Assert-ProcessSucceeded $nestedUInt8IfStage2Process $nestedUInt8IfStage2Error "stage-2 nested UInt8 if emission"
$nestedUInt8IfStage1Hash = Get-NormalizedHash $nestedUInt8IfStage1Llvm
$nestedUInt8IfStage2Hash = Get-NormalizedHash $nestedUInt8IfStage2Llvm
if ($nestedUInt8IfStage1Hash -ne $nestedUInt8IfStage2Hash) {
    throw "nested UInt8 if normalized LLVM differs: stage1=$nestedUInt8IfStage1Hash stage2=$nestedUInt8IfStage2Hash"
}
if ([System.IO.File]::ReadAllText($nestedUInt8IfStage2Llvm).Contains("freeze void")) {
    throw "nested UInt8 if stage-2 LLVM contains a void value operation"
}
Write-Host "[stage2 3/7] PASS if-uint8 $nestedUInt8IfStage2Hash"

$unusedIfStage1Llvm = Join-Path $artifactsDir "stage2-check-unused-if-stage1.ll"
$unusedIfStage1Error = Join-Path $artifactsDir "stage2-check-unused-if-stage1.err"
$unusedIfStage2Error = Join-Path $artifactsDir "stage2-check-unused-if-stage2.err"
$unusedIfArguments = @("windows-stdlib", $stdlibRoot, $unusedIfAssignmentSource)
$unusedIfStage1Process = Invoke-ProcessToFile $stage1Path $unusedIfArguments $unusedIfStage1Llvm $unusedIfStage1Error
$unusedIfStage2Process = Invoke-ProcessToFile $stage2Path $unusedIfArguments $unusedIfStage2Llvm $unusedIfStage2Error
Assert-ProcessSucceeded $unusedIfStage1Process $unusedIfStage1Error "stage-1 unused if emission"
Assert-ProcessSucceeded $unusedIfStage2Process $unusedIfStage2Error "stage-2 unused if emission"
$unusedIfStage1Hash = Get-NormalizedHash $unusedIfStage1Llvm
$unusedIfStage2Hash = Get-NormalizedHash $unusedIfStage2Llvm
if ($unusedIfStage1Hash -ne $unusedIfStage2Hash) {
    throw "unused if normalized LLVM differs: stage1=$unusedIfStage1Hash stage2=$unusedIfStage2Hash"
}
if ([System.IO.File]::ReadAllText($unusedIfStage2Llvm) -match '%if\d+_result = alloca i1') {
    throw "unused statement-position if allocated a Boolean result slot"
}
Write-Host "[stage2 3/7] PASS unused-if $unusedIfStage2Hash"

$unusedMatchStage1Llvm = Join-Path $artifactsDir "stage2-check-unused-match-stage1.ll"
$unusedMatchStage1Error = Join-Path $artifactsDir "stage2-check-unused-match-stage1.err"
$unusedMatchStage2Error = Join-Path $artifactsDir "stage2-check-unused-match-stage2.err"
$unusedMatchArguments = @("windows-stdlib", $stdlibRoot, $unusedMatchAssignmentSource)
$unusedMatchStage1Process = Invoke-ProcessToFile $stage1Path $unusedMatchArguments $unusedMatchStage1Llvm $unusedMatchStage1Error
$unusedMatchStage2Process = Invoke-ProcessToFile $stage2Path $unusedMatchArguments $unusedMatchStage2Llvm $unusedMatchStage2Error
Assert-ProcessSucceeded $unusedMatchStage1Process $unusedMatchStage1Error "stage-1 unused match emission"
Assert-ProcessSucceeded $unusedMatchStage2Process $unusedMatchStage2Error "stage-2 unused match emission"
$unusedMatchStage1Hash = Get-NormalizedHash $unusedMatchStage1Llvm
$unusedMatchStage2Hash = Get-NormalizedHash $unusedMatchStage2Llvm
if ($unusedMatchStage1Hash -ne $unusedMatchStage2Hash) {
    throw "unused match normalized LLVM differs: stage1=$unusedMatchStage1Hash stage2=$unusedMatchStage2Hash"
}
if ([System.IO.File]::ReadAllText($unusedMatchStage2Llvm) -match '%v\d+_result = alloca i1') {
    throw "unused statement-position match allocated a Boolean result slot"
}
Write-Host "[stage2 3/7] PASS unused-match $unusedMatchStage2Hash"

$mutableResetStage1Llvm = Join-Path $artifactsDir "stage2-check-mutable-reset-after-while-stage1.ll"
$mutableResetStage1Error = Join-Path $artifactsDir "stage2-check-mutable-reset-after-while-stage1.err"
$mutableResetStage2Error = Join-Path $artifactsDir "stage2-check-mutable-reset-after-while-stage2.err"
$mutableResetArguments = @("windows-stdlib", $stdlibRoot, $mutableResetAfterWhileSource)
$mutableResetStage1Process = Invoke-ProcessToFile $stage1Path $mutableResetArguments $mutableResetStage1Llvm $mutableResetStage1Error
$mutableResetStage2Process = Invoke-ProcessToFile $stage2Path $mutableResetArguments $mutableResetAfterWhileStage2Llvm $mutableResetStage2Error
Assert-ProcessSucceeded $mutableResetStage1Process $mutableResetStage1Error "stage-1 mutable reset after while emission"
Assert-ProcessSucceeded $mutableResetStage2Process $mutableResetStage2Error "stage-2 mutable reset after while emission"
$mutableResetStage1Hash = Get-NormalizedHash $mutableResetStage1Llvm
$mutableResetStage2Hash = Get-NormalizedHash $mutableResetAfterWhileStage2Llvm
if ($mutableResetStage1Hash -ne $mutableResetStage2Hash) {
    throw "mutable reset after while normalized LLVM differs: stage1=$mutableResetStage1Hash stage2=$mutableResetStage2Hash"
}
$mutableResetStage2Text = [System.IO.File]::ReadAllText($mutableResetAfterWhileStage2Llvm)
$scanPair = [regex]::Match(
    $mutableResetStage2Text,
    '(?ms)^define [^\r\n]+ @sollang_fn_scanPair\([^\r\n]+\) \{\r?\n(?<body>.*?)^\}\r?$')
$scanPairBody = $scanPair.Groups['body'].Value
$mutableResetMatch = [regex]::Match(
    $scanPairBody,
    '(?m)^while\d+_exit:\s+(?:%v\d+ = add i64 0, 0\s+)?store i64 (?<zero>%v\d+), ptr (?<slot>%slot\d+), align 8\s+br label %(?<header>while\d+_header)\r?\n\k<header>:\r?\n[ \t]+%\w+ = load i64, ptr \k<slot>, align 8\r?$')
if (-not $mutableResetMatch.Success -or
    -not [regex]::IsMatch(
        $scanPairBody,
        '(?m)^[ \t]*' + [regex]::Escape($mutableResetMatch.Groups['zero'].Value) + ' = add i64 0, 0\r?$')) {
    throw "mutable reset after while was not emitted after the first control-flow region"
}
Write-Host "[stage2 3/7] PASS mutable-reset-after-while $mutableResetStage2Hash"

$directPatternStage1Llvm = Join-Path $artifactsDir "stage2-check-direct-pattern-second-argument-stage1.ll"
$directPatternStage1Error = Join-Path $artifactsDir "stage2-check-direct-pattern-second-argument-stage1.err"
$directPatternStage2Error = Join-Path $artifactsDir "stage2-check-direct-pattern-second-argument-stage2.err"
$directPatternArguments = @("windows-stdlib", $stdlibRoot, $directPatternSecondArgumentSource, $directPatternSecondArgumentFixture)
$directPatternStage1Process = Invoke-ProcessToFile $stage1Path $directPatternArguments $directPatternStage1Llvm $directPatternStage1Error
$directPatternStage2Process = Invoke-ProcessToFile $stage2Path $directPatternArguments $directPatternStage2Llvm $directPatternStage2Error
Assert-ProcessSucceeded $directPatternStage1Process $directPatternStage1Error "stage-1 direct pattern second-argument emission"
Assert-ProcessSucceeded $directPatternStage2Process $directPatternStage2Error "stage-2 direct pattern second-argument emission"
$directPatternStage1Hash = Get-NormalizedHash $directPatternStage1Llvm
$directPatternStage2Hash = Get-NormalizedHash $directPatternStage2Llvm
if ($directPatternStage1Hash -ne $directPatternStage2Hash) {
    throw "direct pattern second-argument normalized LLVM differs: stage1=$directPatternStage1Hash stage2=$directPatternStage2Hash"
}
Write-Host "[stage2 3/7] PASS direct-pattern-second-argument $directPatternStage2Hash"

$subjectWhenStage1Llvm = Join-Path $artifactsDir "stage2-check-subject-when-direct-result-stage1.ll"
$subjectWhenStage1Error = Join-Path $artifactsDir "stage2-check-subject-when-direct-result-stage1.err"
$subjectWhenStage2Error = Join-Path $artifactsDir "stage2-check-subject-when-direct-result-stage2.err"
$subjectWhenArguments = @("windows-stdlib", $stdlibRoot, $subjectWhenDirectResultSource)
$subjectWhenStage1Process = Invoke-ProcessToFile $stage1Path $subjectWhenArguments $subjectWhenStage1Llvm $subjectWhenStage1Error
$subjectWhenStage2Process = Invoke-ProcessToFile $stage2Path $subjectWhenArguments $subjectWhenStage2Llvm $subjectWhenStage2Error
Assert-ProcessSucceeded $subjectWhenStage1Process $subjectWhenStage1Error "stage-1 subject-when direct-result emission"
Assert-ProcessSucceeded $subjectWhenStage2Process $subjectWhenStage2Error "stage-2 subject-when direct-result emission"
$subjectWhenStage1Hash = Get-NormalizedHash $subjectWhenStage1Llvm
$subjectWhenStage2Hash = Get-NormalizedHash $subjectWhenStage2Llvm
if ($subjectWhenStage1Hash -ne $subjectWhenStage2Hash) {
    throw "subject-when direct-result normalized LLVM differs: stage1=$subjectWhenStage1Hash stage2=$subjectWhenStage2Hash"
}
Write-Host "[stage2 3/7] PASS subject-when-direct-result $subjectWhenStage2Hash"

Write-Host "[stage2 4/7] Compare stage-1 and stage-2 LLVM for imported source files."
$multiStage1Llvm = Join-Path $artifactsDir "stage2-check-multi-stage1.ll"
$multiStage1Error = Join-Path $artifactsDir "stage2-check-multi-stage1.err"
$multiStage2Error = Join-Path $artifactsDir "stage2-check-multi-stage2.err"
$multiArguments = @("windows-stdlib", $stdlibRoot, $multiLibrarySource, $multiMainSource)
$multiStage1Process = Invoke-ProcessToFile $stage1Path $multiArguments $multiStage1Llvm $multiStage1Error
$multiStage2Process = Invoke-ProcessToFile $stage2Path $multiArguments $multiStage2Llvm $multiStage2Error
Assert-ProcessSucceeded $multiStage1Process $multiStage1Error "stage-1 multi-file emission"
Assert-ProcessSucceeded $multiStage2Process $multiStage2Error "stage-2 multi-file emission"
$multiStage1Hash = Get-NormalizedHash $multiStage1Llvm
$multiStage2Hash = Get-NormalizedHash $multiStage2Llvm
if ($multiStage1Hash -ne $multiStage2Hash) {
    throw "multi-file normalized LLVM differs: stage1=$multiStage1Hash stage2=$multiStage2Hash"
}
Write-Host "[stage2 4/7] PASS $multiStage2Hash"

Write-Host "[stage2 4/7] Compare stage-1 and stage-2 LLVM for complete stream pipelines."
$streamParityCases = @(
    @("table", $streamTableSource, "576-linq-multiplication-table.stdout.txt"),
    @("deferred-text", $streamDeferredTextSource, "580-deferred-text-evaluation.stdout.txt"),
    @("sensor", $streamSensorSource, "582-billion-sensor-alerts.stdout.txt"),
    @("state", $streamStateSource, "583-stream-state-take-skip.stdout.txt"),
    @("risk", $streamRiskSource, "585-stream-transaction-risk-scan.stdout.txt"),
    @("partition-bound", $streamPartitionSource, "797-partition-first-match-direct-dispatch.stdout.txt")
)
$streamStage2LlvmPaths = @()
foreach ($streamCase in $streamParityCases) {
    $streamName = $streamCase[0]
    $streamSource = $streamCase[1]
    $streamStage1Llvm = Join-Path $artifactsDir "stage2-check-stream-$streamName-stage1.ll"
    $streamStage2Llvm = Join-Path $artifactsDir "stage2-check-stream-$streamName-stage2.ll"
    $streamStage1Error = Join-Path $artifactsDir "stage2-check-stream-$streamName-stage1.err"
    $streamStage2Error = Join-Path $artifactsDir "stage2-check-stream-$streamName-stage2.err"
    $streamArguments = @("windows-stdlib", $stdlibRoot, $streamSource)
    $streamStage1Process = Invoke-ProcessToFile $stage1Path $streamArguments $streamStage1Llvm $streamStage1Error
    $streamStage2Process = Invoke-ProcessToFile $stage2Path $streamArguments $streamStage2Llvm $streamStage2Error
    Assert-ProcessSucceeded $streamStage1Process $streamStage1Error "stage-1 $streamName stream emission"
    Assert-ProcessSucceeded $streamStage2Process $streamStage2Error "stage-2 $streamName stream emission"
    $streamStage1Hash = Get-NormalizedHash $streamStage1Llvm
    $streamStage2Hash = Get-NormalizedHash $streamStage2Llvm
    if ($streamStage1Hash -ne $streamStage2Hash) {
        throw "$streamName stream normalized LLVM differs: stage1=$streamStage1Hash stage2=$streamStage2Hash"
    }
    $streamStage2LlvmPaths += $streamStage2Llvm
    Write-Host "[stage2 4/7] PASS stream-$streamName $streamStage2Hash"
}

Write-Host "[stage2 4/7] Verify the source-worker LLVM golden before the full native batch."
& dotnet run --project $runnerProject -c Release --no-build -- `
    --skip-bootstrap `
    --compare-compilers `
    --exact 377-selfhost-llvm-source-text-worker-transfer `
    --jobs 1
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Write-Host "[stage2 5/7] Assemble, link, execute, and exercise the native build path."
& (Join-Path $PSScriptRoot "verify-selfhost-private-field-diagnostics.ps1") `
    -Compiler $stage2Path `
    -Label "stage2" `
    -RepositoryRoot $repoRoot
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
for ($streamExecutionIndex = 0; $streamExecutionIndex -lt $streamStage2LlvmPaths.Count; $streamExecutionIndex++) {
    $streamName = $streamParityCases[$streamExecutionIndex][0]
    $streamExecutablePath = Join-Path $artifactsDir "stage2-check-stream-$streamName.exe"
    $streamBitcodePath = [System.IO.Path]::ChangeExtension($streamExecutablePath, ".bc")
    & $llvmAsPath $streamStage2LlvmPaths[$streamExecutionIndex] -o $streamBitcodePath
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Invoke-SelfhostWindowsLlvmLink -LinkPlan $windowsLlvmLink -LlvmPath $streamStage2LlvmPaths[$streamExecutionIndex] -ExecutablePath $streamExecutablePath
    $streamStdoutPath = Join-Path $artifactsDir "stage2-check-stream-$streamName.stdout.txt"
    $streamStderrPath = Join-Path $artifactsDir "stage2-check-stream-$streamName.stderr.txt"
    $streamProcess = Invoke-ProcessToFile `
        -FilePath $streamExecutablePath `
        -ArgumentList @() `
        -OutputPath $streamStdoutPath `
        -ErrorPath $streamStderrPath
    Wait-VerificationProcess $streamProcess "stage-2 stream executable"
    $streamProcess.Refresh()
    $streamExitCode = $streamProcess.ExitCode
    $streamActual = [System.IO.File]::ReadAllText($streamStdoutPath).Replace("`r`n", "`n").TrimEnd("`r", "`n")
    $streamExpectedPath = Join-Path $repoRoot "examples\regression\expected\$($streamParityCases[$streamExecutionIndex][2])"
    $streamExpected = [System.IO.File]::ReadAllText($streamExpectedPath).Replace("`r`n", "`n").TrimEnd("`r", "`n")
    if ($streamExitCode -ne 0 -or -not [string]::Equals($streamActual, $streamExpected, [System.StringComparison]::Ordinal)) {
        throw "stage-2 $streamName stream execution differs from the checked expectation (exit=$streamExitCode, actualLength=$($streamActual.Length), expectedLength=$($streamExpected.Length))"
    }
}
if ($stage2WasRebuilt) {
    $currentPreNativeFingerprint = Get-WindowsStage2CheckpointFingerprint -RepositoryRoot $repoRoot -Settings $checkpointSettings -InputPath $checkpointInputs
    Complete-WindowsStage2Checkpoint -Path $preNativeCheckpoint -StartFingerprint $preNativeFingerprint `
        -EndFingerprint $currentPreNativeFingerprint -OutputPath $preNativeOutputs
}
}
$nativeCheckpoint = Join-Path $stage2ExactDirectory 'stage2-native-checkpoint.json'
$nativeCheckpointOutputs = @($stage2Path, (Join-Path $stage2ExactDirectory 'stage2-batch-results.json'))
$reuseNative = $ResumeCandidate -and (Test-WindowsStage2Checkpoint -Path $nativeCheckpoint `
    -InputFingerprint $preNativeFingerprint -OutputPath $nativeCheckpointOutputs)
if ($env:SOLLANG_WINDOWS_STAGE2_EXPECT_REUSE -eq '1' -and -not $reuseNative) {
    throw 'Expected Windows Stage2 native batch checkpoint reuse. Stopped before repeating the fixtures.'
}
if ($reuseNative) {
    Write-Host '[stage2 checkpoint] Reused the completed Windows Stage2 native fixture batch.'
} else {
    & (Join-Path $PSScriptRoot "verify-native-exact-fixture-batch.ps1") `
        -Compiler $stage2Path `
        -Label "stage2" `
        -CompilerLinkBridgeProof $CompilerLinkBridgeProof `
        -LlvmRoot $llvmDir `
        -StdlibRoot $stdlibRoot `
        -RepositoryRoot $repoRoot `
        -OutputDirectory $stage2ExactDirectory `
        -Jobs $Stage2BuildJobs `
        -CancellationRequestPath $CancellationRequestPath `
        -CancellationRunId $CancellationRunId `
        -CancellationAcknowledgementPath $CancellationAcknowledgementPath
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $currentNativeFingerprint = Get-WindowsStage2CheckpointFingerprint -RepositoryRoot $repoRoot -Settings $checkpointSettings -InputPath $checkpointInputs
    Complete-WindowsStage2Checkpoint -Path $nativeCheckpoint -StartFingerprint $preNativeFingerprint `
        -EndFingerprint $currentNativeFingerprint -OutputPath $nativeCheckpointOutputs
}
$diagnosticCheckpoint = Join-Path $artifactsDir 'stage2-diagnostic-checkpoint.json'
$diagnosticCheckpointOutputs = @(
    $stage1Path, $stage2Path,
    (Join-Path $repoRoot "artifacts/arguments-runtime/$($sharedRuntimeStart.CompilerSha256)/results.json"),
    (Join-Path $repoRoot "artifacts/owned-array-cleanup/$($sharedRuntimeStart.CompilerSha256)/results.json")
)
if ($ResumeCandidate -and (Test-WindowsStage2Checkpoint -Path $diagnosticCheckpoint `
        -InputFingerprint $preNativeFingerprint -OutputPath $diagnosticCheckpointOutputs)) {
    Write-Host '[stage2 checkpoint] Reused completed native controls and ownership diagnostics.'
} else {
$preOwnedArrayOutputs = @($stage1Path, $stage2Path)
$reusePreOwnedArray = $ResumeCandidate -and (Test-WindowsStage2Checkpoint -Path $preOwnedArrayCheckpoint `
    -InputFingerprint $preNativeFingerprint -OutputPath $preOwnedArrayOutputs)
if ($env:SOLLANG_WINDOWS_STAGE2_EXPECT_REUSE -eq '1' -and -not $reusePreOwnedArray -and
    [IO.File]::Exists($preOwnedArrayCheckpoint)) {
    throw 'Expected Windows Stage2 checkpoint before the owned-array audit. Stopped before repeating the controls.'
}
if ($reusePreOwnedArray) {
    Write-Host '[stage2 checkpoint] Reused completed controls and trait diagnostics before the owned-array audit.'
} else {
& (Join-Path $PSScriptRoot "verify-native-exact-fixture.ps1") `
    -Compiler $stage2Path `
    -Label "stage2-large-stdout" `
    -Fixture "1287-windows-large-stdout-complete" `
    -LlvmRoot $llvmDir `
    -StdlibRoot $stdlibRoot `
    -RepositoryRoot $repoRoot `
    -OutputDirectory (Join-Path $artifactsDir "stage2-large-stdout") `
    -Jobs $Stage2BuildJobs `
    -ExpectedStdoutLength 2097152 `
    -CancellationRequestPath $CancellationRequestPath `
    -CancellationRunId $CancellationRunId `
    -CancellationAcknowledgementPath $CancellationAcknowledgementPath
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
foreach ($case in @(
    @($singleStage2Llvm, "stage2-check-single.exe", "stage2-single-ok"),
    @($multiStage2Llvm, "stage2-check-multi.exe", "stage2-multi-ok"),
    @($groupedStage2Llvm, "stage2-check-grouped-not.exe", "grouped-not-ok"),
    @($interpolationLengthStage2Llvm, "stage2-check-interpolation-len.exe", "count=4`nmaterialized=4"),
    @($nestedUInt8IfStage2Llvm, "stage2-check-if-uint8.exe", "ok"),
    @($unusedIfStage2Llvm, "stage2-check-unused-if.exe", "ok"),
    @($unusedMatchStage2Llvm, "stage2-check-unused-match.exe", "ok"),
    @($mutableResetAfterWhileStage2Llvm, "stage2-check-mutable-reset-after-while.exe", "4`ntrue"),
    @($directPatternStage2Llvm, "stage2-check-direct-pattern-second-argument.exe", "42`n42"),
    @($subjectWhenStage2Llvm, "stage2-check-subject-when-direct-result.exe", "6,3,inclusive")
)) {
    $executablePath = Join-Path $artifactsDir $case[1]
    & $llvmAsPath $case[0] -o ([System.IO.Path]::ChangeExtension($executablePath, ".bc"))
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Invoke-SelfhostWindowsLlvmLink -LinkPlan $windowsLlvmLink -LlvmPath $case[0] -ExecutablePath $executablePath
    $run = Invoke-VerificationProcessCapture `
        -FilePath $executablePath `
        -Description "stage-2 smoke executable"
    $actual = $run.Stdout.Replace("`r`n", "`n").Replace("`r", "`n").TrimEnd("`n")
    if ($run.ExitCode -ne 0 -or $actual -ne $case[2]) {
        throw "stage-2 smoke execution failed: expected '$($case[2])', actual '$actual'"
    }
}

$nativeBuildSource = Join-Path $artifactsDir "stage2-check-native-build.slg"
$nativeBuildLlvm = Join-Path $artifactsDir "stage2-check-native-build.ll"
$nativeBuildExecutable = Join-Path $artifactsDir "stage2-check-native-build.exe"
$nativeBuildOutput = Join-Path $artifactsDir "stage2-check-native-build.stdout.txt"
$nativeBuildError = Join-Path $artifactsDir "stage2-check-native-build.stderr.txt"
Remove-Item -LiteralPath $nativeBuildLlvm, $nativeBuildExecutable -ErrorAction SilentlyContinue
# The legacy command builds raw sources without the standard library. The
# loop above already exercises the console fixture and its expected output.
[System.IO.File]::WriteAllText($nativeBuildSource, "main { }" + [Environment]::NewLine)
$nativeBuildProcess = Invoke-ProcessToFile `
    -FilePath $stage2Path `
    -ArgumentList @("build-windows", $nativeBuildLlvm, $nativeBuildExecutable, $clangPath, $nativeBuildSource) `
    -OutputPath $nativeBuildOutput `
    -ErrorPath $nativeBuildError
Assert-ProcessSucceeded $nativeBuildProcess $nativeBuildError "stage-2 native build"

$nativeBuildMessage = ([System.IO.File]::ReadAllText($nativeBuildOutput)).TrimEnd("`r", "`n")
if ($nativeBuildMessage -ne "native build = 0") {
    throw "stage-2 native build did not report success: '$nativeBuildMessage'"
}
if (-not (Test-Path $nativeBuildLlvm) -or -not (Test-Path $nativeBuildExecutable)) {
    throw "stage-2 native build did not produce both LLVM and executable artifacts"
}

$nativeBuildRun = Invoke-VerificationProcessCapture `
    -FilePath $nativeBuildExecutable `
    -Description "stage-2 native build executable"
if ($nativeBuildRun.ExitCode -ne 0 -or $nativeBuildRun.Stdout -cne '' -or $nativeBuildRun.Stderr -cne '') {
    throw "stage-2 raw native build execution failed with exit $($nativeBuildRun.ExitCode): $($nativeBuildRun.Stdout)$($nativeBuildRun.Stderr)"
}

$resultPropagationExecutable = Join-Path $artifactsDir "stage2-check-result-propagation-control.exe"
$resultPropagationLlvm = $resultPropagationExecutable + ".ll"
$resultPropagationOutput = Join-Path $artifactsDir "stage2-check-result-propagation-control.stdout.txt"
$resultPropagationError = Join-Path $artifactsDir "stage2-check-result-propagation-control.stderr.txt"
Remove-Item -LiteralPath $resultPropagationExecutable, $resultPropagationLlvm -ErrorAction SilentlyContinue
$resultPropagationProcess = Invoke-ProcessToFile `
    -FilePath $stage2Path `
    -ArgumentList @(
        "build", $resultPropagationControlSource,
        "-o", $resultPropagationExecutable,
        "--target", "windows-x64",
        "--llvm", $llvmDir,
        "--stdlib", $stdlibRoot,
        "--jobs", $Stage2BuildJobs.ToString([System.Globalization.CultureInfo]::InvariantCulture),
        "-O1", "--keep-temps") `
    -OutputPath $resultPropagationOutput `
    -ErrorPath $resultPropagationError
Assert-ProcessSucceeded $resultPropagationProcess $resultPropagationError "stage-2 Result propagation control-order native build"
if (-not (Test-Path $resultPropagationLlvm) -or -not (Test-Path $resultPropagationExecutable)) {
    throw "stage-2 Result propagation control-order build did not retain LLVM and executable artifacts"
}
& $llvmAsPath $resultPropagationLlvm -o ([System.IO.Path]::ChangeExtension($resultPropagationExecutable, ".bc"))
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$resultPropagationRun = Invoke-VerificationProcessCapture `
    -FilePath $resultPropagationExecutable `
    -Description "stage-2 Result propagation control executable"
$resultPropagationActual = $resultPropagationRun.Stdout.TrimEnd("`r", "`n")
if ($resultPropagationRun.ExitCode -ne 0 -or $resultPropagationActual -ne "quic-endpoint=ok") {
    throw "stage-2 Result propagation control-order execution failed: expected 'quic-endpoint=ok', actual '$resultPropagationActual'"
}

$socketEndpointExecutable = Join-Path $artifactsDir "stage2-check-socket-endpoint-observation.exe"
$socketEndpointLlvm = $socketEndpointExecutable + ".ll"
$socketEndpointOutput = Join-Path $artifactsDir "stage2-check-socket-endpoint-observation.stdout.txt"
$socketEndpointError = Join-Path $artifactsDir "stage2-check-socket-endpoint-observation.stderr.txt"
Remove-Item -LiteralPath $socketEndpointExecutable, $socketEndpointLlvm -ErrorAction SilentlyContinue
$socketEndpointProcess = Invoke-ProcessToFile `
    -FilePath $stage2Path `
    -ArgumentList @(
        "build", $socketEndpointObservationSource,
        "-o", $socketEndpointExecutable,
        "--target", "windows-x64",
        "--llvm", $llvmDir,
        "--stdlib", $stdlibRoot,
        "--jobs", $Stage2BuildJobs.ToString([System.Globalization.CultureInfo]::InvariantCulture),
        "-O1", "--keep-temps") `
    -OutputPath $socketEndpointOutput `
    -ErrorPath $socketEndpointError
Assert-ProcessSucceeded $socketEndpointProcess $socketEndpointError "stage-2 socket endpoint observation native build"
if (-not (Test-Path $socketEndpointLlvm) -or -not (Test-Path $socketEndpointExecutable)) {
    throw "stage-2 socket endpoint observation build did not retain LLVM and executable artifacts"
}
& $llvmAsPath $socketEndpointLlvm -o ([System.IO.Path]::ChangeExtension($socketEndpointExecutable, ".bc"))
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$socketEndpointRun = Invoke-VerificationProcessCapture `
    -FilePath $socketEndpointExecutable `
    -Description "stage-2 socket endpoint observation executable"
$socketEndpointActual = $socketEndpointRun.Stdout.TrimEnd("`r", "`n")
if ($socketEndpointRun.ExitCode -ne 0 -or $socketEndpointActual -ne "socket-endpoints=ok") {
    throw "stage-2 socket endpoint observation execution failed: expected 'socket-endpoints=ok', actual '$socketEndpointActual'"
}

$socketNoDelayExecutable = Join-Path $artifactsDir "stage2-check-socket-no-delay.exe"
$socketNoDelayLlvm = $socketNoDelayExecutable + ".ll"
$socketNoDelayOutput = Join-Path $artifactsDir "stage2-check-socket-no-delay.stdout.txt"
$socketNoDelayError = Join-Path $artifactsDir "stage2-check-socket-no-delay.stderr.txt"
Remove-Item -LiteralPath $socketNoDelayExecutable, $socketNoDelayLlvm -ErrorAction SilentlyContinue
$socketNoDelayProcess = Invoke-ProcessToFile `
    -FilePath $stage2Path `
    -ArgumentList @(
        "build", $socketNoDelaySource,
        "-o", $socketNoDelayExecutable,
        "--target", "windows-x64",
        "--llvm", $llvmDir,
        "--stdlib", $stdlibRoot,
        "--jobs", $Stage2BuildJobs.ToString([System.Globalization.CultureInfo]::InvariantCulture),
        "-O1", "--keep-temps") `
    -OutputPath $socketNoDelayOutput `
    -ErrorPath $socketNoDelayError
Assert-ProcessSucceeded $socketNoDelayProcess $socketNoDelayError "stage-2 socket no-delay native build"
if (-not (Test-Path $socketNoDelayLlvm) -or -not (Test-Path $socketNoDelayExecutable)) {
    throw "stage-2 socket no-delay build did not retain LLVM and executable artifacts"
}
& $llvmAsPath $socketNoDelayLlvm -o ([System.IO.Path]::ChangeExtension($socketNoDelayExecutable, ".bc"))
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$socketNoDelayRun = Invoke-VerificationProcessCapture `
    -FilePath $socketNoDelayExecutable `
    -Description "stage-2 socket no-delay executable"
$socketNoDelayActual = $socketNoDelayRun.Stdout.Replace("`r`n", "`n").TrimEnd("`n")
$socketNoDelayExpectedText = [System.IO.File]::ReadAllText($socketNoDelayExpected).Replace("`r`n", "`n").TrimEnd("`n")
if ($socketNoDelayRun.ExitCode -ne 0 -or $socketNoDelayActual -ne $socketNoDelayExpectedText) {
    throw "stage-2 socket no-delay execution failed: '$socketNoDelayActual'"
}
& (Join-Path $PSScriptRoot "verify-native-socket-timeouts.ps1") `
    -Compiler $stage2Path `
    -Label "stage2" `
    -Platform windows `
    -LlvmRoot $llvmDir `
    -StdlibRoot $stdlibRoot `
    -RepositoryRoot $repoRoot `
    -OutputDirectory $artifactsDir `
    -Jobs $Stage2BuildJobs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $PSScriptRoot "verify-native-mutable-parameter-indexing-batch.ps1") `
    -Compiler $stage2Path `
    -Label "stage2" `
    -Platform windows `
    -LlvmRoot $llvmDir `
    -StdlibRoot $stdlibRoot `
    -RepositoryRoot $repoRoot `
    -OutputDirectory $artifactsDir `
    -Jobs $Stage2BuildJobs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $PSScriptRoot "verify-native-interpolation-reference-arguments.ps1") `
    -Compiler $stage2Path `
    -Label "stage2" `
    -Platform windows `
    -LlvmRoot $llvmDir `
    -StdlibRoot $stdlibRoot `
    -RepositoryRoot $repoRoot `
    -OutputDirectory $artifactsDir `
    -Jobs $Stage2BuildJobs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $PSScriptRoot "verify-native-projected-reference-places.ps1") `
    -Compiler $stage2Path `
    -Label "stage2" `
    -Platform windows `
    -LlvmRoot $llvmDir `
    -StdlibRoot $stdlibRoot `
    -RepositoryRoot $repoRoot `
    -OutputDirectory $artifactsDir `
    -Jobs $Stage2BuildJobs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$stage1FingerprintOutput = Join-Path $artifactsDir "stage2-check-fingerprint-stage1.txt"
$stage2FingerprintOutput = Join-Path $artifactsDir "stage2-check-fingerprint-stage2.txt"
$stage1FingerprintError = Join-Path $artifactsDir "stage2-check-fingerprint-stage1.err"
$stage2FingerprintError = Join-Path $artifactsDir "stage2-check-fingerprint-stage2.err"
$fingerprintArguments = @("fingerprint") + $fingerprintSources
$stage1FingerprintProcess = Invoke-ProcessToFile $stage1Path $fingerprintArguments $stage1FingerprintOutput $stage1FingerprintError
$stage2FingerprintProcess = Invoke-ProcessToFile $stage2Path $fingerprintArguments $stage2FingerprintOutput $stage2FingerprintError
Assert-ProcessSucceeded $stage1FingerprintProcess $stage1FingerprintError "stage-1 module fingerprint emission"
Assert-ProcessSucceeded $stage2FingerprintProcess $stage2FingerprintError "stage-2 module fingerprint emission"
$stage1Fingerprints = [System.IO.File]::ReadAllText($stage1FingerprintOutput).Replace("`r`n", "`n")
$stage2Fingerprints = [System.IO.File]::ReadAllText($stage2FingerprintOutput).Replace("`r`n", "`n")
if ($stage1Fingerprints -ne $stage2Fingerprints) {
    throw "stage-1 and stage-2 module fingerprints differ"
}
$fingerprintLineCount = ([regex]::Matches($stage2Fingerprints, '(?m)^module fingerprint = \d+,\d+,\d+,\d+,\d+,\d+,\d+$')).Count
if ($fingerprintLineCount -ne 3) {
    throw "stage-2 module fingerprint mode emitted $fingerprintLineCount records instead of 3"
}
$stage2PrepareOutput = Join-Path $artifactsDir "stage2-check-prepare-stage2.txt"
$stage2PrepareError = Join-Path $artifactsDir "stage2-check-prepare-stage2.err"
$prepareArguments = @("prepare") + $fingerprintSources
$stage2PrepareProcess = Invoke-ProcessToFile $stage2Path $prepareArguments $stage2PrepareOutput $stage2PrepareError
Assert-ProcessSucceeded $stage2PrepareProcess $stage2PrepareError "stage-2 semantic prepare"
$stage2Prepare = [System.IO.File]::ReadAllText($stage2PrepareOutput).Replace("`r`n", "`n")
if ($stage2Prepare -notmatch '^semantic prepare = \d+,\d+,\d+\r?\n?$') {
    throw "stage-2 semantic prepare emitted an invalid summary: $stage2Prepare"
}
$stage1CacheOutput = Join-Path $artifactsDir "stage2-check-module-cache-stage1.txt"
$stage2CacheOutput = Join-Path $artifactsDir "stage2-check-module-cache-stage2.txt"
$stage1CacheError = Join-Path $artifactsDir "stage2-check-module-cache-stage1.err"
$stage2CacheError = Join-Path $artifactsDir "stage2-check-module-cache-stage2.err"
$stage1CachePath = Join-Path $artifactsDir "stage2-check-module-cache-stage1.bin"
$stage1CacheTemporary = Join-Path $artifactsDir "stage2-check-module-cache-stage1.tmp"
$stage2CachePath = Join-Path $artifactsDir "stage2-check-module-cache-stage2.bin"
$stage2CacheTemporary = Join-Path $artifactsDir "stage2-check-module-cache-stage2.tmp"
# A warm destination can hide effect reordering by letting load observe the
# previous process's cache before the current publish. Always exercise the
# cold create -> publish -> load sequence.
Remove-Item -LiteralPath $stage1CachePath, $stage1CacheTemporary, $stage2CachePath, $stage2CacheTemporary -ErrorAction SilentlyContinue
$stage1CacheArguments = @("interface-cache", $stage1CachePath, $stage1CacheTemporary) + $fingerprintSources
$stage2CacheArguments = @("interface-cache", $stage2CachePath, $stage2CacheTemporary) + $fingerprintSources
$stage1CacheProcess = Invoke-ProcessToFile $stage1Path $stage1CacheArguments $stage1CacheOutput $stage1CacheError
$stage2CacheProcess = Invoke-ProcessToFile $stage2Path $stage2CacheArguments $stage2CacheOutput $stage2CacheError
Assert-ProcessSucceeded $stage1CacheProcess $stage1CacheError "stage-1 module-cache planner"
Assert-ProcessSucceeded $stage2CacheProcess $stage2CacheError "stage-2 module-cache planner"
$stage1CacheText = ([System.IO.File]::ReadAllText($stage1CacheOutput)).Trim()
$stage2CacheText = ([System.IO.File]::ReadAllText($stage2CacheOutput)).Trim()
if ($stage1CacheText -ne "module cache = 0,3,0,0,1") {
    throw "stage-1 module-cache planner result differed: $stage1CacheText"
}
if ($stage2CacheText -ne "module cache = 0,3,0,0,1") {
    throw "stage-2 module-cache planner result differed: $stage2CacheText"
}
$stage1ArtifactOutput = Join-Path $artifactsDir "stage2-check-module-artifacts-stage1.txt"
$stage2ArtifactOutput = Join-Path $artifactsDir "stage2-check-module-artifacts-stage2.txt"
$stage1ArtifactError = Join-Path $artifactsDir "stage2-check-module-artifacts-stage1.err"
$stage2ArtifactError = Join-Path $artifactsDir "stage2-check-module-artifacts-stage2.err"
$artifactArguments = @("module-artifacts") + $fingerprintSources
$stage1ArtifactProcess = Invoke-ProcessToFile $stage1Path $artifactArguments $stage1ArtifactOutput $stage1ArtifactError
$stage2ArtifactProcess = Invoke-ProcessToFile $stage2Path $artifactArguments $stage2ArtifactOutput $stage2ArtifactError
Assert-ProcessSucceeded $stage1ArtifactProcess $stage1ArtifactError "stage-1 canonical module artifacts"
Assert-ProcessSucceeded $stage2ArtifactProcess $stage2ArtifactError "stage-2 canonical module artifacts"
$stage1ArtifactText = ([System.IO.File]::ReadAllText($stage1ArtifactOutput)).Trim()
$stage2ArtifactText = ([System.IO.File]::ReadAllText($stage2ArtifactOutput)).Trim()
if ($stage1ArtifactText -ne "module artifacts = 0,3,1") {
    throw "stage-1 canonical module artifacts differed: $stage1ArtifactText"
}
if ($stage2ArtifactText -ne $stage1ArtifactText) {
    throw "stage-2 canonical module artifacts differed: $stage2ArtifactText"
}
$stage1CodegenOutput = Join-Path $artifactsDir "stage2-check-codegen-units-stage1.txt"
$stage2CodegenOutput = Join-Path $artifactsDir "stage2-check-codegen-units-stage2.txt"
$stage1CodegenError = Join-Path $artifactsDir "stage2-check-codegen-units-stage1.err"
$stage2CodegenError = Join-Path $artifactsDir "stage2-check-codegen-units-stage2.err"
$stage1CodegenProcess = Invoke-ProcessToFile $stage1Path @("llvm-codegen-units") $stage1CodegenOutput $stage1CodegenError
$stage2CodegenProcess = Invoke-ProcessToFile $stage2Path @("llvm-codegen-units") $stage2CodegenOutput $stage2CodegenError
Assert-ProcessSucceeded $stage1CodegenProcess $stage1CodegenError "stage-1 canonical codegen units"
Assert-ProcessSucceeded $stage2CodegenProcess $stage2CodegenError "stage-2 canonical codegen units"
$stage1CodegenText = ([System.IO.File]::ReadAllText($stage1CodegenOutput)).Trim()
$stage2CodegenText = ([System.IO.File]::ReadAllText($stage2CodegenOutput)).Trim()
if ($stage1CodegenText -ne "codegen units = 0,2,6") {
    throw "stage-1 canonical codegen units differed: $stage1CodegenText"
}
if ($stage2CodegenText -ne $stage1CodegenText) {
    throw "stage-2 canonical codegen units differed: $stage2CodegenText"
}
$publicStage2Llvm = Join-Path $artifactsDir "stage2-check-public-stdlib-stage2.ll"
$publicStage2Error = Join-Path $artifactsDir "stage2-check-public-stdlib-stage2.err"
$legacyPublicStage1Llvm = Join-Path $artifactsDir "stage2-check-public-stdlib-stage1.ll"
$legacyPublicStage1Error = Join-Path $artifactsDir "stage2-check-public-stdlib-stage1.err"
Remove-Item -LiteralPath $legacyPublicStage1Llvm, $legacyPublicStage1Error -ErrorAction SilentlyContinue
$publicArguments = @("windows-stdlib", $stdlibRoot, $singleSource)
$publicStage2Process = Invoke-ProcessToFile $stage2Path $publicArguments $publicStage2Llvm $publicStage2Error
Assert-ProcessSucceeded $publicStage2Process $publicStage2Error "stage-2 public stdlib source-root emission"
if (-not [string]::IsNullOrWhiteSpace([System.IO.File]::ReadAllText($publicStage2Error))) {
    throw "stage-2 public stdlib source-root emission produced diagnostics"
}
$publicExecutable = Join-Path $artifactsDir "stage2-check-public-stdlib.exe"
& $llvmAsPath $publicStage2Llvm -o ([System.IO.Path]::ChangeExtension($publicExecutable, ".bc"))
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Invoke-SelfhostWindowsLlvmLink -LinkPlan $windowsLlvmLink -LlvmPath $publicStage2Llvm -ExecutablePath $publicExecutable -Optimization '-O1' -Jobs $Stage2BuildJobs
$publicRun = Invoke-VerificationProcessCapture `
    -FilePath $publicExecutable `
    -Description "stage-2 public stdlib executable"
$publicActual = $publicRun.Stdout.TrimEnd("`r", "`n")
if ($publicRun.ExitCode -ne 0 -or $publicActual -ne "stage2-single-ok") {
    throw "public stdlib source-root execution failed: expected 'stage2-single-ok', actual '$publicActual'"
}
& (Join-Path $PSScriptRoot "verify-native-source-style.ps1") -Compiler $stage2Path
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $PSScriptRoot "verify-native-cli-format.ps1") -Compiler $stage2Path
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $PSScriptRoot "verify-native-binary-codecs.ps1") -Compiler $stage2Path -LlvmHome $llvmDir
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "[stage2 5/7] PASS execution, Result propagation control order, current-generation public stdlib source root, native source style, native formatting, native binary/CRC codecs, native build, fingerprints, module cache, typed-IR artifacts, and codegen-unit parity."

Write-Host "[stage2 6/7] Enforce production ownership diagnostics E17 through E23."
foreach ($conflict in @(
    @($borrowConflictSource, "single"),
    @($borrowUnionConflictSource, "union"),
    @($borrowAliasConflictSource, "alias"),
    @($borrowAggregateConflictSource, "aggregate"),
    @($borrowProjectionConflictSource, "projection")
)) {
    foreach ($compiler in @(
        @($stage1Path, "stage1"),
        @($stage2Path, "stage2")
    )) {
        $diagnosticOutput = Join-Path $artifactsDir "stage2-check-borrow-$($conflict[1])-$($compiler[1]).txt"
        $diagnosticError = Join-Path $artifactsDir "stage2-check-borrow-$($conflict[1])-$($compiler[1]).err"
        $diagnosticProcess = Invoke-ProcessToFile `
            -FilePath $compiler[0] `
            -ArgumentList @("windows-stdlib", $stdlibRoot, $conflict[0]) `
            -OutputPath $diagnosticOutput `
            -ErrorPath $diagnosticError
        Wait-VerificationProcess $diagnosticProcess "$($compiler[1]) borrow-conflict diagnostic"
        $diagnosticProcess.Refresh()
        if ($diagnosticProcess.ExitCode -ne 1) {
            throw "$($compiler[1]) failed to report a source error for a $($conflict[1])-origin move with a live borrowed Text view"
        }
        $diagnosticText = [System.IO.File]::ReadAllText($diagnosticOutput)
        if ($diagnosticText -notmatch '(?m)^sollang: semantic error at \d+:\d+: \[module ''<main>''\] cannot move or mutate origin ''[^'']+'' while borrowed Text view ''[^'']+'' is live in this scope\r?$') {
            throw "$($compiler[1]) did not emit ownership diagnostic E21 for $($conflict[1]) origin: '$diagnosticText'"
        }
        if ($diagnosticText -match '(?m)^target (datalayout|triple)') {
            throw "$($compiler[1]) began LLVM emission before rejecting $($conflict[1])-origin diagnostic E21"
        }
    }
}
foreach ($compiler in @(
    @($stage1Path, "stage1"),
    @($stage2Path, "stage2")
)) {
    $diagnosticOutput = Join-Path $artifactsDir "stage2-check-partial-move-$($compiler[1]).txt"
    $diagnosticError = Join-Path $artifactsDir "stage2-check-partial-move-$($compiler[1]).err"
    $diagnosticProcess = Invoke-ProcessToFile `
        -FilePath $compiler[0] `
        -ArgumentList @("windows-stdlib", $stdlibRoot, $partialMoveConflictSource) `
        -OutputPath $diagnosticOutput `
        -ErrorPath $diagnosticError
    Wait-VerificationProcess $diagnosticProcess "$($compiler[1]) partial-move diagnostic"
    $diagnosticProcess.Refresh()
    if ($diagnosticProcess.ExitCode -ne 1) {
        throw "$($compiler[1]) failed to report a source error for a reachable whole-owner use after a partial move"
    }
    $diagnosticText = [System.IO.File]::ReadAllText($diagnosticOutput)
    if ($diagnosticText -notmatch '(?m)^sollang: semantic error at \d+:\d+: \[module ''<main>''\] owned binding ''pair'' is partially moved; use only live sibling fields\r?$') {
        throw "$($compiler[1]) did not emit ownership diagnostic E17: '$diagnosticText'"
    }
    if ($diagnosticText -match '(?m)^target (datalayout|triple)') {
        throw "$($compiler[1]) began LLVM emission before rejecting partial-move diagnostic E17"
    }
}
foreach ($compiler in @(
    @($stage1Path, "stage1"),
    @($stage2Path, "stage2")
)) {
    $diagnosticOutput = Join-Path $artifactsDir "stage2-check-branch-partial-move-$($compiler[1]).txt"
    $diagnosticError = Join-Path $artifactsDir "stage2-check-branch-partial-move-$($compiler[1]).err"
    $diagnosticProcess = Invoke-ProcessToFile `
        -FilePath $compiler[0] `
        -ArgumentList @("windows-stdlib", $stdlibRoot, $branchPartialMoveConflictSource) `
        -OutputPath $diagnosticOutput `
        -ErrorPath $diagnosticError
    Wait-VerificationProcess $diagnosticProcess "$($compiler[1]) branch-partial-move diagnostic"
    $diagnosticProcess.Refresh()
    if ($diagnosticProcess.ExitCode -ne 1) {
        throw "$($compiler[1]) failed to report a source error for a branch that exits with a partial move"
    }
    $diagnosticText = [System.IO.File]::ReadAllText($diagnosticOutput)
    if ($diagnosticText -notmatch '(?m)^; sollang error\[E20\]: partial move of owned field\(s\) ''left'' from binding ''pair'' exits a branch; reinitialize each moved field before the branch exits or return from the moving branch\r?$') {
        throw "$($compiler[1]) did not emit ownership diagnostic E20: '$diagnosticText'"
    }
    if ($diagnosticText -match '(?m)^target (datalayout|triple)') {
        throw "$($compiler[1]) began LLVM emission before rejecting branch-partial-move diagnostic E20"
    }
}
foreach ($compiler in @(
    @($stage1Path, "stage1"),
    @($stage2Path, "stage2")
)) {
    $diagnosticOutput = Join-Path $artifactsDir "stage2-check-parallel-mutable-capture-$($compiler[1]).txt"
    $diagnosticError = Join-Path $artifactsDir "stage2-check-parallel-mutable-capture-$($compiler[1]).err"
    $diagnosticProcess = Invoke-ProcessToFile `
        -FilePath $compiler[0] `
        -ArgumentList @("windows-stdlib", $stdlibRoot, $parallelMutableCaptureSource) `
        -OutputPath $diagnosticOutput `
        -ErrorPath $diagnosticError
    Wait-VerificationProcess $diagnosticProcess "$($compiler[1]) mutable parallel-capture diagnostic"
    $diagnosticProcess.Refresh()
    if ($diagnosticProcess.ExitCode -ne 1) {
        throw "$($compiler[1]) failed to report a source error for a transitive mutable parallel capture"
    }
    $diagnosticText = [System.IO.File]::ReadAllText($diagnosticOutput)
    if ($diagnosticText -notmatch '(?m)^sollang: semantic error at \d+:\d+: \[module ''<main>''\] parallel callback cannot capture mutable binding ''offset!''\r?$') {
        throw "$($compiler[1]) did not emit ownership diagnostic E18: '$diagnosticText'"
    }
    if ($diagnosticText -match '(?m)^target (datalayout|triple)') {
        throw "$($compiler[1]) began LLVM emission before rejecting parallel-capture diagnostic E18"
    }
}
foreach ($compiler in @(
    @($stage1Path, "stage1"),
    @($stage2Path, "stage2")
)) {
    $diagnosticOutput = Join-Path $artifactsDir "stage2-check-parallel-nonsendable-capture-$($compiler[1]).txt"
    $diagnosticError = Join-Path $artifactsDir "stage2-check-parallel-nonsendable-capture-$($compiler[1]).err"
    $diagnosticProcess = Invoke-ProcessToFile `
        -FilePath $compiler[0] `
        -ArgumentList @("windows-stdlib", $stdlibRoot, $parallelNonSendableCaptureSource) `
        -OutputPath $diagnosticOutput `
        -ErrorPath $diagnosticError
    Wait-VerificationProcess $diagnosticProcess "$($compiler[1]) non-sendable parallel-capture diagnostic"
    $diagnosticProcess.Refresh()
    if ($diagnosticProcess.ExitCode -ne 1) {
        throw "$($compiler[1]) failed to report a source error for a transitive non-sendable parallel capture"
    }
    $diagnosticText = [System.IO.File]::ReadAllText($diagnosticOutput)
    if ($diagnosticText -notmatch '(?m)^sollang: semantic error at \d+:\d+: \[module ''<main>''\] parallel callback cannot capture non-sendable binding ''memory'' of type Arena\r?$') {
        throw "$($compiler[1]) did not emit ownership diagnostic E19: '$diagnosticText'"
    }
    if ($diagnosticText -match '(?m)^target (datalayout|triple)') {
        throw "$($compiler[1]) began LLVM emission before rejecting parallel-capture diagnostic E19"
    }
}
foreach ($compiler in @(
    @($stage1Path, "stage1"),
    @($stage2Path, "stage2")
)) {
    $diagnosticOutput = Join-Path $artifactsDir "stage2-check-reference-temporary-$($compiler[1]).txt"
    $diagnosticError = Join-Path $artifactsDir "stage2-check-reference-temporary-$($compiler[1]).err"
    $diagnosticProcess = Invoke-ProcessToFile $compiler[0] @("windows-stdlib", $stdlibRoot, $referenceTemporarySource) $diagnosticOutput $diagnosticError
    Wait-VerificationProcess $diagnosticProcess "$($compiler[1]) temporary-reference diagnostic"
    $diagnosticProcess.Refresh()
    if ($diagnosticProcess.ExitCode -ne 1) { throw "$($compiler[1]) failed to report a source error for a temporary readonly-reference argument" }
    $diagnosticText = [System.IO.File]::ReadAllText($diagnosticOutput)
    if ($diagnosticText -notmatch '(?m)^sollang: semantic error at \d+:\d+: \[module ''<main>''\] function ''second'' requires an addressable owner or reference; literals and temporary values cannot be borrowed\r?$') {
        throw "$($compiler[1]) did not emit ownership diagnostic E22: '$diagnosticText'"
    }
    if ($diagnosticText -match '(?m)^target (datalayout|triple)') {
        throw "$($compiler[1]) began LLVM emission before rejecting readonly-reference diagnostic E22"
    }
}
foreach ($compiler in @(
    @($stage1Path, "stage1"),
    @($stage2Path, "stage2")
)) {
    foreach ($referenceConflict in @(
        @($referenceLivenessSource, "mutation"),
        @($referenceOwnerMoveSource, "move"),
        @($referenceLoopContinueSource, "loop-continue"),
        @($referenceStoredStructSource, "stored-struct"),
        @($referenceStoredEnumSource, "stored-enum"),
        @($referenceStoredArraySource, "stored-array")
    )) {
        $diagnosticOutput = Join-Path $artifactsDir "stage2-check-reference-$($referenceConflict[1])-$($compiler[1]).txt"
        $diagnosticError = Join-Path $artifactsDir "stage2-check-reference-$($referenceConflict[1])-$($compiler[1]).err"
        $diagnosticProcess = Invoke-ProcessToFile $compiler[0] @("windows-stdlib", $stdlibRoot, $referenceConflict[0]) $diagnosticOutput $diagnosticError
        Wait-VerificationProcess $diagnosticProcess "$($compiler[1]) $($referenceConflict[1])-reference diagnostic"
        $diagnosticProcess.Refresh()
        if ($diagnosticProcess.ExitCode -ne 1) { throw "$($compiler[1]) failed to report a source error for owner $($referenceConflict[1]) with a live readonly reference" }
        $diagnosticText = [System.IO.File]::ReadAllText($diagnosticOutput)
        if ($diagnosticText -notmatch '(?m)^sollang: semantic error at \d+:\d+: \[module ''<main>''\] cannot move or mutate owner ''[^'']+'' while readonly reference ''[^'']+'' is live in this scope\r?$') {
            throw "$($compiler[1]) did not emit ownership diagnostic E23 for owner $($referenceConflict[1]): '$diagnosticText'"
        }
        if ($diagnosticText -match '(?m)^target (datalayout|triple)') {
            throw "$($compiler[1]) began LLVM emission before rejecting readonly-reference owner $($referenceConflict[1]) diagnostic E23"
        }
    }

    foreach ($referenceEscape in @(
        @($referenceAggregateEscapeSource, "aggregate-escape"),
        @($referenceEnumEscapeSource, "enum-escape"),
        @($referenceArrayEscapeSource, "array-escape")
    )) {
        $aggregateEscapeOutput = Join-Path $artifactsDir "stage2-check-reference-$($referenceEscape[1])-$($compiler[1]).txt"
        $aggregateEscapeError = Join-Path $artifactsDir "stage2-check-reference-$($referenceEscape[1])-$($compiler[1]).err"
        $aggregateEscapeProcess = Invoke-ProcessToFile $compiler[0] @("windows-stdlib", $stdlibRoot, $referenceEscape[0]) $aggregateEscapeOutput $aggregateEscapeError
        Wait-VerificationProcess $aggregateEscapeProcess "$($compiler[1]) $($referenceEscape[1])-escape diagnostic"
        $aggregateEscapeProcess.Refresh()
        $aggregateEscapeText = (Get-Content $aggregateEscapeOutput -Raw) + (Get-Content $aggregateEscapeError -Raw)
        if ($aggregateEscapeProcess.ExitCode -ne 1) { throw "$($compiler[1]) failed to report a source error for returned $($referenceEscape[1]) containing a callee-owned readonly reference" }
        if ($aggregateEscapeText -notmatch '(?m)^sollang: semantic error at \d+:\d+: \[module ''<main>''\] function ''escape'' cannot return a value containing a readonly reference whose origin is not inferred from a reference-bearing input\r?$') {
            throw "$($compiler[1]) did not emit ownership diagnostic E22 for $($referenceEscape[1]): '$aggregateEscapeText'"
        }
        if ($aggregateEscapeText -match '(?m)^target (datalayout|triple)') {
            throw "$($compiler[1]) began LLVM emission before rejecting $($referenceEscape[1]) diagnostic E22"
        }
    }
}
Write-Host "[stage2 6/7] PASS E17-E23 ownership violations block LLVM emission in stage-1 and stage-2."
& (Join-Path $PSScriptRoot "verify-selfhost-owned-block-result-diagnostics.ps1") `
    -Compiler $stage2Path `
    -RepositoryRoot $repoRoot
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "[stage2 6/7] PASS E27 owned block results require an explicit owner binding in stage-2."
& (Join-Path $PSScriptRoot "verify-selfhost-owned-container-rebind-diagnostic.ps1") `
    -Compiler $stage2Path `
    -RepositoryRoot $repoRoot
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "[stage2 6/7] PASS E28 owned container replacement requires one selected owner in stage-2."
& (Join-Path $PSScriptRoot "verify-selfhost-semantic-parity-diagnostics.ps1") `
    -Compiler $stage2Path `
    -RepositoryRoot $repoRoot
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "[stage2 6/7] PASS logical operands and enum exhaustiveness match the source-language diagnostics."
& (Join-Path $PSScriptRoot "verify-selfhost-trait-ownership-diagnostics.ps1") `
    -Compiler $stage2Path `
    -StandardLibrary $stdlibRoot `
    -UseRegressionExpectations `
    -RepositoryRoot $repoRoot
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$currentPreOwnedArrayFingerprint = Get-WindowsStage2CheckpointFingerprint -RepositoryRoot $repoRoot -Settings $checkpointSettings -InputPath $checkpointInputs
Complete-WindowsStage2Checkpoint -Path $preOwnedArrayCheckpoint -StartFingerprint $preNativeFingerprint `
    -EndFingerprint $currentPreOwnedArrayFingerprint -OutputPath $preOwnedArrayOutputs
}
& (Join-Path $PSScriptRoot "verify-selfhost-owned-array-cleanup.ps1") `
    -Compiler $stage2Path `
    -ReuseVerifiedResult `
    -RepositoryRoot $repoRoot
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $PSScriptRoot "verify-selfhost-arguments-runtime.ps1") `
    -Compiler $stage2Path `
    -RepositoryRoot $repoRoot `
    -LlvmRoot $llvmDir
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$argumentsCompilerHash = (Get-FileHash -LiteralPath $stage2Path -Algorithm SHA256).Hash
Copy-Item -LiteralPath (Join-Path $repoRoot "artifacts/arguments-runtime/$argumentsCompilerHash/results.json") `
    -Destination (Join-Path $artifactsDir "stage2-arguments-runtime.json") -Force
foreach ($diagnosticCompiler in @(
    [ordered]@{ Name = "stage1"; Path = $stage1Path },
    [ordered]@{ Name = "stage2"; Path = $stage2Path }
)) {
    & (Join-Path $PSScriptRoot "verify-selfhost-unresolved-call-diagnostic.ps1") `
        -Compiler $diagnosticCompiler.Path `
        -Label $diagnosticCompiler.Name `
        -RepositoryRoot $repoRoot
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & (Join-Path $PSScriptRoot "verify-selfhost-interpolation-capacity-diagnostics.ps1") `
        -Compiler $diagnosticCompiler.Path `
        -Label $diagnosticCompiler.Name `
        -RepositoryRoot $repoRoot
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & (Join-Path $PSScriptRoot "verify-selfhost-result-propagation-diagnostics.ps1") `
        -Compiler $diagnosticCompiler.Path `
        -Label $diagnosticCompiler.Name `
        -RepositoryRoot $repoRoot
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
Write-Host "[stage2 6/7] PASS unresolved calls, invalid Result propagation, and invalid capacity receivers remain blocked before LLVM in stage-1 and stage-2."
$currentDiagnosticFingerprint = Get-WindowsStage2CheckpointFingerprint -RepositoryRoot $repoRoot -Settings $checkpointSettings -InputPath $checkpointInputs
Complete-WindowsStage2Checkpoint -Path $diagnosticCheckpoint -StartFingerprint $preNativeFingerprint `
    -EndFingerprint $currentDiagnosticFingerprint -OutputPath $diagnosticCheckpointOutputs
}

$stage2ManagedInputHashes = Get-WindowsStageManagedRunnerInputs -RepositoryRoot $repoRoot
$stage2ManagedFixtures = @(Get-WindowsStageManagedExactFixtures -Stage2Script $PSCommandPath)
$stage2ManagedExactReport = Join-Path $artifactsDir 'stage2-managed-exact-result.json'
$stage2ManagedExactCheckpoint = Join-Path $artifactsDir 'stage2-managed-exact-checkpoint.json'
$managedCheckpointOutputs = @($stage2Path, $stage2ManagedExactReport) + @($stage2ManagedInputHashes.Keys)
$reuseManagedExact = $ResumeCandidate -and (Test-WindowsStage2Checkpoint -Path $stage2ManagedExactCheckpoint `
    -InputFingerprint $preNativeFingerprint -OutputPath $managedCheckpointOutputs)
if ($env:SOLLANG_WINDOWS_STAGE2_EXPECT_REUSE -eq '1' -and -not $reuseManagedExact -and
    [IO.File]::Exists($stage2ManagedExactCheckpoint)) {
    throw 'Expected Windows Stage2 managed exact checkpoint reuse. Stopped before repeating the fixtures.'
}
if ($reuseManagedExact) {
    Write-Host "[stage2 checkpoint] Reused the completed Windows Stage2 C# differential suite ($($stage2ManagedFixtures.Count) fixtures)."
} else {
Write-Host "[stage2 7/7] Compare C# reference and native Sollang compiler runtime behavior."
& dotnet run --project $runnerProject -c Release --no-build -- `
    --skip-bootstrap `
    --compare-compilers `
    --exact 377-selfhost-llvm-source-text-worker-transfer `
    --exact 787-selfhost-file-write-match-subject-ir `
    --exact 1119-time-checked-instance-arithmetic `
    --exact 1120-selfhost-negated-long-literal-context `
    --exact 1121-selfhost-consecutive-control-consumers `
    --exact 1122-consecutive-control-consumer-runtime `
    --exact 1123-selfhost-materialized-console-call `
    --exact 1124-function-control-consumer-runtime `
    --exact 1125-control-region-consumer-runtime `
    --exact 1126-selfhost-console-emission-invariant `
    --exact 1127-unreachable-parallel-callback `
    --exact 1128-selfhost-late-set-intrinsic-classification `
    --exact 1129-selfhost-control-producer-call-shape `
    --exact 1130-four-term-logical-binding `
    --exact 1131-selfhost-four-term-logical-ir `
    --exact 1132-process-child-wait `
    --exact 1133-process-child-scope-drop `
    --exact 1140-selfhost-directory-intrinsic-ir `
    --exact 1143-enum-match-negative-unary-result `
    --exact 1147-mut-parameter-refresh-after-call `
    --exact 1148-second-mut-parameter-refresh-after-call `
    --exact 1149-control-region-mut-parameter-refresh `
    --exact 1150-while-region-mut-parameter-refresh `
    --exact 1151-mutable-parameter-indexing-matrix `
    --exact 1152-early-return-before-checked-index `
    --exact 1153-checked-index-control-before-logical-result `
    --exact 1157-call-wrapped-checked-index-after-early-return `
    --exact 1154-multiline-redundant-control-parentheses-note `
    --exact 1155-multiline-partial-control-parentheses-preserved `
    --exact 1156-interpolation-readonly-struct-reference `
    --exact 1162-selfhost-zero-argument-mut-receiver `
    --exact 1163-selfhost-method-receiver-metadata `
    --exact 1164-selfhost-unqualified-literal-receiver-resolution `
    --exact 1165-selfhost-method-receiver-invariant `
    --exact 1168-qualified-literal-instance-precedence `
    --exact 1169-selfhost-process-instance-precedence `
    --exact 1170-instance-call-after-each-return `
    --exact 1171-process-call-after-each-return `
    --exact 1172-selfhost-qualified-impl-receiver `
    --exact 1173-selfhost-projected-binding-method `
    --exact 987-selfhost-nested-arithmetic-width-contract `
    --exact 1174-selfhost-projected-socket-close-intrinsic `
    --exact 1175-ref-struct-receiver-inside-while `
    --exact 1176-ref-struct-direct-call-forwarding `
    --exact 1177-ref-struct-array-element-assignment `
    --exact 1178-call-result-receiver-before-literal-fallback `
    --exact 1179-process-stdio-file-instance `
    --exact 1180-process-stdio-null-instance `
    --exact 1181-process-status-to-file-configuration `
    --exact 1182-process-bounded-concurrent-capture `
    --exact 1183-process-zero-limit-concurrent-capture `
    --exact 1184-non-process-collect-has-no-process-runtime `
    --exact 1185-selfhost-projected-receiver-instance-call `
    --exact 1186-selfhost-interpolation-projected-call-topology `
    --exact 1187-selfhost-raw-string-no-interpolation `
    --exact 1188-io-memory-reader-caller-buffer `
    --exact 1189-selfhost-member-assignment-after-while `
    --exact 1192-readonly-captured-nested-parameter-projection `
    --exact 1193-struct-field-collection-binding-baseline `
    --exact 1194-struct-field-collection-binding-perturbed `
    --exact 1196-selfhost-cross-fragment-ref-dynamic-array `
    --exact 1197-control-struct-array-result `
    --exact 1198-parallel-transferable-struct-worker `
    --exact 1199-local-function-parallel-callback `
    --exact 1200-parallel-nominal-readonly-captures `
    --exact 1201-parallel-move-parameter `
    --exact 1202-array-element-owner-replacement-after-read `
    --exact 1203-selfhost-enum-payload-binary-binding `
    --exact 1204-selfhost-enum-payload-binary-binding-permuted `
    --exact 1206-quic-bidirectional-multi-stream-routing `
    --exact 1207-enum-owned-payload-projected-queue `
    --exact 1208-multiline-projected-assignment `
    --exact 1209-quic-connection-options-queue-limits `
    --exact 1210-quic-directional-control-frames `
    --exact 1211-quic-directional-owner-transitions `
    --exact 1212-selfhost-member-assignment-after-take `
    --exact 1213-selfhost-result-field-transfer-after-take `
    --exact 1214-gzip-transactional-streaming-decoder `
    --exact 1215-gzip-incremental-byte-boundaries `
    --exact 1216-late-indexed-element-array-type `
    --exact 1217-selfhost-late-indexed-array-type-contract `
    --exact 1220-zstd-raw-rle-streaming `
    --exact 1304-zstd-literal-only-compressed-block `
    --exact 1305-selfhost-interpolation-numeric-separator `
    --exact 1306-zstd-direct-huffman-literals `
    --exact 1308-selfhost-nested-result-many-argument-owner `
    --exact 1309-selfhost-terminating-if-branch-result `
    --exact 1321-parallel-additional-borrow-result `
    --exact 1228-xxhash64-streaming `
    --exact 1229-http-body-framing `
    --exact 1230-selfhost-short-circuit-array-argument `
    --exact 1231-selfhost-nested-result-match-value `
    --exact 1232-selfhost-console-call-owns-if-result `
    --exact 1233-http-response-head-writer `
    --exact 1385-http-request-head-writer `
    --exact 1386-http-client-connection-reuse `
    --exact 1388-selfhost-imported-ref-struct-value-receiver `
    --exact 1389-selfhost-nested-aggregate-partial-move-cleanup `
    --exact 1391-opaque-struct-instance-boundary `
    --exact 1392-selfhost-opaque-struct-ast `
    --exact 1393-selfhost-opaque-struct-diagnostics `
    --exact diagnostic/opaque-struct-construction `
    --exact diagnostic/opaque-struct-field-read `
    --exact diagnostic/opaque-struct-field-write `
    --exact diagnostic/opaque-struct-modifier-rejected `
    --exact diagnostic/private-inferred-field-chain `
    --exact 1352-selfhost-consuming-call-owned-outcome `
    --exact 1234-selfhost-parallel-nested-flow-arguments `
    --exact 1236-socket-send-range-all `
    --exact 1240-http-one-request-server `
    --exact 1340-selfhost-result-arm-owned-field-transfer `
    --exact 1341-http-persistent-pipeline `
    --exact 1354-selfhost-read-before-direct-self-consume `
    --exact 1379-selfhost-nested-control-implicit-return `
    --exact 1382-selfhost-terminal-flow-control-return `
    --exact 1383-selfhost-inferred-receiver-method-owner `
    --exact 1384-nested-result-logical-condition `
    --exact 1395-selfhost-aggregate-child-index-rules `
    --exact 1404-function-tail-each-statement `
    --exact 1405-selfhost-collection-comprehension-syntax `
    --exact 1406-selfhost-constant-integer-arithmetic `
    --exact 1407-module-local-enum-identity `
    --exact 1408-selfhost-qualified-value-shadow `
    --exact 1409-import-qualified-enum-pattern `
    --exact 1410-selfhost-constant-expression-plan `
    --exact 1411-borrowed-receiver-error-reuse `
    --exact 1412-direct-result-control-match `
    --exact 1413-selfhost-constant-collection-expansion `
    --exact 1414-module-local-range-identity `
    --exact 1415-imported-result-projected-each-element `
    --exact 1416-result-match-propagation-producer `
    --exact 1417-imported-result-match-propagation `
    --exact 1418-function-enum-constructor-call-chain `
    --exact 1419-selfhost-constant-collection-lowering `
    --exact 1420-owned-flow-result-preserves-input `
    --exact 1421-early-return-aggregate-move-input `
    --exact 1422-owned-enum-payload-block-result `
    --exact 1423-disjoint-owned-field-transfer `
    --exact 1424-nested-each-interpolation `
    --exact 1425-nested-match-result-constructor `
    --exact 1426-dictionary-index-interpolation `
    --exact 1427-enum-reference-payload-forwarding `
    --exact 1428-mutable-scalar-readonly-reference `
    --exact 1429-tap-side-call-argument-plan `
    --exact 1430-tap-explicit-side-chain `
    --exact 1431-trait-constant-method-receiver `
    --exact 1432-dyn-trait-reachable-implementations `
    --exact 1433-parallel-existing-role-array-references `
    --exact 1434-multistage-console-wrapper `
    --exact 1435-dyn-result-console-wrapper `
    --exact 1436-user-printer-method-flow `
    --exact 1437-generic-inherent-method `
    --exact 1438-generic-method-inference-types `
    --exact 1439-generic-method-trait-constraint `
    --exact 1440-generic-method-owner-scope `
    --exact 1441-generic-function-concrete-abi `
    --exact 1442-selfhost-generic-multi-input-unification `
    --exact 1443-selfhost-generic-method-call-type-isolation `
    --exact 1444-each-mutable-nested-control `
    --exact 1445-each-role-projected-readonly-array `
    --exact 1446-member-assignment-lexical-sibling `
    --exact 1447-generic-trait-constraint-isolation `
    --exact 1448-nested-generic-method-helper `
    --exact 1449-recursive-generic-call-closure `
    --exact 1450-selfhost-generic-closure-reuse `
    --exact 1451-dictionary-absent-instance-result `
    --exact 1452-each-call-result-record-type `
    --exact 1453-each-push-return-alias `
    --exact 1454-trait-imported-collision-main `
    --exact 1455-trait-contract-buffer `
    --exact 1456-trait-associated-array `
    --exact 1457-trait-associated-dictionary `
    --exact 1458-trait-associated-result `
    --exact 1459-trait-associated-fixed `
    --exact 1460-fixed-array-length-preservation `
    --exact 1461-indexed-owned-readonly-positive `
    --exact 1462-indexed-owned-additional-readonly-positive `
    --exact 1463-generic-owned-take-positive `
    --exact 1464-generic-owned-nested-take-positive `
    --exact 1465-chained-match-fixed-enum-array `
    --exact 1466-moving-fixed-array-implicit-cleanup `
    --exact 1467-moving-fixed-array-explicit-cleanup `
    --exact 1468-arena-explicit-return `
    --exact 1469-region-array-scalar-parameters `
    --exact 1470-region-array-bool-literals `
    --exact 1471-region-array-readonly-values `
    --exact 1472-region-array-owned-transfer `
    --exact 1473-struct-initializer-effect-order `
    --exact 1474-array-capacity-hint-contexts `
    --exact 1475-region-array-partial-field-transfer `
    --exact 1476-entry-mutable-binding-scope `
    --exact 1477-typed-record-array-field-identity `
    --exact 1480-direct-repeat-readonly-slice `
    --exact 1482-signed-unary-contexts `
    --exact 1481-resolved-call-early-return-cleanup `
    --exact 1497-narrow-integer-parameter-print `
    --exact 1498-hmac-streaming-segments `
    --exact 1501-bound-imported-method-owner `
    --exact 1502-same-call-projected-owner-controls `
    --exact 1503-nested-call-statement-effect-order `
    --exact 1504-readonly-fixed-call-temporary-cleanup `
    --exact 1505-readonly-independent-copy-cleanup `
    --exact 1506-readonly-owned-element-temporary-cleanup `
    --exact 1507-empty-unit-function-contract `
    --exact 1508-named-fixed-named-reuse-cleanup `
    --exact 1509-named-fixed-stack-literal-cleanup `
    --exact 1510-named-fixed-implicit-return-cleanup `
    --exact 1511-named-fixed-explicit-return-cleanup `
    --exact 1512-named-fixed-early-scalar-return-cleanup `
    --exact 1513-named-fixed-owned-element-named-cleanup `
    --exact 1514-named-fixed-moved-owner-cleanup `
    --exact 1515-named-fixed-ref-return-cleanup `
    --exact 1516-named-fixed-before-binding-return-cleanup `
    --exact 1517-named-fixed-loop-region-cleanup `
    --exact 1518-local-function-intrinsic-collision `
    --exact 1519-fixed-stack-argument-return `
    --exact 1520-fixed-named-argument-return `
    --exact 1521-fixed-implicit-moving-wrapper `
    --exact 1522-fixed-explicit-moving-wrapper `
    --exact 1523-fixed-owned-explicit-wrapper `
    --exact 1524-fixed-owned-implicit-wrapper `
    --exact 1525-fixed-additional-argument-return `
    --exact 1526-fixed-branch-explicit-return `
    --exact 1527-projected-table-push-loop `
    --exact 1528-fixed-field-factory `
    --exact 1529-fixed-field-named `
    --exact 1530-fixed-field-stack `
    --exact 1531-fixed-field-owned `
    --exact 1532-fixed-field-region `
    --exact 1533-fixed-branch-binding `
    --exact 1534-fixed-branch-loop-binding `
    --exact 1535-branch-value-owner `
    --exact 1536-branch-value-fixed `
    --exact 1537-branch-fixed-mixed-storage `
    --exact 1538-branch-fixed-outer-reuse `
    --exact 1539-branch-fixed-owned-elements `
    --exact 1540-branch-fixed-mutable-local `
    --exact 1541-branch-fixed-return `
    --exact 1542-entry-branch-lifetime `
    --exact 1543-fixed-int-branch-result `
    --exact 1544-fixed-text-branch-result `
    --exact 1545-fixed-field-copy-independence `
    --exact 1546-logical-flow-bool `
    --exact 1547-owned-branch-taken `
    --exact 1548-owned-nested-terminating-branch `
    --exact 1549-owned-when-terminating-branch `
    --exact 1552-async-console-capability `
    --exact 1553-projected-push-sibling-reuse `
    --exact 1554-borrowed-fixed-field-copy-independence `
    --exact 1555-generic-stream-consumer-call-identity `
    --exact 1556-generic-inherent-open-import-precedence `
    --exact 1562-nested-bool-region-short-circuit-effects `
    --exact 1563-borrowed-fixed-return-copy-independence `
    --exact 1564-borrowed-nested-fixed-field-copy-independence `
    --exact 1567-borrowed-temporary-record-cleanup `
    --exact 1568-borrowed-named-record-reuse `
    --exact 1569-borrowed-flow-temporary-cleanup `
    --exact 1570-borrowed-temporary-enum-cleanup `
    --exact 1571-borrowed-temporary-independent-result `
    --exact 1572-borrowed-nested-flow-argument-cleanup `
    --exact 1573-named-mutable-receiver-borrow-reuse `
    --exact 1574-consuming-temporary-receiver-cleanup `
    --exact 1575-borrowed-enum-variant-tag-cleanup `
    --exact 1576-consuming-enum-match-cleanup `
    --exact 1577-consuming-enum-payload-transfer `
    --exact 1578-borrowed-named-enum-reuse `
    --exact 1579-borrowed-record-literal-cleanup `
    --exact 1580-borrowed-array-literal-cleanup `
    --exact 1581-borrowed-enum-literal-cleanup `
    --exact 1592-late-contextual-array-boundaries `
    --exact 1602-stream-mapped-text-flatmap-input `
    --exact 1603-stream-mapped-int-flatmap-arithmetic `
    --exact 1604-stream-mapped-flatmap-direct-roles `
    --exact 1605-stream-mapped-bool-flatmap-input `
    --exact 1606-stream-mapped-uint64-flatmap-input `
    --exact 1607-stream-bool-map-filter-input `
    --exact 1609-parameter-range-text-flatmap `
    --exact 1610-parameter-range-map-flatmap `
    --exact 1611-parameter-range-empty-flatmap `
    --exact 1612-parameter-upper-range-flatmap `
    --exact 1613-function-constant-range-flatmap `
    --exact 1614-parameter-range-direct-each `
    --exact 1598-recursive-enum-heap-owner `
    --exact 1599-recursive-enum-box-layout `
    --exact 1600-nested-enum-owned-payload `
    --exact 1601-nested-result-owned-payload `
    --exact 1619-finite-bounded-array-layout `
    --exact 1620-finite-bounded-dictionary-layout `
    --exact 1615-flatmap-single-receiver-scalar-int `
    --exact 1634-flatmap-single-receiver-text `
    --exact 1635-flatmap-single-receiver-parameter `
    --exact 1636-flatmap-single-receiver-take `
    --exact 1637-flatmap-single-receiver-empty `
    --exact 1638-flatmap-single-receiver-uint64 `
    --exact 1639-flatmap-single-receiver-bool `
    --exact 1640-flatmap-single-receiver-range-value `
    --exact 1626-boxed-recursive-enum-cleanup `
    --exact 1627-boxed-enum-named-match-reuse `
    --exact 1628-boxed-enum-payload-transfer `
    --exact 1629-boxed-primitive-cleanup `
    --exact 1630-boxed-nested-cleanup `
    --exact 1642-zero-fixed-recursive-layout `
    --exact 1643-nominal-enum-zero-fixed-payload `
    --exact 1649-static-factory-distinct-owners `
    --exact 1651-enum-integer-payload-boundaries `
    --exact 1658-unused-arguments-runtime `
    --exact 1659-arguments-runtime-lifetime `
    --exact 1660-arguments-runtime-function `
    --exact 1661-arguments-each-layout `
    --exact 1662-nominal-slice-each-direct `
    --exact 1663-nominal-slice-each-function `
    --exact 1664-nominal-slice-each-nested `
    --exact 1665-nominal-slice-each-boundary `
    --exact 1666-arguments-primary-parameter `
    --exact 1667-arguments-additional-parameter `
    --exact 1668-arguments-return-forwarding `
    --exact 1669-arguments-aggregate-storage `
    --exact 1670-arguments-branch-generic `
    --exact 1671-arguments-while-forwarding `
    --exact 1672-arguments-local-capture `
    --exact 1673-imported-struct-enum-field-prefix `
    --exact 1674-owned-field-extraction-repair `
    --exact 1675-owned-field-borrow-preserves-owner `
    --exact 1676-owned-field-replacement-keeps-drop `
    --exact 1677-scalar-enum-copy-with-sibling-text-borrow `
    --exact 1678-nested-enum-payload-move-consumer `
    --exact 1679-nested-enum-payload-borrow-inspection `
    --exact 1621-option-enum-payload-value `
    --exact 1622-nested-option-result-enum-payload `
    --exact 1623-owned-option-enum-payload-cleanup `
    --exact 1624-owned-result-enum-payload-cleanup `
    --exact 1645-runtime-result-nominal-field `
    --exact 1646-owned-runtime-result-field-cleanup `
    --exact 1647-borrowed-runtime-result-field-reuse `
    --exact 1631-boxed-enum-member-consume `
    --exact 1632-boxed-enum-member-borrow-reuse `
    --exact 1633-boxed-temporary-readonly-call `
    --exact 814-concurrent-latest-early-cancellation `
    --exact 816-concurrent-latest-uninitialized-completion `
    --exact 815-stream-join-return-signature-inference `
    --exact diagnostic/1565-borrowed-fixed-owned-element-store `
    --exact diagnostic/1566-borrowed-fixed-owned-element-return `
    --exact diagnostic/1550-mixed-owned-continuing-branches `
    --exact diagnostic/1551-partially-terminating-owned-branch `
    --exact diagnostic/1557-typed-int-array-to-byte-slice `
    --exact diagnostic/1558-additional-typed-array-element-mismatch `
    --exact diagnostic/1559-typed-fixed-array-element-mismatch `
    --exact diagnostic/1560-readonly-fixed-array-element-mismatch `
    --exact diagnostic/1561-returned-array-element-mismatch `
    --exact diagnostic/1507-empty-unit-u8-primary-overflow `
    --exact diagnostic/1507-empty-unit-u8-additional-overflow `
    --exact 1499-projected-owned-call-lifetime `
    --exact 1500-readonly-call-temporary-lifetime `
    --exact diagnostic/1499-projected-owned-call-branch `
    --exact diagnostic/1499-projected-owned-call-break `
    --exact diagnostic/1499-projected-owned-call-continue `
    --exact diagnostic/1499-projected-owned-call-loop `
    --exact diagnostic/1499-projected-owned-call-read-after-move `
    --exact diagnostic/1499-projected-owned-call-readonly `
    --exact diagnostic/1499-projected-owned-call-reuse `
    --exact diagnostic/1499-projected-owned-call-whole-owner `
    --exact diagnostic/1499-projected-owned-same-call `
    --exact diagnostic/1499-projected-owned-return-same-call `
    --exact diagnostic/1500-readonly-slice-alias-return-escape `
    --exact diagnostic/1500-readonly-slice-return-escape `
    --exact 1496-wide-integer-array-flow-context `
    --exact 1478-contextual-integer-field-boundaries `
    --exact diagnostic/typed-array-unknown-field `
    --exact diagnostic/typed-array-wrong-box-element `
    --exact diagnostic/typed-array-duplicate-field `
    --exact diagnostic/nominal-integer-variable-negative `
    --exact diagnostic/nominal-integer-minimum-negative `
    --exact diagnostic/array-integer-u8-primary-repeat-above `
    --exact diagnostic/array-integer-u8-additional-list-below `
    --exact diagnostic/array-integer-i8-primary-list-below `
    --exact diagnostic/array-integer-i8-additional-repeat-above `
    --exact diagnostic/array-integer-i16-primary-repeat-below `
    --exact diagnostic/nominal-codepoint-surrogate-negative `
    --exact diagnostic/contextual-array-element-missing-field `
    --exact diagnostic/contextual-struct-integer-literal-out-of-range `
    --exact diagnostic/struct-wrong-field-type `
    --exact 1486-interpolation-capacity-receivers `
    --exact diagnostic/1487-interpolation-capacity-fixed `
    --exact diagnostic/1488-interpolation-capacity-slice `
    --exact diagnostic/1489-interpolation-capacity-text `
    --exact 857-dictionary-put-if-absent `
    --exact 858-dictionary-put-if-absent-owned `
    --exact 66-generic-dictionary-function-contracts `
    --exact 487-selfhost-borrowed-container-return-analysis `
    --exact 1221-numeric-subject-when-arm-result `
    --exact 1222-selfhost-numeric-subject-when-binding `
    --exact 1223-contextual-intrinsic-instance-precedence `
    --exact 631-selfhost-native-handle-type `
    --exact 1095-selfhost-checked-borrowed-owned-return `
    --exact 892-quic-frame-codec `
    --exact 901-quic-ack-frame-ranges `
    --exact 941-quic-one-rtt-application-engine `
    --exact 942-owned-frame-result-field-match `
    --exact 965-consecutive-frame-encode-owned-payload `
    --exact 915-quic-version-negotiation `
    --exact 916-quic-version-packet `
    --exact 1015-quic-p2p-peer-record `
    --exact 854-set-key-only `
    --exact 365-selfhost-llvm-stage2-single-smoke `
    --exact 366-selfhost-llvm-stage2-multi-file-smoke `
    --jobs 2
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}
$managedExactEnd = Get-WindowsStageManagedRunnerInputs -RepositoryRoot $repoRoot
if (-not (Test-WindowsStageManagedRunnerInputs -Expected $stage2ManagedInputHashes -Current $managedExactEnd)) {
    throw 'Windows Stage2 managed fixture inputs changed during the exact suite.'
}
$managedExactFingerprint = Get-WindowsStage2CheckpointFingerprint -RepositoryRoot $repoRoot -Settings $checkpointSettings -InputPath $checkpointInputs
Write-VerificationExecutionRecord -Path $stage2ManagedExactReport -Record ([ordered]@{
    schemaVersion = 1
    status = 'passed'
    passed = $stage2ManagedFixtures.Count
    total = $stage2ManagedFixtures.Count
    fixtures = $stage2ManagedFixtures
    runnerInputs = $managedExactEnd
})
Complete-WindowsStage2Checkpoint -Path $stage2ManagedExactCheckpoint -StartFingerprint $preNativeFingerprint `
    -EndFingerprint $managedExactFingerprint -OutputPath $managedCheckpointOutputs
}
& (Join-Path $PSScriptRoot "verify-managed-owned-call-cleanup.ps1") -RepositoryRoot $repoRoot
$stage2ManagedEnd = Get-WindowsStageManagedRunnerInputs -RepositoryRoot $repoRoot
if (-not (Test-WindowsStageManagedRunnerInputs -Expected $stage2ManagedInputHashes -Current $stage2ManagedEnd)) {
    throw "Windows Stage2 managed verification inputs changed during execution."
}
Write-Host "[stage2 7/7] PASS complete stage-2 differential verification."
$verifiedStage2FingerprintPath = if ($stage2WasRebuilt) {
    $stage2CandidateFingerprintPath
} else {
    $stage2FingerprintPath
}
$verifiedStage2InputFingerprint = [System.IO.File]::ReadAllText($verifiedStage2FingerprintPath).Trim()
Assert-InputFingerprintStable `
    -ExpectedFingerprint $verifiedStage2InputFingerprint `
    -CurrentFingerprint (Get-Stage2InputFingerprint) `
    -Phase "Stage2"
$sharedRuntimeEnd = Get-WindowsStageSharedRuntimeInputs -RepositoryRoot $repoRoot -Compiler $stage2Path `
    -StdlibRoot $stdlibRoot -LlvmRoot $llvmDir -Jobs $Stage2BuildJobs -LinkInputs $sharedRuntimeInputs
if ($sharedRuntimeStart.CompilerSha256 -cne $sharedRuntimeEnd.CompilerSha256 -or
    $sharedRuntimeStart.InputSha256 -cne $sharedRuntimeEnd.InputSha256) {
    throw 'Windows Stage2 shared runtime inputs changed during verification.'
}
$sharedRuntimeReports = Get-WindowsStageSharedRuntimeReports -RepositoryRoot $repoRoot -ExactDirectory $stage2ExactDirectory `
    -CompilerSha256 $sharedRuntimeEnd.CompilerSha256 -Fixtures $sharedRuntimeEnd.Fixtures
if ($null -eq $sharedRuntimeReports) { throw 'Windows Stage2 shared runtime reports are incomplete.' }
$sharedRuntimeReportHashes = [ordered]@{}
foreach ($name in $sharedRuntimeReports.Keys) { $sharedRuntimeReportHashes[$name] = $sharedRuntimeReports[$name].Sha256 }
if ($stage2WasRebuilt) {
    Move-Item -LiteralPath $stage2LlvmPath -Destination $publishedStage2LlvmPath -Force
    Move-Item -LiteralPath $stage2BitcodePath -Destination $publishedStage2BitcodePath -Force
    Move-Item -LiteralPath $stage2Path -Destination $publishedStage2Path -Force
    $stage2LlvmPath = $publishedStage2LlvmPath
    $stage2BitcodePath = $publishedStage2BitcodePath
    $stage2Path = $publishedStage2Path
    Remove-Item -LiteralPath $stage2CandidateFingerprintPath, $stage2CandidateArtifactReceiptPath -ErrorAction SilentlyContinue
}
Write-Stage2ArtifactReceipt `
    -LlvmPath $stage2LlvmPath `
    -BitcodePath $stage2BitcodePath `
    -ExecutablePath $stage2Path `
    -ReceiptPath $stage2ArtifactReceiptPath
$stage2FingerprintCandidatePath = Get-CandidateArtifactPath $stage2FingerprintPath
[System.IO.File]::WriteAllText(
    $stage2FingerprintCandidatePath,
    $verifiedStage2InputFingerprint)
Move-Item -LiteralPath $stage2FingerprintCandidatePath -Destination $stage2FingerprintPath -Force
Write-VerificationExecutionRecord -Path (Join-Path $stage2ExactDirectory 'shared-runtime.json') -Record ([ordered]@{
    schemaVersion = 1; status = 'passed'; compilerSha256 = $sharedRuntimeEnd.CompilerSha256
    inputSha256 = $sharedRuntimeEnd.InputSha256; reportSha256 = $sharedRuntimeReportHashes
    managedExact = [ordered]@{ Fixtures = $stage2ManagedFixtures; InputHashes = $stage2ManagedInputHashes }
})
}
finally {
    Release-SelfHostVerificationLock $selfHostVerificationLock
}
