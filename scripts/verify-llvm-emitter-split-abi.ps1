[CmdletBinding()]
param(
    [string]$OutputDirectory = '',
    [string]$Compiler = ''
)

$ErrorActionPreference = "Stop"
function Test-UnreferencedSplitHelper {
    param([string]$Name, [string]$LlvmName, [string]$SourceText, [string]$LlvmText)
    return [regex]::Matches($SourceText, '\b' + [regex]::Escape($Name) + '\b').Count -eq 1 -and
        -not [regex]::IsMatch($LlvmText, '@' + [regex]::Escape($LlvmName) + '\b')
}
function Get-SplitContextStateParameters {
    param([string[]]$Parameters, [ValidateRange(0, 64)][int]$FollowingParameters)
    if ($Parameters.Count -lt 2 + $FollowingParameters) { throw 'Split ABI parameter inventory is incomplete.' }
    return @($Parameters[$Parameters.Count - 2 - $FollowingParameters], $Parameters[$Parameters.Count - 1 - $FollowingParameters])
}
function Get-SplitContextMaterializations {
    param([string]$LlvmText)
    $entry = [regex]::Match($LlvmText, '(?ms)^define [^\r\n]*@sollang_fn_sollang_compiler_llvm_text_emitCheckedProduct\([^\r\n]*\)[^{]*\{(?<body>.*?)^\}')
    if (-not $entry.Success) { throw 'Generated LLVM omits the checked product entry.' }
    $body = $entry.Groups['body'].Value
    $calls = [regex]::Matches($body, '(?m)^\s*call [^\r\n]*@sollang_fn_sollang_compiler_llvm_text_emitPrepared(?<target>Windows|Linux|Wasm)ContextWithUnitStream\((?<arguments>[^\r\n]*)\)')
    $targets = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
    $owners = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
    foreach ($call in $calls) {
        [void]$targets.Add($call.Groups['target'].Value)
        $arguments = @($call.Groups['arguments'].Value.Split(',') | ForEach-Object { $_.Trim() })
        $pointers = @(Get-SplitContextStateParameters -Parameters $arguments -FollowingParameters 2)
        if ($pointers[0] -notmatch '^ptr (?<owner>%[A-Za-z0-9_]+)$') { throw 'Entry context argument is not a pointer.' }
        [void]$owners.Add($Matches.owner)
    }
    if ($targets.Count -ne 3 -or $owners.Count -ne 1) {
        throw 'Windows, Linux, and Wasm must borrow the same checked-product context owner.'
    }
    $owner = [regex]::Escape(@($owners)[0])
    $allocations = [regex]::Matches($body, '(?m)^\s*(?<pointer>' + $owner + ') = alloca (?<type>%sollang\.struct\.[0-9]+), align [0-9]+\r?$')
    if ($allocations.Count -ne 1) { throw 'Entry context must have exactly one owner in its own function.' }
    $allocations[0]
}
function Get-SplitStatefulParameters {
    param([string]$RepoRoot)
    $fragmentPaths = @(
        "selfhost/llvm/text/entry_expressions.slg"
        "selfhost/llvm/text/core_prepare.slg"
        "selfhost/llvm/text/core_calls.slg"
        "selfhost/llvm/text/call_arguments.slg"
        "selfhost/llvm/text/ownership.slg"
        "selfhost/llvm/text/platform_io.slg"
        "selfhost/llvm/text/containers.slg"
        "selfhost/llvm/text/container_control.slg"
        "selfhost/llvm/text/control.slg"
        "selfhost/llvm/text/control_regions.slg"
        "selfhost/llvm/text/control_region_expressions.slg"
        "selfhost/llvm/text/functions.slg"
        "selfhost/llvm/text/function_expressions.slg"
        "selfhost/llvm/text/function_calls.slg"
        "selfhost/llvm/text/function_returns.slg"
    )
    $declarationPattern = [regex]::new(
        '(?m)^([A-Za-z_][A-Za-z0-9_]*)[^\r\n{]*context: ref emitterContext\.EmitContext, state: ref CoreEmitterState[^\r\n{]*\{')
    $helperTrailingParameters = [Collections.Generic.Dictionary[string, int]]::new([StringComparer]::Ordinal)
    foreach ($relativePath in $fragmentPaths) {
        $source = [IO.File]::ReadAllText((Join-Path $repoRoot $relativePath))
        foreach ($match in $declarationPattern.Matches($source)) {
            $suffix = [regex]::Match($match.Value, 'state: ref CoreEmitterState(?<following>.*?) ->')
            if (-not $suffix.Success -or $suffix.Groups['following'].Value -notmatch '^(?:, [A-Za-z_][A-Za-z0-9_]*: Int)*$') {
                throw "Unsupported split helper parameter suffix: $($match.Value)"
            }
            $name = $match.Groups[1].Value
            $trailing = [regex]::Matches($suffix.Groups['following'].Value, ', ').Count
            if (-not $helperTrailingParameters.TryAdd($name, $trailing)) {
                throw "Duplicate stateful split declaration '$name'."
            }
        }
    }
    return $helperTrailingParameters
}

