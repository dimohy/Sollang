[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Compiler,
    [Parameter(Mandatory)][ValidatePattern('^[A-Fa-f0-9]{64}$')][string]$ExpectedCompilerSha256,
    [string]$RepositoryRoot = (Split-Path -Parent $PSScriptRoot),
    [string]$CompilerInputRoot = '',
    [string]$OutputDirectory = '',
    [switch]$ValidateInputsOnly,
    [switch]$Native,
    [switch]$ControlledSnapshotClock,
    [string]$ManagedResult = '',
    [string]$SourceComparison = '',
    [ValidateSet('legacy-ir-comment', 'v05-cli')][string]$BrowserDiagnosticFormat = 'legacy-ir-comment'
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = [IO.Path]::GetFullPath($RepositoryRoot)
$inputRoot = $root
if ($CompilerInputRoot) {
    $inputRoot = (Resolve-Path -LiteralPath $CompilerInputRoot).Path
    $solutionMarker = Join-Path $inputRoot 'Sollang.slnx'
    if (-not (Test-Path -LiteralPath $solutionMarker -PathType Leaf) -or
        -not (Test-Path -LiteralPath (Join-Path $inputRoot 'stdlib') -PathType Container)) {
        throw 'ASYNC_MATRIX_COMPILER_INPUT_ROOT_INVALID'
    }
}
$stdlib = Join-Path $inputRoot 'stdlib'
$Compiler = (Resolve-Path -LiteralPath $Compiler).Path
$compilerKind = if ($Native) { 'native' } else { 'managed' }
$ExpectedCompilerSha256 = $ExpectedCompilerSha256.ToUpperInvariant()
if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    $OutputDirectory = Join-Path $root ('artifacts/scratch/async-task-observability-managed-matrix-' + [Guid]::NewGuid().ToString('N'))
}
$OutputDirectory = [IO.Path]::GetFullPath($OutputDirectory)
[IO.Directory]::CreateDirectory($OutputDirectory) | Out-Null

$contractPath = Join-Path $root 'scripts/contracts/async-task-observability.json'
$schemaPath = Join-Path $root 'scripts/contracts/async-task-observability-managed-matrix-result.schema.json'
$closurePath = Join-Path $root 'scripts/verify-llvm-direct-call-closure.ps1'
$auditShim = Join-Path $root 'tests/native-interop/owned_array_audit.c'
$llvmRoot = Join-Path $root '.tools/llvm-22.1.8'
$llvmAs = Join-Path $llvmRoot 'bin/llvm-as.exe'
$clang = Join-Path $llvmRoot 'bin/clang.exe'
$contract = [IO.File]::ReadAllText($contractPath) | ConvertFrom-Json
$cases = @($contract.probeMatrix | Where-Object managed)

$expectedById = @{
    'normal-parent-child-states' = 'parent-child-states.expected.txt'
    'normal-stable-id-transitions' = 'stable-id-transitions.expected.txt'
    'normal-suspension-locator' = 'unicode-suspension-locator.expected.txt'
    'boundary-caller-buffer-truncation' = 'bounded-snapshot.expected.txt'
    'boundary-record-capacity' = 'capacity-saturation.expected.txt'
    'boundary-close-busy-owner-return' = 'session-close-reuse.expected.txt'
    'boundary-session-id-no-reuse' = 'session-close-reuse.expected.txt'
    'production-off-zero-overhead' = 'production-off.expected.txt'
}
$diagnosticById = @{
    'negative-affine-session-copy' = "unknown binding 'session'"
    'negative-use-after-close' = "unknown binding 'session'"
    'negative-ambient-registry' = "unknown function or method 'std.async.diagnostics.allTasks'"
    'negative-scheduler-control' = "unknown function or method 'std.async.diagnostics.resumeTask'"
    'browser-async-actionable-rejection' = 'async functions are unavailable on the current target'
}

