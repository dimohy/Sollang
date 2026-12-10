"""Reject changed native producer evidence before any external receipt probe."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from phase_native_producers import (current_whole_native_cases, current_windows_exact_cases,
                                    native_producer, qualified_inputs)
from phase_original_observations import MODEL, OriginalScopeReview


class NativeProducerControls(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent.parent / 'artifacts/scratch')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.compiler = self.root/'compiler.exe'
        self.compiler.write_bytes(b'compiler')
        self.digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest().upper()
        self.primary = {'path': 'compiler.exe', 'sha256': self.digest(self.compiler)}
        manifest = {'schemaVersion': 1, 'phase': 'semantic-analysis', 'executionEvidenceModel': MODEL,
                    'claimsGoalComplete': False, 'compilerBinaries': {'selfhost': self.primary}}
        self.save('manifest.json', manifest)
        self.check = OriginalScopeReview(self.root, self.root/'manifest.json')
        self.source = dict(status='passed', inputsStable=True, processesStopped=True,
            inputHashes={}, inputSha256={}, completed=7, total=7, cases=[
                dict(id=f'case{i}', status='passed', passed=True, buildExit=0, runExit=0) for i in range(7)])

    def save(self, name, value):
        p = self.root/name
        p.write_text(json.dumps(value))
        return {'path': name, 'sha256': self.digest(p)}

    def wrapper(self):
        source_ref = self.save('source.json', self.source)
        parent = self.save('parent.json', dict(status='passed', inputsStable=True, processesStopped=True,
                                             sourceQualification=source_ref))
        cleanup = self.save('cleanup.json', {})
        batch = self.save('batch.json', dict(state='passed', completed=7, passed=7, total=7,
            failed=0, missing=0, compilerSha256=self.primary['sha256'],
            phaseFixturePlan=[r['id'] for r in self.source['cases']]))
        return dict(status='verified-original-native-exact-producer-observations', record=source_ref,
                    originalParent=parent, cleanup=dict(plan=cleanup, execution=cleanup), batch=batch,
                    cases=[dict(id=r['id']) for r in self.source['cases']])

    def external_input(self):
        temp = tempfile.TemporaryDirectory(dir=self.root.parent)
        self.addCleanup(temp.cleanup)
        external = Path(temp.name)/'build-host.exe'
        external.write_bytes(b'build host')
        digest = self.digest(external)
        birth = dict(inputHashesStart={str(external):digest},
                     generatedOutputHashes={str(self.compiler):self.primary['sha256']})
        self.check.manifest['selfhostActualBuild'] = self.save('birth.json',birth)
        return external,birth,dict(inputHashes={str(external):digest})

    def test_external_input_requires_selected_compiler_birth_and_current_closure(self):
        external,birth,source=self.external_input()
        with patch('verification_source_proof.current_build_inputs',return_value=[external]) as validate:
            qualified_inputs(self.check,source)
            validate.assert_called_once_with(self.root,birth)

    def test_external_input_without_birth_authority_is_rejected(self):
        _,_,source=self.external_input()
        self.check.manifest.pop('selfhostActualBuild')
        with self.assertRaisesRegex(ValueError,'EXTERNAL_INPUT_AUTHORITY_MISSING'):
            qualified_inputs(self.check,source)

    def test_external_input_cannot_use_another_compiler_birth(self):
        _,birth,source=self.external_input()
        birth['generatedOutputHashes'][str(self.compiler)]='0'*64
        self.check.manifest['selfhostActualBuild']=self.save('birth.json',birth)
        with self.assertRaisesRegex(ValueError,'EXTERNAL_INPUT_PRODUCT_CHANGED'):
            qualified_inputs(self.check,source)

    def test_external_input_must_match_exact_birth_pin(self):
        external,_,source=self.external_input()
        source['inputHashes'][str(external)]='0'*64
        with patch('verification_source_proof.current_build_inputs',return_value=[external]):
            with self.assertRaisesRegex(ValueError,'EXTERNAL_INPUT_NOT_IN_BIRTH'):
                qualified_inputs(self.check,source)

    def test_external_input_bytes_are_still_hashed(self):
        external,_,source=self.external_input()
        external.write_bytes(b'changed host')
        with patch('verification_source_proof.current_build_inputs',return_value=[external]):
            with self.assertRaisesRegex(ValueError,'INPUT_CHANGED'):
                qualified_inputs(self.check,source)

    def test_relative_escape_cannot_be_authenticated_as_external_birth_input(self):
        external,birth,source=self.external_input()
        relative='../'+external.parent.name+'/'+external.name
        source['inputHashes']={relative:self.digest(external)}
        birth['inputHashesStart']=dict(source['inputHashes'])
        self.check.manifest['selfhostActualBuild']=self.save('birth.json',birth)
        with patch('verification_source_proof.current_build_inputs',return_value=[external]):
            with self.assertRaisesRegex(ValueError,'EXTERNAL_INPUT_NOT_IN_BIRTH'):
                qualified_inputs(self.check,source)

    def test_invalid_current_build_closure_is_not_bypassed(self):
        _,_,source=self.external_input()
        with patch('verification_source_proof.current_build_inputs',side_effect=ValueError('SOURCE_CHANGED')):
            with self.assertRaisesRegex(ValueError,'SOURCE_CHANGED'):
                qualified_inputs(self.check,source)

    def test_external_input_authority_does_not_allow_external_json_references(self):
        external,_,source=self.external_input()
        with patch('verification_source_proof.current_build_inputs',return_value=[external]):
            qualified_inputs(self.check,source)
        with self.assertRaisesRegex(ValueError,'REFERENCE_BOUNDARY'):
            self.check.local(str(external))

    def test_arbitrary_pass_status_is_not_a_producer(self):
        with self.assertRaisesRegex(ValueError, 'UNSUPPORTED_PRODUCER'):
            native_producer(self.check, {'status': 'passed'})

    def test_current_compiler_drift(self):
        saved = self.wrapper()
        self.compiler.write_bytes(b'different compiler')
        with self.assertRaisesRegex(ValueError, 'COMPILER_CHANGED'):
            native_producer(self.check, saved)

    def test_failed_case_cannot_hide_in_passed_parent(self):
        self.source['cases'][0].update(status='failed', passed=False)
        with self.assertRaisesRegex(ValueError, 'WRAPPER_SCOPE'):
            native_producer(self.check, self.wrapper())

    def test_reordered_cases_are_not_equivalent_scope(self):
        saved = self.wrapper()
        saved['cases'].reverse()
        with self.assertRaisesRegex(ValueError, 'CASE_SCOPE'):
            native_producer(self.check, saved)

    def test_case_budget_cannot_be_increased(self):
        saved = self.wrapper()
        process = dict(status='passed', exit=0, failure=None, processesStopped=True, pid=123,
            startedAtUtc='2026-11-14T00:00:00+00:00', finishedAtUtc='2026-11-14T00:03:01+00:00')
        saved['cases'][0]['caseRecord'] = self.save('process.json', process)
        with patch('phase_native_producers.subprocess.run') as external:
            with self.assertRaisesRegex(ValueError, 'CASE_BUDGET'):
                native_producer(self.check, saved)
            external.assert_not_called()

    def test_wrong_profile_rejected_before_external_probe(self):
        saved = self.wrapper()
        process = dict(status='passed', exit=0, failure=None, processesStopped=True, pid=123,
            startedAtUtc='2026-11-14T00:00:00+00:00', finishedAtUtc='2026-11-14T00:00:01+00:00',
            command=['pwsh.exe', '-NoProfile', '-File', str(self.root/'scripts/verify-native-exact-fixture.ps1'),
                     '-Compiler', str(self.compiler), '-Jobs', '4'])
        saved['cases'][0]['caseRecord'] = self.save('process.json', process)
        with patch('phase_native_producers.subprocess.run') as external:
            with self.assertRaisesRegex(ValueError, 'COMMAND_CHANGED'):
                native_producer(self.check, saved)
            external.assert_not_called()


class CurrentWholeNativeControls(unittest.TestCase):
    setUp = NativeProducerControls.setUp
    save = NativeProducerControls.save
    external_input = NativeProducerControls.external_input

    def fixture(self):
        self.check = OriginalScopeReview(self.root, self.root/'manifest.json')
        ids = [f'case{i}' for i in range(405)]
        batch = dict(state='passed', completed=405, passed=405, total=405, failed=0, missing=0,
            compilerSha256=self.primary['sha256'], phaseFixturePlan=ids,
            results=[dict(Fixture=name, Success=True, Error='') for name in ids])
        admission = dict(status='final-whole405-admitted-after-current-focused-units',
            claimsGoalComplete=False, oraclesEditedByThisRun=False, originalCaseOrderUnchanged=True,
            compilerBinaries={'selfhost':'compiler.exe'}, compilerHashes={'selfhost':self.primary['sha256']},
            caseBudgetMilliseconds=180000, wholeFixturePlan=ids,
            currentSourceHashes={'compiler.exe':self.primary['sha256']})
        original = dict(status='current-native-positive6-fingerprints-confirmed', completed=6, total=6,
            claimsPhaseComplete=False, cases=[dict(id=name,
                inputHashes={'compiler.exe':self.primary['sha256']}) for name in ids[:6]])
        qualification = dict(basis={'batch':self.save('batch.json',batch),
            'currentInputCheck':self.save('original-inputs.json',original),
            'originalNativeParameters':self.save('parameters.json',dict(Fixture=ids[:6]))})
        whole = dict(status='current-whole405-paired-qualified', completed=810, total=810,
            actualCaseProcessesPassedAndStopped=True, currentInputsStable=True,
            originalCriteriaUnchanged=True, claimsGoalComplete=False, sourcePhaseCredit=0,
            stageCredit=0, frozen2708Credit=0, stdlibCredit=0,
            workflow=self.save('workflow.json',dict(status='completed', stages=[
                dict(id='act',status='completed'),dict(id='verify',status='completed')])),
            admission=self.save('admission.json',admission),
            selfhost=dict(completed=405,total=405,batch=qualification['basis']['batch'],cases=[
                dict(id=name,compilerJobs=1,inputFingerprint='A'*64,
                    caseExecution=dict(path=f'process{i}.json',sha256='0'*64))
                for i,name in enumerate(ids)]))
        return qualification,whole,batch

    def consume(self, fixture):
        return current_whole_native_cases(self.check,*fixture,self.primary)

    def test_current_format_reads_actual_case_list_without_legacy_audit(self):
        fixture=self.fixture()
        self.assertIs(self.consume(fixture),fixture[1]['selfhost']['cases'])

    def test_current_windows_receipts_preserve_original_membership(self):
        qualification, _, batch = self.fixture()
        managed = self.save('managed.dll', {})
        self.check.manifest['compilerBinaries']['managed'] = managed
        catalog = batch['phaseFixturePlan']
        rows = [{'case': name, 'process': {'path': f'{name}.json', 'sha256': 'A'*64},
                 'inputRecord': {'path': f'{name}.inputs.sha256', 'sha256': ''},
                 'productRecord': {'path': f'{name}.outputs.sha256', 'sha256': 'B'*64}} for name in catalog]
        for row in rows[:6]:
            receipt = self.root/row['inputRecord']['path']
            receipt.write_text('F'*64, encoding='utf-8')
            row['inputRecord']['sha256'] = self.digest(receipt)
        qualification['records'] = [{'id': row['case'], 'process': row['process'],
                                     'inputReceipt': row['inputRecord'], 'outputReceipt': row['productRecord']}
                                    for row in rows[:6]]
        whole = {'platform': 'windows-x64', 'completed': 810, 'total': 810, 'casesPerSide': 405,
                 'managedCompleted': 405, 'nativeCompleted': 405, 'sourcePhaseCredit': 0,
                 'frozenCredit': 0, 'stageCredit': 0, 'nativeWholeBatch': qualification['basis']['batch'],
                 'currentManaged': managed, 'currentNative': self.primary, 'caseIds': catalog,
                 'nativeCompletedCaseRecords': rows}
        def consume():
            return current_windows_exact_cases(self.check, qualification, whole, batch, self.primary)

        self.assertEqual([x['id'] for x in consume()], catalog[:6])
        self.assertEqual(consume()[0]['inputFingerprint'], 'F'*64)
        rows[0]['productRecord'] = rows[1]['productRecord']
        with self.assertRaisesRegex(ValueError, 'REUSE_MEMBERSHIP'):
            consume()
        rows[-1]['process'] = rows[-2]['process']
        with self.assertRaisesRegex(ValueError, 'DUPLICATE_PROCESS'):
            consume()

    def test_partial_or_goal_credit_cannot_be_promoted(self):
        for key,value in [('completed',809),('stageCredit',1),('sourcePhaseCredit',False),
                          ('actualCaseProcessesPassedAndStopped',810),('status','passed')]:
            with self.subTest(key=key):
                fixture=self.fixture();fixture[1][key]=value
                with self.assertRaisesRegex(ValueError,'CURRENT_WHOLE_SCOPE'):self.consume(fixture)

    def test_batch_from_another_compiler_is_rejected(self):
        fixture=self.fixture();fixture[2]['compilerSha256']='0'*64
        with self.assertRaisesRegex(ValueError,'CURRENT_WHOLE_MEMBERSHIP'):self.consume(fixture)

    def test_missing_or_failed_batch_case_is_rejected(self):
        for missing in [False,True]:
            with self.subTest(missing=missing):
                fixture=self.fixture()
                if missing:fixture[2]['results'].pop()
                else:fixture[2]['results'][0]['Success']=False
                with self.assertRaisesRegex(ValueError,'CURRENT_WHOLE_MEMBERSHIP|CURRENT_ORIGINAL_PROFILE'):self.consume(fixture)

    def test_duplicate_case_or_wrong_jobs_is_rejected(self):
        for key,value in [('id','case1'),('compilerJobs',4),('compilerJobs',True)]:
            with self.subTest(key=key,value=value):
                fixture=self.fixture();fixture[1]['selfhost']['cases'][0][key]=value
                with self.assertRaisesRegex(ValueError,'CURRENT_WHOLE_MEMBERSHIP|CURRENT_ORIGINAL_PROFILE'):self.consume(fixture)

    def test_one_process_cannot_supply_multiple_cases(self):
        fixture=self.fixture();fixture[1]['selfhost']['cases'][1]['caseExecution']=fixture[1]['selfhost']['cases'][0]['caseExecution']
        with self.assertRaisesRegex(ValueError,'DUPLICATE_PROCESS'):self.consume(fixture)

    def test_unselected_case_preserves_its_own_parallelism(self):
        fixture=self.fixture();fixture[1]['selfhost']['cases'][6]['compilerJobs']=2
        self.assertEqual(len(self.consume(fixture)),405)

    def test_external_process_reference_is_rejected(self):
        fixture=self.fixture();fixture[1]['selfhost']['cases'][0]['caseExecution']['path']='../outside.json'
        with self.assertRaisesRegex(ValueError,'REFERENCE_BOUNDARY'):self.consume(fixture)

    def test_changed_current_source_is_rejected(self):
        fixture=self.fixture();self.compiler.write_bytes(b'changed source')
        with self.assertRaisesRegex(ValueError,'INPUT_CHANGED'):self.consume(fixture)

    def test_external_source_input_uses_exact_selected_birth_authority(self):
        fixture=self.fixture();external,birth,source=self.external_input()
        admission=json.loads((self.root/'admission.json').read_bytes())
        admission['currentSourceHashes'].update(source['inputHashes'])
        fixture[1]['admission']=self.save('admission.json',admission)
        with patch('verification_source_proof.current_build_inputs',return_value=[external]) as validate:
            self.consume(fixture)
            validate.assert_called_once_with(self.root,birth)

    def test_external_source_input_without_birth_is_rejected(self):
        fixture=self.fixture();external,_,source=self.external_input()
        self.check.manifest.pop('selfhostActualBuild')
        admission=json.loads((self.root/'admission.json').read_bytes())
        admission['currentSourceHashes'].update(source['inputHashes'])
        fixture[1]['admission']=self.save('admission.json',admission)
        with self.assertRaisesRegex(ValueError,'EXTERNAL_INPUT_AUTHORITY_MISSING'):self.consume(fixture)

    def test_wrong_admission_compiler_or_budget_is_rejected(self):
        for key in ['compiler','budget','sources','oracles']:
            with self.subTest(key=key):
                fixture=self.fixture();admission=json.loads((self.root/'admission.json').read_bytes())
                if key=='compiler':admission['compilerHashes']['selfhost']='0'*64
                elif key=='budget':admission['caseBudgetMilliseconds']=180001
                elif key=='oracles':admission['oraclesEditedByThisRun']=True
                else:admission['currentSourceHashes']={}
                fixture[1]['admission']=self.save('admission.json',admission)
                with self.assertRaisesRegex(ValueError,'CURRENT_WHOLE_AUTHORITY'):self.consume(fixture)

    def test_pending_workflow_is_not_closed(self):
        fixture=self.fixture();fixture[1]['workflow']=self.save('workflow.json',dict(status='running',stages=[]))
        with self.assertRaisesRegex(ValueError,'CURRENT_WHOLE_AUTHORITY'):self.consume(fixture)

    def test_original_six_scope_cannot_be_replaced(self):
        fixture=self.fixture();original=json.loads((self.root/'original-inputs.json').read_bytes());original['cases'].pop()
        fixture[0]['basis']['currentInputCheck']=self.save('original-inputs.json',original)
        with self.assertRaisesRegex(ValueError,'CURRENT_ORIGINAL_SCOPE'):self.consume(fixture)

    def test_original_fixture_oracle_hash_must_remain_current(self):
        fixture=self.fixture();original=json.loads((self.root/'original-inputs.json').read_bytes());original['cases'][0]['inputHashes']['compiler.exe']='0'*64
        fixture[0]['basis']['currentInputCheck']=self.save('original-inputs.json',original)
        with self.assertRaisesRegex(ValueError,'CURRENT_ORIGINAL_INPUT_CHANGED'):self.consume(fixture)


if __name__ == '__main__':
    unittest.main()