function Assert-SplitStatefulInventory {
    param([string[]]$HelperNames)
    if ($HelperNames.Count -ne 626) {
        throw "Expected 626 stateful split declarations, found $($HelperNames.Count). Update the ABI gate with the intentional split."
    }
    $requiredStatefulHelpers = @(
        "asyncPointHasSlot"
        "bindingFixedStorageCopyTypeId"
        "borrowedFixedStructReturnNeedsCopy"
        "directCopyableFixedStructType"
        "fixedStructCopyState"
        "regionCandidateReady"
        "boundedDictionaryEntriesNeedDrop"
        "emitIndexTemporaryDrop"
        "emitStoredValueDrop"
        "prepareMutableBindingRoots"
        "projectRegionStatement"
        "requiresOwnedDropCall"
        "resolveMutableBindingRoot"
        "storedValueNeedsDrop"
        "emitBorrowedFixedStructReturnCopy"
        "emitDirectNumericConversion"
        "emitFixedArrayStorageCopy"
        "emitReferenceTemporaryRootStore"
        "emitReturnParameterDrops"
        "emitSubjectWhenWithSubjectDomain"
        "enumArmVariantCarriesPayload"
        "fixedResultBranchRegion"
        "partialMoveDescendsField"
        "projectedEnumMatchPathMatchesDropTask"
        "boundedIntrinsicDictionaryTypeId"
        "emitAsyncFileScalarCall"
        "usesReachableAsyncFileRuntime"
        "usesReachableAsyncRuntime"
        "emitBoundedDictionaryIndexAssignment"
        "emitBoundedDictionaryPut"
        "emitBoundedDictionaryTake"
        "emitCancelTaskValue"
        "emitCompletedFileRead"
        "emitDeferredBoolTextRoot"
        "emitWhilePathText"
        "isImportedLibraryFunction"
        "targetsImportedLibraryFunction"
        "emitNativeTargetLoad"
        "writeResolvedCallTarget"
        "emitImportedLibraryGlobals"
        "isNativePathStyleCall"
        "emitNativePathStyleValue"
        "emitAwaitTaskValue"
        "emitDurationSleepTask"
        "emitAsyncFunction"
        "workerTryParallelResultType"
        "emitExchange"
    )
    foreach ($requiredStatefulHelper in $requiredStatefulHelpers) {
        if ($requiredStatefulHelper -cnotin $HelperNames) {
            throw "Stateful split helper '$requiredStatefulHelper' is missing from the pointer-ABI gate."
        }
    }
}

function Get-SplitReadonlyHelpers {
    param([string]$RepoRoot)
    $fragments = [ordered]@{
        'selfhost/llvm/emitter/diagnostics.slg' = 'emitter_diagnostics'
        'selfhost/llvm/text/foundation.slg' = 'text'
        'selfhost/llvm/text/text_literals.slg' = 'text'
        'selfhost/llvm/text/native_handles.slg' = 'text'
    }
    $declaration = [regex]::new(
        '(?m)^(?:public\s+)?([A-Za-z_][A-Za-z0-9_]*)\s+context: ref emitterContext\.EmitContext[^\r\n{]*\{')
    $helpers = foreach ($fragment in $fragments.GetEnumerator()) {
        $source = [IO.File]::ReadAllText((Join-Path $RepoRoot $fragment.Key))
        foreach ($match in $declaration.Matches($source)) {
            $name = $match.Groups[1].Value
            [pscustomobject]@{
                Name = $name
                LlvmName = "sollang_fn_sollang_compiler_llvm_$($fragment.Value)_$name"
            }
        }
    }
    $helpers | Sort-Object LlvmName -CaseSensitive -Unique
}

