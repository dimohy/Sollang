"""Versioned phase admission cannot substitute a flag or partial scope."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from completed_artifact_plan import RETAINED_OUTPUT
from phase_original_observations import MODEL, OriginalScopeReview
from phase_auxiliary_observations import current_llvm_product
from phase_native_producers import _symbol_products


class FunctionSymbolProducts(unittest.TestCase):
    def test_single_side_layouts(self):
        for side in ('managed', 'selfhost'):
            prefix = Path('proof') / ('2838-function-symbol-identity.' + side)
            bc = Path(str(prefix) + '.bc')
            for folder in (prefix.parent, prefix.parent / 'run-0'):
                with self.subTest(side=side, folder=folder):
                    exe = folder / (prefix.name + '.exe')
                    llvm = Path(str(exe) + '.ll')
                    files = dict.fromkeys(map(str, (exe, llvm, bc, folder / '.sollang-cache/group.cgu')))
                    self.assertEqual(_symbol_products(prefix, files), (exe, llvm, bc))

    def test_mixed_or_unowned_products_are_not_a_single_run(self):
        prefix = Path('proof/2838-function-symbol-identity.managed')
        exe = prefix.name + '.exe'
        llvm = exe + '.ll'
        bc = prefix.name + '.bc'
        for files in (
            (exe, 'run-0/' + llvm, bc),
            ('run-0/' + exe, 'run-0/' + llvm, 'run-0/' + bc),
            ('run-1/' + exe, 'run-1/' + llvm, bc),
            (exe, llvm, bc, 'run-0/' + exe),
            (exe, llvm),
            (exe, llvm, bc, '../unrelated.exe'),
        ):
            with self.subTest(files=files), self.assertRaisesRegex(ValueError, 'ORIGINAL_SYMBOL_PRODUCT_SET'):
                _symbol_products(prefix, {str(prefix.parent / name): '' for name in files})


class OriginalObservationAdmission(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent.parent / 'artifacts/scratch')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.manifest_path = self.root / 'manifest.json'
        self.manifest = dict(schemaVersion=1, phase='semantic-analysis',
                             executionEvidenceModel=MODEL, claimsGoalComplete=False)

    def save(self, name, value):
        path = self.root / name
        path.write_text(json.dumps(value))
        return {'path': name, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest().upper()}

    def review(self):
        self.save('manifest.json', self.manifest)
        return OriginalScopeReview(self.root, self.manifest_path)

    def generic_proof(self, completed=2):
        manifest = self.save('observations.json', {'records': []})
        value = dict(status='verified-original-generic-observation-set', completed=completed,
                     total=completed, records=[], manifest=manifest)
        return self.save('proof.json', value), value

    def test_unknown_model(self):
        self.manifest['executionEvidenceModel'] = 'accept-passed-flags'
        with self.assertRaisesRegex(ValueError, 'UNKNOWN_MODEL'):
            self.review()

    def test_no_goal_completion_from_admission(self):
        self.manifest['claimsGoalComplete'] = True
        with self.assertRaisesRegex(ValueError, 'CANNOT_CLAIM_GOAL'):
            self.review()

    def test_reference_cannot_escape_repository(self):
        with self.assertRaisesRegex(ValueError, 'REFERENCE_BOUNDARY'):
            self.review().local('../foreign.json')

    def test_hashed_record_of_a_former_output_is_read_where_it_is_kept(self):
        kept = self.root / RETAINED_OUTPUT / 'run'
        kept.mkdir(parents=True)
        reference = self.save(RETAINED_OUTPUT + '/run/result.json', {
            'status': 'passed', 'compiler': 'L:\\Artifacts\\Sollang\\run\\compiler.exe'})
        reference['path'] = 'C:/Users/someone/AppData/Local/Sollang/run/result.json'
        review = self.review()
        self.assertEqual(review.linked(reference), {'status': 'passed', 'compiler': str(kept / 'compiler.exe')})
        with self.assertRaisesRegex(ValueError, 'REFERENCE_CHANGED'):
            review.linked(dict(reference, sha256='0'*64))

    def test_manifest_outside_the_repository_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            record = Path(directory).resolve() / 'result.json'
            record.write_text('{"status":"passed"}', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'REFERENCE_BOUNDARY'):
                OriginalScopeReview(self.root, record)

    def test_unknown_producer_status(self):
        ref = self.save('proof.json', {'status': 'passed'})
        with self.assertRaisesRegex(ValueError, 'UNSUPPORTED_PRODUCER'):
            self.review().verify_proof(ref)

    def command_proof(self, wrong_compiler=False):
        compiler = self.root / 'selected-native.exe'
        compiler.write_bytes(b'selected')
        selected = dict(path=compiler.name, sha256=hashlib.sha256(compiler.read_bytes()).hexdigest().upper())
        self.manifest['compilerBinaries'] = dict(selfhost=selected)
        actual = self.root / 'other-native.exe' if wrong_compiler else compiler
        if wrong_compiler:
            actual.write_bytes(b'other')
        record = self.save('command-record.json', dict(inputHashes={
            str(compiler): selected['sha256'],
            str(actual): hashlib.sha256(actual.read_bytes()).hexdigest().upper()}))
        plan = self.save('command-plan.json', dict(cases=[dict(steps=[dict(
            kind='build', command=[str(actual), 'build', 'negative.slg'])])]))
        value = dict(status='verified-original-focused-command-plan-read-only', record=record, plan=plan)
        return self.save('command-proof.json', value), value

    def test_command_proof_checks_actual_selected_compiler_then_existing_consumer(self):
        ref, value = self.command_proof()
        with patch('verification_focused_proof.command_plan_observations', return_value=value) as consume:
            self.assertEqual(self.review().verify_proof(ref), value)
            consume.assert_called_once_with(self.root/'command-record.json', self.root/'command-plan.json')

    def test_command_proof_rejects_unused_selected_compiler_pin(self):
        ref, value = self.command_proof(wrong_compiler=True)
        with patch('verification_focused_proof.command_plan_observations', return_value=value) as consume:
            with self.assertRaisesRegex(ValueError, 'OBSERVED_COMPILER_CHANGED'):
                self.review().verify_proof(ref)
            consume.assert_not_called()

    def test_existing_consumer_is_reused_once_for_shared_proof(self):
        ref, value = self.generic_proof()
        check = self.review()
        with patch('verification_focused_proof.observation_set', return_value=value) as consume:
            self.assertEqual(check.verify_proof(ref), value)
            self.assertEqual(check.verify_proof(ref), value)
            consume.assert_called_once_with(self.root, self.root / 'observations.json')

    def test_passed_proof_does_not_override_current_consumer(self):
        ref, value = self.generic_proof()
        with patch('verification_focused_proof.observation_set', return_value=dict(value, completed=1)):
            with self.assertRaisesRegex(ValueError, 'PROOF_RESULT_CHANGED'):
                self.review().verify_proof(ref)

    def test_saved_annotation_does_not_change_canonical_consumer_result(self):
        ref, value = self.generic_proof()
        self.save('proof.json', dict(value, scope='claimed extra scope'))
        annotated = {'path': ref['path'], 'sha256': hashlib.sha256(
            (self.root/ref['path']).read_bytes()).hexdigest().upper()}
        with patch('verification_focused_proof.observation_set', return_value=value):
            with self.assertRaisesRegex(ValueError, 'PROOF_RESULT_CHANGED'):
                self.review().verify_proof(annotated)

    def test_sdk_proof_may_differ_only_in_its_reader_version(self):
        compiler = self.root / 'managed.dll'
        compiler.write_bytes(b'managed')
        selected = dict(path=compiler.name, sha256=hashlib.sha256(compiler.read_bytes()).hexdigest().upper())
        self.manifest['compilerBinaries'] = dict(managed=selected)
        from source_phase_context import authority
        name = 'scripts/verification_sdk_observations.py'
        current = self.root / name
        current.parent.mkdir()
        current.write_bytes(b'current SDK reader')
        registry = self.root / 'artifacts/verification/snapshots'
        original = registry / 'original' / current.name
        original.parent.mkdir(parents=True)
        original.write_bytes(b'original SDK reader')
        reader = dict(path=str(current), sha256=authority.file_hash(original).upper())
        tools = {key: [] for key in authority.READONLY_CONSUMERS}
        tools[name].append({'path': original.relative_to(self.root).as_posix(), 'sha256': reader['sha256']})
        (registry / 'readonly-consumer-origins.json').write_text(json.dumps(dict(schemaVersion=1, tools=tools)))
        saved = dict(status='verified-original-sdk-simple-observations', observations=[1], consumer=reader,
                     manifest=self.save('sdk-manifest.json', dict(compiler=selected)))
        ref = self.save('sdk-proof.json', saved)
        newer = dict(reader, sha256=authority.file_hash(current).upper())
        with patch('verification_sdk_observations.sdk_observations', return_value=dict(saved, consumer=newer)):
            self.assertEqual(self.review().verify_proof(ref), saved)
        for change in (dict(observations=[]), dict(consumer=dict(newer, path='scripts/other.py'))):
            with self.subTest(change=change), \
                 patch('verification_sdk_observations.sdk_observations', return_value=dict(saved, consumer=newer) | change):
                with self.assertRaisesRegex(ValueError, 'PROOF_RESULT_CHANGED'):
                    self.review().verify_proof(ref)

        original.write_bytes(b'wrong SDK reader')
        with patch('verification_sdk_observations.sdk_observations', return_value=dict(saved, consumer=newer)):
            with self.assertRaisesRegex(ValueError, 'consumer bytes changed'):
                self.review().verify_proof(ref)

    def test_cached_proof_cannot_hide_later_change(self):
        ref, value = self.generic_proof()
        check = self.review()
        with patch('verification_focused_proof.observation_set', return_value=value):
            check.verify_proof(ref)
            self.save('proof.json', dict(value, completed=1))
            with self.assertRaisesRegex(ValueError, 'INPUT_CHANGED_DURING_REVIEW|ORIGINAL_PHASE_REFERENCE_CHANGED'):
                check.verify_proof(ref)

    def admission(self, completed):
        original = self.save('original.json', {'strictUniqueExecutionsPerCompiler': 1})
        ref, observed = self.generic_proof(completed)
        self.manifest.update(fullOriginalObservationProof=ref,
            compilerBinaries={}, reviewedInventory={}, requiredOriginalScopeBindings={})
        check = self.review()
        with patch.object(check, 'source_context', return_value=(
                {}, {'fullOriginalIntake': original}, {'managed': {}, 'selfhost': {}},
                {'managed': {}, 'selfhost': {}}, {'completed': 2, 'total': 2})), \
             patch('verification_focused_proof.observation_set', return_value=observed):
            return check.source_and_original_admission()

    def test_complete_original_observations_still_have_no_phase_credit(self):
        value = self.admission(2)
        self.assertEqual(value['originalObservations'], 2)
        self.assertEqual(value['phaseCompletionCredit'], 0)
        self.assertTrue(value['remaining'])

    def test_original_half_cannot_close_admission(self):
        with self.assertRaisesRegex(ValueError, 'FULL_ORIGINAL_SCOPE_INCOMPLETE'):
            self.admission(1)

    def test_other_native_compiler_path_is_not_selected_epoch(self):
        selected = self.save('compiler.exe', {})
        other = self.save('older.exe', {})
        self.manifest['compilerBinaries'] = {'selfhost': selected}
        with self.assertRaisesRegex(ValueError, 'OBSERVED_COMPILER_CHANGED'):
            self.review().compiler_reference(other, 'selfhost')

    def test_missing_selected_runtime_dll_pin(self):
        self.manifest['compilerBinaries'] = {'managed': self.save('compiler.dll', {})}
        with self.assertRaisesRegex(ValueError, 'RUNTIME_COMPILER_PIN_MISSING'):
            self.review().runtime_compiler_pin({'inputHashes': {}}, 'managed')

    def library_domain(self, wrong_native=False):
        managed = self.save('managed.dll', {})
        native = self.save('native.exe', {})
        self.manifest['compilerBinaries'] = {'managed': managed, 'selfhost': native}
        rows = []
        for side, ref in [('managed', managed), ('native', native)]:
            record = self.save(side + '-run.json', {'inputHashes': {
                str(self.root/ref['path']): ref['sha256']}})
            rows.append({'mode': side, 'result': record})
        qualified = self.save('qualified.json', {'groups': rows, 'workflowEvidence': []})
        actions = [['--compiler', str(self.root/'managed.dll')],
                   ['--native-compiler', str(self.root/('managed.dll' if wrong_native else 'native.exe'))]]
        return self.review(), {'qualification': qualified}, actions

    def test_library_domain_accepts_verified_split_workflow_actions(self):
        check, saved, actions = self.library_domain()
        with patch('verification_focused_proof._library_workflow_actions', return_value=actions) as read:
            check.domain_compilers(saved, 'verified-original-library-abi-read-only')
        read.assert_called_once()

    def test_library_native_flag_cannot_select_managed_compiler(self):
        check, saved, actions = self.library_domain(wrong_native=True)
        with patch('verification_focused_proof._library_workflow_actions', return_value=actions):
            with self.assertRaisesRegex(ValueError, 'OBSERVED_COMPILER_CHANGED'):
                check.domain_compilers(saved, 'verified-original-library-abi-read-only')

    def test_apphost_must_belong_to_same_actual_build(self):
        selected = self.save('compiler.dll', {})
        apphost = self.save('compiler.exe', {})
        birth = self.save('birth.json', {'generatedOutputHashes': {str(self.root/'compiler.exe'): 'A'*64}})
        build = self.save('build.json', {'actualBuildRecord': birth})
        self.manifest.update(compilerBinaries={'managed': selected}, buildViews={'managed': build})
        with self.assertRaisesRegex(ValueError, 'APPHOST_BIRTH_CHANGED'):
            self.review().compiler_reference(apphost, 'managed')

    def test_full_direct_scope_cannot_be_reduced(self):
        a, b = self.save('a.json', {}), self.save('b.json', {})
        references = self.save('references.json', {'records': [a, b]})
        admitted = self.save('admitted.json', {'records': [{'record': a, 'proofs': []}],
            'completedRecords': 1, 'totalIdentifiedRecords': 1, 'remainingDirectRecords': []})
        self.manifest['requiredOriginalScopeBindings'] = self.save('binding.json', {
            'directReferenceInventory': references, 'directAdmissionIndex': admitted})
        check = self.review()
        with patch.object(check, 'source_and_original_admission', return_value={}):
            with self.assertRaisesRegex(ValueError, 'DIRECT_SCOPE_INCOMPLETE'):
                check.all_original_admission()

    def test_verified_other_record_cannot_cover_required_record(self):
        a, b = self.save('a.json', {}), self.save('b.json', {})
        proof_ref = self.save('proof.json', {})
        references = self.save('references.json', {'records': [a]})
        admitted = self.save('admitted.json', {'records': [{'record': a, 'proofs': [proof_ref]}],
            'completedRecords': 1, 'totalIdentifiedRecords': 1, 'remainingDirectRecords': []})
        self.manifest['requiredOriginalScopeBindings'] = self.save('binding.json', {
            'directReferenceInventory': references, 'directAdmissionIndex': admitted})
        check = self.review()
        proof = {'status': 'verified-original-generic-observation-set', 'records': [{'record': b}]}
        with patch.object(check, 'source_and_original_admission', return_value={}), \
             patch.object(check, 'verify_proof', return_value=proof):
            with self.assertRaisesRegex(ValueError, 'RECORD_NOT_IN_PROOF'):
                check.all_original_admission()


class CurrentLlvmProductBindings(unittest.TestCase):
    setUp = OriginalObservationAdmission.setUp
    save = OriginalObservationAdmission.save
    review = OriginalObservationAdmission.review

    def fixture(self):
        old = self.root/'original.ll';old.write_bytes(b'original LLVM bytes')
        folder = self.root/'case0';folder.mkdir()
        product = folder/'probe.exe.ll';product.write_bytes(old.read_bytes())
        digest = hashlib.sha256(product.read_bytes()).hexdigest().upper()
        record = dict(fixture='fixture',target='windows-x64',criterion='common-original-llvm',
            status='passed',failure=None,completed=1,total=1,inputsStable=True,
            assertionStates={'oracle':'A'*64},assertions=['oracle'],inputHashes={str(old):digest},
            inputHashesEnd={str(old):digest})
        original = self.save('original.json',record)
        producer = self.save('producer.json',dict(status='passed',inputsStable=True,processesStopped=True,
            cases=[dict(id='case0',passed=True)],generatedOutputHashes={str(product):digest}))
        binding = dict(originalProof=original,producerRecord=producer,side='paired',caseId='case0',
                       product='case0/probe.exe.ll')
        runtime = dict(records=[dict(record=producer,mode='paired',caseIds=['case0'])])
        return binding,runtime,record,original

    def consume(self, values):
        return current_llvm_product(self.review(),*values)

    def test_identical_llvm_bytes_reuse_original_facts_at_current_product(self):
        self.consume(self.fixture())

    def test_historical_llvm_need_not_survive_if_current_product_is_authenticated(self):
        values=self.fixture();(self.root/'original.ll').unlink()
        self.consume(values)

    def test_failed_original_assertion_cannot_supply_reused_facts(self):
        values=self.fixture();record=json.loads((self.root/'original.json').read_bytes());record['status']='failed'
        reference=self.save('original.json',record);values[0]['originalProof']=reference
        values=(values[0],values[1],values[2],reference)
        with self.assertRaisesRegex(ValueError,'ORACLE_CHANGED'):self.consume(values)

    def test_another_case_cannot_supply_the_product(self):
        values=self.fixture();values[0]['caseId']='other-case'
        with self.assertRaisesRegex(ValueError,'CURRENT_PRODUCER'):self.consume(values)

    def test_another_provider_cannot_supply_the_product(self):
        values=self.fixture();values[1]['records'][0]['mode']='managed'
        with self.assertRaisesRegex(ValueError,'CURRENT_PRODUCER'):self.consume(values)

    def test_producer_output_digest_must_match_original_llvm(self):
        values=self.fixture();p=json.loads((self.root/'producer.json').read_bytes())
        p['generatedOutputHashes'][str(self.root/'case0/probe.exe.ll')]='0'*64
        reference=self.save('producer.json',p);values[0]['producerRecord']=reference;values[1]['records'][0]['record']=reference
        with self.assertRaisesRegex(ValueError,'CURRENT_PRODUCT_CHANGED'):self.consume(values)

    def test_live_bytes_cannot_drift_after_generation(self):
        values=self.fixture();(self.root/'case0/probe.exe.ll').write_bytes(b'different LLVM')
        with self.assertRaises(ValueError):self.consume(values)

    def test_original_oracles_cannot_be_replaced(self):
        values=self.fixture();values[2]['assertionStates']={'oracle':'B'*64}
        with self.assertRaisesRegex(ValueError,'ORACLE_CHANGED'):self.consume(values)

    def test_missing_product_requires_real_retirement_authority(self):
        values=self.fixture();(self.root/'case0/probe.exe.ll').unlink()
        with self.assertRaises(ValueError):self.consume(values)

    def test_retirement_is_delegated_to_existing_cleanup_validator(self):
        values=self.fixture();(self.root/'case0/probe.exe.ll').unlink()
        cleanup=dict(plan=self.save('cleanup-plan.json',{}),execution=self.save('cleanup-execution.json',{}))
        values[0]['cleanup']=cleanup
        with patch('phase_auxiliary_observations.authority.validate_fixture_binary') as validate:
            self.consume(values)
            self.assertEqual(validate.call_args.args[2],cleanup)

    def test_product_path_stays_bound_to_current_case(self):
        values=self.fixture();values[0]['product']='original.ll'
        with self.assertRaisesRegex(ValueError,'CURRENT_PRODUCT_CHANGED'):self.consume(values)


if __name__ == '__main__':
    unittest.main()
