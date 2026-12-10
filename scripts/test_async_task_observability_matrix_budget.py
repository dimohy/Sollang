"""Check the production matrix deadline before any compiler is launched."""
import json
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parent.parent
MATRIX = ROOT / "scripts/verify-managed-async-task-observability-matrix.ps1"
SCHEMA = ROOT / "scripts/contracts/async-task-observability-managed-matrix-result.schema.json"
HISTORICAL = ROOT / "scripts/contracts/evidence/source13293/coroutine14925/managed13-14935.json"


def ps(script):
    result = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
                            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(result.stdout)


class MatrixCaseBudgetTests(unittest.TestCase):
    def test_native_switch_is_not_overwritten_by_process_capture(self):
        actual = ps(f"""
            $ast=[Management.Automation.Language.Parser]::ParseFile('{MATRIX.as_posix()}',[ref]$null,[ref]$null)
            $assignments=@($ast.FindAll({{param($node) $node -is [Management.Automation.Language.AssignmentStatementAst] -and $node.Left -is [Management.Automation.Language.VariableExpressionAst] -and $node.Left.VariablePath.UserPath -ieq 'Native'}},$true))
            @{{conflictingAssignments=$assignments.Count}} | ConvertTo-Json -Compress
        """)
        self.assertEqual(0, actual['conflictingAssignments'])

    def actual_functions(self, names):
        selected = ','.join("'" + name + "'" for name in names)
        return f"""
            $ast = [Management.Automation.Language.Parser]::ParseFile('{MATRIX.as_posix()}', [ref]$null, [ref]$null)
            foreach ($name in @({selected})) {{
                $function = $ast.Find({{param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $name}}, $true)
                Invoke-Expression $function.Extent.Text
            }}
        """

    def test_native_case_and_aggregate_budget_before_cost(self):
        actual = ps(self.actual_functions(['Get-RemainingCaseSeconds']) + """
            $failures=@()
            foreach ($aggregate in @(900000,900001)) {
                try { Get-RemainingCaseSeconds 0 $true $aggregate; throw 'ACCEPTED' }
                catch { $failures += $_.Exception.Message }
            }
            @{ ordinary=(Get-RemainingCaseSeconds 0 $true 0); near=(Get-RemainingCaseSeconds 0 $true 899000); failures=$failures } | ConvertTo-Json -Compress
        """)
        self.assertEqual(180, actual['ordinary'])
        self.assertEqual(1, actual['near'])
        self.assertEqual(['ASYNC_TASK_OBSERVABILITY_AGGREGATE_BUDGET_EXHAUSTED'] * 2, actual['failures'])

    def test_clock_observation_rejects_other_cases_and_runtime_errors(self):
        actual = ps(self.actual_functions(['Test-DeferredClockMismatch']) + """
            $c=[pscustomobject]@{ExitCode=0;StderrBytes=[byte[]]@()}
            $values=@((Test-DeferredClockMismatch 'normal-parent-child-states' $true $c),
                (Test-DeferredClockMismatch 'other' $true $c),
                (Test-DeferredClockMismatch 'normal-parent-child-states' $false $c))
            $c.ExitCode=1;$values+=Test-DeferredClockMismatch 'normal-parent-child-states' $true $c
            $c.ExitCode=0;$c.StderrBytes=[byte[]]@(1)
            $values+=Test-DeferredClockMismatch 'normal-parent-child-states' $true $c
            ConvertTo-Json -InputObject $values -Compress
        """)
        self.assertEqual([True,False,False,False,False],actual)

    def test_clock_failure_cannot_claim_original_or_matrix_success(self):
        actual = ps(f"""
            $record=Get-Content '{HISTORICAL.as_posix()}' -Raw|ConvertFrom-Json -AsHashtable
            function Accepted {{($record|ConvertTo-Json -Depth 32)|Test-Json -SchemaFile '{SCHEMA.as_posix()}' -ErrorAction SilentlyContinue}}
            $case=$record.cases|Where-Object id -EQ 'normal-parent-child-states'
            $case.passed=$false;$case.nativeExact=$false;$case.originalClockMismatch=$true
            $case.controlledClockExact=$true;$case.claimsOriginalRealClockPassed=$false
            $record.status='failed';$record.completed=12;$record.failure='clock';$record.failureIds=@('CLOCK')
            $normal=Accepted
            $case.claimsOriginalRealClockPassed=$true;$forged=Accepted
            $case.claimsOriginalRealClockPassed=$false;$record.status='passed';$record.completed=13;$record.failureIds=@();$record.Remove('failure')|Out-Null
            $whole=Accepted
            @{{normal=$normal;forged=$forged;whole=$whole}}|ConvertTo-Json -Compress
        """)
        self.assertEqual(dict(normal=True,forged=False,whole=False),actual)

    def test_native_browser_uses_original_compilation_only_command(self):
        actual = ps(self.actual_functions(['Get-NativeMatrixArguments']) + """
            $browser=Get-NativeMatrixArguments ([pscustomobject]@{id='browser-async-actionable-rejection'}) @('build','fixture','-O0') 'stdlib' 'fixture'
            $ordinary=Get-NativeMatrixArguments ([pscustomobject]@{id='negative-use-after-close'}) @('build','fixture','-O0') 'stdlib' 'fixture'
            @{browser=$browser;ordinary=$ordinary}|ConvertTo-Json -Compress
        """)
        self.assertEqual(['wasm-stdlib','stdlib','fixture'],actual['browser'])
        self.assertEqual(['build','fixture','-O0','--stdlib','stdlib'],actual['ordinary'])

    def test_browser_original_stream_cannot_be_normalized_or_redirected(self):
        actual = ps(self.actual_functions(['BytesEqual','Test-MatrixNativeBrowserRejection']) + """
            $expected=[Text.Encoding]::UTF8.GetBytes("; sollang semantic error: async functions are unavailable on the current target`n")
            $capture=[pscustomobject]@{ExitCode=1;StdoutBytes=$expected;StderrBytes=[byte[]]@()}
            $normal=Test-MatrixNativeBrowserRejection $capture $expected
            $capture.ExitCode=0;$wrongExit=Test-MatrixNativeBrowserRejection $capture $expected
            $capture.ExitCode=1;$capture.StderrBytes=$expected;$wrongStream=Test-MatrixNativeBrowserRejection $capture $expected
            $capture.StderrBytes=[byte[]]@();$capture.StdoutBytes=[Text.Encoding]::UTF8.GetBytes(([Text.Encoding]::UTF8.GetString($expected)).Trim())
            $trimmed=Test-MatrixNativeBrowserRejection $capture $expected
            @{normal=$normal;wrongExit=$wrongExit;wrongStream=$wrongStream;trimmed=$trimmed}|ConvertTo-Json -Compress
        """)
        self.assertEqual(dict(normal=True,wrongExit=False,wrongStream=False,trimmed=False),actual)

    def test_actual_schema_controls_reject_all_nine_false_successes(self):
        actual = ps(self.actual_functions(['Confirm-MatrixSchemaControls']) + f"""
            $record=Get-Content '{HISTORICAL.as_posix()}' -Raw|ConvertFrom-Json
            $count=Confirm-MatrixSchemaControls $record '{SCHEMA.as_posix()}'
            $record.status='failed'
            try {{Confirm-MatrixSchemaControls $record '{SCHEMA.as_posix()}';throw 'ACCEPTED'}}catch{{$failure=$_.Exception.Message}}
            @{{count=$count;failure=$failure}}|ConvertTo-Json -Compress
        """)
        self.assertEqual(dict(count=9,failure='ASYNC_MATRIX_SCHEMA_POSITIVE_REQUIRED'),actual)

    def test_composite_requires_unique_complete_source_mapping(self):
        actual = ps(f"""
            $record=Get-Content '{HISTORICAL.as_posix()}' -Raw|ConvertFrom-Json -AsHashtable
            function Accepted {{($record|ConvertTo-Json -Depth 32)|Test-Json -SchemaFile '{SCHEMA.as_posix()}' -ErrorAction SilentlyContinue}}
            $record.evidenceMode='composite-postverification'
            $missing=Accepted
            $record.sourceResults=@(@{{path='old.json';sha256=('A'*64);caseIds=@($record.cases[0..11].id)}},@{{path='new.json';sha256=('B'*64);caseIds=@($record.cases[12].id)}})
            $normal=Accepted
            $record.sourceResults[1].caseIds=@($record.cases[0].id);$duplicate=Accepted
            @{{missing=$missing;normal=$normal;duplicate=$duplicate}}|ConvertTo-Json -Compress
        """)
        self.assertEqual(dict(missing=False,normal=True,duplicate=False),actual)

    def test_alias_contract_and_missing_or_changed_source(self):
        actual = ps(self.actual_functions(['Get-MatrixAliasSource']) + f"""
            $contract=Get-Content '{(ROOT/'scripts/contracts/async-task-observability.json').as_posix()}' -Raw | ConvertFrom-Json
            $case=$contract.probeMatrix | Where-Object id -EQ 'boundary-session-id-no-reuse'
            $expected=@{{'boundary-close-busy-owner-return'='same';'boundary-session-id-no-reuse'='same'}}
            $normal=Get-MatrixAliasSource $case $contract.probeMatrix $expected
            $failures=@()
            $case.source='different.slg'
            try {{Get-MatrixAliasSource $case $contract.probeMatrix $expected;throw 'ACCEPTED'}} catch {{$failures+=$_.Exception.Message}}
            $case.source='scripts/probes/async-task-observability/session-close-reuse.slg';$expected[$case.id]='other'
            try {{Get-MatrixAliasSource $case $contract.probeMatrix $expected;throw 'ACCEPTED'}} catch {{$failures+=$_.Exception.Message}}
            try {{Get-MatrixAliasSource $case @($case) $expected;throw 'ACCEPTED'}} catch {{$failures+=$_.Exception.Message}}
            @{{normal=$normal;failures=$failures}} | ConvertTo-Json -Compress
        """)
        self.assertEqual('boundary-close-busy-owner-return', actual['normal'])
        self.assertEqual(['ASYNC_MATRIX_ALIAS_CONTRACT_MISMATCH'] * 2 + ['ASYNC_MATRIX_ALIAS_SOURCE_MISSING'], actual['failures'])

    def test_alias_cannot_copy_failed_or_live_result(self):
        actual = ps(self.actual_functions(['Copy-MatrixAlias']) + """
            $source=[pscustomobject]@{id='boundary-close-busy-owner-return';passed=$true;compileExit=0;nativeExact=$true;nativeExit=0;llvmAsExit=0;v004Exit=0;rootProcessIds=@(7);orphanProcessIds=@();wholeCaseElapsedMilliseconds=100}
            $case=[pscustomobject]@{id='boundary-session-id-no-reuse'}
            $normal=Copy-MatrixAlias $source $case $source.id 1
            $failures=@();$source.v004Exit=1
            try {Copy-MatrixAlias $source $case $source.id 1;throw 'ACCEPTED'} catch {$failures+=$_.Exception.Message}
            $source.v004Exit=0;$source.orphanProcessIds=@(8)
            try {Copy-MatrixAlias $source $case $source.id 1;throw 'ACCEPTED'} catch {$failures+=$_.Exception.Message}
            @{id=$normal.id;source=$normal.reusedFrom;pid=$normal.rootProcessIds[0];elapsed=$normal.wholeCaseElapsedMilliseconds;failures=$failures} | ConvertTo-Json -Compress
        """)
        self.assertEqual('boundary-session-id-no-reuse', actual['id'])
        self.assertEqual('boundary-close-busy-owner-return', actual['source'])
        self.assertEqual(7, actual['pid'])
        self.assertEqual(1, actual['elapsed'])
        self.assertEqual(['ASYNC_MATRIX_ALIAS_SOURCE_NOT_VERIFIED'] * 2, actual['failures'])

    def test_managed_apphost_is_rejected_before_compiler_start(self):
        base = ROOT/'artifacts/scratch/resume-20261113/junction-arity521/envelope553/candidate554'
        actual = ps(self.actual_functions(['Assert-MatrixCompilerImage']) + f"""
            Assert-MatrixCompilerImage '{(base/'managed752/compiler/Sollang.Compiler.dll').as_posix()}' $false
            Assert-MatrixCompilerImage '{(base/'native1234/compiler.exe').as_posix()}' $true
            $failures=@()
            try {{Assert-MatrixCompilerImage '{(base/'managed752/compiler/Sollang.Compiler.exe').as_posix()}' $false;throw 'ACCEPTED'}} catch {{$failures+=$_.Exception.Message}}
            try {{Assert-MatrixCompilerImage '{(base/'managed752/compiler/Sollang.Compiler.dll').as_posix()}' $true;throw 'ACCEPTED'}} catch {{$failures+=$_.Exception.Message}}
            @{{failures=$failures}} | ConvertTo-Json -Compress
        """)
        self.assertEqual(['ASYNC_MATRIX_COMPILER_IMAGE_KIND'] * 2, actual['failures'])

    def test_schema_rejects_alias_authority_expansion(self):
        actual = ps(f"""
            $record=Get-Content '{HISTORICAL.as_posix()}' -Raw | ConvertFrom-Json -AsHashtable
            function Accepted {{($record | ConvertTo-Json -Depth 32) | Test-Json -SchemaFile '{SCHEMA.as_posix()}' -ErrorAction SilentlyContinue}}
            $alias=$record.cases | Where-Object id -EQ 'boundary-session-id-no-reuse';$alias.reusedFrom='boundary-close-busy-owner-return';$normal=Accepted
            $alias.reusedFrom='other';$badAlias=Accepted;$alias.reusedFrom='boundary-close-busy-owner-return'
            $record.compilerKind='native';$badKind=Accepted
            @{{normal=$normal;badAlias=$badAlias;badKind=$badKind}} | ConvertTo-Json -Compress
        """)
        self.assertEqual(dict(normal=True, badAlias=False, badKind=False), actual)

    def test_production_run_rejects_expired_case_before_process_start(self):
        # Load the actual two functions without executing the matrix entry point.
        actual = ps(f"""
            $ErrorActionPreference = 'Stop'
            $ast = [Management.Automation.Language.Parser]::ParseFile('{MATRIX.as_posix()}', [ref]$null, [ref]$null)
            foreach ($name in @('Get-RemainingCaseSeconds', 'Run')) {{
                $function = $ast.Find({{ param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $name }}, $true)
                Invoke-Expression $function.Extent.Text
            }}
            $script:started = 0
            function Unexpected-Process {{ $script:started++; throw 'UNEXPECTED_PROCESS_STARTED' }}
            $processPython = 'Unexpected-Process'
            $failures = @()
            foreach ($elapsed in @(180000, 180001)) {{
                $script:caseStopwatch = [pscustomobject]@{{ Elapsed = [TimeSpan]::FromMilliseconds($elapsed) }}
                try {{ Run 'compiler' @() 'expired'; throw 'EXPIRED_CASE_ACCEPTED' }}
                catch {{ $failures += $_.Exception.Message }}
            }}
            $script:caseStopwatch = $null
            try {{ Run 'compiler' @() 'missing'; throw 'MISSING_CONTEXT_ACCEPTED' }}
            catch {{ $failures += $_.Exception.Message }}
            @{{ ordinary = (Get-RemainingCaseSeconds 0); nearDeadline = (Get-RemainingCaseSeconds 179000);
                started = $script:started; failures = $failures }} | ConvertTo-Json -Compress
        """)
        self.assertEqual(120, actual["ordinary"])
        self.assertEqual(1, actual["nearDeadline"])
        self.assertEqual(0, actual["started"])
        self.assertEqual(["ASYNC_TASK_OBSERVABILITY_CASE_BUDGET_EXHAUSTED"] * 2
                         + ["ASYNC_TASK_OBSERVABILITY_CASE_CONTEXT_REQUIRED"], actual["failures"])

    def test_result_schema_preserves_history_and_rejects_missing_or_over_budget_time(self):
        actual = ps(f"""
            $ErrorActionPreference = 'Stop'
            $record = Get-Content -LiteralPath '{HISTORICAL.as_posix()}' -Raw | ConvertFrom-Json -AsHashtable
            function Accepted {{ ($record | ConvertTo-Json -Depth 32) | Test-Json -SchemaFile '{SCHEMA.as_posix()}' -ErrorAction SilentlyContinue }}
            $historical = Accepted
            $record.maximumCaseMilliseconds = 180000
            foreach ($case in $record.cases) {{ $case.wholeCaseElapsedMilliseconds = 1500 }}
            $normal = Accepted
            $record.cases[0].wholeCaseElapsedMilliseconds = 180001
            $over = Accepted
            $record.cases[0].Remove('wholeCaseElapsedMilliseconds') | Out-Null
            $missing = Accepted
            $record.status = 'running'; $record.completed = 0; $record.cases = @()
            $running = Accepted
            @{{ historical=$historical; normal=$normal; over=$over; missing=$missing; running=$running }} | ConvertTo-Json -Compress
        """)
        self.assertEqual(dict(historical=True, normal=True, over=False, missing=False, running=True), actual)