function Get-RequiredSplitReadonlyNames {
    param([string[]]$LlvmNames)
    if ($LlvmNames.Count -ne 235) {
        throw "Expected 235 readonly-context helpers, found $($LlvmNames.Count). Update the ABI gate with the intentional split."
    }
    $diagnostics = @(
        "boundedDictionaryInitializerDiagnostics"
        "comparisonCallFailed"
        "comparisonOperandDiagnosticCount"
        "expressionOperandDiagnosticCount"
        "comparisonOperandFailureAt"
        "dictionaryPutArgumentDiagnostics"
        "emitComparisonOperandDiagnostics"
        "emitExpressionOperandDiagnostics"
        "emitMissingCallParentheses"
        "emitUnresolvedMutableNameDiagnostics"
        "emitConsumedBindingReadDiagnostics"
        "isBlockingMappedIndexInterpolation"
        "isBlockingInvalidUnaryInterpolation"
        "usesMappedBytesRuntime"
        "arrayElementLayoutDiagnosticCount"
        "emitArrayElementLayoutDiagnostics"
        "libraryImportDiagnosticCount"
        "emitLibraryImportDiagnostics"
        "emitOpenImportAmbiguity"
    )
    $required = @(
        'sollang_fn_sollang_compiler_llvm_text_invalidInterpolationFlowTargetNode'
        foreach ($name in $diagnostics) { "sollang_fn_sollang_compiler_llvm_emitter_diagnostics_$name" }
    )
    foreach ($name in $required) {
        if ($name -cnotin $LlvmNames) {
            throw "Readonly split helper '$name' is missing from the pointer-ABI gate."
        }
    }
    return $required
}

function Test-SplitReadonlyContextPointer {
    param([string]$Parameters, [switch]$Call)
    # The five runtime arguments precede the explicit context receiver.
    # The first pointer belongs to stdin, even if the context is copied.
    $parts = $Parameters.Split(',', 7, [StringSplitOptions]::TrimEntries)
    if ($parts.Count -lt 6 -or
        ($parts[0..4] -join ', ') -cne 'ptr %stdin, ptr %stdout, ptr %written, ptr %read, ptr %ok_state') {
        return $false
    }
    if ($Call) {
        return $parts[5] -cmatch '^ptr %[A-Za-z0-9_]+$' -and $parts[5] -cnotin $parts[0..4]
    }
    return $parts[5] -ceq 'ptr %it'
}

$repoRoot = Split-Path -Parent $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($Compiler)) {
    $Compiler = Join-Path $repoRoot "src/Sollang.Compiler/bin/Release/net11.0/Sollang.Compiler.dll"
}
$Compiler = (Resolve-Path -LiteralPath $Compiler).Path
$manifest = Join-Path $repoRoot "tests/Sollang.ExampleTests/Fixtures/selfhost-sollangc-driver.sources.txt"
$outputRoot = if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    Join-Path $repoRoot ("artifacts/scratch/llvm-emitter-split-abi-" + [guid]::NewGuid().ToString('N'))
} else {
    [IO.Path]::GetFullPath($OutputDirectory)
}
if (-not [string]::IsNullOrWhiteSpace($OutputDirectory) -and
    (Test-Path -LiteralPath $outputRoot)) {
    throw "LLVM emitter split ABI output already exists: $outputRoot"
}
$output = Join-Path $outputRoot "generator.exe"
$llvm = "${output}.ll"

$sources = [IO.File]::ReadAllLines($manifest)
$sources[0] = "examples/regression/1195-selfhost-emitter-split-abi.slg"
$stdlibSources = @(Get-ChildItem -LiteralPath (Join-Path $repoRoot 'stdlib') -Recurse -File -Filter '*.slg' |
    ForEach-Object { $_.FullName })
