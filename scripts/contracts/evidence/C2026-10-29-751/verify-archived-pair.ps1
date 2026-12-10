[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$BaselineResult,
    [Parameter(Mandatory)][string]$CandidateResult,
    [Parameter(Mandatory)][string]$Oracle
)

$ErrorActionPreference = 'Stop'
$fixtureId = 'ordinary-upper-fail'
$baseline = Get-Content -LiteralPath $BaselineResult -Raw | ConvertFrom-Json -AsHashtable
$candidate = Get-Content -LiteralPath $CandidateResult -Raw | ConvertFrom-Json -AsHashtable
$contract = Get-Content -LiteralPath $Oracle -Raw | ConvertFrom-Json -AsHashtable
$expected = $contract.cases | Where-Object id -ceq $fixtureId

function Get-Pair([hashtable]$Result) {
    if (!$Result.inputsStable -or !$Result.processesStopped) {
        throw 'Archived execution is not terminal with stable inputs'
    }
    $processes = @($Result.processes | Where-Object {
        $_.command -and (($_.command -join ' ').Contains("\$fixtureId\"))
    })
    if ($processes.Count -ne 2 -or $processes[0].command[1] -cne 'build' -or
        !$processes[0].shutdownConfirmed -or !$processes[1].shutdownConfirmed -or
        $processes[0].command[4] -cne $processes[1].command[0]) {
        throw 'Archived compiler invocation and runtime product do not match'
    }
    $case = $Result.cases | Where-Object id -ceq $fixtureId
    if ($processes[0].exit -ne $case.buildExit -or $processes[1].exit -ne $case.runExit) {
        throw 'Archived process exit differs from the case outcome'
    }
    [ordered]@{ build = $processes[0]; run = $processes[1]; test = $case }
}

$old = Get-Pair $baseline
$new = Get-Pair $candidate
$fixtureHash = (Get-FileHash -LiteralPath $expected.source).Hash
if ($baseline.inputHashes[$old.build.command[2]] -cne $fixtureHash -or
    $candidate.inputHashes[$new.build.command[2]] -cne $fixtureHash -or
    ($old.build.command[5..($old.build.command.Count-1)] -join ' ') -cne
    ($new.build.command[5..($new.build.command.Count-1)] -join ' ')) {
    throw 'Historical compilation inputs differ'
}
$stdlib = [ordered]@{}
$paths = @($baseline.inputHashes.Keys | Where-Object { $_ -match '[\\/]stdlib[\\/]' })
if ($paths.Count -ne 144 -or @($candidate.inputHashes.Keys | Where-Object { $_ -match '[\\/]stdlib[\\/]' }).Count -ne 144) {
    throw 'Historical stdlib membership differs'
}
foreach ($path in $paths) {
    if (!$candidate.inputHashes.Contains($path) -or $candidate.inputHashes[$path] -cne $baseline.inputHashes[$path]) {
        throw "Historical stdlib bytes differ: $path"
    }
    $stdlib[$path] = $baseline.inputHashes[$path]
}
if ($old.test.passed -or $old.test.runExit -ne 0 -or $old.test.runStdout -cne 'converted=44' -or $old.test.runStderr -cne '') {
    throw 'Archived baseline must show the original silent truncation'
}
if (!$new.test.passed -or $new.test.buildExit -ne $expected.exit -or $new.test.runExit -ne $expected.expectedRuntimeExit -or
    $new.test.runStdout -cne $expected.stdout -or $new.test.runStderr -cne $expected.runStderr -or
    $old.test.expectedRuntimeExit -ne $expected.expectedRuntimeExit -or $new.test.expectedRuntimeExit -ne $expected.expectedRuntimeExit) {
    throw 'Candidate runtime did not match the original bounds-check oracle'
}
[ordered]@{
    status = 'passed'
    fixtureSha256 = $fixtureHash
    stdlibInputs = $stdlib
    oracleSha256 = (Get-FileHash -LiteralPath $Oracle).Hash
    priorRunExit = $old.test.runExit
    priorRunStdout = $old.test.runStdout
    candidateRunExit = $new.test.runExit
    candidateRunStderr = $new.test.runStderr
    baselineBuild = $old.build
    baselineRun = $old.run
    candidateBuild = $new.build
    candidateRun = $new.run
} | ConvertTo-Json -Depth 9

