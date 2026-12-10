$ErrorActionPreference='Stop'
function Read-ArchivedTrial([string]$Name){
    $inputStream=[IO.File]::OpenRead((Join-Path $PSScriptRoot "$Name.json.gz"))
    try {
        $compressed=[IO.Compression.GzipStream]::new($inputStream,[IO.Compression.CompressionMode]::Decompress)
        try {
            $reader=[IO.StreamReader]::new($compressed)
            try { $reader.ReadToEnd() | ConvertFrom-Json -AsHashtable } finally { $reader.Dispose() }
        } finally { $compressed.Dispose() }
    } finally { $inputStream.Dispose() }
}
$managed=Read-ArchivedTrial 'original-managed'
$native=Read-ArchivedTrial 'original-candidate'
$label='borrowed-nested-local'
$managedCase=$managed.cases | Where-Object id -ceq $label
$nativeCase=$native.cases | Where-Object id -ceq $label
$managedBuild=$managed.processes | Where-Object { $_.stdoutPath -match '[\\/]borrowed-nested-local[\\/]build\.stdout$' }
$nativeBuild=$native.processes | Where-Object { $_.stdoutPath -match '[\\/]borrowed-nested-local[\\/]build\.stdout$' }
$log=Join-Path $PSScriptRoot 'original-candidate.stderr'
$actual=Get-Content -Raw -LiteralPath $log
if(!$managed.inputsStable -or !$managed.processesStopped -or !$native.inputsStable -or !$native.processesStopped -or !$managedCase.passed -or !$nativeCase.passed -or $managedBuild.exit -ne 1 -or $nativeBuild.exit -ne 1 -or !$managedBuild.shutdownConfirmed -or !$nativeBuild.shutdownConfirmed -or $actual.TrimEnd([char]13,[char]10) -cne $managedCase.buildStderr -or $managedCase.buildStderr -cne $nativeCase.buildStderr -or $actual -notmatch "owned value 'values' is borrowed and cannot be stored in owned binding 'request'" -or $actual -match 'must be consumed on every control-flow branch' -or (Get-FileHash -LiteralPath $log).Hash -cne $nativeBuild.stderrSha256 -or $nativeBuild.stderrSha256 -cne $managedBuild.stderrSha256){
    throw 'Archived managed and native borrowed storage observations differ'
}
foreach($control in 'owned-nested-local','fixed-nested-local'){
    $c0=$managed.cases | Where-Object id -ceq $control
    $c1=$native.cases | Where-Object id -ceq $control
    if(!$c0.passed -or !$c1.passed -or $c0.runExit -ne 0 -or $c1.runExit -ne 0 -or $c0.runStdout -cne '2' -or $c1.runStdout -cne '2'){
        throw "Archived positive control differs: $control"
    }
}
[ordered]@{status='passed';cases=3;expectedNegativeExit=1;diagnostic=$nativeCase.buildStderr;positiveOutputs=@('2','2')} |
    ConvertTo-Json -Compress