& (Join-Path $PSScriptRoot 'verify-source-manifest-closure.ps1') -SourcePath (@($sources) + $stdlibSources)

$helperTrailingParameters = Get-SplitStatefulParameters -RepoRoot $repoRoot
$helperNames = @($helperTrailingParameters.Keys | Sort-Object -CaseSensitive)
Assert-SplitStatefulInventory -HelperNames $helperNames

$readonlyHelpers = @(Get-SplitReadonlyHelpers -RepoRoot $repoRoot)
$requiredReadonlyNames = @(Get-RequiredSplitReadonlyNames -LlvmNames $readonlyHelpers.LlvmName)
# Inventory and closure checks finish before the expensive compiler build.
$llvmHome = Join-Path $repoRoot '.tools/llvm-22.1.8'
if (-not (Test-Path -LiteralPath (Join-Path $llvmHome 'bin/clang.exe') -PathType Leaf)) {
    throw 'LLVM emitter split ABI pinned clang tool is missing.'
}
New-Item -ItemType Directory -Force $outputRoot | Out-Null
& dotnet $Compiler build @sources -o $output --keep-temps --llvm $llvmHome
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
if (-not (Test-Path -LiteralPath $llvm -PathType Leaf)) {
    throw "Emitter split ABI LLVM was not produced: $llvm"
}
$llvmText = [IO.File]::ReadAllText($llvm)
$llvmDefinitions = [Collections.Generic.Dictionary[string, object]]::new([StringComparer]::Ordinal)
foreach ($definition in [regex]::Matches($llvmText, '(?m)^define [^\r\n]*@(?<name>sollang_fn_sollang_compiler_\w+)\((?<parameters>[^)]*)\)')) {
    $llvmDefinitions.Add($definition.Groups['name'].Value, $definition)
}
$selfhostSourceText = [string]::Join("`n", @(Get-ChildItem -LiteralPath (Join-Path $repoRoot 'selfhost') -Recurse -File -Filter '*.slg' | ForEach-Object { [IO.File]::ReadAllText($_.FullName) }))
$unreferencedReadonlyHelpers = [Collections.Generic.List[string]]::new()
$readonlyCallees = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
foreach ($helper in $readonlyHelpers) {
    $helperName = $helper.Name
    $llvmName = $helper.LlvmName
    if (-not $llvmDefinitions.ContainsKey($llvmName)) {
        if ($llvmName -cnotin $requiredReadonlyNames -and
            (Test-UnreferencedSplitHelper -Name $helperName -LlvmName $llvmName -SourceText $selfhostSourceText -LlvmText $llvmText)) {
            $unreferencedReadonlyHelpers.Add($helperName)
            continue
        }
        throw "Generated LLVM omits readonly-context helper '$helperName'."
    }
    $definition = $llvmDefinitions[$llvmName]
    if (-not (Test-SplitReadonlyContextPointer -Parameters $definition.Groups['parameters'].Value)) {
        throw "Readonly-context helper '$helperName' lacks the EmitContext pointer after the runtime parameters: $($definition.Value)"
    }
    [void]$readonlyCallees.Add($llvmName)
}

$readonlyCallCount = 0
$calledReadonlyHelpers = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
$readonlyCallPattern = [regex]::new(
    '(?m)^[ \t]*(?:%[A-Za-z0-9_]+ = )?(?:tail )?call [^@\r\n]+@(?<name>sollang_fn_sollang_compiler_llvm_\w+)\((?<arguments>[^\r\n]*)\)')
foreach ($call in $readonlyCallPattern.Matches($llvmText)) {
    $callee = $call.Groups['name'].Value
    if (-not $readonlyCallees.Contains($callee)) { continue }
    if (-not (Test-SplitReadonlyContextPointer -Parameters $call.Groups['arguments'].Value -Call)) {
        throw "Call to '$callee' lacks the EmitContext pointer after the runtime arguments: $($call.Value)"
    }
    [void]$calledReadonlyHelpers.Add($callee)
    $readonlyCallCount++
}
if (-not $readonlyCallees.SetEquals($calledReadonlyHelpers)) {
    $missing = $readonlyCallees | Where-Object { -not $calledReadonlyHelpers.Contains($_) }
    throw "No direct readonly call inspected for: $($missing -join ', ')"
}
Write-Host "[split ABI] Checked the EmitContext pointer in $($readonlyCallees.Count) readonly definitions and $readonlyCallCount calls."

