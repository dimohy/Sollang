[CmdletBinding()]
param([string]$RepositoryRoot = (Split-Path -Parent $PSScriptRoot))
$ErrorActionPreference = 'Stop'
$path = Join-Path $RepositoryRoot 'scripts/verify-llvm-emitter-split-abi.ps1'
$tokens = $null; $errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile($path, [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw 'Split ABI verifier parse failure.' }
$classifiers = @(
    'Test-UnreferencedSplitHelper', 'Get-SplitContextStateParameters', 'Get-SplitContextMaterializations',
    'Get-SplitStatefulParameters', 'Assert-SplitStatefulInventory',
    'Get-SplitReadonlyHelpers', 'Get-RequiredSplitReadonlyNames', 'Test-SplitReadonlyContextPointer'
)
$functions = @($ast.FindAll({
    param($node)
    $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -cin $classifiers
}, $true))
if ($functions.Count -ne $classifiers.Count) { throw 'Expected all production ABI classifiers.' }
foreach ($function in $functions) { . ([scriptblock]::Create($function.Extent.Text)) }
$declaration = 'helper context: ref EmitContext, state: ref State -> Unit {}'
$llvmName = 'sollang_fn_sollang_compiler_llvm_emitter_diagnostics_helper'
$cases = @(
    @{ Name = 'unused-declaration'; Source = $declaration; Llvm = ''; Expected = $true },
    @{ Name = 'referenced-helper-cannot-disappear'; Source = "$declaration`ncontext -> helper(state)"; Llvm = ''; Expected = $false },
    @{ Name = 'missing-declaration'; Source = ''; Llvm = ''; Expected = $false },
    @{ Name = 'duplicate-declaration'; Source = "$declaration`n$declaration"; Llvm = ''; Expected = $false },
    @{ Name = 'dangling-generated-call'; Source = $declaration; Llvm = "call void @$llvmName(ptr %context, ptr %state)"; Expected = $false },
    @{ Name = 'dangling-generated-reference'; Source = $declaration; Llvm = "store ptr @$llvmName, ptr %slot"; Expected = $false }
)
foreach ($case in $cases) {
    if ((Test-UnreferencedSplitHelper -Name helper -LlvmName $llvmName -SourceText $case.Source -LlvmText $case.Llvm) -ne $case.Expected) { throw "Split ABI classifier failed: $($case.Name)" }
}
foreach ($case in @(
    @{ Parameters = @('i32 %input', 'ptr %context', 'ptr %state'); Following = 0 },
    @{ Parameters = @('ptr %context', 'ptr %state', 'i32 %builtin'); Following = 1 }
)) {
    $selected = @(Get-SplitContextStateParameters -Parameters $case.Parameters -FollowingParameters $case.Following)
    if ($selected.Count -ne 2 -or $selected[0] -cne 'ptr %context' -or $selected[1] -cne 'ptr %state') { throw 'Split ABI pointer positions changed.' }
}
$rejected = $false
try { Get-SplitContextStateParameters -Parameters @('ptr %context', 'i32 %builtin') -FollowingParameters 1 | Out-Null } catch { $rejected = $true }
if (-not $rejected) { throw 'Missing pointer inventory accepted.' }
$llvm = @'
define void @unrelated() {
  %ref_arg0 = alloca %sollang.struct.1, align 8
  ret void
}
define void @sollang_fn_sollang_compiler_llvm_text_emitCheckedProduct() {
  %ref_arg0 = alloca %sollang.struct.2, align 8
  call void @sollang_fn_sollang_compiler_llvm_text_emitPreparedWindowsContextWithUnitStream(ptr %ref_arg0, ptr %state, i1 true, i1 false)
  call void @sollang_fn_sollang_compiler_llvm_text_emitPreparedLinuxContextWithUnitStream(ptr %ref_arg0, ptr %state, i1 true, i1 false)
  call void @sollang_fn_sollang_compiler_llvm_text_emitPreparedWasmContextWithUnitStream(ptr %ref_arg0, ptr %state, i1 true, i1 false)
  ret void
}
'@
$owners = @(Get-SplitContextMaterializations -LlvmText $llvm)
if ($owners.Count -ne 1 -or $owners[0].Groups['type'].Value -cne '%sollang.struct.2') { throw 'Entry context incorrectly captured an unrelated function owner.' }
$rejected = $false
try { Get-SplitContextMaterializations -LlvmText $llvm.Replace('  %ref_arg0 = alloca %sollang.struct.2, align 8', '') | Out-Null } catch { $rejected = $true }
if (-not $rejected) { throw 'Cross-function owner fallback accepted.' }
$rejected = $false
try {
    Get-SplitContextMaterializations -LlvmText $llvm.Replace('WasmContextWithUnitStream(ptr %ref_arg0', 'WasmContextWithUnitStream(ptr %different') | Out-Null
} catch { $rejected = $true }
if (-not $rejected) { throw 'A distinct context owner for the WASM target was accepted.' }

$parameters = Get-SplitStatefulParameters -RepoRoot $RepositoryRoot
$names = @($parameters.Keys)
Assert-SplitStatefulInventory -HelperNames $names
$missing = $names[1..($names.Count - 1)]
try {
    Assert-SplitStatefulInventory -HelperNames $missing
    throw 'Incomplete stateful inventory accepted.'
} catch {
    if ($_.Exception.Message -notlike 'Expected * stateful split declarations, found *') { throw }
}

# A replacement preserves the total. The required name must still be rejected.
foreach ($helper in @('bindingFixedStorageCopyTypeId', 'borrowedFixedStructReturnNeedsCopy',
                       'directCopyableFixedStructType', 'fixedStructCopyState', 'regionCandidateReady')) {
    if ($parameters[$helper] -ne 0) { throw "Unexpected parameter after state for '$helper'." }
    $replaced = @($names -cne $helper) + 'unrelatedSplitHelper'
    try {
        Assert-SplitStatefulInventory -HelperNames $replaced
        throw "Missing helper '$helper' was accepted."
    } catch {
        if ($_.Exception.Message -cne "Stateful split helper '$helper' is missing from the pointer-ABI gate.") { throw }
    }
}
$readonlyHelpers = @(Get-SplitReadonlyHelpers -RepoRoot $RepositoryRoot)
$required = @(Get-RequiredSplitReadonlyNames -LlvmNames $readonlyHelpers.LlvmName)
$comparison = 'sollang_fn_sollang_compiler_llvm_emitter_diagnostics_comparisonCallFailed'
if ($comparison -cnotin $required) { throw 'Missing comparison diagnostic can escape the generated LLVM check.' }
$previous = @($readonlyHelpers.LlvmName -cne $comparison)
try {
    Get-RequiredSplitReadonlyNames -LlvmNames $previous | Out-Null
    throw 'The earlier readonly inventory was accepted.'
} catch {
    if ($_.Exception.Message -cnotlike 'Expected 235 readonly-context helpers, found 234.*') { throw }
}
# Match the full name so a different diagnostic or a same-named text helper cannot replace it.
foreach ($replacement in @('sollang_fn_sollang_compiler_llvm_emitter_diagnostics_unrelatedHelper',
                            'sollang_fn_sollang_compiler_llvm_text_comparisonCallFailed')) {
    try {
        Get-RequiredSplitReadonlyNames -LlvmNames ($previous + $replacement) | Out-Null
        throw "Replacement '$replacement' was accepted."
    } catch {
        if ($_.Exception.Message -cne "Readonly split helper '$comparison' is missing from the pointer-ABI gate.") { throw }
    }
}
$runtime = 'ptr %stdin, ptr %stdout, ptr %written, ptr %read, ptr %ok_state'
foreach ($case in @(
    @{ Parameters = "$runtime, ptr %it"; Call = $false; Expected = $true },
    @{ Parameters = "$runtime, ptr %arg_1, i32 %index"; Call = $true; Expected = $true },
    @{ Parameters = "$runtime, %sollang.struct.1 %it, ptr %arg_0"; Call = $false; Expected = $false },
    @{ Parameters = "$runtime, %sollang.struct.1 %copy"; Call = $true; Expected = $false },
    @{ Parameters = "$runtime, ptr %stdin"; Call = $true; Expected = $false },
    @{ Parameters = $runtime; Call = $false; Expected = $false }
)) {
    $actual = Test-SplitReadonlyContextPointer -Parameters $case.Parameters -Call:$case.Call
    if ($actual -ne $case.Expected) { throw "Readonly context parameter misclassified: $($case.Parameters)" }
}
Write-Host '[split ABI controls] PASS 29/29. Pointer positions, unused declarations, function-scoped owners, stateful names and qualified readonly names checked.'
