param([Parameter(Mandatory)][string]$CandidateArchive)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
function Read-ArchivedText($Path,$Suffix){
 $zip=[IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $Path).Path)
 try {
  $e=@($zip.Entries | Where-Object { $_.FullName.EndsWith($Suffix,[StringComparison]::Ordinal) })
  if($e.Count -ne 1){throw "Expected one archive member $Suffix in $Path"}
  $ms=[IO.MemoryStream]::new()
  try {
   $stream=$e[0].Open()
   try{$stream.CopyTo($ms)}finally{$stream.Dispose()}
   $bytes=$ms.ToArray()
   [ordered]@{path=$Path;archiveSha256=(Get-FileHash -LiteralPath $Path).Hash;member=$e[0].FullName;sha256=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($bytes));text=[Text.Encoding]::UTF8.GetString($bytes)}
  }finally{$ms.Dispose()}
 }finally{$zip.Dispose()}
}

$prefix='arguments20805-native6'
$report=(Read-ArchivedText $CandidateArchive "$prefix/result.json").text|ConvertFrom-Json -AsHashtable
$expected=[ordered]@{
 none=@('[]',0,'310a')
 unicode=@('[[49556,55357,56832]]',0,'320aec8694f09f98800a')
 empty=@('[[]]',0,'320a0a')
 high=@('[[55296]]',1,'300a')
 low=@('[[56320]]',1,'300a')
 partial=@('[[65],[55296]]',1,'300a')
}
if(!$report.inputsStable -or !$report.processesStopped -or $report.completed -ne 6 -or $report.total -ne 6){throw 'Original candidate run is incomplete'}
$results=foreach($label in $expected.Keys){
 $child=(Read-ArchivedText $CandidateArchive "$prefix/$label/child.json").text|ConvertFrom-Json -AsHashtable
 $case=$report.cases|Where-Object id -ceq $label
 $process=@($report.processes|Where-Object {$_.command[-1] -match ('[\\/]'+$label+'[\\/]child\.json$')})
 $stdout=Read-ArchivedText $CandidateArchive "$prefix/$label/run.stdout"
 $stderr=Read-ArchivedText $CandidateArchive "$prefix/$label/run.stderr"
 $stdoutHex=[Convert]::ToHexString([Text.Encoding]::UTF8.GetBytes($stdout.text)).ToLowerInvariant()
 $caseExpected=$expected[$label]
 if($process.Count -ne 1 -or !$process[0].shutdownConfirmed -or !$child.shutdownConfirmed -or $label -cne $case.id -or !$case.passed -or !$case.stdoutExact -or $process[0].command[2] -cne $child.program -or ($process[0].command[3] -replace '\s','') -cne $caseExpected[0] -or (ConvertTo-Json -InputObject $child.argumentCodeUnits -Compress -Depth 5) -cne $caseExpected[0] -or $child.exit -ne $caseExpected[1] -or $case.runtimeExit -ne $child.exit -or $process[0].exit -ne $child.exit -or $stdoutHex -cne $caseExpected[2] -or $stderr.text.Length -ne 0){throw "Original child exit, argument or byte output did not match for $label"}
 [ordered]@{case=$label;programExit=$child.exit;stdoutHex=$stdoutHex;casePassed=$true}
}
[ordered]@{completed=$results.Count;total=$expected.Count;cases=$results}|ConvertTo-Json -Depth 5 -Compress