$helperLlvmNames = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
$unreferencedHelpers = [Collections.Generic.List[string]]::new()
foreach ($helperName in $helperNames) {
    $llvmName = "sollang_fn_sollang_compiler_llvm_text_$helperName"
    $null = $helperLlvmNames.Add($llvmName)
    if (-not $llvmDefinitions.ContainsKey($llvmName)) {
        # The source inventory also includes unused declarations. Accept their
        # omission only when the name appears exactly once in all selfhost
        # source (its declaration); every referenced helper remains mandatory.
        if (Test-UnreferencedSplitHelper -Name $helperName -LlvmName $llvmName -SourceText $selfhostSourceText -LlvmText $llvmText) {
            $unreferencedHelpers.Add($helperName)
            continue
        }
        throw "Generated LLVM omits split helper '$helperName'."
    }

    $definition = $llvmDefinitions[$llvmName]
    $parameters = @($definition.Groups["parameters"].Value.Split(",") | ForEach-Object { $_.Trim() })
    $pointerParameters = @(Get-SplitContextStateParameters -Parameters $parameters -FollowingParameters $helperTrailingParameters[$helperName])
    if ($pointerParameters[0] -notmatch '^ptr %' -or $pointerParameters[1] -notmatch '^ptr %') {
        throw "Split helper '$helperName' does not pass EmitContext/CoreEmitterState as two pointers: $($definition.Value)"
    }
}

$emitCore = [regex]::Match(
    $llvmText,
    '(?ms)^define [^\r\n]*@sollang_fn_sollang_compiler_llvm_text_emitCoreWithUnitStream\((?<parameters>[^)]*)\)[^{]*\{(?<body>.*?)^\}')
if (-not $emitCore.Success) {
    throw 'Generated LLVM omits emitCoreWithUnitStream.'
}
$emitCoreParameters = @($emitCore.Groups["parameters"].Value.Split(",") | ForEach-Object { $_.Trim() })
$corePointers = @(Get-SplitContextStateParameters -Parameters $emitCoreParameters -FollowingParameters 2)
if ($corePointers[0] -notmatch '^ptr %' -or $corePointers[1] -notmatch '^ptr %' -or
    $emitCoreParameters[-2] -notmatch '^i1 %' -or $emitCoreParameters[-1] -notmatch '^i1 %') {
    throw 'emitCoreWithUnitStream must borrow context and state and receive both stream flags as scalar values.'
}

$stateFactory = [regex]::Match(
    $llvmText,
    '(?m)^define [^\r\n]*?(?<type>%sollang\.struct\.[0-9]+) @sollang_fn_sollang_compiler_llvm_text_prepareScheduledCoreEmitterState\(')
if (-not $stateFactory.Success) {
    throw "Generated LLVM omits the CoreEmitterState preparation boundary."
}
$stateType = $stateFactory.Groups["type"].Value