function Hash([string]$Path) { (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash }
function HashMap([hashtable]$Paths) {
    $map = [ordered]@{}
    foreach ($entry in $Paths.GetEnumerator() | Sort-Object Key) { $map[$entry.Key] = Hash $entry.Value }
    $map
}
function MapsEqual($Left, $Right) { (($Left | ConvertTo-Json -Compress) -ceq ($Right | ConvertTo-Json -Compress)) }
function BytesEqual([byte[]]$Left, [byte[]]$Right) {
    $Left.Length -eq $Right.Length -and [Convert]::ToHexString($Left) -ceq [Convert]::ToHexString($Right)
}
function Test-DeferredClockMismatch([string]$CaseId, [bool]$Enabled, $Capture) {
    $Enabled -and $CaseId -ceq 'normal-parent-child-states' -and
        $Capture.ExitCode -eq 0 -and $Capture.StderrBytes.Length -eq 0
}
# Reuse the owned Windows job supervisor. PID ancestry snapshots can outlive
# exited processes and cannot prove that a descendant still belongs to a job.
$processBridge = Join-Path $PSScriptRoot 'verification_process_bridge.py'
$processPython = (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$matrixShell = (Get-Process -Id $PID).Path
$script:caseStopwatch = $null
function Get-RemainingCaseSeconds([double]$ElapsedMilliseconds, [bool]$NativeProfile = $false, [double]$AggregateElapsedMilliseconds = 0) {
    $remaining = 180000 - $ElapsedMilliseconds
    if ($ElapsedMilliseconds -lt 0 -or $remaining -le 0) {
        throw 'ASYNC_TASK_OBSERVABILITY_CASE_BUDGET_EXHAUSTED'
    }
    if ($NativeProfile) {
        $aggregateRemaining = 900000 - $AggregateElapsedMilliseconds
        if ($aggregateRemaining -le 0) { throw 'ASYNC_TASK_OBSERVABILITY_AGGREGATE_BUDGET_EXHAUSTED' }
        return [Math]::Min(180.0, [Math]::Min($remaining, $aggregateRemaining) / 1000.0)
    }
    [Math]::Min(120.0, $remaining / 1000.0)
}
function Run([string]$File, [string[]]$Arguments, [string]$Description) {
    if ($null -eq $script:caseStopwatch) { throw 'ASYNC_TASK_OBSERVABILITY_CASE_CONTEXT_REQUIRED' }
    $aggregateElapsed = if ($Native) { $script:aggregateStopwatch.Elapsed.TotalMilliseconds } else { 0 }
    $remainingSeconds = Get-RemainingCaseSeconds $script:caseStopwatch.Elapsed.TotalMilliseconds ([bool]$Native) $aggregateElapsed
    $captureDirectory = Join-Path $OutputDirectory ('process-' + [Guid]::NewGuid().ToString('N'))
    & $processPython $processBridge --repo $root --output $captureDirectory --timeout-seconds $remainingSeconds -- $File @Arguments | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "$Description did not complete with confirmed owned-process shutdown: $captureDirectory" }
    $evidence = Get-Content -LiteralPath (Join-Path $captureDirectory 'result.json') -Raw | ConvertFrom-Json
    if (-not $evidence.inputsStable -or -not $evidence.processesStopped -or @($evidence.processes).Count -ne 1) {
        throw "$Description has incomplete owned-process evidence"
    }
    $owned = $evidence.processes[0]
    if (-not $owned.shutdownConfirmed) { throw "$Description left an unconfirmed process tree" }
    $observedDescendants = @(
        foreach ($sample in @($owned.naturalShutdownObservation.samples)) {
            foreach ($observedId in @($sample.ownedPids)) {
                if ($observedId -ne $owned.pid) { $observedId }
            }
        }
    )
    [pscustomobject]@{
        ExitCode = $evidence.programExit
        StdoutBytes = [IO.File]::ReadAllBytes((Join-Path $captureDirectory 'command.stdout'))
        StderrBytes = [IO.File]::ReadAllBytes((Join-Path $captureDirectory 'command.stderr'))
        RootProcessId = $owned.pid
        DescendantProcessIds = @($observedDescendants | Sort-Object -Unique)
        OrphanProcessIds = @()
    }
}
function Save-Capture([string]$Directory, [string]$Stem, $Capture) {
    [IO.File]::WriteAllBytes((Join-Path $Directory "$Stem.stdout.txt"), $Capture.StdoutBytes)
    [IO.File]::WriteAllBytes((Join-Path $Directory "$Stem.stderr.txt"), $Capture.StderrBytes)
}
function Add-ProcessEvidence($Capture, [System.Collections.IDictionary]$Item) {
    $Item.rootProcessIds += $Capture.RootProcessId
    $Item.descendantProcessIds += @($Capture.DescendantProcessIds)
    $Item.orphanProcessIds += @($Capture.OrphanProcessIds)
}

function Get-MatrixAliasSource($Case, $Definitions, $ExpectedFiles) {
    if ($Case.id -cne 'boundary-session-id-no-reuse') { return $null }
    $sourceId = 'boundary-close-busy-owner-return'
    $definition = @($Definitions | Where-Object id -CEQ $sourceId)
    if ($definition.Count -ne 1) { throw 'ASYNC_MATRIX_ALIAS_SOURCE_MISSING' }
    $left = [ordered]@{}; $right = [ordered]@{}
    foreach ($property in @($Case.PSObject.Properties | Where-Object Name -CNE 'id' | Sort-Object Name)) { $left[$property.Name] = $property.Value }
    foreach ($property in @($definition[0].PSObject.Properties | Where-Object Name -CNE 'id' | Sort-Object Name)) { $right[$property.Name] = $property.Value }
    if ($Case.expectation -cne 'exact-stdout' -or
        ($left | ConvertTo-Json -Depth 16 -Compress) -cne ($right | ConvertTo-Json -Depth 16 -Compress) -or
        $ExpectedFiles[$Case.id] -cne $ExpectedFiles[$sourceId]) { throw 'ASYNC_MATRIX_ALIAS_CONTRACT_MISMATCH' }
    return $sourceId
}
function Copy-MatrixAlias($Source, $Case, [string]$SourceId, [double]$ElapsedMilliseconds) {
    if ($Source.id -cne $SourceId -or -not $Source.passed -or $Source.compileExit -ne 0 -or
        -not $Source.nativeExact -or $Source.nativeExit -ne 0 -or $Source.llvmAsExit -ne 0 -or $Source.v004Exit -ne 0 -or
        @($Source.rootProcessIds).Count -eq 0 -or @($Source.orphanProcessIds).Count -ne 0) { throw 'ASYNC_MATRIX_ALIAS_SOURCE_NOT_VERIFIED' }
    $copy = ($Source | ConvertTo-Json -Depth 16) | ConvertFrom-Json -AsHashtable
    $copy.id = $Case.id; $copy.reusedFrom = $SourceId
    $copy.wholeCaseElapsedMilliseconds = $ElapsedMilliseconds
    return $copy
}
function Get-NativeMatrixArguments($Case, [string[]]$RegularArguments, [string]$Stdlib, [string]$Source) {
    if ($Case.id -ceq 'browser-async-actionable-rejection') { return @('wasm-stdlib', $Stdlib, $Source) }
    return @($RegularArguments + @('--stdlib', $Stdlib))
}
function Test-MatrixNativeBrowserRejection($Capture, [byte[]]$Expected) {
    $Capture.ExitCode -eq 1 -and $Capture.StderrBytes.Length -eq 0 -and
        (BytesEqual $Capture.StdoutBytes $Expected)
}
function Confirm-MatrixSchemaControls($Record, [string]$SchemaPath) {
    if ($Record.status -cne 'passed' -or -not (($Record | ConvertTo-Json -Depth 16) | Test-Json -SchemaFile $SchemaPath -ErrorAction SilentlyContinue)) { throw 'ASYNC_MATRIX_SCHEMA_POSITIVE_REQUIRED' }
    $negativeRejected = 0
    $mutations = @(
        { param($r) $r.cases = @($r.cases | Select-Object -First 12) },
        { param($r) $r.cases[1].id = $r.cases[0].id },
        { param($r) $r.completed = 12 },
        { param($r) $r.cases[0].passed = $false },
        { param($r) $r.orphanProcessIds = @(99999) },
        { param($r) $r.compilerDrift = $true },
        { param($r) $r.failureIds = @('FORGED_SUCCESS') },
        { param($r) $r.rootProcessIds = @() },
        { param($r) $r.cases[0].rootProcessIds = @() }
    )
    foreach ($mutate in $mutations) {
        $negative = (($Record | ConvertTo-Json -Depth 16) | ConvertFrom-Json)
        & $mutate $negative
        if (-not (($negative | ConvertTo-Json -Depth 16) | Test-Json -SchemaFile $SchemaPath -ErrorAction SilentlyContinue)) { $negativeRejected++ }
    }
    $Record.schemaControls.negativeRejected = $negativeRejected
    if ($negativeRejected -ne $Record.schemaControls.negativeTotal) { throw 'managed matrix schema accepted a negative control' }
    return $negativeRejected
}
function Assert-MatrixCompilerImage([string]$Path, [bool]$NativeImage) {
    $stream = [IO.File]::OpenRead($Path)
    try {
        $pe = [Reflection.PortableExecutable.PEReader]::new($stream)
        try { if ($pe.HasMetadata -ne (-not $NativeImage)) { throw 'ASYNC_MATRIX_COMPILER_IMAGE_KIND' } }
        finally { $pe.Dispose() }
    } finally { $stream.Dispose() }
    if (-not $NativeImage -and ([IO.Path]::GetExtension($Path) -cne '.dll' -or
        [Reflection.AssemblyName]::GetAssemblyName($Path).Name -cne 'Sollang.Compiler')) { throw 'ASYNC_MATRIX_MANAGED_DLL_REQUIRED' }
}
Assert-MatrixCompilerImage $Compiler ([bool]$Native)

if ($cases.Count -ne 13 -or @($cases.id | Sort-Object -Unique).Count -ne 13) { throw 'managed observability matrix identity drifted' }
foreach ($case in $cases) {
    $expectedExit = if ($case.expectation -ceq 'compiler-rejected') { 1 } else { 0 }
    if ($case.expectedBuildExit -ne $expectedExit) { throw "managed observability exit contract mismatch: $($case.id)" }
    $null = Get-MatrixAliasSource $case $cases $expectedById
}
$paths = @{ processBridge=$processBridge; processPython=$processPython; processSupervisor=(Join-Path $PSScriptRoot 'verification_execution.py'); compiler=$Compiler; contract=$contractPath; schema=$schemaPath; verifier=$PSCommandPath; closure=$closurePath; auditShim=$auditShim; llvmAs=$llvmAs; clang=$clang }
$paths.allocationInstrumenter = Join-Path $root 'scripts/verification_llvm_allocation.py'
if ($Native) {
    $browserExpectation = if ($BrowserDiagnosticFormat -ceq 'v05-cli') {
        'browser-async-cli-rejection.expected.txt'
    } else {
        'browser-async-rejection.expected.txt'
    }
    $paths.nativeBrowserExpected = Join-Path $root "scripts/probes/async-task-observability/$browserExpectation"
} elseif ($PSBoundParameters.ContainsKey('BrowserDiagnosticFormat')) {
    throw 'ASYNC_MATRIX_BROWSER_DIAGNOSTIC_FORMAT_REQUIRES_NATIVE'
}
if ($ControlledSnapshotClock) { $paths.clockInstrumenter = Join-Path $root 'scripts/verification_async_clock.py' }
if ($CompilerInputRoot) { $paths.compilerInputSolutionMarker = $solutionMarker }
foreach ($file in Get-ChildItem -LiteralPath $stdlib -Filter '*.slg' -Recurse -File) { $paths['stdlib:' + [IO.Path]::GetRelativePath($inputRoot, $file.FullName)] = $file.FullName }
if ($Native) {
    if ([string]::IsNullOrWhiteSpace($ManagedResult) -or [string]::IsNullOrWhiteSpace($SourceComparison)) { throw 'ASYNC_MATRIX_NATIVE_REQUIRES_MANAGED_AND_SOURCE_PROOF' }
    $ManagedResult = (Resolve-Path -LiteralPath $ManagedResult).Path
    $SourceComparison = (Resolve-Path -LiteralPath $SourceComparison).Path
    $managed = Get-Content -LiteralPath $ManagedResult -Raw | ConvertFrom-Json
    $comparison = Get-Content -LiteralPath $SourceComparison -Raw | ConvertFrom-Json
    if (-not ((Get-Content -LiteralPath $ManagedResult -Raw) | Test-Json -SchemaFile $schemaPath -ErrorAction SilentlyContinue)) { throw 'ASYNC_MATRIX_NATIVE_MANAGED_SCHEMA_INVALID' }
    if ($managed.status -cne 'passed' -or $managed.completed -ne 13 -or $managed.total -ne 13 -or
        $managed.scope -cne 'async-task-observability-managed-matrix' -or $managed.compilerDrift -or $managed.inputDrift -or
        @($managed.cases).Count -ne 13 -or @($managed.cases | Where-Object { -not $_.passed }).Count -ne 0 -or
        -not $managed.schemaControls.positiveAccepted -or $managed.schemaControls.negativeRejected -ne 9 -or
        @($managed.orphanProcessIds).Count -ne 0 -or $comparison.status -cne 'compared-before-slg-edit') { throw 'ASYNC_MATRIX_NATIVE_MANAGED_PROOF_INCOMPLETE' }
    if ((Hash $managed.compilerPath) -cne $managed.compilerSha256End) { throw 'ASYNC_MATRIX_NATIVE_MANAGED_COMPILER_DRIFT' }
    $paths.managedResult = $ManagedResult; $paths.sourceComparison = $SourceComparison
    $paths.managedCompiler = $managed.compilerPath
} elseif (-not [string]::IsNullOrWhiteSpace($ManagedResult) -or -not [string]::IsNullOrWhiteSpace($SourceComparison)) { throw 'ASYNC_MATRIX_MANAGED_HAS_NATIVE_ARGUMENTS' }
if (-not $Native) {
    foreach ($file in Get-ChildItem -LiteralPath (Split-Path -Parent $Compiler) -File | Where-Object Extension -In @('.dll','.json')) { $paths['runtime:' + $file.Name] = $file.FullName }
}
foreach ($case in $cases) {
    $paths["source:$($case.id)"] = Join-Path $inputRoot $case.source
    if ($expectedById.ContainsKey($case.id)) {
        $paths["expected:$($case.id)"] = Join-Path $root ('scripts/probes/async-task-observability/' + $expectedById[$case.id])
    }
}
foreach ($path in $paths.Values) { if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "missing managed matrix input: $path" } }
$startHashes = HashMap $paths
if ($startHashes.compiler -cne $ExpectedCompilerSha256) { throw "compiler hash mismatch: expected=$ExpectedCompilerSha256 actual=$($startHashes.compiler)" }
if ($Native) {
    # Producer verifier/schema hashes describe the preserved successful C# run.
    # Revalidate its schema; require unchanged compiler, runtime, sources, oracles
    # and execution dependencies without rerunning completed C# cases.
    foreach ($property in $managed.inputHashesStart.PSObject.Properties) {
        if ($property.Name.StartsWith('runtime:', [StringComparison]::Ordinal)) {
            $runtimePath = Join-Path (Split-Path -Parent $managed.compilerPath) $property.Name.Substring(8)
            if ((Hash $runtimePath) -cne $property.Value) { throw 'ASYNC_MATRIX_NATIVE_MANAGED_RUNTIME_DRIFT' }
            $paths['managed:' + $property.Name] = $runtimePath
        } elseif ($property.Name -notin @('compiler', 'verifier', 'schema') -and $startHashes.Contains($property.Name) -and $startHashes[$property.Name] -cne $property.Value) { throw 'ASYNC_MATRIX_NATIVE_MANAGED_INPUT_DRIFT' }
    }
    $startHashes = HashMap $paths
}

