[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$OutputDirectory,
    [string]$Distribution = 'Ubuntu'
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$stage2VerifierPath = Join-Path $repoRoot 'scripts/verify-selfhost-stage2-linux.ps1'
. (Join-Path $PSScriptRoot 'verification-process.ps1')
. (Join-Path $PSScriptRoot 'input-fingerprint-stability.ps1')
. (Join-Path $PSScriptRoot 'native-exact-fixture-receipt.ps1')
. (Join-Path $PSScriptRoot 'linux-stage-runtime-inputs.ps1')
$tokens = $null
$errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile($stage2VerifierPath, [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
foreach ($name in 'Get-LinuxStage2ControlFingerprint','Save-LinuxStage2ControlPass') {
    $definition = $ast.Find({ param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -ceq $name }, $true)
    if (-not $definition) { throw "Missing production function $name" }
    . ([scriptblock]::Create($definition.Extent.Text))
}
$route = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'linux-stage-exact-fixtures.ps1') -Raw
if (-not (Test-LinuxStageExactBatchRoute $ast.Extent.Text $route 'linux-stage2')) { throw 'The exact batch was removed from the normal route' }
$seedIf = $ast.Find({ param($node) $node -is [Management.Automation.Language.IfStatementAst] -and $node.Clauses[0].Item1.Extent.Text.Contains('-Fingerprint $seedControlStart -ReceiptPath $seedControlRecord') }, $true)
$preExactIf = $ast.Find({ param($node) $node -is [Management.Automation.Language.IfStatementAst] -and $node.Clauses[0].Item1.Extent.Text.Contains('-Fingerprint $preExactControlStart -ReceiptPath $preExactControlRecord') }, $true)
foreach ($clause in $seedIf,$preExactIf) {
    if (-not $clause.ElseClause.Extent.Text.Contains('Save-LinuxStage2ControlPass') -or
        $clause.Extent.Text.Contains('linux-stage-exact-fixtures.ps1')) { throw 'A control checkpoint guards the wrong commands' }
}
$seedDecision = [scriptblock]::Create($seedIf.Clauses[0].Item1.Extent.Text)
$preExactDecision = [scriptblock]::Create($preExactIf.Clauses[0].Item1.Extent.Text)
$root = [IO.Path]::GetFullPath($OutputDirectory)
if (Test-Path -LiteralPath $root) { throw 'A fresh output directory is required.' }
[void][IO.Directory]::CreateDirectory($root)
$binary = Join-Path $root 'compiler.bin'
$oracle = Join-Path $root 'expectation.txt'
[IO.File]::WriteAllText($binary, 'synthetic compiler bytes')
[IO.File]::WriteAllText($oracle, 'synthetic expectation')
$runtimeInputs = @{
    CompilerHash=(Get-FileHash -LiteralPath $binary).Hash; RepositoryRoot=$repoRoot; OutputDirectory=$root
    Distribution=$Distribution; LlvmRoot=(Join-Path $repoRoot '.tools/llvm-22.1.8')
    StdlibRoot=(Join-Path $repoRoot 'stdlib'); Jobs=4; Fixtures=@('1731-character-literals')
}
$runtime = Get-LinuxStageRuntimeFingerprint @runtimeInputs
if ($runtime -cnotmatch '^[0-9A-F]{64}$') { throw 'The real WSL toolchain and fixture fingerprint was unavailable' }
$seedControlRecord = Join-Path $root 'seed.inputs.sha256'
$preExactControlRecord = Join-Path $root 'pre-exact.inputs.sha256'
$seedControlStart = Get-LinuxStage2ControlFingerprint -Group 'seed' -RuntimeHash $runtime -InputPath @($binary)
$preExactControlStart = Get-LinuxStage2ControlFingerprint -Group 'pre-exact' -RuntimeHash $runtime -InputPath @($binary,$oracle)
if ($seedControlStart -cnotmatch '^[0-9A-F]{64}$' -or $preExactControlStart -cnotmatch '^[0-9A-F]{64}$' -or $seedControlStart -ceq $preExactControlStart) { throw 'Invalid independent group hashes' }
$results = [Collections.Generic.List[string]]::new()
$Rebuild = $false
if ((& $seedDecision) -or (& $preExactDecision)) { throw 'Absent checkpoints were used' }
$results.Add('missing-records-execute')
Save-LinuxStage2ControlPass -Path $seedControlRecord -StartHash $seedControlStart -EndHash $seedControlStart
# A failing group never reaches its pass-record write.
if (-not (& $seedDecision) -or (& $preExactDecision)) { throw 'Failure did not preserve only the successful predecessor' }
$results.Add('failed-pre-exact-reuses-seed-only')
Save-LinuxStage2ControlPass -Path $preExactControlRecord -StartHash $preExactControlStart -EndHash $preExactControlStart
if (-not (& $seedDecision) -or -not (& $preExactDecision)) { throw 'Retry after failure in the exact batch repeated earlier controls' }
$results.Add('failed-exact-batch-reuses-both-predecessors')
$Rebuild = $true
if ((& $seedDecision) -or (& $preExactDecision)) { throw 'Explicit rebuild did not run controls' }
$Rebuild = $false
$results.Add('explicit-rebuild-executes')
$previousHash = $preExactControlStart
[IO.File]::AppendAllText($oracle,' different expectation')
$preExactControlStart = Get-LinuxStage2ControlFingerprint -Group 'pre-exact' -RuntimeHash $runtime -InputPath @($binary,$oracle)
if (-not (& $seedDecision) -or (& $preExactDecision)) { throw 'Changed expectation did not invalidate exactly its group' }
$results.Add('changed-expectation-invalidates-affected-group')
try {
    Save-LinuxStage2ControlPass -Path $preExactControlRecord -StartHash $previousHash -EndHash $preExactControlStart
    throw 'Input-change guard accepted a changed result'
} catch {
    if (-not $_.Exception.Message.Contains('inputs changed during verification')) { throw }
}
if (-not (Test-NativeExactFixtureInputReceipt -Fingerprint $previousHash -ReceiptPath $preExactControlRecord)) { throw 'Prior pass record was overwritten' }
$results.Add('changed-during-run-preserves-prior-record')
[IO.File]::AppendAllText($binary,' different compiler')
$seedControlStart = Get-LinuxStage2ControlFingerprint -Group 'seed' -RuntimeHash $runtime -InputPath @($binary)
$preExactControlStart = Get-LinuxStage2ControlFingerprint -Group 'pre-exact' -RuntimeHash $runtime -InputPath @($binary,$oracle)
if ((& $seedDecision) -or (& $preExactDecision)) { throw 'Changed product reused an old record' }
$results.Add('changed-compiler-invalidates-both-groups')
$missingPath = Join-Path $root 'missing-input-record.sha256'
try {
    Save-LinuxStage2ControlPass -Path $missingPath -StartHash $previousHash -EndHash ''
    throw 'Unexpected write for unavailable input identity'
} catch {
    if (-not $_.Exception.Message.Contains('identity was lost')) { throw }
}
if ([IO.File]::Exists($missingPath)) { throw 'Unavailable input identity published a checkpoint' }
$results.Add('lost-input-identity-does-not-publish')
Write-VerificationExecutionRecord -Path (Join-Path $root 'result.json') -Record ([ordered]@{
    schemaVersion=1; status='passed'; completed=$results.Count; total=$results.Count
    controls=$results.ToArray(); observedAtUtc=[DateTimeOffset]::UtcNow.ToString('o')
    productionDriver='scripts/verify-selfhost-stage2-linux.ps1'
    productionDriverSha256=(Get-FileHash -LiteralPath $stage2VerifierPath).Hash
    realWslToolchainFingerprint=$runtime; compilerExecutions=0; syntheticFailureInjection=$true
})
Write-Host "Linux Stage2 retry controls passed $($results.Count)/$($results.Count). Result: $root/result.json"