class MatrixRecordSelectionTests(unittest.TestCase):
    def current(self):
        return dict(status='passed-current-original-matrices26',completed=26,total=26,
            matrixCompleted=26,matrixTotal=26,managedMatrix=dict(path='managed.json',sha256='1'*64),
            nativeMatrix=dict(path='native.json',sha256='2'*64),sourceComparison=dict(path='compared.json',sha256='3'*64),
            claimsWholeDecisionComplete=False,claimsPhaseComplete=False,claimsGoalComplete=False)

    def select(self,value):
        from verification_coroutine_observations import coroutine_matrix_references
        return coroutine_matrix_references(value)

    def test_current_matrix_scope_is_twenty_six_only(self):
        value=self.current()
        self.assertEqual(self.select(value),dict(managed=value['managedMatrix'],selfhost=value['nativeMatrix']))

    def test_legacy_fifty_eight_uses_its_recorded_composite(self):
        value=self.current();value.update(status='passed-original58-current-products',completed=58,total=58,
            nativeMatrixComposite=value.pop('nativeMatrix'))
        self.assertEqual(self.select(value)['selfhost'],value['nativeMatrixComposite'])

    def test_current_scope_cannot_claim_wider_completion(self):
        for field,new in [('completed',58),('total',58),('claimsWholeDecisionComplete',True),
                          ('claimsPhaseComplete',True),('claimsGoalComplete',True)]:
            with self.subTest(field=field):
                value=self.current();value[field]=new
                with self.assertRaisesRegex(ValueError,'COROUTINE_QUALIFICATION_SCOPE'):self.select(value)

    def test_current_and_legacy_native_paths_cannot_be_ambiguous(self):
        for field in ['nativeMatrixComposite','nativeReuseAudit']:
            with self.subTest(field=field):
                value=self.current();value[field]=dict(path='other.json',sha256='4'*64)
                with self.assertRaisesRegex(ValueError,'COROUTINE_QUALIFICATION_SCOPE'):self.select(value)

    def test_partial_or_missing_reference_is_not_a_matrix(self):
        for field in ['matrixCompleted','managedMatrix','nativeMatrix','sourceComparison']:
            with self.subTest(field=field):
                value=self.current();value.pop(field)
                with self.assertRaisesRegex(ValueError,'COROUTINE_QUALIFICATION_SCOPE'):self.select(value)

    def test_unknown_protocol_is_rejected(self):
        value=self.current();value['status']='passed'
        with self.assertRaisesRegex(ValueError,'COROUTINE_QUALIFICATION_SCOPE'):self.select(value)


class OriginalCoroutineObservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import verification_coroutine_observations as consumer
        cls.consumer = consumer
        cls.qualification = ROOT / 'scripts/contracts/evidence/source13293/cooperative-coroutine-original58-current/qualification.json'
        cls.native = ROOT / 'artifacts/verification/runs/0136fee7f156/cooperative-coroutine/matrix-v3/native'
        cls.managed = ROOT / 'artifacts/verification/runs/0136fee7f156/cooperative-coroutine/matrix-v2/managed'

    def changed_read(self, suffix, change):
        original = self.consumer.read
        def changed(path):
            value = original(path)
            if str(path).replace('\\', '/').endswith(suffix):
                change(value)
            return value
        return patch.object(self.consumer, 'read', side_effect=changed)

    def test_actual_original_twenty_six_cases_and_schema_controls_without_reexecution(self):
        original_popen = subprocess.Popen
        scans = []
        def readonly_schema(command, *args, **kwargs):
            self.assertEqual(command[:4], ['pwsh', '-NoProfile', '-NonInteractive', '-Command'])
            self.assertIn('Confirm-MatrixSchemaControls', command[4])
            scans.append(command)
            return original_popen(command, *args, **kwargs)
        with patch('subprocess.Popen', side_effect=readonly_schema):
            result = self.consumer.coroutine_observations(self.qualification)
        self.assertEqual(result['completed'], 26)
        self.assertEqual(result['newRuntimeExecutions'], 0)
        self.assertEqual(result['schemaControls']['negativeCasesPerRecord'], 9)
        self.assertEqual(result['excludedOriginalFailedBrowserObservations'], 1)
        self.assertEqual(len(scans), 1)

    def test_changed_native_reference_is_rejected(self):
        with self.changed_read('cooperative-coroutine-original58-current/qualification.json',
                               lambda d: d['nativeMatrixComposite'].update(sha256='0' * 64)):
            with self.assertRaisesRegex(ValueError, 'COROUTINE_REFERENCE_CHANGED'):
                self.consumer.coroutine_observations(self.qualification)

    def altered_program_output(self, parent, case_id, executable, capture):
        folder = parent / case_id
        paths = {folder / capture}
        for path in parent.glob('process-*/result.json'):
            for process in json.loads(path.read_bytes())['processes']:
                if process['command'] == [str(folder / executable)]:
                    paths.add(Path(process['stdoutPath']))
        self.assertEqual(len(paths), 2)
        original = self.consumer.CoroutineReview.raw
        def changed(review, path):
            return b'altered-output\n' if Path(path) in paths else original(review, path)
        return patch.object(self.consumer.CoroutineReview, 'raw', changed)

    def test_controlled_clock_cannot_replace_original_real_clock(self):
        with self.altered_program_output(self.native, 'normal-parent-child-states', 'probe.exe', 'native.stdout.txt'):
            with self.assertRaisesRegex(ValueError, 'COROUTINE_REAL_RUNTIME_CHANGED'):
                self.consumer.coroutine_observations(self.qualification)

    def test_allocation_boolean_cannot_replace_actual_audit_output(self):
        with self.altered_program_output(self.managed, 'production-off-zero-overhead', 'probe.audit.exe', 'audit.stdout.txt'):
            with self.assertRaisesRegex(ValueError, 'COROUTINE_ALLOCATION_CHANGED'):
                self.consumer.coroutine_observations(self.qualification)

    def test_alias_must_have_identical_original_contract(self):
        def change(d):
            next(c for c in d['cases'] if c['id'] == 'boundary-session-id-no-reuse')['reusedFrom'] = 'normal-parent-child-states'
        with self.changed_read('matrix-v2/managed/result.json', change):
            with self.assertRaisesRegex(ValueError, 'COROUTINE_ALIAS_CONTRACT_CHANGED'):
                self.consumer.coroutine_observations(self.qualification)

    def test_partial_native_composite_is_rejected(self):
        with self.changed_read('matrix-postverification/result.json', lambda d: d['sourceResults'][0]['caseIds'].pop()):
            with self.assertRaisesRegex(ValueError, 'COROUTINE_COMPOSITE_CHANGED'):
                self.consumer.coroutine_observations(self.qualification)

    def test_missing_runtime_source_is_not_controller_metadata(self):
        def change(d):
            for field in ('inputHashesStart', 'inputHashesEnd'):
                d[field].pop('source:normal-parent-child-states')
        with self.changed_read('matrix-v2/managed/result.json', change):
            with self.assertRaisesRegex(ValueError, 'COROUTINE_RUNTIME_SCOPE_CHANGED'):
                self.consumer.coroutine_observations(self.qualification)

    def test_controlled_instrumentation_cannot_certify_real_clock(self):
        with self.changed_read('probe.controlled.clock.json', lambda d: d.update(claimsOriginalRealClockPassed=True)):
            with self.assertRaisesRegex(ValueError, 'COROUTINE_CONTROLLED_IR_CHANGED'):
                self.consumer.coroutine_observations(self.qualification)

    def test_missing_owned_child_is_rejected(self):
        original = self.consumer.CoroutineReview.primitive_children
        def changed(review, directory):
            result = original(review, directory)
            if directory == self.native:
                output = str(self.native / 'normal-parent-child-states/probe.exe')
                result = [p for p in result if not ('-o' in p['command'] and p['command'][p['command'].index('-o') + 1] == output)]
            return result
        with patch.object(self.consumer.CoroutineReview, 'primitive_children', changed):
            with self.assertRaisesRegex(ValueError, 'COROUTINE_CASE_PROCESS_SCOPE'):
                self.consumer.coroutine_observations(self.qualification)

    def test_arbitrary_partial_source_cannot_replace_recorded_browser_failure(self):
        with self.changed_read('matrix-v3/native/result.json', lambda d: d.update(failure='different failure')):
            with self.assertRaisesRegex(ValueError, 'COROUTINE_PARTIAL_SOURCE_SCOPE_CHANGED'):
                self.consumer.coroutine_observations(self.qualification)

    def test_child_outside_all_case_scopes_is_rejected(self):
        original = self.consumer.CoroutineReview.primitive_children
        def changed(review, directory):
            result = original(review, directory)
            if directory == self.managed:
                result[0] = dict(result[0], command=['unowned-command'])
            return result
        with patch.object(self.consumer.CoroutineReview, 'primitive_children', changed):
            with self.assertRaisesRegex(ValueError, 'COROUTINE_UNOWNED_CHILD_PROCESS'):
                self.consumer.coroutine_observations(self.qualification)


class FullNativeCoroutineObservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import verification_coroutine_observations as consumer
        cls.consumer = consumer
        cls.current = ROOT / 'artifacts/verification/current/source-remaining/cooperative-coroutine-current'
        cls.native = ROOT / 'artifacts/verification/runs/0136fee7f156/cooperative-coroutine-current/matrix-native/result.json'
        cls.managed = ROOT / 'artifacts/verification/runs/0136fee7f156/cooperative-coroutine/matrix-v2/managed/result.json'

    def review(self, change=None):
        review = self.consumer.CoroutineReview(self.current / 'matrix-inputs.json')
        record = self.consumer.read(self.native)
        if change:
            change(record)
        processes = review.side(self.native, record, [c['id'] for c in review.cases],
                                self.managed, self.current / 'source-comparison.json', native=True)
        self.assertEqual({p['pid'] for p in processes}, set(record['rootProcessIds']))
        self.assertEqual(review.excluded_browser_observations, 0)
        review.hashes.finish()
        return record

    def test_full_native_thirteen_raw_observations_without_reexecution(self):
        self.assertEqual(self.review()['completed'], 13)

    def test_direct_matrix_pair_requires_no_synthetic_native_composite(self):
        def ref(path):return dict(path=path.relative_to(ROOT).as_posix(),
            sha256=hashlib.sha256(path.read_bytes()).hexdigest().upper())
        q=MatrixRecordSelectionTests().current()
        q.update(managedMatrix=ref(self.managed),nativeMatrix=ref(self.native),
                 sourceComparison=ref(self.current/'source-comparison.json'))
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/scratch') as directory:
            path=Path(directory)/'matrices26.json';path.write_text(json.dumps(q),encoding='utf-8')
            result=self.consumer.coroutine_observations(path)
        self.assertEqual((result['completed'],result['total']),(26,26))
        self.assertEqual(result['excludedOriginalFailedBrowserObservations'],0)
        self.assertEqual(result['newCompilerInvocations'],0)

    def test_native_browser_oracle_is_a_runtime_input(self):
        def remove(record):
            for field in ('inputHashesStart', 'inputHashesEnd'):
                record[field].pop('nativeBrowserExpected')
        with self.assertRaisesRegex(ValueError, 'COROUTINE_FULL_NATIVE_SCOPE_CHANGED'):
            self.review(remove)

    def test_native_browser_raw_output_must_match_original(self):
        original = self.consumer.CoroutineReview.raw
        expected = ROOT / 'scripts/probes/async-task-observability/browser-async-rejection.expected.txt'
        def changed(review, path):
            return b'changed-browser-output' if Path(path) == expected else original(review, path)
        with patch.object(self.consumer.CoroutineReview, 'raw', changed):
            with self.assertRaisesRegex(ValueError, 'COROUTINE_BROWSER_ORIGINAL_OUTPUT_CHANGED'):
                self.review()

    def test_browser_output_profile_selects_one_exact_expectation(self):
        qualification = {
            'status': 'passed-current-original-matrices26',
            'browserDiagnosticFormat': 'v05-cli',
        }
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts/scratch') as directory:
            path = Path(directory) / 'qualification.json'
            path.write_text(json.dumps(qualification), encoding='utf-8')
            review = self.consumer.CoroutineReview(path)
            self.assertEqual(review.raw(review.native_browser_expected),
                             b'sollang: async functions are unavailable on the current target\n')

            del qualification['browserDiagnosticFormat']
            path.write_text(json.dumps(qualification), encoding='utf-8')
            review = self.consumer.CoroutineReview(path)
            self.assertEqual(review.raw(review.native_browser_expected),
                             b'; sollang semantic error: async functions are unavailable on the current target\n')

            qualification.update(status='passed-original58-current-products', browserDiagnosticFormat='v05-cli')
            path.write_text(json.dumps(qualification), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'COROUTINE_BROWSER_DIAGNOSTIC_FORMAT_REQUIRES_DIRECT_NATIVE'):
                self.consumer.CoroutineReview(path)

    def test_partial_native_cannot_claim_full_completion(self):
        with self.assertRaisesRegex(ValueError, 'COROUTINE_FULL_NATIVE_SCOPE_CHANGED'):
            self.review(lambda r: r.update(completed=12))

    def test_native_runtime_hash_cannot_be_controller_metadata(self):
        def change(record):
            for field in ('inputHashesStart', 'inputHashesEnd'):
                record[field]['nativeBrowserExpected'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'COROUTINE_RUNTIME_INPUT_CHANGED'):
            self.review(change)

    def test_full_native_still_requires_original_real_clock_output(self):
        with OriginalCoroutineObservationTests.altered_program_output(
                self, self.native.parent, 'normal-parent-child-states', 'probe.exe', 'native.stdout.txt'):
            with self.assertRaisesRegex(ValueError, 'COROUTINE_REAL_RUNTIME_CHANGED'):
                self.review()

    def test_browser_owner_match_requires_exact_original_command(self):
        original = self.consumer.CoroutineReview.primitive_children
        def changed(review, directory):
            processes = original(review, directory)
            browser = next(p for p in processes if 'wasm-stdlib' in p['command'])
            browser['command'] = [*browser['command'], 'unapproved-argument']
            return processes
        with patch.object(self.consumer.CoroutineReview, 'primitive_children', changed):
            with self.assertRaisesRegex(ValueError, 'COROUTINE_UNOWNED_CHILD_PROCESS'):
                self.review()


if __name__ == "__main__":
    unittest.main()
