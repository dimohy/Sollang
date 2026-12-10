param(
    [Parameter(Mandatory)][string]$Compiler,
    [Parameter(Mandatory)][ValidateSet('linux-stage2', 'linux-stage3')][string]$Label,
    [Parameter(Mandatory)][string]$Distribution,
    [Parameter(Mandatory)][string]$LlvmRoot,
    [Parameter(Mandatory)][string]$StdlibRoot,
    [Parameter(Mandatory)][string]$RepositoryRoot,
    [Parameter(Mandatory)][string]$OutputDirectory,
    [Parameter(Mandatory)][ValidateRange(1, 64)][int]$Jobs,
    [string[]]$Fixture
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'linux-stage-runtime-inputs.ps1')
. (Join-Path $PSScriptRoot 'verification-process.ps1')

$batch = Join-Path $PSScriptRoot 'verify-native-exact-fixture-batch.ps1'
$fixtureParameter = (Get-Command $batch).ScriptBlock.Ast.ParamBlock.Parameters |
    Where-Object { $_.Name.VariablePath.UserPath -ceq 'Fixture' }
$fixtures = if ($PSBoundParameters.ContainsKey('Fixture')) { $Fixture } else { @($fixtureParameter.DefaultValue.SafeGetValue()) }
$reportPath = Join-Path $OutputDirectory "$Label-batch-results.json"
$evidencePath = Join-Path $OutputDirectory "$Label-exact-input.json"

function Read-LinuxExactExecutionRecord {
    param([string]$Path)

    $content = [IO.File]::ReadAllText($Path)
    try { $content | ConvertFrom-Json -AsHashtable }
    catch [System.ArgumentException] { return $null }
}

$compilerHash = (Get-FileHash -LiteralPath $Compiler -Algorithm SHA256).Hash
$runtimeInputs = @{
    CompilerHash = $compilerHash; RepositoryRoot = $RepositoryRoot; OutputDirectory = $OutputDirectory
    Distribution = $Distribution; LlvmRoot = $LlvmRoot; StdlibRoot = $StdlibRoot; Jobs = $Jobs; Fixtures = $fixtures
}
function Get-VerifiedLinuxExactExecution {
    param([string]$PriorLabel, [switch]$AllowPartial)

    if (-not $fingerprint) { return $null }
    $priorReportPath = Join-Path $OutputDirectory "$PriorLabel-batch-results.json"
    $priorEvidencePath = Join-Path $OutputDirectory "$PriorLabel-exact-input.json"
    if (-not [IO.File]::Exists($priorEvidencePath) -or -not [IO.File]::Exists($priorReportPath)) { return $null }
    $proof = Read-LinuxExactExecutionRecord -Path $priorEvidencePath
    if ($proof -is [System.Collections.IDictionary] -and $proof['schemaVersion'] -eq 1 -and
        $proof['inputSha256'] -ceq $fingerprint -and
        $proof['reportSha256'] -ceq (Get-FileHash -LiteralPath $priorReportPath -Algorithm SHA256).Hash) {
        $report = Read-LinuxExactExecutionRecord -Path $priorReportPath
        if ($report -is [System.Collections.IDictionary] -and
            $report['label'] -ceq $PriorLabel -and $report['platform'] -ceq 'linux' -and
            $report['compilerSha256'] -ceq $compilerHash -and $report['total'] -eq $fixtures.Count -and
            ($report['phaseFixturePlan'] -join "`n") -ceq ($fixtures -join "`n")) {
            $rows = @($report['results'])
            if ($rows.Count -ne $report['completed'] -or $rows.Count -gt $fixtures.Count -or
                $report['missing'] -ne ($fixtures.Count - $rows.Count)) { return $null }
            $names = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
            $passed = 0
            foreach ($row in $rows) {
                if ($row -isnot [Collections.IDictionary] -or $row['Success'] -isnot [bool] -or
                    $row['Fixture'] -cnotin $fixtures -or -not $names.Add($row['Fixture'])) { return $null }
                if ($row['Success']) {
                    if ($row['Error'] -cne '') { return $null }
                    $passed++
                }
            }
            if ($report['passed'] -ne $passed -or $report['failed'] -ne ($rows.Count - $passed)) { return $null }
            if (($report['state'] -ceq 'passed' -and $passed -eq $fixtures.Count) -or
                ($AllowPartial -and $report['state'] -ceq 'failed' -and $passed -gt 0 -and $report['failed'] -gt 0)) {
                return [pscustomobject]@{ Report = $report; Path = $priorReportPath; Sha256 = $proof['reportSha256'] }
            }
        }
    }
}

function Write-LinuxExactExecutionProof {
    $proof = [ordered]@{
        schemaVersion = 1; inputSha256 = $fingerprint
        reportSha256 = (Get-FileHash -LiteralPath $reportPath -Algorithm SHA256).Hash
    }
    Write-VerificationExecutionRecord -Path $evidencePath -Record $proof
}

$fingerprint = Get-LinuxStageRuntimeFingerprint @runtimeInputs
if (Get-VerifiedLinuxExactExecution -PriorLabel $Label) {
    Assert-VerificationCancellationNotRequested
    Write-Host "[native exact batch] Reuse $($fixtures.Count) verified $Label fixtures from the prior invocation."
    exit 0
}
if ($Label -ceq 'linux-stage3') {
    $stage2 = Get-VerifiedLinuxExactExecution -PriorLabel 'linux-stage2'
    if ($null -ne $stage2) {
        Assert-VerificationCancellationNotRequested
        $report = $stage2.Report
        $report.label = $Label
        $report.reusedExecution = [ordered]@{
            path = $stage2.Path; sha256 = $stage2.Sha256; inputSha256 = $fingerprint
        }
        Write-VerificationExecutionRecord -Path $reportPath -Record $report
        Write-LinuxExactExecutionProof
        Write-Host "[native exact batch] Reuse $($fixtures.Count) verified Linux Stage2 fixtures for Stage3."
        exit 0
    }
}

$partial = Get-VerifiedLinuxExactExecution -PriorLabel $Label -AllowPartial
$retryArguments = @{}
if ($null -ne $partial) { $retryArguments.RetainedLinuxExactReportSha256 = $partial.Sha256 }
$executionId = [guid]::NewGuid().ToString('N')
$batchExit = 0
$failure = $null
try {
    & $batch -Compiler $Compiler -Label $Label -Platform linux -Distribution $Distribution `
        -LlvmRoot $LlvmRoot -StdlibRoot $StdlibRoot -RepositoryRoot $RepositoryRoot `
        -OutputDirectory $OutputDirectory -Jobs $Jobs -Fixture $fixtures -BatchExecutionId $executionId @retryArguments
    $batchExit = $LASTEXITCODE
} catch {
    $failure = $_
}
$currentReport = if ([IO.File]::Exists($reportPath)) { Read-LinuxExactExecutionRecord -Path $reportPath }
if ($fingerprint -and $currentReport -is [System.Collections.IDictionary] -and
    $currentReport['executionId'] -ceq $executionId -and $currentReport['state'] -cin @('passed', 'failed') -and
    $compilerHash -ceq (Get-FileHash -LiteralPath $Compiler -Algorithm SHA256).Hash -and
    $fingerprint -ceq (Get-LinuxStageRuntimeFingerprint @runtimeInputs)) {
    Assert-VerificationCancellationNotRequested
    Write-LinuxExactExecutionProof
}
if ($failure) { throw $failure }
if ($batchExit -ne 0) { exit $batchExit }