$contextOwner = Get-SplitContextMaterializations -LlvmText $llvmText
$contextType = $contextOwner.Groups['type'].Value
$borrowedTypePattern = [regex]::Escape($contextType) + '|' + [regex]::Escape($stateType)
if ([regex]::IsMatch($emitCore.Groups['body'].Value, '(?m)^\s*%[A-Za-z0-9_]+ = alloca (?:' + $borrowedTypePattern + '),')) {
    throw 'emitCoreWithUnitStream rematerializes its borrowed context or emitter state.'
}
$groupCalls = [regex]::Matches($emitCore.Groups['body'].Value, '(?m)^\s*call [^\r\n]*@sollang_fn_sollang_compiler_llvm_text_emitCoreFunctionGroupsWithEntry\((?<arguments>[^\r\n]*)\)')
if ($groupCalls.Count -ne 1) { throw 'The common core must emit the prepared function groups once.' }
$groupArguments = @($groupCalls[0].Groups['arguments'].Value.Split(',') | ForEach-Object { $_.Trim() })
$groupPointers = @(Get-SplitContextStateParameters -Parameters $groupArguments -FollowingParameters 3)
if ($groupPointers[0] -cne $corePointers[0] -or $groupPointers[1] -cne $corePointers[1]) {
    throw 'Function group emission must receive the original context and state pointers.'
}
foreach ($platform in @('Windows', 'Linux', 'Wasm')) {
    $wrapperName = 'sollang_fn_sollang_compiler_llvm_text_emitPrepared' + $platform + 'ContextWithUnitStream'
    $wrapper = [regex]::Match($llvmText, '(?ms)^define [^\r\n]*@' + $wrapperName + '\((?<parameters>[^)]*)\)[^{]*\{(?<body>.*?)^\}')
    if (-not $wrapper.Success) { throw "Generated LLVM omits $wrapperName." }
    $parameters = @($wrapper.Groups['parameters'].Value.Split(',') | ForEach-Object { $_.Trim() })
    $wrapperPointers = @(Get-SplitContextStateParameters -Parameters $parameters -FollowingParameters 2)
    $coreCalls = [regex]::Matches($wrapper.Groups['body'].Value, '(?m)^\s*call [^\r\n]*@sollang_fn_sollang_compiler_llvm_text_emitCoreWithUnitStream\((?<arguments>[^\r\n]*)\)')
    if ($coreCalls.Count -ne 1) { throw "$wrapperName must call the common core once." }
    $arguments = @($coreCalls[0].Groups['arguments'].Value.Split(',') | ForEach-Object { $_.Trim() })
    $forwardedPointers = @(Get-SplitContextStateParameters -Parameters $arguments -FollowingParameters 2)
    if ($wrapperPointers[0] -notmatch '^ptr %' -or $wrapperPointers[1] -notmatch '^ptr %' -or
        $forwardedPointers[0] -cne $wrapperPointers[0] -or $forwardedPointers[1] -cne $wrapperPointers[1]) {
        throw "$wrapperName must forward the original context and state pointers to the core."
    }
}

$helperNamePattern = [string]::Join(
    "|",
    @($helperLlvmNames | ForEach-Object { [regex]::Escape($_) }))
$helperDefinitionPattern = [regex]::new(
    "(?ms)^define [^`r`n]*@(?<name>$helperNamePattern)\((?<parameters>[^)]*)\)[^{]*\{(?<body>.*?)^\}")
$forwardedCalls = 0
foreach ($definition in $helperDefinitionPattern.Matches($llvmText)) {
    $parameters = @($definition.Groups["parameters"].Value.Split(",") | ForEach-Object { $_.Trim() })
    $sourceHelperName = $definition.Groups['name'].Value.Substring('sollang_fn_sollang_compiler_llvm_text_'.Length)
    $pointerParameters = @(Get-SplitContextStateParameters -Parameters $parameters -FollowingParameters $helperTrailingParameters[$sourceHelperName])
    $contextParameter = [regex]::Match($pointerParameters[0], '^ptr (?<pointer>%[A-Za-z0-9_]+)$')
    $stateParameter = [regex]::Match($pointerParameters[1], '^ptr (?<pointer>%[A-Za-z0-9_]+)$')
    if (-not $contextParameter.Success -or -not $stateParameter.Success) {
        throw "Split helper '$($definition.Groups["name"].Value)' has an invalid context/state pointer tail."
    }

    $body = $definition.Groups["body"].Value
    if ($body -match "(?m)^\s*%[A-Za-z0-9_]+ = alloca ($([regex]::Escape($contextType))|$([regex]::Escape($stateType))),") {
        throw "Split helper '$($definition.Groups["name"].Value)' rematerializes EmitContext/CoreEmitterState."
    }

    $calls = [regex]::Matches(
        $body,
        "(?m)^\s*(?:%[A-Za-z0-9_]+ = )?call [^@`r`n]+@(?<name>$helperNamePattern)\((?<arguments>[^`r`n]*)\)")
    foreach ($call in $calls) {
        $arguments = @($call.Groups["arguments"].Value.Split(",") | ForEach-Object { $_.Trim() })
        $calleeHelperName = $call.Groups['name'].Value.Substring('sollang_fn_sollang_compiler_llvm_text_'.Length)
        $tail = @(Get-SplitContextStateParameters -Parameters $arguments -FollowingParameters $helperTrailingParameters[$calleeHelperName])
        $expectedTail = @(
            "ptr $($contextParameter.Groups["pointer"].Value)",
            "ptr $($stateParameter.Groups["pointer"].Value)")
        if ($tail.Count -ne 2 -or $tail[0] -ne $expectedTail[0] -or $tail[1] -ne $expectedTail[1]) {
            throw "Split helper '$($definition.Groups["name"].Value)' recopies context/state when calling '$($call.Groups["name"].Value)'."
        }
        $forwardedCalls++
    }
}
if ($forwardedCalls -lt 1) {
    throw "Split ABI gate did not inspect any helper-to-helper calls."
}