if ($ValidateInputsOnly) {
    if (Test-Path -LiteralPath (Join-Path $OutputDirectory 'result.json')) {
        throw 'Input validation requires an output directory without a prior execution result'
    }
    $endHashes = HashMap $paths
    if (-not (MapsEqual $startHashes $endHashes)) { throw 'Managed matrix inputs changed during preflight' }
    $preflight = [ordered]@{
        schemaVersion=1; status='validated-inputs'; scope=('async-task-observability-' + $compilerKind + '-matrix-inputs')
        executionMode='inputs-only'; completed=0; total=$cases.Count; validatedInputs=$cases.Count
        compilerPath=$Compiler; expectedCompilerSha256=$ExpectedCompilerSha256
        inputHashesStart=$startHashes; inputHashesEnd=$endHashes; inputDrift=$false
        executedCases=@(); rootProcessIds=@(); descendantProcessIds=@(); orphanProcessIds=@()
    }
    $preflightPath = Join-Path $OutputDirectory 'preflight.json'
    $preflight | ConvertTo-Json -Depth 16 | Set-Content -LiteralPath $preflightPath -Encoding utf8
    Write-Host "[async task observability $compilerKind matrix inputs] VALIDATED $($cases.Count); executed 0/$($cases.Count); $preflightPath"
    return
}


