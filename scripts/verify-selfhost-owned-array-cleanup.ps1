[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Compiler,
    [string]$RepositoryRoot = (Split-Path -Parent $PSScriptRoot),
    [string]$LlvmRoot = '',
    [string]$StandardLibraryRoot = (Join-Path (Split-Path $PSScriptRoot -Parent) 'stdlib'),
    [string]$OutputDirectory = '',
    [string[]]$Fixture = @(),
    [switch]$ReuseVerifiedResult
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot 'verification-process.ps1')
$repoRoot = (Resolve-Path -LiteralPath $RepositoryRoot).Path
$compilerPath = (Resolve-Path -LiteralPath $Compiler).Path
if ([string]::IsNullOrWhiteSpace($LlvmRoot)) { $LlvmRoot = Join-Path $repoRoot '.tools/llvm-22.1.8' }
$assembler = (Resolve-Path (Join-Path $LlvmRoot 'bin/llvm-as.exe')).Path
$clang = (Resolve-Path (Join-Path $LlvmRoot 'bin/clang.exe')).Path
$shim = (Resolve-Path (Join-Path $repoRoot 'tests/native-interop/owned_array_audit.c')).Path
$python = (Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$instrumentScript = @"
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from verification_llvm_allocation import instrument_owned_allocation_audit
source = Path(sys.argv[2]).read_bytes().decode("utf-8-sig")
Path(sys.argv[3]).write_bytes(instrument_owned_allocation_audit(source).encode("utf-8"))
"@
if ([string]::IsNullOrWhiteSpace($StandardLibraryRoot)) { throw 'Standard library source root is required' }
$standardLibrary = (Resolve-Path -LiteralPath $StandardLibraryRoot).Path
if (-not (Test-Path -LiteralPath $standardLibrary -PathType Container)) {
    throw 'Standard library source root must be a directory'
}
$standardLibrarySources = @(Get-ChildItem -LiteralPath $standardLibrary -Recurse -File -Filter '*.slg' |
    Sort-Object FullName | ForEach-Object FullName)
if ($standardLibrarySources.Count -eq 0) { throw 'Standard library source root is empty' }
$compilerHash = (Get-FileHash -LiteralPath $compilerPath).Hash
$outputRoot = if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    Join-Path $repoRoot "artifacts/owned-array-cleanup/$compilerHash"
} else {
    $selectedOutput = [IO.Path]::GetFullPath($OutputDirectory, $repoRoot)
    $artifactRoot = (Join-Path $repoRoot 'artifacts') + [IO.Path]::DirectorySeparatorChar
    if (-not $selectedOutput.StartsWith($artifactRoot, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Cleanup audit output must stay inside repository artifacts'
    }
    $selectedOutput
}
[IO.Directory]::CreateDirectory($outputRoot) | Out-Null
$cases = @(
    # SHA-256 shares the round constants across block compression calls.
    @{name='882-stdlib-hmac-hkdf';expected='hmac-hkdf=ok';allocations=125},
    @{name='1631-boxed-enum-member-consume';allocations=1;expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1631-boxed-enum-member-consume.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd()},
    @{name='1632-boxed-enum-member-borrow-reuse';allocations=1;expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1632-boxed-enum-member-borrow-reuse.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd()},
    @{name='1633-boxed-temporary-readonly-call';allocations=1;expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1633-boxed-temporary-readonly-call.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd()},
    @{name='1626-boxed-recursive-enum-cleanup';allocations=1;expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1626-boxed-recursive-enum-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd()},
    @{name='1627-boxed-enum-named-match-reuse';allocations=1;expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1627-boxed-enum-named-match-reuse.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd()},
    @{name='1628-boxed-enum-payload-transfer';allocations=1;expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1628-boxed-enum-payload-transfer.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd()},
    @{name='1629-boxed-primitive-cleanup';allocations=1;expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1629-boxed-primitive-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd()},
    @{name='1630-boxed-nested-cleanup';allocations=2;expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1630-boxed-nested-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd()},
    @{name='1466-moving-fixed-array-implicit-cleanup';expected='2';allocations=3},
    @{name='1467-moving-fixed-array-explicit-cleanup';expected='2';allocations=3},
    @{name='1472-region-array-owned-transfer';expected='1';allocations=2},
    @{name='1475-region-array-partial-field-transfer';expected='1';allocations=3},
    @{name='1479-conditional-fixed-array-unconsumed-cleanup';expected='2';allocations=3},
    @{name='1481-resolved-call-early-return-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1481-resolved-call-early-return-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=6},
    @{name='1504-readonly-fixed-call-temporary-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1504-readonly-fixed-call-temporary-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=3},
    @{name='1505-readonly-independent-copy-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1505-readonly-independent-copy-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1506-readonly-owned-element-temporary-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1506-readonly-owned-element-temporary-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1508-named-fixed-named-reuse-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1508-named-fixed-named-reuse-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1509-named-fixed-stack-literal-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1509-named-fixed-stack-literal-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=0},
    @{name='1510-named-fixed-implicit-return-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1510-named-fixed-implicit-return-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1511-named-fixed-explicit-return-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1511-named-fixed-explicit-return-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1512-named-fixed-early-scalar-return-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1512-named-fixed-early-scalar-return-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1513-named-fixed-owned-element-named-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1513-named-fixed-owned-element-named-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1514-named-fixed-moved-owner-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1514-named-fixed-moved-owner-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1515-named-fixed-ref-return-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1515-named-fixed-ref-return-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1516-named-fixed-before-binding-return-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1516-named-fixed-before-binding-return-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1517-named-fixed-loop-region-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1517-named-fixed-loop-region-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1519-fixed-stack-argument-return';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1519-fixed-stack-argument-return.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1520-fixed-named-argument-return';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1520-fixed-named-argument-return.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1521-fixed-implicit-moving-wrapper';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1521-fixed-implicit-moving-wrapper.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1522-fixed-explicit-moving-wrapper';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1522-fixed-explicit-moving-wrapper.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1523-fixed-owned-explicit-wrapper';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1523-fixed-owned-explicit-wrapper.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=3},
    @{name='1524-fixed-owned-implicit-wrapper';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1524-fixed-owned-implicit-wrapper.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=3},
    @{name='1525-fixed-additional-argument-return';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1525-fixed-additional-argument-return.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1526-fixed-branch-explicit-return';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1526-fixed-branch-explicit-return.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1527-projected-table-push-loop';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1527-projected-table-push-loop.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=5},
    @{name='1528-fixed-field-factory';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1528-fixed-field-factory.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1529-fixed-field-named';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1529-fixed-field-named.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1530-fixed-field-stack';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1530-fixed-field-stack.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1531-fixed-field-owned';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1531-fixed-field-owned.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1532-fixed-field-region';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1532-fixed-field-region.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1533-fixed-branch-binding';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1533-fixed-branch-binding.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1534-fixed-branch-loop-binding';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1534-fixed-branch-loop-binding.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1535-branch-value-owner';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1535-branch-value-owner.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1536-branch-value-fixed';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1536-branch-value-fixed.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1537-branch-fixed-mixed-storage';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1537-branch-fixed-mixed-storage.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1538-branch-fixed-outer-reuse';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1538-branch-fixed-outer-reuse.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=4},
    @{name='1539-branch-fixed-owned-elements';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1539-branch-fixed-owned-elements.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=4},
    @{name='1540-branch-fixed-mutable-local';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1540-branch-fixed-mutable-local.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=4},
    @{name='1541-branch-fixed-return';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1541-branch-fixed-return.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1543-fixed-int-branch-result';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1543-fixed-int-branch-result.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1544-fixed-text-branch-result';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1544-fixed-text-branch-result.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1542-entry-branch-lifetime';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1542-entry-branch-lifetime.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1545-fixed-field-copy-independence';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1545-fixed-field-copy-independence.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=6},
    @{name='selfhost-named-product-scope-cleanup';source='tests/Sollang.ExampleTests/Fixtures/selfhost-named-product-scope-cleanup.slg';expected=(('13','78','0') -join [char]10);allocations=4},
    @{name='1554-borrowed-fixed-field-copy-independence';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1554-borrowed-fixed-field-copy-independence.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=3},
    @{name='1563-borrowed-fixed-return-copy-independence';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1563-borrowed-fixed-return-copy-independence.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1564-borrowed-nested-fixed-field-copy-independence';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1564-borrowed-nested-fixed-field-copy-independence.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=3},
    @{name='1567-borrowed-temporary-record-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1567-borrowed-temporary-record-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1568-borrowed-named-record-reuse';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1568-borrowed-named-record-reuse.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1569-borrowed-flow-temporary-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1569-borrowed-flow-temporary-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1570-borrowed-temporary-enum-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1570-borrowed-temporary-enum-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1571-borrowed-temporary-independent-result';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1571-borrowed-temporary-independent-result.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1572-borrowed-nested-flow-argument-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1572-borrowed-nested-flow-argument-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1573-named-mutable-receiver-borrow-reuse';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1573-named-mutable-receiver-borrow-reuse.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1574-consuming-temporary-receiver-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1574-consuming-temporary-receiver-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1575-borrowed-enum-variant-tag-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1575-borrowed-enum-variant-tag-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1576-consuming-enum-match-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1576-consuming-enum-match-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='1577-consuming-enum-payload-transfer';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1577-consuming-enum-payload-transfer.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=3},
    @{name='1578-borrowed-named-enum-reuse';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1578-borrowed-named-enum-reuse.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1579-borrowed-record-literal-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1579-borrowed-record-literal-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1580-borrowed-array-literal-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1580-borrowed-array-literal-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='1581-borrowed-enum-literal-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/1581-borrowed-enum-literal-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=1},
    @{name='2925-branch-aggregate-transfer-cleanup';expected=(Get-Content (Join-Path $repoRoot 'examples/regression/expected/2925-branch-aggregate-transfer-cleanup.stdout.txt') -Raw).Replace("`r`n","`n").TrimEnd();allocations=2},
    @{name='2723-invalid-artifact-type-count-admission';expected='rejected';allocations=1;buildJobs=8;buildTimeoutMilliseconds=300000}
)
if ($Fixture.Count -gt 0) {
    $unknown = @($Fixture | Where-Object { $_ -notin $cases.name })
    if ($unknown.Count -gt 0) { throw "Unknown cleanup fixture: $($unknown -join ', ')" }
    $cases = @($cases | Where-Object { $_.name -in $Fixture })
    $selection = [Text.Encoding]::UTF8.GetBytes(($cases.name -join "`n"))
    $selectionHash = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($selection))
    $outputRoot = Join-Path $outputRoot "selected-$selectionHash"
    [IO.Directory]::CreateDirectory($outputRoot) | Out-Null
}
foreach ($case in $cases) {
    $relativeSource = $case['source'] ?? "examples/regression/$($case.name).slg"
    $source = (Resolve-Path -LiteralPath (Join-Path $repoRoot $relativeSource)).Path
    $case.rootSource = $source
    $manifest = Join-Path $repoRoot "examples/regression/expected/$($case.name).sources.txt"
    $case.sourcePaths = @(if (Test-Path -LiteralPath $manifest) {
        Get-Content -LiteralPath $manifest | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } |
            ForEach-Object { (Resolve-Path -LiteralPath (Join-Path $repoRoot $_.Trim())).Path }
    } else { $source })
    if (-not $case.sourcePaths.Contains($source)) { throw "Cleanup manifest must contain its executable root: $manifest" }
}
$auditInputs = @($compilerPath, $PSCommandPath, $assembler, $clang, $shim,
    (Join-Path $PSScriptRoot 'verification-process.ps1'),
    (Join-Path $PSScriptRoot 'verification_llvm_allocation.py')) + $standardLibrarySources
foreach ($case in $cases) {
    $auditInputs += $case.sourcePaths
    foreach ($suffix in 'sources.txt', 'stdout.txt') {
        $path = Join-Path $repoRoot "examples/regression/expected/$($case.name).$suffix"
        if (Test-Path -LiteralPath $path -PathType Leaf) {
            $auditInputs += (Get-Item -LiteralPath $path).FullName
        }
    }
}
$auditInputs = @($auditInputs | Sort-Object -Unique)
function Get-AuditInputHashes {
    $hashes = [ordered]@{}
    foreach ($path in $auditInputs) {
        $hashes[$path] = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
    }
    $hashes
}
$inputHashes = Get-AuditInputHashes
$resultPath = Join-Path $outputRoot 'results.json'
if (Test-Path -LiteralPath $resultPath) {
    if (-not $ReuseVerifiedResult) {
        throw 'Cleanup audit results already exist; select a new OutputDirectory to preserve the previous run'
    }

    $previous = Get-Content -LiteralPath $resultPath -Raw | ConvertFrom-Json -AsHashtable
    if ($previous['status'] -cne 'passed' -or $previous['compilerSha256'] -cne $compilerHash -or
        $previous['completed'] -ne $cases.Count -or $previous['total'] -ne $cases.Count -or
        $previous['cases'].Count -ne $cases.Count -or -not $previous['inputsStable'] -or
        -not $previous['processesStopped'] -or $previous['inputHashesStart'].Count -ne $inputHashes.Count -or
        $previous['inputHashesEnd'].Count -ne $inputHashes.Count) {
        throw 'Existing cleanup audit does not verify this scope; select a new OutputDirectory'
    }
    $receiptCompilerPath = $compilerPath
    $previousCompilerPath = $previous['compiler']
    $stageCompilerName = '^selfhost-stage[23](?:\.candidate)?\.exe$'
    if ($previousCompilerPath -is [string] -and [IO.Path]::IsPathFullyQualified($previousCompilerPath) -and
        [IO.Path]::GetFileName($previousCompilerPath) -match $stageCompilerName -and
        [IO.Path]::GetFileName($compilerPath) -match $stageCompilerName -and
        [IO.Path]::GetDirectoryName($previousCompilerPath) -ieq [IO.Path]::GetDirectoryName($compilerPath)) {
        # Publication renames the compiler in place. The recorded executable
        # digest still has to match at both ends of the original audit.
        $receiptCompilerPath = $previousCompilerPath
    }
    foreach ($entry in $inputHashes.GetEnumerator()) {
        $receiptPath = if ($entry.Key -ceq $compilerPath) { $receiptCompilerPath } else { $entry.Key }
        if ($previous.inputHashesStart[$receiptPath] -cne $entry.Value -or
            $previous.inputHashesEnd[$receiptPath] -cne $entry.Value) {
            throw "Existing cleanup audit input changed: $($entry.Key)"
        }
    }
    for ($index = 0; $index -lt $cases.Count; $index++) {
        $case = $cases[$index]
        $recorded = $previous.cases[$index]
        $expected = [string]::Concat($case.expected, [char]10, "allocations=$($case.allocations),releases=$($case.allocations)")
        if ($recorded.fixture -cne $case.name -or -not $recorded.passed -or $recorded.output -cne $expected) {
            throw "Existing cleanup audit has an unverified case: $($case.name)"
        }
    }
    Write-Host "[owned array cleanup] PASS $($previous.completed)/$($previous.total) exact allocation/release counts; reused verified results."
    return
}
function Invoke-CleanupProcess {
    param([string]$FilePath, [string[]]$Arguments, [string]$Description, [int]$TimeoutMilliseconds = 120000)
    $result = Invoke-VerificationProcessCapture -FilePath $FilePath -ArgumentList $Arguments -WorkingDirectory $repoRoot -Description $Description -TimeoutMilliseconds $TimeoutMilliseconds
    if ($result.ExitCode -ne 0 -or -not [string]::IsNullOrWhiteSpace($result.Stderr)) {
        throw "$Description exit=$($result.ExitCode): $($result.Stdout) $($result.Stderr)"
    }
    $result.Stdout
}
$results = foreach ($case in $cases) {
    $source = $case.rootSource
    $prefix = Join-Path $outputRoot $case.name
    $item = [ordered]@{fixture=$case.name;sourceSha256=$inputHashes[$source];sourceInputs=@((@($standardLibrarySources) + @($case.sourcePaths)) | ForEach-Object { @{path=$_;sha256=$inputHashes[$_]} });passed=$false;output='';error=$null}
    try {
        # Use the same public build contract as the paired fixture runner.
        # Retained LLVM is an output of this build, not compiler stdout.
        $buildExecutable = "$prefix.original.exe"
        $null = Invoke-CleanupProcess $compilerPath (@('build') + $case.sourcePaths +
            @('-o', $buildExecutable, '--target', 'windows-x64', '--llvm', $LlvmRoot,
              '--stdlib', $standardLibrary, '-O1', '--jobs', [string]($case['buildJobs'] ?? 1), '--keep-temps')) "$($case.name) build" `
            -TimeoutMilliseconds ($case['buildTimeoutMilliseconds'] ?? 120000)
        $llvmPath = "$buildExecutable.ll"
        if (-not (Test-Path -LiteralPath $llvmPath -PathType Leaf)) { throw 'Public build did not retain LLVM' }
        $llvm = [IO.File]::ReadAllText($llvmPath)
        [IO.File]::WriteAllText("$prefix.ll",$llvm,[Text.UTF8Encoding]::new($false))
        $entries = [regex]::Matches($llvm, '(?m)^define (?:dso_local )?i32 @(?:main|sollang_start)\(\)')
        if ($llvm -notmatch '(?m)^target triple' -or $entries.Count -ne 1) { throw 'Missing LLVM target or unique supported program entry' }
        $null = Invoke-CleanupProcess $assembler @("$prefix.ll",'-o',"$prefix.bc") "$($case.name) assemble"
        $null = Invoke-CleanupProcess $python @('-c',$instrumentScript,$PSScriptRoot,"$prefix.ll","$prefix.audit.ll") "$($case.name) instrument"
        $null = Invoke-CleanupProcess $clang @('-Wno-override-module',"-DEXPECTED_ALLOCATIONS=$($case.allocations)","$prefix.audit.ll",$shim,'-O1','-o',"$prefix.exe",'-lws2_32','-lshell32','-lbcrypt','-lole32') "$($case.name) link"
        $item.output = (Invoke-CleanupProcess "$prefix.exe" @() "$($case.name) execute").Replace("`r`n","`n").TrimEnd()
        if ($item.output -cne "$($case.expected)`nallocations=$($case.allocations),releases=$($case.allocations)") { throw "Cleanup count or stdout mismatch: $($item.output)" }
        $item.passed = $true
    } catch { $item.error = $_.Exception.Message }
    [pscustomobject]$item
}
$inputHashesEnd = Get-AuditInputHashes
$inputsStable = @($inputHashes.GetEnumerator() | Where-Object {
    $inputHashesEnd[$_.Key] -cne $_.Value
}).Count -eq 0
$passed = @($results | Where-Object passed).Count
$report = [ordered]@{
    status = if ($passed -eq $cases.Count -and $inputsStable) { 'passed' } else { 'failed' }
    compiler = $compilerPath
    compilerSha256 = $compilerHash
    passed = $passed
    completed = $passed
    total = $cases.Count
    cases = @($results)
    inputsStable = $inputsStable
    processesStopped = $true
    inputHashesStart = $inputHashes
    inputHashesEnd = $inputHashesEnd
}
$report | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $resultPath -Encoding utf8
if (-not $inputsStable) { throw 'Cleanup audit inputs changed during verification' }
if ($report.passed -ne $report.total) {
    $failed = @($results | Where-Object {-not $_.passed} | Select-Object fixture,error)
    throw "Owned array cleanup $($report.passed)/$($report.total): $($failed | ConvertTo-Json -Compress)"
}
Write-Host "[owned array cleanup] PASS $($report.passed)/$($report.total) exact allocation/release counts."