$typedComHelper = [regex]::Match(
    $llvmText,
    '(?m)^define [^\r\n]*@sollang_fn_sollang_compiler_ir_typed_lowerComGeneratedFunction\((?<parameters>[^)]*)\)')
if (-not $typedComHelper.Success) {
    throw "Generated LLVM omits the C80 Typed IR COM fragment helper."
}
$typedComParameters = @($typedComHelper.Groups["parameters"].Value.Split(",") | ForEach-Object { $_.Trim() })
$typedComUserParameters = @($typedComParameters | Select-Object -Last 4)
if ($typedComUserParameters.Count -ne 4 `
    -or $typedComUserParameters[0] -notmatch '^ptr %' `
    -or $typedComUserParameters[1] -notmatch '^ptr %' `
    -or $typedComUserParameters[2] -notmatch '^ptr %') {
    throw "Typed IR COM fragment copies its prepared snapshot or canonical tables by value: $($typedComHelper.Value)"
}

$typedComCalls = @([regex]::Matches(
    $llvmText,
    '(?m)^\s*(?:%[A-Za-z0-9_]+ = )?call [^\r\n]*@sollang_fn_sollang_compiler_ir_typed_lowerComGeneratedFunction\((?<arguments>[^\r\n]*)\)'))
if ($typedComCalls.Count -lt 1) {
    throw "Generated LLVM does not exercise the C80 Typed IR COM fragment call boundary."
}
foreach ($typedComCall in $typedComCalls) {
    $arguments = @($typedComCall.Groups["arguments"].Value.Split(",") | ForEach-Object { $_.Trim() })
    $userArguments = @($arguments | Select-Object -Last 4)
    if ($userArguments.Count -ne 4 `
        -or $userArguments[0] -notmatch '^ptr %' `
        -or $userArguments[1] -notmatch '^ptr %' `
        -or $userArguments[2] -notmatch '^ptr %') {
        throw "Typed IR COM fragment call rematerializes its prepared snapshot or canonical tables: $($typedComCall.Value)"
    }
}

$typedShapeHelper = [regex]::Match(
    $llvmText,
    '(?m)^define [^\r\n]*@sollang_fn_sollang_compiler_ir_typed_declaredArrayShapeKind\((?<parameters>[^)]*)\)')
