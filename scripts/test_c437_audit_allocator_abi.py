from pathlib import Path
import json
import subprocess
import unittest


class AuditOutputTests(unittest.TestCase):
    def test_audit_counts_follow_the_entire_program_output(self):
        source = Path(__file__).with_name('verify-c437-current-source.ps1').resolve()
        script = r'''
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$tokens = $null
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($args[0], [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw 'Invalid production source' }
$reader = $ast.Find({
    param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
        $node.Name -ceq 'Get-C437AuditCounts'
}, $true)
if ($null -eq $reader) { throw 'Missing allocation audit output reader' }
. ([scriptblock]::Create($reader.Extent.Text))

# C424_COPY_TAIL reports its own counters before the allocation wrapper writes its line.
$program = "first=1,second=2,code=7`nallocations=2,releases=2,invalid=0`n"
$summary = "allocations=0,releases=0,invalid=0`r`n"
$counts = Get-C437AuditCounts $program ($program + $summary)
if ($counts.allocationCount -ne 0 -or $counts.releaseCount -ne 0 -or $counts.invalidReleaseCount -ne 0) {
    throw 'Program counters were attributed to the audit wrapper'
}
$unbalanced = Get-C437AuditCounts $program ($program + "allocations=12,releases=9,invalid=1`n")
if ($unbalanced.allocationCount -ne 12 -or $unbalanced.releaseCount -ne 9 -or $unbalanced.invalidReleaseCount -ne 1) {
    throw 'A valid program line masked the failing wrapper counters'
}
foreach ($prefix in @('', "ok`n", 'no final newline')) {
    $ordinary = Get-C437AuditCounts $prefix ($prefix + "allocations=7,releases=7,invalid=0`n")
    if ($ordinary.allocationCount -ne 7 -or $ordinary.releaseCount -ne 7) { throw 'Lost wrapper count' }
}
$rejected = 0
foreach ($bad in @($program, $summary, ($program + $summary + $summary),
                   ("FIRST" + $program.Substring(5) + $summary), ($program + $summary + "extra`n"),
                   ($program + "allocations=x,releases=2,invalid=0`n"), ($program + $summary.TrimEnd()))) {
    try { Get-C437AuditCounts $program $bad | Out-Null }
    catch [FormatException] { $rejected++; continue }
    throw 'Accepted missing, ambiguous or changed audit output'
}
Write-Output $rejected
'''
        script = script.replace('$args[0]', "'" + str(source).replace("'", "''") + "'")
        result = subprocess.run(['pwsh', '-NoProfile', '-Command', script],
                                capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '7')


class ProcessTrackingTests(unittest.TestCase):
    def test_pid_reuse_and_late_descendants(self):
        source = Path(__file__).with_name('verification-descendants.ps1').resolve()
        script = r'''
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
. $args[0]
$start = [datetime]::new(638000000000000000, [DateTimeKind]::Utc)
function New-Row($id, $parent, $offset) {
    [pscustomobject]@{ProcessId=$id; ParentProcessId=$parent; CreationDate=$start.AddSeconds($offset)}
}
function Get-CimInstance { $script:snapshot }
$seen = @{}
$snapshot = @((New-Row 47200 10 0), (New-Row 51292 47200 -900), (New-Row 25856 51292 -899), (New-Row 12 47200 0))
Observe-Descendants 47200 ($start.AddTicks(9)) $seen
if ($seen.Count -ne 1 -or !$seen.ContainsKey(12)) { throw 'stale child or lost equal-time child' }
$snapshot += @((New-Row 13 12 1), (New-Row 14 13 -1))
Observe-Descendants 47200 $start $seen
if ($seen.Count -ne 2 -or !$seen.ContainsKey(13)) { throw 'late child or stale grandchild' }
# The root can exit before a later poll. A surviving child is still observable.
$snapshot = @((New-Row 12 47200 0), (New-Row 13 12 1), (New-Row 15 47200 1))
Observe-Descendants 47200 $start $seen
if ($seen.Count -ne 3 -or !$seen.ContainsKey(15)) { throw 'lost child after root exit' }
# Follow the original live parent, excluding a replacement root and a stale tree.
$snapshot = @((New-Row 47200 2 3), (New-Row 16 47200 4), (New-Row 13 12 1), (New-Row 17 13 4))
Observe-Descendants 47200 $start $seen
if ($seen.Count -ne 4 -or !$seen.ContainsKey(17) -or $seen.ContainsKey(16)) { throw 'root PID reuse' }
$snapshot = @((New-Row 12 100 2), (New-Row 13 12 1))
if ((@(Get-LiveDescendants $seen) -join ',') -cne '13') { throw 'live orphan lost or reused PID included' }
$snapshot = @()
if (@(Get-LiveDescendants $seen).Count) { throw 'exited descendants still live' }
# A stale process can have many current children sharing its original parent PID.
$snapshot = @((New-Row 110 101 -500)) + @(111..121 | ForEach-Object { New-Row $_ 110 -400 })
$seen = @{}
Observe-Descendants 101 $start $seen
if ($seen.Count) { throw 'unrelated process tree predates verification' }
'''
        script = script.replace('$args[0]', "'" + str(source).replace("'", "''") + "'")
        result = subprocess.run(['pwsh', '-NoProfile', '-Command', script],
                                capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)


