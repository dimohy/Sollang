[CmdletBinding()]
param([string]$RepositoryRoot = (Split-Path -Parent $PSScriptRoot))

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$tokens = $null
$errors = $null
$verifier = Join-Path $RepositoryRoot 'scripts/verify-project-progress.ps1'
$tree = [Management.Automation.Language.Parser]::ParseFile($verifier, [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw 'Project progress verifier has syntax errors' }
$functions = @($tree.FindAll({
    param($node)
    $node -is [Management.Automation.Language.FunctionDefinitionAst] -and
        $node.Name -ceq 'Assert-ProjectStageProgress'
}, $false))
if ($functions.Count -ne 1) { throw 'Project stage progress verifier is missing' }
. ([scriptblock]::Create($functions[0].Extent.Text))

function New-Stages([string]$Stage2, [string]$Stage3) {
    @([pscustomobject]@{ name = 'stage2'; status = $Stage2 },
      [pscustomobject]@{ name = 'stage3'; status = $Stage3 })
}

function New-Projection([object[]]$Gates, [int]$Complete) {
    [pscustomobject]@{
        scope = 'current-goal'
        evidenceReference = 'scripts/contracts/active-goal-progress.json#/stageGates'
        gates = $Gates
        total = 2
        complete = $Complete
        completePercent = $Complete * 50
    }
}

function Assert-Rejected([scriptblock]$Action, [string]$Expected) {
    try { & $Action; throw 'EXPECTED_STAGE_PROGRESS_REJECTION' }
    catch { if ($_.Exception.Message -cne $Expected) { throw } }
}

$pending = New-Stages pending pending
$stage2Running = New-Stages running pending
$stage3Running = New-Stages complete running
$complete = New-Stages complete complete
Assert-ProjectStageProgress (New-Projection $pending 0) $pending
Assert-ProjectStageProgress (New-Projection $stage2Running 0) $stage2Running
Assert-ProjectStageProgress (New-Projection $stage3Running 1) $stage3Running
Assert-ProjectStageProgress (New-Projection $complete 2) $complete

$beforeStage2 = New-Stages running running
Assert-Rejected { Assert-ProjectStageProgress (New-Projection $beforeStage2 0) $beforeStage2 } 'PROJECT_STAGE_PROGRESS_OUT_OF_ORDER'
Assert-Rejected { Assert-ProjectStageProgress (New-Projection $complete 2) $pending } 'PROJECT_STAGE_PROGRESS_GATES_INVALID'
Assert-Rejected { Assert-ProjectStageProgress (New-Projection $complete 0) $complete } 'PROJECT_STAGE_PROGRESS_COUNTS_INVALID'
$historical = New-Projection $complete 2
$historical.scope = 'historical'
Assert-Rejected { Assert-ProjectStageProgress $historical $complete } 'PROJECT_STAGE_PROGRESS_SCOPE_INVALID'

Write-Host '[project stage progress] PASS 8/8 ordered-state, current-scope, and count controls.'