if (-not $typedShapeHelper.Success) {
    throw "Generated LLVM omits the C80 Typed IR type-query fragment helper."
}
$typedShapeParameters = @($typedShapeHelper.Groups["parameters"].Value.Split(",") | ForEach-Object { $_.Trim() })
$typedShapeUserParameters = @($typedShapeParameters | Select-Object -Last 3)
if ($typedShapeUserParameters.Count -ne 3 `
    -or $typedShapeUserParameters[0] -notmatch '^ptr %' `
    -or $typedShapeUserParameters[1] -notmatch '^i32 %' `
    -or $typedShapeUserParameters[2] -notmatch '^i32 %') {
    throw "Typed IR type-query fragment copies its prepared snapshot or changed its scalar ABI: $($typedShapeHelper.Value)"
}

$typedShapeCalls = @([regex]::Matches(
    $llvmText,
    '(?m)^\s*(?:%[A-Za-z0-9_]+ = )?call [^\r\n]*@sollang_fn_sollang_compiler_ir_typed_declaredArrayShapeKind\((?<arguments>[^\r\n]*)\)'))
if ($typedShapeCalls.Count -lt 1) {
    throw "Generated LLVM does not exercise the C80 Typed IR type-query fragment call boundary."
}
foreach ($typedShapeCall in $typedShapeCalls) {
    $arguments = @($typedShapeCall.Groups["arguments"].Value.Split(",") | ForEach-Object { $_.Trim() })
    $userArguments = @($arguments | Select-Object -Last 3)
    if ($userArguments.Count -ne 3 `
        -or $userArguments[0] -notmatch '^ptr %' `
        -or $userArguments[1] -notmatch '^i32 ' `
        -or $userArguments[2] -notmatch '^i32 ') {
        throw "Typed IR type-query fragment call copies its prepared snapshot or changed its scalar ABI: $($typedShapeCall.Value)"
    }
}

$typedResultQueryHelper = [regex]::Match(
    $llvmText,
    '(?m)^define [^\r\n]*@sollang_fn_sollang_compiler_ir_typed_comGeneratedResultTypeId\((?<parameters>[^)]*)\)')
if (-not $typedResultQueryHelper.Success) {
    throw "Generated LLVM omits the C80 Typed IR COM result-query helper."
}
$typedResultQueryParameters = @($typedResultQueryHelper.Groups["parameters"].Value.Split(",") | ForEach-Object { $_.Trim() })
$typedResultQueryUserParameters = @($typedResultQueryParameters | Select-Object -Last 4)
if ($typedResultQueryUserParameters.Count -ne 4 `
    -or $typedResultQueryUserParameters[0] -notmatch '^ptr %' `
    -or $typedResultQueryUserParameters[1] -notmatch '^i32 %' `
    -or $typedResultQueryUserParameters[2] -notmatch '^i32 %' `
    -or $typedResultQueryUserParameters[3] -notmatch '^i32 %') {
    throw "Typed IR COM result query copies its canonical type table or changed its scalar ABI: $($typedResultQueryHelper.Value)"
}

$typedResultQueryCalls = @([regex]::Matches(
    $llvmText,
    '(?m)^\s*(?:%[A-Za-z0-9_]+ = )?call [^\r\n]*@sollang_fn_sollang_compiler_ir_typed_comGeneratedResultTypeId\((?<arguments>[^\r\n]*)\)'))
if ($typedResultQueryCalls.Count -lt 1) {
    throw "Generated LLVM does not exercise the C80 Typed IR COM result-query boundary."
}
foreach ($typedResultQueryCall in $typedResultQueryCalls) {
    $arguments = @($typedResultQueryCall.Groups["arguments"].Value.Split(",") | ForEach-Object { $_.Trim() })
    $userArguments = @($arguments | Select-Object -Last 4)
    if ($userArguments.Count -ne 4 `
        -or $userArguments[0] -notmatch '^ptr %' `
        -or $userArguments[1] -notmatch '^i32 ' `
        -or $userArguments[2] -notmatch '^i32 ' `
        -or $userArguments[3] -notmatch '^i32 ') {
        throw "Typed IR COM result-query call copies its canonical type table or changed its scalar ABI: $($typedResultQueryCall.Value)"
    }
}

Write-Host "PASS LLVM emitter split ABI: source stateful helpers=$($helperNames.Count), emitted stateful helpers=$($helperNames.Count - $unreferencedHelpers.Count), unreferenced stateful declarations=$($unreferencedHelpers.Count), source readonly helpers=$($readonlyHelpers.Count), emitted readonly helpers=$($readonlyHelpers.Count - $unreferencedReadonlyHelpers.Count), unreferenced readonly declarations=$($unreferencedReadonlyHelpers.Count), shared entry-context owners=1, target forwards=3, core-state materializations=0, helper forwards=$forwardedCalls, typed-borrowed-tables=5, typed-com-calls=$($typedComCalls.Count), typed-shape-calls=$($typedShapeCalls.Count), typed-result-query-calls=$($typedResultQueryCalls.Count), per-call aggregate copies=0"