class AuditAllocationAbiTests(unittest.TestCase):
    def test_actual_converter_handles_both_allocation_abis_and_rejects_bypasses(self):
        source = Path(__file__).with_name('verify-c437-current-source.ps1').resolve()
        script = r'''
$ErrorActionPreference='Stop'
$tokens=$null; $errors=$null
$ast=[System.Management.Automation.Language.Parser]::ParseFile($args[0],[ref]$tokens,[ref]$errors)
if ($errors.Count) { throw 'Invalid production source' }
$function=@($ast.FindAll({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -ceq 'Convert-C437AuditLlvm'},$true))
if ($function.Count -ne 1) { throw 'Missing single production converter' }
. ([scriptblock]::Create($function[0].Extent.Text))
$passed=0
foreach ($kind in @('managed','native')) {
    foreach ($family in @('legacy','current')) {
        $entry=if($kind -ceq 'native'){'define i32 @main() {'}else{'define i32 @sollang_start() {'}
        $allocate=if($family -ceq 'legacy'){'malloc'}else{'sollang_alloc'}
        $release=if($family -ceq 'legacy'){'free'}else{'sollang_free'}
        $resize=if($family -ceq 'legacy'){'realloc'}else{'sollang_realloc'}
        $inputText="declare ptr @$allocate(i64)`ndeclare void @$release(ptr)`ndeclare ptr @$resize(ptr,i64)`ndefine internal ptr @sollang_alloc(i64 %bytes) {`n ret ptr null`n}`n"+$entry+"`n %p = call ptr @$allocate(i64 8)`n call void @$release(ptr %p)`n %q = call ptr @$resize(ptr %p, i64 16)`n store ptr @$release, ptr %callback`n ret i32 0`n}"
        $actual=Convert-C437AuditLlvm -LlvmText $inputText -CompilerKind $kind -CaseId "$kind-$family"
        foreach($required in @('call ptr @c437_audit_malloc(','call void @c437_audit_free(','call ptr @c437_audit_realloc(','ptr @c437_audit_free','@slg_program_main()')) {
            if(-not $actual.Contains($required)){throw "Missing instrumentation $required"}
        }
        $passed++
    }
}
foreach ($kind in @('managed','native')) {
    $entry=if($kind -ceq 'native'){'define i32 @sollang_start() {'}else{'define dso_local i32 @sollang_start() local_unnamed_addr {'}
    $literal='@label = private constant [16 x i8] c"@sollang_start()"'
    $comment='; @sollang_start() call ptr @malloc( ptr @free, @c437_audit_free'
    $callback='  store ptr @free_extra, ptr %callback'
    $wrapper='define void @sollang_process_start() noreturn {'
    $module=@($literal,$comment,$entry,$callback,'  ret i32 0','}',$wrapper,'  %code = call i32 @sollang_start()','  unreachable','}') -join "`n"
    $actual=Convert-C437AuditLlvm -LlvmText $module -CompilerKind $kind -CaseId current
    foreach ($required in @($literal,$comment,$callback,$wrapper,$entry.Replace('@sollang_start()', '@slg_program_main()'),'  %code = call i32 @slg_program_main()')) {
        if(-not $actual.Contains($required)){throw "Entry or literal drift: $required"}
    }
    $passed++
}
$rejected=0
$invalid=@(
    'define i32 @main() { call ptr @c437_audit_malloc(i64 8) }'
    'define i32 @wrong_main() { }'
    "define i32 @main() {`n call ptr @sollang_alloc (i64 8)`n}"
    "define i32 @sollang_start() { }`ndefine i32 @main() { }"
    "define i32 @sollang_start() { }`ndefine i32 @sollang_start() { }"
    "define i32 @sollang_start() { }`ndefine i32 @slg_program_main() { }"
    'define void @sollang_start() { }'
)
foreach($bad in $invalid) {
    try { Convert-C437AuditLlvm -LlvmText $bad -CompilerKind native -CaseId negative | Out-Null }
    catch { $rejected++;continue }
    throw "Forbidden audit bypass accepted: $bad"
}
@{normal=$passed;negativeRejected=$rejected}|ConvertTo-Json -Compress
'''
        script = script.replace('$args[0]', "'" + str(source).replace("'", "''") + "'")
        result = subprocess.run(['pwsh', '-NoProfile', '-Command', script],
                                capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {'normal': 6, 'negativeRejected': 7})


if __name__ == '__main__':
    unittest.main()