$record = [ordered]@{
    schemaVersion=1; status='running'; scope=('async-task-observability-' + $compilerKind + '-matrix'); compilerKind=$compilerKind
    compilerPath=$Compiler; expectedCompilerSha256=$ExpectedCompilerSha256
    compilerSha256Start=$startHashes.compiler; compilerSha256End=$startHashes.compiler; compilerDrift=$false
    inputHashesStart=$startHashes; inputHashesEnd=$startHashes; inputDrift=$false
    completed=0; total=13; cases=@(); failureIds=@(); rootProcessIds=@(); descendantProcessIds=@(); orphanProcessIds=@()
    maximumCaseMilliseconds=180000
    schemaControls=[ordered]@{ positiveAccepted=$false; negativeRejected=0; negativeTotal=9 }
    executedUniqueCases=0; reusedExecutions=0
}
if ($Native) { $record.maximumAggregateMilliseconds = 900000; $record.managedResultSha256 = Hash $ManagedResult }
$resultPath = Join-Path $OutputDirectory 'result.json'
function Save-MatrixResult {
    [IO.File]::WriteAllText($resultPath, (($record | ConvertTo-Json -Depth 16) + "`n"), [Text.UTF8Encoding]::new($false))
}
Save-MatrixResult
$failureId = 'ASYNC_TASK_OBSERVABILITY_' + $compilerKind.ToUpperInvariant() + '_MATRIX_PREFLIGHT_FAILED'
$script:aggregateStopwatch = [Diagnostics.Stopwatch]::StartNew()
try {
    foreach ($case in $cases) {
        $script:caseStopwatch = [Diagnostics.Stopwatch]::StartNew()
        $item = [ordered]@{
            id=$case.id; class=$case.class; target=if($case.id -ceq 'browser-async-actionable-rejection'){'wasm32-browser'}else{'windows-x64'}
            expectation=$case.expectation; sourceSha256=Hash $paths["source:$($case.id)"]
            compileExit=0; warningCount=0; noteCount=0; diagnosticMatched=$null; nativeExit=$null; nativeExact=$null
            llvmAsExit=$null; v004Exit=$null; allocationParity=$null; passed=$true
            rootProcessIds=@(); descendantProcessIds=@(); orphanProcessIds=@()
        }
        if (-not $ValidateInputsOnly) {
            $aggregateElapsed = if ($Native) { $script:aggregateStopwatch.Elapsed.TotalMilliseconds } else { 0 }
            $null = Get-RemainingCaseSeconds $script:caseStopwatch.Elapsed.TotalMilliseconds ([bool]$Native) $aggregateElapsed
            $aliasSource = Get-MatrixAliasSource $case $cases $expectedById
            if ($null -ne $aliasSource) {
                $sourceRows = @($record.cases | Where-Object id -CEQ $aliasSource)
                if ($sourceRows.Count -ne 1 -or $sourceRows[0].sourceSha256 -cne $item.sourceSha256) { throw 'ASYNC_MATRIX_ALIAS_SOURCE_DRIFT' }
                $item = Copy-MatrixAlias $sourceRows[0] $case $aliasSource $script:caseStopwatch.Elapsed.TotalMilliseconds
                $record.cases += [pscustomobject]$item; $record.completed++; $record.reusedExecutions++
                Save-MatrixResult
                continue
            }
            $caseDirectory = Join-Path $OutputDirectory $case.id
            [IO.Directory]::CreateDirectory($caseDirectory) | Out-Null
            $outputName = if ($item.target -ceq 'wasm32-browser') { 'probe.wasm' } else { 'probe.exe' }
            $nativePath = Join-Path $caseDirectory $outputName
            $compileArguments = @('build', $paths["source:$($case.id)"], '-o', $nativePath, '--target', $item.target, '--llvm', $llvmRoot, '-O0', '--keep-temps')
            if ($Native) {
                $nativeArguments = Get-NativeMatrixArguments $case $compileArguments $stdlib $paths["source:$($case.id)"]
                $compile = Run $Compiler $nativeArguments "$($case.id) compile"
            }
            else { $compile = Run 'dotnet' @(@($Compiler) + $compileArguments) "$($case.id) compile" }
            $record.executedUniqueCases++
            Save-Capture $caseDirectory 'compile' $compile
            Add-ProcessEvidence $compile $item
            $item.compileExit = $compile.ExitCode
            $diagnostics = [Text.Encoding]::UTF8.GetString($compile.StdoutBytes + $compile.StderrBytes)
            $item.warningCount = [regex]::Matches($diagnostics, '(?im)\bwarning\b').Count
            $item.noteCount = [regex]::Matches($diagnostics, '(?im)\bnote\b').Count
            if ($case.expectation -ceq 'compiler-rejected') {
                $failureId = ('ASYNC_TASK_OBSERVABILITY_' + $case.id.Replace('-', '_').ToUpperInvariant() + '_REJECTION_FAILED')
                $item.diagnosticMatched = $diagnosticById.ContainsKey($case.id) -and $diagnostics.Contains($diagnosticById[$case.id], [StringComparison]::Ordinal)
                if ($compile.ExitCode -ne $case.expectedBuildExit -or -not $item.diagnosticMatched -or (Test-Path -LiteralPath $nativePath)) { throw "$($case.id) did not fail closed with its actionable diagnostic" }
                if ($Native -and $case.id -ceq 'browser-async-actionable-rejection') {
                    $item.diagnosticMatched = Test-MatrixNativeBrowserRejection $compile ([IO.File]::ReadAllBytes($paths.nativeBrowserExpected))
                    if (-not $item.diagnosticMatched) { throw 'ASYNC_MATRIX_NATIVE_BROWSER_ORIGINAL_STREAM_MISMATCH' }
                } elseif ($Native) {
                    $baseline = Join-Path (Split-Path -Parent $ManagedResult) ($case.id + '/compile.stderr.txt')
                    if (-not (BytesEqual $compile.StderrBytes ([IO.File]::ReadAllBytes($baseline)))) { throw 'ASYNC_MATRIX_NATIVE_DIAGNOSTIC_DIFFERS_FROM_MANAGED' }
                }
            } else {
                $failureId = ('ASYNC_TASK_OBSERVABILITY_' + $case.id.Replace('-', '_').ToUpperInvariant() + '_EXECUTION_FAILED')
                if ($compile.ExitCode -ne 0 -or $compile.StderrBytes.Length -ne 0 -or $item.warningCount -ne 0 -or $item.noteCount -ne 0) { throw "$($case.id) compile failed or emitted diagnostics" }
                # NativeOutputTransaction publishes retained LLVM beside the product.
                # Select that exact product's IR, never an arbitrary temporary unit.
                $ll = $nativePath + '.ll'
                if (-not (Test-Path -LiteralPath $ll -PathType Leaf)) { throw "$($case.id) emitted no LLVM" }
                $nativeRun = Run $nativePath @() "$($case.id) native"
                Save-Capture $caseDirectory 'native' $nativeRun
                Add-ProcessEvidence $nativeRun $item
                $item.nativeExit = $nativeRun.ExitCode
                $item.nativeExact = $nativeRun.ExitCode -eq 0 -and $nativeRun.StderrBytes.Length -eq 0 -and (BytesEqual $nativeRun.StdoutBytes ([IO.File]::ReadAllBytes($paths["expected:$($case.id)"])) )
                $deferredClockMismatch = -not $item.nativeExact -and (Test-DeferredClockMismatch $case.id ([bool]$ControlledSnapshotClock) $nativeRun)
                if (-not $item.nativeExact -and -not $deferredClockMismatch) { throw "$($case.id) native raw-byte mismatch" }
                $bc = Join-Path $caseDirectory 'probe.bc'
                $assembled = Run $llvmAs @($ll, '-o', $bc) "$($case.id) llvm-as"
                $closed = Run $matrixShell @('-NoProfile', '-File', $closurePath, '-LlvmPath', $ll) "$($case.id) V004"
                Save-Capture $caseDirectory 'llvm-as' $assembled
                Save-Capture $caseDirectory 'v004' $closed
                Add-ProcessEvidence $assembled $item
                Add-ProcessEvidence $closed $item
                $item.llvmAsExit = $assembled.ExitCode
                $item.v004Exit = $closed.ExitCode
                if ($assembled.ExitCode -ne 0 -or $assembled.StdoutBytes.Length -ne 0 -or $assembled.StderrBytes.Length -ne 0 -or $closed.ExitCode -ne 0 -or $closed.StderrBytes.Length -ne 0) { throw "$($case.id) LLVM verification failed" }
                if ($ControlledSnapshotClock -and $case.id -ceq 'normal-parent-child-states') {
                    $controlledLl = Join-Path $caseDirectory 'probe.controlled.ll'
                    $controlledExe = Join-Path $caseDirectory 'probe.controlled.exe'
                    $clockSteps = @(
                        @{File=$processPython; Arguments=@($paths.clockInstrumenter, '--input', $ll, '--output', $controlledLl, '--checkpoint', 'probes.async_task_observability.parent_child_states.printSnapshot', '--release-after', '4', '--base-millis', '1000', '--delay-millis', '5')}
                        @{File=$clang; Arguments=@('-Wno-override-module', $controlledLl, '-O0', '-o', $controlledExe, '-lws2_32', '-lshell32', '-lbcrypt', '-lole32')}
                        @{File=$llvmAs; Arguments=@($controlledLl, '-o', (Join-Path $caseDirectory 'probe.controlled.bc'))}
                        @{File=$matrixShell; Arguments=@('-NoProfile', '-File', $closurePath, '-LlvmPath', $controlledLl)}
                        @{File=$controlledExe; Arguments=@()}
                    )
                    for ($clockIndex = 0; $clockIndex -lt $clockSteps.Count; $clockIndex++) {
                        $capture = Run $clockSteps[$clockIndex].File $clockSteps[$clockIndex].Arguments "controlled clock step $clockIndex"
                        Save-Capture $caseDirectory "controlled-$clockIndex" $capture
                        Add-ProcessEvidence $capture $item
                        if ($capture.ExitCode -ne 0 -or $capture.StderrBytes.Length -ne 0) { throw 'ASYNC_MATRIX_CONTROLLED_CLOCK_FAILED' }
                    }
                    $item.controlledClockExact = BytesEqual $capture.StdoutBytes ([IO.File]::ReadAllBytes($paths["expected:$($case.id)"]))
                    if (-not $item.controlledClockExact) { throw 'ASYNC_MATRIX_CONTROLLED_CLOCK_OUTPUT_MISMATCH' }
                    $item.claimsOriginalRealClockPassed = [bool]$item.nativeExact
                }
                if ($deferredClockMismatch) {
                    $item.passed = $false
                    $item.originalClockMismatch = $true
                    $record.failureIds += 'ASYNC_MATRIX_ORIGINAL_CLOCK_OUTPUT_MISMATCH'
                    $record.failure = 'Original real-clock snapshot differs; controlled-clock result is additional evidence only'
                }
                if ($case.id -ceq 'production-off-zero-overhead') {
                    $llvmText = [IO.File]::ReadAllText($ll)
                    $layout = [string]$contract.productionOffGate.taskControlLlvmType
                    $reservation = "%control = call ptr @sollang_alloc(i64 $($contract.productionOffGate.taskControlBytes))"
                    if (-not $llvmText.Contains($layout, [StringComparison]::Ordinal) -or
                        -not $llvmText.Contains($reservation, [StringComparison]::Ordinal) -or
                        [regex]::Matches($llvmText, '(?i)sollang_diagnostic_|diagnostic_session|diagnostic_header').Count -ne 0) { throw 'production-off layout or symbol parity failed' }
                    $auditLl = Join-Path $caseDirectory 'probe.audit.ll'
                    $instrumentCode = 'import sys;from pathlib import Path;sys.path.insert(0,str(Path(sys.argv[1])/"scripts"));from verification_llvm_allocation import instrument_owned_allocation_audit;Path(sys.argv[3]).write_text(instrument_owned_allocation_audit(Path(sys.argv[2]).read_text(encoding="utf-8-sig")),encoding="utf-8")'
                    $instrumented = Run $processPython @('-c', $instrumentCode, $root, $ll, $auditLl) 'production-off allocation instrumentation'
                    Add-ProcessEvidence $instrumented $item
                    if ($instrumented.ExitCode -ne 0 -or $instrumented.StderrBytes.Length -ne 0) { throw 'production-off allocation instrumentation failed' }
                    $auditExe = Join-Path $caseDirectory 'probe.audit.exe'
                    $auditLink = Run $clang @('-Wno-override-module', '-DEXPECTED_ALLOCATIONS=2', $auditLl, $auditShim, '-O1', '-o', $auditExe, '-lws2_32', '-lshell32', '-lbcrypt', '-lole32') 'production-off audit link'
                    $audit = Run $auditExe @() 'production-off allocation audit'
                    Save-Capture $caseDirectory 'audit-link' $auditLink
                    Save-Capture $caseDirectory 'audit' $audit
                    Add-ProcessEvidence $auditLink $item
                    Add-ProcessEvidence $audit $item
                    $auditOutput = [Text.Encoding]::UTF8.GetString($audit.StdoutBytes)
                    $item.allocationParity = $auditLink.ExitCode -eq 0 -and $auditLink.StdoutBytes.Length -eq 0 -and $auditLink.StderrBytes.Length -eq 0 -and $audit.ExitCode -eq 0 -and $audit.StderrBytes.Length -eq 0 -and $auditOutput.Contains('allocations=2,releases=2', [StringComparison]::Ordinal)
                    if (-not $item.allocationParity) { throw 'production-off allocation parity failed' }
                }
            }
            $item.rootProcessIds = @($item.rootProcessIds | Sort-Object -Unique)
            $item.descendantProcessIds = @($item.descendantProcessIds | Sort-Object -Unique)
            $item.orphanProcessIds = @($item.orphanProcessIds | Sort-Object -Unique)
            if ($item.orphanProcessIds.Count -ne 0) { throw "$($case.id) left live descendants" }
        }
        $item.wholeCaseElapsedMilliseconds = $script:caseStopwatch.Elapsed.TotalMilliseconds
        if ($item.wholeCaseElapsedMilliseconds -gt $record.maximumCaseMilliseconds) {
            throw 'ASYNC_TASK_OBSERVABILITY_CASE_BUDGET_EXHAUSTED'
        }
        $script:caseStopwatch.Stop()
        $record.cases += [pscustomobject]$item
        if ($item.passed) { $record.completed++ }
        Save-MatrixResult
    }
    $record.status = if ($record.failureIds.Count -eq 0) { 'passed' } else { 'failed' }
} catch {
    $record.status = 'failed'
    if ($_.Exception.Message -in @('ASYNC_TASK_OBSERVABILITY_CASE_BUDGET_EXHAUSTED', 'ASYNC_TASK_OBSERVABILITY_CASE_CONTEXT_REQUIRED')) {
        $failureId = $_.Exception.Message
    }
    $record.failureIds = @($failureId)
    $record.failure = $_.Exception.Message
} finally {
    $record.compilerSha256End = Hash $Compiler
    $record.compilerDrift = $record.compilerSha256Start -cne $record.compilerSha256End
    $record.inputHashesEnd = HashMap $paths
    $record.inputDrift = -not (MapsEqual $record.inputHashesStart $record.inputHashesEnd)
    $allRootProcessIds = @()
    $allDescendantProcessIds = @()
    $allOrphanProcessIds = @()
    foreach ($caseRecord in $record.cases) {
        $allRootProcessIds += @($caseRecord.rootProcessIds)
        $allDescendantProcessIds += @($caseRecord.descendantProcessIds)
        $allOrphanProcessIds += @($caseRecord.orphanProcessIds)
    }
    $record.rootProcessIds = @($allRootProcessIds | Sort-Object -Unique)
    $record.descendantProcessIds = @($allDescendantProcessIds | Sort-Object -Unique)
    $record.orphanProcessIds = @($allOrphanProcessIds | Sort-Object -Unique)
    if (($record.compilerDrift -or $record.inputDrift) -and $record.failureIds.Count -eq 0) {
        $record.status='failed'; $record.failureIds=@('ASYNC_TASK_OBSERVABILITY_MANAGED_MATRIX_INPUT_DRIFT'); $record.failure='managed matrix inputs drifted'
    }
}

