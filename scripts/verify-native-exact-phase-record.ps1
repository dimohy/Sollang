[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Contract,
    [Parameter(Mandatory)][ValidateSet('managed','selfhost')][string]$CompilerSide,
    [switch]$RequirePaired,
    [switch]$LiveInputsOnly
)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$repositoryRoot=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
. (Join-Path $PSScriptRoot 'native-exact-fixture-receipt.ps1')
$contractPath=[IO.Path]::GetFullPath($Contract,$repositoryRoot)
$definition=Get-Content -LiteralPath $contractPath -Raw | ConvertFrom-Json
$python=(Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
$reader=Join-Path $PSScriptRoot 'verify-native-exact-phase-record.py'
# The producer remains strict about live paths. This read-only consumer keeps
# original path identities while checking byte-identical archived fixtures.
$script:ReadOnlyPhaseFile=(Get-Command Get-NativeExactPhaseFile).ScriptBlock
$script:ReadOnlyPhaseReference=(Get-Command Get-NativeExactPhaseReference).ScriptBlock
$script:ReadOnlyArchivedInputs=@{}
if (-not $LiveInputsOnly -and (Test-Path -LiteralPath (Join-Path $repositoryRoot 'artifacts/verification/archives/fixture-locations.json'))) {
    $locations=@(& $python $reader --archive-locations)
    if ($LASTEXITCODE -ne 0) { throw 'READONLY_PHASE_ARCHIVE_LOCATIONS_INVALID' }
    $script:ReadOnlyArchivedInputs=($locations -join "`n") | ConvertFrom-Json -AsHashtable
}
function Get-NativeExactPhaseFile {
    param([string]$RepositoryRoot,[string]$Path)
    $logical=[IO.Path]::GetFullPath($Path,$RepositoryRoot)
    if ($script:ReadOnlyArchivedInputs.ContainsKey($logical)) { return $logical }
    return & $script:ReadOnlyPhaseFile $RepositoryRoot $Path
}
function Get-NativeExactPhaseReference {
    param([string]$RepositoryRoot,[string]$Path)
    $logical=[IO.Path]::GetFullPath($Path,$RepositoryRoot)
    if ($script:ReadOnlyArchivedInputs.ContainsKey($logical)) {
        $entry=$script:ReadOnlyArchivedInputs[$logical]
        $physical=& $script:ReadOnlyPhaseFile $RepositoryRoot $entry.physical
        $digest=(Get-FileHash -LiteralPath $physical -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($digest -ine $entry.reference.sha256) {
            throw "READONLY_PHASE_ARCHIVE_INPUT_DRIFT: $Path ($digest != $($entry.reference.sha256))"
        }
        return [ordered]@{path=$entry.reference.path;sha256=$digest}
    }
    return & $script:ReadOnlyPhaseReference $RepositoryRoot $Path
}
$compilerPath=[IO.Path]::GetFullPath($definition.compilerBinaries.$CompilerSide.path,$repositoryRoot)
$runnerPath=Join-Path $PSScriptRoot 'verify-native-exact-fixture-batch.ps1'
$context=Get-NativeExactPhaseContext $repositoryRoot $contractPath $CompilerSide $compilerPath $runnerPath
if ($definition.phase -cne 'parsing') {
    $adapter=Join-Path $PSScriptRoot 'source_phase_context.py'
    $producer=Join-Path $PSScriptRoot 'verify-source-phase.ps1'
    $expanded=$context | ConvertTo-Json -Depth 60 -EscapeHandling EscapeNonAscii |
        & $python $adapter --root $repositoryRoot --enrich --runner $producer
    if ($LASTEXITCODE -ne 0) { throw 'READONLY_PHASE_SOURCE_CONTEXT_INVALID' }
    $context=$expanded | ConvertFrom-Json
}
$evidence=[IO.Path]::GetFullPath($definition.evidenceDirectory,$repositoryRoot)
$recordPath=Join-Path $evidence "$CompilerSide-phase-execution.json"
$readerArguments=@($reader,'--record',$recordPath)
if($RequirePaired){
    if($CompilerSide -cne 'selfhost'){throw 'READONLY_PHASE_PAIRED_SIDE'}
    $readerArguments+=@('--paired-record',(Join-Path $evidence 'paired-phase-execution.json'))
}
$context | ConvertTo-Json -Depth 50 -EscapeHandling EscapeNonAscii | & $python @readerArguments
if($LASTEXITCODE -ne 0){throw 'READONLY_PHASE_VERIFICATION_FAILED'}
