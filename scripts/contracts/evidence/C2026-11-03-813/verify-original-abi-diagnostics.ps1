param([Parameter(Mandatory)][string]$EvidenceRoot)
$ErrorActionPreference='Stop'
function Read-Record([string]$Name){
    Get-Content -Raw -LiteralPath "$EvidenceRoot/$Name.json" | ConvertFrom-Json -AsHashtable
}
$managed=Read-Record 'handle25808-affine-managed'
$native=Read-Record 'handle25814-affine-native'
$controls=Read-Record 'handle25812-native'
$managedCase=$managed.cases | Where-Object id -ceq 'managed'
$nativeCase=$native.cases | Where-Object id -ceq 'native'
$other=$controls.cases | Where-Object id -ceq 'distinct-aliases'
$duplicate=$controls.cases | Where-Object id -ceq 'true-duplicate'
$nativeBuild=$native.processes | Where-Object { $_.command -contains 'build' }
$managedBuild=$managed.processes | Where-Object { $_.command -contains 'build' }
$controlBuilds=@($controls.processes | Where-Object { $_.command -contains 'build' })
$nativeLog="$EvidenceRoot/logs/handle25814-affine-native/native/build.stderr"
$nativeText=Get-Content -Raw -LiteralPath $nativeLog
$toolPath=$nativeBuild.command[0]
$fixture=$nativeBuild.command[2]
$typeId=$managedCase.diagnosticTypeId
if(!$managedCase.passed -or !$nativeCase.passed -or !$other.passed -or !$duplicate.passed -or $managedBuild.exit -ne 1 -or $nativeBuild.exit -ne 1 -or !$nativeBuild.shutdownConfirmed -or !$managedBuild.shutdownConfirmed -or $typeId -le 0 -or $nativeCase.diagnosticTypeId -ne $typeId -or !$native.inputHashes[$fixture] -or $native.inputHashes[$fixture] -cne $managed.inputHashes[$fixture] -or $controlBuilds.Count -ne 2 -or @($controlBuilds | Where-Object { $_.command[0] -cne $toolPath -or !$_.shutdownConfirmed }).Count -ne 0 -or !$native.inputHashes[$toolPath] -or $native.inputHashes[$toolPath] -cne $controls.inputHashes[$toolPath]){
    throw 'Native and managed observations or control build inputs do not agree'
}
if((Get-FileHash -LiteralPath $nativeLog).Hash -cne $nativeBuild.stderrSha256 -or $nativeBuild.stderrSha256 -cne $managedBuild.stderrSha256 -or $nativeCase.stderr -cne $managedCase.stderr -or ($nativeText -replace '
',[char]10) -cne $nativeCase.stderr -or $nativeText.TrimEnd([char]13,[char]10) -cne "sollang: type '$typeId' is not a fixed-width library ABI type" -or $other.runExit -ne 0 -or $other.runStdout -cne 'distinct aliases' -or $duplicate.buildExit -ne 1 -or $duplicate.buildStderr -notmatch "function 'counter\.create' already exists$"){
    throw 'ABI rejection and native alias controls do not match the preserved observations'
}
[ordered]@{
    status='passed';cases=3;nativeBuildExit=$nativeBuild.exit;diagnosticTypeId=$typeId
    diagnostic=$nativeCase.stderr;distinctAliasesRunExit=$other.runExit;duplicateAliasBuildExit=$duplicate.buildExit
} | ConvertTo-Json -Compress