[IO.File]::WriteAllText($resultPath, (($record | ConvertTo-Json -Depth 16) + "`n"), [Text.UTF8Encoding]::new($false))
$record.schemaControls.positiveAccepted = $true
if ($record.status -eq 'passed') { $record.schemaControls.negativeRejected = $record.schemaControls.negativeTotal }
$record.schemaControls.positiveAccepted = (($record | ConvertTo-Json -Depth 16) | Test-Json -SchemaFile $schemaPath -ErrorAction SilentlyContinue)
if (-not $record.schemaControls.positiveAccepted) { throw 'managed matrix schema rejected the positive record' }
if ($record.status -ne 'passed') {
    [IO.File]::WriteAllText($resultPath, (($record | ConvertTo-Json -Depth 16) + "`n"), [Text.UTF8Encoding]::new($false))
    throw $record.failure
}
$negativeRejected = Confirm-MatrixSchemaControls $record $schemaPath
[IO.File]::WriteAllText($resultPath, (($record | ConvertTo-Json -Depth 16) + "`n"), [Text.UTF8Encoding]::new($false))
Write-Host "[async task observability $compilerKind matrix] PASS 13/13; executed $($record.executedUniqueCases); reused $($record.reusedExecutions); schema positive1/1 negative$negativeRejected/$($record.schemaControls.negativeTotal); $resultPath"
