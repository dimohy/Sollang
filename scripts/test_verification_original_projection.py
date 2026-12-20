"""Frozen replacement-record checks: preserve scope, sources, oracles and runs."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from phase_original_observations import MODEL, OriginalScopeReview
from verification_original_projection import (CACHE_PRODUCER, CACHE_SCHEMA12_REVIEW, _cache_producer_update,
                                              _socket_import_sources, _verify_managed_epoch,
                                              _windows_link_policy_expectation, verify_original_record)


class OriginalRecordProjection(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent.parent / 'artifacts/scratch')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.old_source = self.file('old.slg', 'main { 1 -> println }')
        self.current_source = self.file('current.slg', 'main { 1 -> println }')
        self.old_case = dict(id='one', source='old.slg', exit=0, stderr='', stdout='1')
        self.current_case = dict(self.old_case, source='current.slg')
        self.old_additional_pins = {}

    def file(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return self.ref(path)

    def ref(self, path):
        path = Path(path)
        return dict(path=path.relative_to(self.root).as_posix(),
                    sha256=hashlib.sha256(path.read_bytes()).hexdigest().upper())

    def save(self, name, data):
        return self.file(name, json.dumps(data))

    def setup_review(self, *, old_extra=None, current_extra=None, mappings=None, kind=None,
                     old_cases=None, manifest_extra=None):
        old_cases = old_cases or [self.old_case]
        old_contract = self.save('old-contract.json', dict(
            schemaVersion=1, cases=old_cases, **(old_extra or {})))
        current_contract = self.save('current-contract.json', dict(
            schemaVersion=1, cases=[self.current_case], **(current_extra or {})))
        old = dict(status='passed', mode='managed', completed=len(old_cases), total=len(old_cases),
                   inputsStable=True, processesStopped=True,
                   cases=[dict(id=c['id'], passed=True) for c in old_cases],
                   inputHashes={str(self.root/'old-contract.json'): old_contract['sha256'],
                                str(self.root/'old.slg'): self.old_source['sha256']})
        for name in (old_extra or {}).get('runtimeInputFiles', []):
            old['inputHashes'][str(self.root/name)] = self.ref(self.root/name)['sha256']
        for name in self.old_case.get('additionalSources', []):
            old['inputHashes'][str(self.root/name)] = self.old_additional_pins.get(
                name, self.ref(self.root/name)['sha256'])
        original = self.save('old-record.json', old)
        current = self.save('current-record.json', dict(mode='managed', processes=[dict(
            stdoutPath=str(self.root/self.current_case['id']/'build.stdout'), startedAtUtc='time')]))
        manifest = self.save('observations.json', dict(records=[dict(
            mode='managed', record=current, contract=current_contract)]))
        proof = dict(status='verified-original-generic-observation-set', manifest=manifest, completed=1, total=1,
                     records=[dict(record=current, caseIds=[self.current_case['id']])])
        proof_ref = self.save('proof.json', proof)
        row = dict(record=original, originalContract=old_contract, currentExecutionRecord=current,
                   proofs=[dict(proof_ref, selectedCaseIds=[self.current_case['id']])])
        if mappings is not None:
            row['originalCaseMappings'] = mappings
        if kind:
            row['originalProjection'] = kind
        manifest_path = self.save('phase.json', dict(schemaVersion=1, phase='semantic-analysis',
            executionEvidenceModel=MODEL, claimsGoalComplete=False, **(manifest_extra or {})))
        review = OriginalScopeReview(self.root, self.root/manifest_path['path'])
        review.verify_proof = lambda reference: proof
        return review, row

    def test_exact_relocation_keeps_original_record(self):
        review, row = self.setup_review()
        result = verify_original_record(review, row, set())
        self.assertEqual(result['cases'], 1)
        self.assertEqual(row['record']['path'], 'old-record.json')

    def test_windows_socket_import_requires_the_whole_original_policy(self):
        old, new = b'WSAPoll,GetAddrInfoW', b'WSAPoll,select,GetAddrInfoW'
        digest = lambda data: hashlib.sha256(data).hexdigest().upper()
        managed = b'policy\r\n' + old + b'\r\n'
        generated = b'# source-sha256: ' + digest(managed.replace(b'\r\n', b'\n')).encode() + b'\n' + old
        authority = dict(managedSource=dict(sha256=digest(managed)), generatedSlg=dict(sha256=digest(generated)))
        updated = managed.replace(old, new)
        module = b'# source-sha256: ' + digest(updated.replace(b'\r\n', b'\n')).encode() + b'\n' + new
        _socket_import_sources(updated, module, authority)
        for pair in [(managed, module), (updated, generated), (updated + new, module),
                     (updated, module + b',other'), (updated, generated.replace(old, new)),
                     (updated.replace(new, b'select,' + old), module)]:
            with self.subTest(pair=pair), self.assertRaisesRegex(ValueError, 'WINDOWS_SOCKET_SOURCES'):
                _socket_import_sources(*pair, authority)

    def test_socket_import_requires_prior_process_entry_evidence(self):
        review, _ = self.setup_review()
        with self.assertRaisesRegex(ValueError, 'WINDOWS_LINK_POLICY'):
            _windows_link_policy_expectation(review, {}, {}, {}, socket_review={'status': 'passed'})

    def test_managed_epoch_change_requires_both_execution_pins_and_current_selection(self):
        old_dll = self.file('old-compiler.dll', 'old compiler')
        new_dll = self.file('new-compiler.dll', 'selected compiler')
        review, _ = self.setup_review(manifest_extra={'compilerBinaries': {'managed': new_dll}})

        def pinned_record(dll):
            path = self.root / dll['path']
            return {'managedCompiler': str(path.with_suffix('.exe')),
                    'managedCompilerDllSha256': dll['sha256'],
                    'inputHashes': {str(path): dll['sha256']}}

        original, current = pinned_record(old_dll), pinned_record(new_dll)
        old_contract = {'expectedManagedDllSha256': old_dll['sha256']}
        new_contract = {'expectedManagedDllSha256': new_dll['sha256']}
        _verify_managed_epoch(review, original, current, old_contract, new_contract)
        with self.assertRaisesRegex(ValueError, 'MANAGED_EPOCH'):
            _verify_managed_epoch(review, original, dict(current, inputHashes={}), old_contract, new_contract)
        with self.assertRaisesRegex(ValueError, 'MANAGED_EPOCH'):
            _verify_managed_epoch(review, current, current, old_contract, new_contract)
        review.manifest['compilerBinaries']['managed'] = old_dll
        with self.assertRaisesRegex(ValueError, 'MANAGED_EPOCH'):
            _verify_managed_epoch(review, original, current, old_contract, new_contract)

    def library_review(self, *, old_mode='managed', new_mode='managed', new_kind=0,
                       changed_fixture=False, changed_contract=False, partial=False,
                       original_native=None, original_source=None):
        fixture = self.file('library.slg', 'public value x: Int32 -> Int32 { x }')
        contract = self.save('library-contract.json', dict(
            target='windows-x64', optimization='O0', jobs=1, wholeCaseSeconds=180,
            cases=[dict(id=f'n{i}', source='library.slg', stderr='rejected') for i in range(7)],
            positive=dict(source='library.slg', argument=1, expected=1)))
        ids = [f'n{i}' for i in range(7)] + ['positive']
        original = self.save('library-old.json', dict(status='passed', completed=8, total=8,
            inputsStable=True, processesStopped=True, cases=[dict(id=i, passed=True) for i in ids],
            inputHashes={str(self.root/'library-contract.json'): contract['sha256'],
                         str(self.root/'library.slg'): fixture['sha256']},
            processes=[dict(stdoutPath=str(self.root/'positive/build.stdout'),
                command=['old-compiler', 'build', str(self.root/(original_source or 'library.slg'))]
                    + (['--stdlib', str(self.root/'stdlib')]
                       if (old_mode == 'native' if original_native is None else original_native) else []))]))
        current = self.save('library-current.json', dict(cases=[dict(id=i) for i in ids]))
        oldq = self.save('library-old-qualification.json', dict(groups=[
            dict(mode=old_mode, kind=0, result=original)]))
        currentq = self.save('library-current-qualification.json', dict(groups=[
            dict(mode=new_mode, kind=new_kind, result=current)]))
        oldproof = self.save('library-old-proof.json', dict(
            status='verified-original-library-abi-read-only', qualification=oldq))
        proof = dict(status='verified-original-library-abi-read-only', qualification=currentq)
        pf = self.save('library-proof.json', proof)
        manifest = self.save('library-phase.json', dict(schemaVersion=1, phase='semantic-analysis',
            executionEvidenceModel=MODEL, claimsGoalComplete=False))
        review = OriginalScopeReview(self.root, self.root/manifest['path'])
        review.verify_proof = lambda _: proof
        row = dict(record=original, currentExecutionRecord=current, proofs=[pf],
                   originalSpecialProjection=dict(kind='library-abi-group-v1', originalProof=oldproof))
        if partial:
            row['proofs'][0]['selectedCaseIds'] = ['positive']
        if changed_fixture:
            self.file('library.slg', 'public value x: Int32 -> Int32 { 0 }')
        if changed_contract:
            self.save('library-contract.json', dict(target='windows-x64', cases=[]))
        actions = [['--output', str(self.root), '--contract', str(self.root/'library-contract.json')]]
        return review, row, actions

    def test_library_original_group_can_use_current_verified_domain_proof(self):
        review, row, actions = self.library_review()
        with patch('verification_focused_proof._library_workflow_actions', return_value=actions):
            result = verify_original_record(review, row, set())
        self.assertTrue(result['specialProducer'])
        self.assertEqual(result['cases'], 0)
        self.assertEqual(result['specialObservations'], 8)

    def test_library_group_cannot_switch_compiler_side(self):
        review, row, actions = self.library_review(new_mode='native')
        with patch('verification_focused_proof._library_workflow_actions', return_value=actions):
            with self.assertRaisesRegex(ValueError, 'LIBRARY_ROLE'):
                verify_original_record(review, row, set())

    def test_library_group_cannot_switch_abi_contract_kind(self):
        review, row, actions = self.library_review(new_kind=1)
        with patch('verification_focused_proof._library_workflow_actions', return_value=actions):
            with self.assertRaisesRegex(ValueError, 'LIBRARY_ROLE'):
                verify_original_record(review, row, set())

    def test_library_qualification_cannot_relabel_original_managed_command(self):
        review, row, actions = self.library_review(
            old_mode='native', new_mode='native', original_native=False)
        with patch('verification_focused_proof._library_workflow_actions', return_value=actions):
            with self.assertRaisesRegex(ValueError, 'LIBRARY_ROLE'):
                verify_original_record(review, row, set())

    def test_library_contract_must_match_original_positive_build_source(self):
        review, row, actions = self.library_review(original_source='different.slg')
        with patch('verification_focused_proof._library_workflow_actions', return_value=actions):
            with self.assertRaisesRegex(ValueError, 'LIBRARY_CONTRACT'):
                verify_original_record(review, row, set())

    def test_library_changed_contract_is_not_original_scope(self):
        review, row, actions = self.library_review(changed_contract=True)
        with patch('verification_focused_proof._library_workflow_actions', return_value=actions):
            with self.assertRaisesRegex(ValueError, 'LIBRARY_CONTRACT'):
                verify_original_record(review, row, set())

    def test_library_changed_source_is_not_original_scope(self):
        review, row, actions = self.library_review(changed_fixture=True)
        with patch('verification_focused_proof._library_workflow_actions', return_value=actions):
            with self.assertRaisesRegex(ValueError, 'LIBRARY_SOURCE'):
                verify_original_record(review, row, set())

    def test_library_positive_only_cannot_cover_whole_original_group(self):
        review, row, actions = self.library_review(partial=True)
        with patch('verification_focused_proof._library_workflow_actions', return_value=actions):
            with self.assertRaisesRegex(ValueError, 'LIBRARY_SCOPE'):
                verify_original_record(review, row, set())

    def test_library_physical_group_cannot_cover_two_original_records(self):
        review, row, actions = self.library_review()
        with patch('verification_focused_proof._library_workflow_actions', return_value=actions):
            seen = set()
            verify_original_record(review, row, seen)
            with self.assertRaisesRegex(ValueError, 'DUPLICATE_BUILD'):
                verify_original_record(review, row, seen)

    def registry_review(self, *, role='sourceObserverBuild', change=None):
        emitter = self.file('emitter.slg', 'main {}')
        fixture = self.file('registry.slg', 'main {}')
        managed = self.save('registry-managed.json', {})
        def record(folder, observer):
            product = str(self.root/(folder + '.exe'))
            command = ['managed.exe', 'build', str(self.root/'emitter.slg'), '-o', product, '--jobs', '4', '-O1']
            producer = dict(status='passed', completed=1, total=1, inputsStable=True,
                processesStopped=True, cases=[dict(id='current-source-emitter-build', passed=True)],
                inputHashes={str(self.root/'emitter.slg'): emitter['sha256'],
                    str(self.root/managed['path']): '0'*64
                        if change == 'managed-link' and not observer else managed['sha256']}, product=product,
                productSha256='A'*64, generatedOutputHashes={product: 'A'*64},
                processes=[dict(command=command, stdoutPath=str(self.root/folder/'build.stdout'),
                                durationMilliseconds=10)])
            native = dict(status='passed', completed=2, total=2, inputsStable=True,
                processesStopped=True, cases=[dict(id=i, passed=True) for i in ('universe', 'selection')],
                inputHashes={str(self.root/'registry.slg'): fixture['sha256']},
                maximumCaseSeconds=180, maximumAggregateSeconds=360, retryCount=0, expectedDefinitions=1682,
                processes=[dict(command=[product, mode, str(self.root/'stdlib'), 'unused-cache',
                    'unused-staged', str(self.root/'registry.slg')], durationMilliseconds=10,
                    stdoutPath=str(self.root/folder/(name+'.stdout')))
                    for name, mode in [('universe', 'universe-windows'), ('selection', 'registry-windows')]])
            if observer and change == 'command':
                producer['processes'][0]['command'].append('--different-profile')
                native['processes'][0]['command'].append('--different-fixture')
            if observer and change == 'budget':
                native['maximumCaseSeconds'] = 181
            built = self.save(folder+'-build.json', producer)
            native['inputHashes'].update({str(self.root/managed['path']): managed['sha256'],
                str(self.root/built['path']): built['sha256'], product: 'A'*64})
            native['registeredComparison'] = dict(equal=True, managedTotal=1682, nativeTotal=1682)
            return built, self.save(folder+'-native.json', native)
        old_build, old_native = record('old-registry', False)
        build, native = record('current-registry', True)
        graph = dict(equal=True, managedTotal=1682, nativeTotal=1682)
        oldq = self.save('registry-old-qualification.json', dict(managedResult=managed,
            sourceObserverBuild=old_build, nativeResult=old_native, registeredComparison=graph))
        current_graph = dict(graph, nativeTotal=1) if change == 'graph' else graph
        currentq = self.save('registry-current-qualification.json', dict(managedResult=managed,
            sourceObserverBuild=build, nativeResult=native, registeredComparison=current_graph))
        oldproof = self.save('registry-old-proof.json', dict(
            status='verified-original-registry-read-only', qualification=oldq))
        proof = dict(status='verified-original-registry-read-only', qualification=currentq)
        pf = self.save('registry-proof.json', proof)
        manifest = self.save('registry-phase.json', dict(schemaVersion=1, phase='semantic-analysis',
            executionEvidenceModel=MODEL, claimsGoalComplete=False))
        review = OriginalScopeReview(self.root, self.root/manifest['path'])
        review.verify_proof = lambda _: proof
        row = dict(record=old_build if role == 'sourceObserverBuild' else old_native,
            currentExecutionRecord=(native if change == 'role' else build)
                if role == 'sourceObserverBuild' else native, proofs=[pf],
            originalSpecialProjection=dict(kind='prepared-registry-record-v1', originalProof=oldproof))
        if change == 'source':
            self.file('emitter.slg' if role == 'sourceObserverBuild' else 'registry.slg', 'main { 2 -> println }')
        return review, row

    def test_registry_original_observer_uses_current_verified_source_build(self):
        review, row = self.registry_review()
        self.assertTrue(verify_original_record(review, row, set())['specialProducer'])

    def test_registry_original_native_uses_same_fixture_profile_and_graph(self):
        review, row = self.registry_review(role='nativeResult')
        self.assertTrue(verify_original_record(review, row, set())['specialProducer'])

    def test_registry_cannot_map_build_record_to_native_run(self):
        review, row = self.registry_review(change='role')
        with self.assertRaisesRegex(ValueError, 'REGISTRY_ROLE'):
            verify_original_record(review, row, set())

    def test_registry_changed_original_fixture_is_rejected(self):
        for role in ('sourceObserverBuild', 'nativeResult'):
            review, row = self.registry_review(role=role, change='source')
            with self.subTest(role=role), self.assertRaisesRegex(ValueError, 'REGISTRY_SOURCE'):
                verify_original_record(review, row, set())

    def test_registry_changed_command_is_rejected(self):
        for role in ('sourceObserverBuild', 'nativeResult'):
            review, row = self.registry_review(role=role, change='command')
            with self.subTest(role=role), self.assertRaisesRegex(ValueError, 'REGISTRY_COMMAND'):
                verify_original_record(review, row, set())

    def test_registry_changed_native_budget_is_rejected(self):
        review, row = self.registry_review(role='nativeResult', change='budget')
        with self.assertRaisesRegex(ValueError, 'REGISTRY_PROFILE'):
            verify_original_record(review, row, set())

    def test_registry_changed_full_graph_oracle_is_rejected(self):
        review, row = self.registry_review(change='graph')
        with self.assertRaisesRegex(ValueError, 'REGISTRY_ORACLE'):
            verify_original_record(review, row, set())

    def test_registry_original_record_must_pin_the_same_managed_oracle(self):
        review, row = self.registry_review(change='managed-link')
        with self.assertRaisesRegex(ValueError, 'REGISTRY_ORACLE'):
            verify_original_record(review, row, set())

    def test_registry_current_record_cannot_cover_two_original_roles(self):
        review, row = self.registry_review()
        seen = set()
        verify_original_record(review, row, seen)
        with self.assertRaisesRegex(ValueError, 'DUPLICATE_BUILD'):
            verify_original_record(review, row, seen)

    def coroutine_review(self, change=None):
        consumer=self.file('scripts/verification_coroutine_observations.py','current reader')
        managed=self.save('managed-matrix.json',{})
        cases=[dict(id='case'+str(i),sourceSha256='F'*64,passed=True,nativeExact=True,
                    wholeCaseElapsedMilliseconds=1) for i in range(13)]
        def record(name,current):
            rows=[dict(c) for c in cases]
            if current and change=='facts':rows[0]['nativeExact']=False
            if current and change=='source':rows[0]['sourceSha256']='0'*64
            if current and change=='cases':rows.reverse()
            return self.save(name,dict(status='passed',compilerKind='native',completed=13,total=13,
                maximumCaseMilliseconds=180001 if current and change=='budget' else 180000,
                maximumAggregateMilliseconds=900000,compilerDrift=False,inputDrift=False,
                failureIds=[],orphanProcessIds=[],cases=rows))
        old_record=record('old-coroutine.json',False);current=record('current-coroutine.json',True)
        oldq=self.save('old-coroutine-qualified.json',dict(status='passed-original58-current-products',
            completed=58,total=58,matrixCompleted=26,matrixTotal=26,managedMatrix=managed,nativeMatrixComposite=old_record))
        q=self.save('coroutine-qualified.json',dict(status='passed-current-original-matrices26',completed=26,total=26,
            matrixCompleted=26,matrixTotal=26,managedMatrix=managed,nativeMatrix=current,sourceComparison={},
            claimsWholeDecisionComplete=False,claimsPhaseComplete=False,claimsGoalComplete=False))
        status='verified-original-coroutine-matrices-read-only'
        old_value=dict(status=status,completed=26,total=26,qualification=oldq,
            consumer=dict(path=consumer['path'],sha256='A'*64))
        original_proof=self.save('old-coroutine-proof.json',old_value)
        proof=dict(status=status,completed=26,total=26,qualification=q)
        pf=self.save('coroutine-proof.json',proof)
        manifest=self.save('coroutine-phase.json',dict(schemaVersion=1,phase='semantic-analysis',
            executionEvidenceModel=MODEL,claimsGoalComplete=False,compilerBinaries={}))
        review=OriginalScopeReview(self.root,self.root/manifest['path']);review.verify_proof=lambda _:proof
        row=dict(record=old_record,currentExecutionRecord=managed if change=='role' else current,proofs=[pf],
            originalSpecialProjection=dict(kind='coroutine-matrix-record-v1',originalProof=original_proof))
        if change=='partial':pf['selectedCaseIds']=['case0']
        actual=dict(old_value,consumer=consumer)
        if change=='old-proof':actual['completed']=25
        mock=patch('verification_coroutine_observations.coroutine_observations',return_value=actual)
        mock.start();self.addCleanup(mock.stop)
        return review,row

    def test_coroutine_matrix_allows_reader_version_metadata_only(self):
        review,row=self.coroutine_review()
        self.assertEqual(verify_original_record(review,row,set())['specialObservations'],13)

    def test_coroutine_matrix_preserves_original_outcomes(self):
        review,row=self.coroutine_review('facts')
        with self.assertRaisesRegex(ValueError,'COROUTINE_FACTS'):verify_original_record(review,row,set())

    def test_coroutine_matrix_preserves_source_hashes(self):
        review,row=self.coroutine_review('source')
        with self.assertRaisesRegex(ValueError,'COROUTINE_FACTS'):verify_original_record(review,row,set())

    def test_coroutine_matrix_cannot_reorder_cases(self):
        review,row=self.coroutine_review('cases')
        with self.assertRaisesRegex(ValueError,'COROUTINE_SCOPE'):verify_original_record(review,row,set())

    def test_coroutine_matrix_cannot_increase_case_budget(self):
        review,row=self.coroutine_review('budget')
        with self.assertRaisesRegex(ValueError,'COROUTINE_SCOPE'):verify_original_record(review,row,set())

    def test_coroutine_matrix_cannot_change_native_role(self):
        review,row=self.coroutine_review('role')
        with self.assertRaisesRegex(ValueError,'COROUTINE_ROLE'):verify_original_record(review,row,set())

    def test_coroutine_matrix_cannot_select_only_some_cases(self):
        review,row=self.coroutine_review('partial')
        with self.assertRaisesRegex(ValueError,'COROUTINE_KIND'):verify_original_record(review,row,set())

    def test_coroutine_matrix_requires_all_original_observations_unchanged(self):
        review,row=self.coroutine_review('old-proof')
        with self.assertRaisesRegex(ValueError,'COROUTINE_ORIGINAL_PROOF'):verify_original_record(review,row,set())

    def test_coroutine_matrix_cannot_duplicate_current_observations(self):
        review,row=self.coroutine_review();seen=set();verify_original_record(review,row,seen)
        with self.assertRaisesRegex(ValueError,'DUPLICATE_BUILD'):verify_original_record(review,row,seen)

    def native_wrapper_review(self, change=None):
        old_compiler=self.file('old-wrapper.exe','old compiler')
        compiler=self.file('current-wrapper.exe','current compiler')
        cases=[dict(id='case'+str(i)) for i in range(7)]
        original=self.save('old-wrapper.json',dict(cases=cases,inputHashes={
            str(self.root/old_compiler['path']):'0'*64 if change=='compiler-pin' else old_compiler['sha256']}))
        current_cases=cases[::-1] if change=='cases' else cases
        current=self.save('current-wrapper.json',dict(cases=current_cases))
        status='verified-original-native-exact-producer-observations'
        process=self.save('old-wrapper-process.json',dict(command=['pwsh.exe','-Compiler',str(self.root/old_compiler['path'])]))
        batch=self.save('old-wrapper-batch.json',dict(compilerSha256=old_compiler['sha256']))
        old_value=dict(status=status,record=original,batch=batch,
            cases=[dict(caseRecord=process,**c) for c in cases])
        if change=='old-record':old_value['record']=self.save('unrelated-wrapper.json',dict(cases=cases))
        old_proof=self.save('old-wrapper-proof.json',old_value)
        value=dict(status=status,record=current,cases=current_cases)
        if change=='current-record':value['record']=original
        pf=self.save('current-wrapper-proof.json',value)
        manifest=self.save('wrapper-phase.json',dict(schemaVersion=1,phase='semantic-analysis',
            executionEvidenceModel=MODEL,claimsGoalComplete=False,compilerBinaries={'selfhost':compiler},
            selfhostActualBuild=dict(path='current-build.json',sha256='0'*64)))
        review=OriginalScopeReview(self.root,self.root/manifest['path']);review.verify_proof=lambda _:value
        row=dict(record=original,currentExecutionRecord=current,proofs=[pf],
            originalSpecialProjection=dict(kind='native-exact-wrapper-record-v1',originalProof=old_proof))
        if change=='partial':pf['selectedCaseIds']=['case0']
        def historical(subject,observed):
            self.assertEqual(Path(subject.manifest['compilerBinaries']['selfhost']['path']),self.root/old_compiler['path'])
            self.assertNotIn('selfhostActualBuild',subject.manifest)
            self.assertEqual(review.manifest['compilerBinaries']['selfhost'],compiler)
            return dict(observed,completed=0) if change=='old-proof' else observed
        mock=patch('phase_native_producers.native_producer',side_effect=historical);mock.start();self.addCleanup(mock.stop)
        return review,row

    def test_native_wrapper_binds_original_recipe_without_promoting_original_compiler(self):
        review,row=self.native_wrapper_review()
        self.assertEqual(verify_original_record(review,row,set())['specialObservations'],7)

    def test_native_wrapper_cannot_reorder_original_cases(self):
        review,row=self.native_wrapper_review('cases')
        with self.assertRaisesRegex(ValueError,'NATIVE_CASE_SCOPE'):verify_original_record(review,row,set())

    def test_native_wrapper_requires_original_proof_record_identity(self):
        review,row=self.native_wrapper_review('old-record')
        with self.assertRaisesRegex(ValueError,'NATIVE_RECORD'):verify_original_record(review,row,set())

    def test_native_wrapper_requires_current_proof_record_identity(self):
        review,row=self.native_wrapper_review('current-record')
        with self.assertRaisesRegex(ValueError,'NATIVE_RECORD'):verify_original_record(review,row,set())

    def test_native_wrapper_cannot_admit_only_selected_cases(self):
        review,row=self.native_wrapper_review('partial')
        with self.assertRaisesRegex(ValueError,'NATIVE_KIND'):verify_original_record(review,row,set())

    def test_native_wrapper_revalidates_actual_original_producer(self):
        review,row=self.native_wrapper_review('old-proof')
        with self.assertRaisesRegex(ValueError,'NATIVE_ORIGINAL_PROOF'):verify_original_record(review,row,set())

    def test_native_wrapper_requires_original_compiler_input_pin(self):
        review,row=self.native_wrapper_review('compiler-pin')
        with self.assertRaisesRegex(ValueError,'NATIVE_ORIGINAL_COMPILER'):verify_original_record(review,row,set())

    def test_native_wrapper_cannot_duplicate_current_observations(self):
        review,row=self.native_wrapper_review();seen=set();verify_original_record(review,row,seen)
        with self.assertRaisesRegex(ValueError,'DUPLICATE_BUILD'):verify_original_record(review,row,seen)

    def cache_review(self, change=None):
        source = self.file('cache-source.slg', 'main {}')
        producer = self.file('scripts/verify-contextual-numeric-cache.py', 'fixed producer')
        old_compiler = self.file('old-cache-native.exe', 'old')
        compiler = self.file('cache-native.exe', 'current')
        def record(folder, selected, current):
            output = self.root/folder
            commands = []
            for _ in range(2):
                chosen = old_compiler if current and change == 'compiler' else selected
                commands.extend([dict(command=[str(self.root/chosen['path']), 'build',
                    str(self.root/source['path']), '-o', str(output/'probe.exe'), '--target',
                    'linux-x64' if current and change == 'command' else 'windows-x64'], exit=0),
                    dict(command=[str(output/'probe.exe')], exit=0)])
            pins = {str(self.root/p['path']):p['sha256'] for p in (source,producer,selected)}
            if current and change == 'compiler':
                pins[str(self.root/old_compiler['path'])] = old_compiler['sha256']
            if current and change == 'source-pin':
                pins[str(self.root/source['path'])] = '0'*64
            cases = [dict(id=label, passed=True, wholeCaseBudgetSeconds=181 if current and change == 'budget' else 180,
                wholeCaseElapsedSeconds=1, numericAnnotations={'0':[1,0,0,18 if current and change == 'facts' else 16]},
                mainModule='main', runStdout='4,4,4,'+str(i+1)) for i,label in enumerate(['cold','warm'])]
            return self.save(folder+'/result.json',dict(status='passed',completed=2,total=2,
                inputsStable=True,processesStopped=True,inputHashes=pins,cases=cases,processes=commands))
        old_record = record('old-cache',old_compiler,False)
        current_record = record('current-cache',compiler,True)
        oldq = self.save('old-cache-qualified.json',dict(groups=[dict(mode='native',kind='numeric',result=old_record)]))
        q = self.save('cache-qualified.json',dict(groups=[dict(mode='native',
            kind='generic-closure' if change=='role' else 'numeric',result=current_record)]))
        status='verified-original-cache-production-read-only'
        old_value=dict(status=status,qualification=oldq)
        old_proof=self.save('old-cache-proof.json',old_value)
        value=dict(status=status,qualification=q)
        proof=self.save('cache-proof.json',value)
        manifest=self.save('cache-phase.json',dict(schemaVersion=1,phase='semantic-analysis',
            executionEvidenceModel=MODEL,claimsGoalComplete=False,compilerBinaries={'selfhost':compiler}))
        review=OriginalScopeReview(self.root,self.root/manifest['path'])
        review.verify_proof=lambda _:value
        row=dict(record=old_record,currentExecutionRecord=current_record,proofs=[proof],
            originalSpecialProjection=dict(kind='cache-production-record-v1',originalProof=old_proof))
        if change=='partial':
            row['proofs'][0]['selectedCaseIds']=['cold']
        if change=='producer':
            self.file(producer['path'],'changed producer')
        observed=dict(old_value,completed=0) if change=='old-proof' else old_value
        mocked=patch('verification_cache_observations.cache_observations',return_value=observed)
        mocked.start();self.addCleanup(mocked.stop)
        return review,row

    def test_cache_record_relocates_owned_paths_and_selected_compiler_only(self):
        review,row=self.cache_review()
        self.assertEqual(verify_original_record(review,row,set())['specialObservations'],2)

    def check_schema12_review(self, invalid=None):
        review, _ = self.cache_review()
        producer = self.ref(self.root / CACHE_PRODUCER)
        compilers = {name: self.file(name + '.bin', name) for name in ('managed', 'native')}
        groups = []
        for side, compiler in compilers.items():
            scopes = ['numeric', 'generic-closure', 'container-intrinsics']
            if side == 'native':
                scopes.append('link-failure')
            for scope in scopes:
                if invalid == 'missing' and scope == 'link-failure':
                    continue
                ids = ['existing-cache-link-failure'] if scope == 'link-failure' else ['cold', 'warm']
                pins = {str(self.root / r['path']): r['sha256'] for r in (producer, compiler)}
                if invalid == 'compiler' and side == 'native' and scope == 'generic-closure':
                    pins[str(self.root / compiler['path'])] = compilers['managed']['sha256']
                if invalid == 'producer' and scope == 'numeric':
                    pins[str(self.root / CACHE_PRODUCER)] = '0' * 64
                result = dict(status='passed', inputsStable=True, processesStopped=True,
                              completed=len(ids), total=len(ids), inputHashes=pins,
                              cases=[dict(id=name, passed=True) for name in ids])
                if scope == 'numeric':
                    result['compilerKind'] = side
                    scope = side + '-cache'
                record = self.save(f'{side}/{scope}/result.json', result)
                groups.append(dict(compiler=side, scope=scope, result=record))
        if invalid == 'duplicate':
            groups.append(groups[0])
        name = 'other-proof.json' if invalid == 'path' else CACHE_SCHEMA12_REVIEW
        reference = self.save(name, dict(status='passed', completed=1, passed=1, total=1,
                                          sources=[producer], cached=groups, **compilers))
        _cache_producer_update(review, reference, self.root / CACHE_PRODUCER, producer['sha256'])
        review.hashes.finish()

    def test_cache_producer_change_needs_the_complete_schema12_review(self):
        self.check_schema12_review()

    def test_cache_producer_change_rejects_partial_or_duplicate_observations(self):
        for kind in ('missing', 'duplicate'):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, 'CACHE_PRODUCER'):
                self.check_schema12_review(kind)

    def test_cache_producer_change_rejects_unreviewed_tools_and_other_proofs(self):
        for kind in ('compiler', 'producer', 'path'):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, 'CACHE_PRODUCER'):
                self.check_schema12_review(kind)

    def test_cache_record_preserves_original_producer(self):
        review,row=self.cache_review('producer')
        with self.assertRaisesRegex(ValueError,'CACHE_PRODUCER'):
            verify_original_record(review,row,set())

    def test_cache_record_revalidates_original_domain_proof(self):
        review,row=self.cache_review('old-proof')
        with self.assertRaisesRegex(ValueError,'CACHE_ORIGINAL_PROOF'):
            verify_original_record(review,row,set())

    def test_cache_record_preserves_input_source_pins(self):
        review,row=self.cache_review('source-pin')
        with self.assertRaisesRegex(ValueError,'CACHE_SOURCE'):
            verify_original_record(review,row,set())

    def test_cache_record_preserves_group_role(self):
        review,row=self.cache_review('role')
        with self.assertRaisesRegex(ValueError,'CACHE_ROLE'):
            verify_original_record(review,row,set())

    def test_cache_record_cannot_change_compiler_flags(self):
        review,row=self.cache_review('command')
        with self.assertRaisesRegex(ValueError,'CACHE_COMMAND'):
            verify_original_record(review,row,set())

    def test_cache_record_cannot_weaken_original_case_budget(self):
        review,row=self.cache_review('budget')
        with self.assertRaisesRegex(ValueError,'CACHE_SCOPE'):
            verify_original_record(review,row,set())

    def test_cache_record_preserves_all_original_numeric_facts(self):
        review,row=self.cache_review('facts')
        with self.assertRaisesRegex(ValueError,'CACHE_FACTS'):
            verify_original_record(review,row,set())

    def test_cache_record_cannot_only_pin_unused_selected_compiler(self):
        review,row=self.cache_review('compiler')
        with self.assertRaisesRegex(ValueError,'OBSERVED_COMPILER_CHANGED'):
            verify_original_record(review,row,set())

    def test_cache_record_cannot_admit_a_partial_cold_warm_pair(self):
        review,row=self.cache_review('partial')
        with self.assertRaisesRegex(ValueError,'CACHE_KIND'):
            verify_original_record(review,row,set())

    def test_cache_record_cannot_duplicate_current_observation(self):
        review,row=self.cache_review()
        seen=set();verify_original_record(review,row,seen)
        with self.assertRaisesRegex(ValueError,'DUPLICATE_BUILD'):
            verify_original_record(review,row,seen)

    def negative_plan_review(self, change=None):
        source = self.file('negative.slg', 'main {}')
        old_compiler = self.file('old-native.exe', 'old-native')
        compiler = self.file('selected-native.exe', 'selected-native')
        old_oracle = self.file('original.stderr', 'bad diagnostic\n')
        oracle = self.file('preserved.stderr', 'bad but different\n' if change == 'oracle' else 'bad diagnostic\n')
        old_case = dict(id='negative', source=str(self.root/'negative.slg'), target='windows-x64',
            expectedBuildExit=1, diagnostic='bad', requiredDiagnosticStream='stderr', requireNoLlvm=True)
        current_case = dict(old_case)
        if change == 'case':
            current_case['diagnostic'] = 'weaker'
        if change == 'no-llvm':
            current_case['requireNoLlvm'] = False
        def plan_record(folder, selected, gold, case, current):
            output = self.root/folder
            command = [str(self.root/selected['path']), 'build', str(self.root/'negative.slg'),
                '-o', str(output/'negative/negative.exe'), '--jobs',
                '8' if current and change == 'command' else '1', '-O1', '--keep-temps']
            pins = {str(self.root/'negative.slg'): source['sha256'],
                    str(self.root/selected['path']): selected['sha256'],
                    str(self.root/gold['path']): gold['sha256']}
            if current and change == 'compiler':
                command[0] = str(self.root/old_compiler['path'])
                pins[str(self.root/old_compiler['path'])] = old_compiler['sha256']
            budget = 31 if current and change == 'budget' else 30
            plan = dict(schemaVersion=1, mode='paired', total=1, totalBudgetSeconds=budget,
                output=str(output), inputHashes=pins, cases=[dict(case=case, steps=[dict(kind='build',
                    command=command, expectedExit=1, originalLog=str(self.root/gold['path']))])])
            pref = self.save(folder+'-plan.json', plan)
            inputs = dict(pins)
            if not (change == 'old-pin' and not current):
                inputs[str(self.root/pref['path'])] = pref['sha256']
            stderr = self.file(folder+'/negative/build.stderr', 'bad diagnostic\n')
            record = dict(mode='paired', status='passed', completed=1, total=1, inputsStable=True,
                processesStopped=True, maximumCaseSeconds=180, maximumAggregateSeconds=budget,
                cases=[dict(id='negative', status='passed', passed=True)], inputHashes=inputs,
                processes=[dict(command=command, exit=1, stdoutPath=str(output/'negative/build.stdout'),
                                stderrPath=str(self.root/stderr['path']))])
            return pref, self.save(folder+'/result.json', record)
        old_plan, original = plan_record('old-command', old_compiler, old_oracle, old_case, False)
        plan, record = plan_record('current-command', compiler, oracle, current_case, True)
        status = 'verified-original-focused-command-plan-read-only'
        original_proof = self.save('old-command-proof.json', dict(status=status, record=original, plan=old_plan))
        proof = dict(status=status, record=record, plan=plan)
        pf = self.save('current-command-proof.json', proof)
        manifest = self.save('command-phase.json', dict(schemaVersion=1, phase='semantic-analysis',
            executionEvidenceModel=MODEL, claimsGoalComplete=False, compilerBinaries={'selfhost': compiler}))
        review = OriginalScopeReview(self.root, self.root/manifest['path'])
        review.verify_proof = lambda _: proof
        row = dict(record=original, currentExecutionRecord=record, proofs=[pf],
            originalSpecialProjection=dict(kind='original-negative-command-plan-v1', originalProof=original_proof))
        if change == 'source':
            self.file('negative.slg', 'main { 3 -> println }')
        return review, row

    def test_original_negative_plan_allows_only_compiler_and_output_relocation(self):
        review, row = self.negative_plan_review()
        self.assertEqual(verify_original_record(review, row, set())['specialObservations'], 1)

    def test_original_negative_plan_must_be_pinned_by_original_record(self):
        review, row = self.negative_plan_review('old-pin')
        with self.assertRaisesRegex(ValueError, 'COMMAND_CONTRACT'):
            verify_original_record(review, row, set())

    def test_original_negative_plan_cannot_change_diagnostic_contract(self):
        review, row = self.negative_plan_review('case')
        with self.assertRaisesRegex(ValueError, 'COMMAND_CASE'):
            verify_original_record(review, row, set())

    def test_original_negative_plan_cannot_increase_aggregate_budget(self):
        review, row = self.negative_plan_review('budget')
        with self.assertRaisesRegex(ValueError, 'COMMAND_PROFILE'):
            verify_original_record(review, row, set())

    def test_original_negative_plan_cannot_weaken_no_llvm(self):
        review, row = self.negative_plan_review('no-llvm')
        with self.assertRaisesRegex(ValueError, 'COMMAND_NO_LLVM'):
            verify_original_record(review, row, set())

    def test_original_negative_plan_cannot_change_jobs(self):
        review, row = self.negative_plan_review('command')
        with self.assertRaisesRegex(ValueError, 'COMMAND_ARGUMENTS'):
            verify_original_record(review, row, set())

    def test_original_negative_plan_cannot_replace_original_stderr_oracle(self):
        review, row = self.negative_plan_review('oracle')
        with self.assertRaisesRegex(ValueError, 'COMMAND_ORACLE'):
            verify_original_record(review, row, set())

    def test_original_negative_plan_cannot_change_source(self):
        review, row = self.negative_plan_review('source')
        with self.assertRaisesRegex(ValueError, 'COMMAND_SOURCE'):
            verify_original_record(review, row, set())

    def test_original_negative_plan_cannot_only_pin_an_unused_selected_compiler(self):
        review, row = self.negative_plan_review('compiler')
        with self.assertRaisesRegex(ValueError, 'OBSERVED_COMPILER_CHANGED'):
            verify_original_record(review, row, set())

    def test_original_negative_plan_cannot_duplicate_current_scope(self):
        review, row = self.negative_plan_review()
        seen = set()
        verify_original_record(review, row, seen)
        with self.assertRaisesRegex(ValueError, 'DUPLICATE_BUILD'):
            verify_original_record(review, row, seen)

    def test_case_id_alias_requires_explicit_mapping(self):
        self.current_case['id'] = 'renamed'
        review, row = self.setup_review()
        with self.assertRaisesRegex(ValueError, 'CASE_MAPPING'):
            verify_original_record(review, row, set())
        review, row = self.setup_review(mappings=[dict(originalCaseId='one', currentCaseId='renamed')])
        self.assertEqual(verify_original_record(review, row, set())['cases'], 1)

    def test_changed_stdout_is_not_a_green_replacement(self):
        self.current_case['stdout'] = '2'
        review, row = self.setup_review()
        with self.assertRaisesRegex(ValueError, 'ORACLE'):
            verify_original_record(review, row, set())

    def test_fixture_expectation_note_is_metadata_not_an_oracle(self):
        review, row = self.setup_review(old_extra={
            'currentFixtureExpectationAuthority': 'Keep existing and associated checks.'})
        self.assertEqual(verify_original_record(review, row, set())['cases'], 1)

    def test_fixture_expectation_note_cannot_authorize_changed_output(self):
        self.current_case['stdout'] = 'weakened'
        review, row = self.setup_review(
            old_extra={'currentFixtureExpectationAuthority': 'Keep original output.'},
            current_extra={'currentFixtureExpectationAuthority': 'Accept weakened output.'})
        with self.assertRaisesRegex(ValueError, 'ORACLE'):
            verify_original_record(review, row, set())

    def test_changed_main_bytes_are_rejected(self):
        self.file('current.slg', 'main { 2 -> println }')
        review, row = self.setup_review()
        with self.assertRaisesRegex(ValueError, 'SOURCE'):
            verify_original_record(review, row, set())

    def test_original_probe_executes_after_live_program_expands(self):
        projection = {'originalFixtureSources': {'old.slg': self.current_source}}
        review, row = self.setup_review(kind=projection)
        self.file('old.slg', 'main { 1 -> println\n2 -> println }')
        with self.assertRaisesRegex(ValueError, 'SOURCE_CHANGED'):
            verify_original_record(review, {**row, 'originalProjection': {}}, set())
        self.assertEqual(verify_original_record(review, row, set())['cases'], 1)

    def test_original_probe_requires_exact_pinned_bytes_and_execution_path(self):
        review, row = self.setup_review()
        other = self.file('unused.slg', 'main { 1 -> println }')
        changed = self.file('current.slg', 'main { 2 -> println }')
        for sources in ({'other.slg': self.current_source}, {'old.slg': other},
                        {'old.slg': self.current_source}, {'old.slg': changed}, {}):
            row['originalProjection'] = {'originalFixtureSources': sources}
            with self.subTest(sources=sources), self.assertRaisesRegex(ValueError, 'FIXTURE_SOURCE'):
                verify_original_record(review, row, set())

    def test_changed_profile_is_rejected(self):
        review, row = self.setup_review(old_extra={'harnessBuildJobs': 1},
                                        current_extra={'harnessBuildJobs': 2})
        with self.assertRaisesRegex(ValueError, 'PROFILE'):
            verify_original_record(review, row, set())

    def test_repeated_actual_build_cannot_cover_two_original_records(self):
        review, row = self.setup_review()
        seen = set()
        verify_original_record(review, row, seen)
        with self.assertRaisesRegex(ValueError, 'DUPLICATE'):
            verify_original_record(review, row, seen)

    def shared_rows(self):
        review, first = self.setup_review()
        second = json.loads(json.dumps(first))
        original = json.loads((self.root/first['record']['path']).read_text())
        second['record'] = self.save('second-original.json', original)
        second['originalObservationReuse'] = dict(kind='identical-case-across-original-scopes-v1',
            cases=[dict(currentCaseId='one', originalCaseId='one', fromOriginalRecord=first['record'])])
        return review, first, second

    def test_explicit_identical_cross_scope_reuse_keeps_both_original_scopes(self):
        review, first, second = self.shared_rows()
        seen = set()
        verify_original_record(review, first, seen)
        result = verify_original_record(review, second, seen)
        self.assertEqual(result['cases'], 1)
        self.assertEqual(result['sharedCases'], 1)
        self.assertEqual(sum(x[0] == 'generic-build' for x in seen), 1)

    def test_cross_scope_reuse_requires_explicit_declaration(self):
        review, first, second = self.shared_rows()
        del second['originalObservationReuse']
        seen = set()
        verify_original_record(review, first, seen)
        with self.assertRaisesRegex(ValueError, 'DUPLICATE_BUILD'):
            verify_original_record(review, second, seen)

    def test_shared_case_must_name_the_previously_verified_original(self):
        review, first, second = self.shared_rows()
        second['originalObservationReuse']['cases'][0]['originalCaseId'] = 'unverified'
        seen = set()
        verify_original_record(review, first, seen)
        with self.assertRaisesRegex(ValueError, 'SHARED_BUILD'):
            verify_original_record(review, second, seen)

    def test_same_original_record_cannot_use_cross_scope_reuse(self):
        review, first, second = self.shared_rows()
        second['record'] = first['record']
        seen = set()
        verify_original_record(review, first, seen)
        with self.assertRaisesRegex(ValueError, 'SHARED_BUILD'):
            verify_original_record(review, second, seen)

    def test_shared_declaration_cannot_invent_a_prior_execution(self):
        review, first, second = self.shared_rows()
        with self.assertRaisesRegex(ValueError, 'SHARED_BUILD'):
            verify_original_record(review, second, set())

    def test_shared_execution_cannot_authorize_changed_original_oracle(self):
        review, first, second = self.shared_rows()
        seen = set()
        verify_original_record(review, first, seen)
        contract = self.save('changed-old-contract.json', dict(schemaVersion=1,
            cases=[dict(self.old_case, stdout='different')]))
        original = json.loads((self.root/second['record']['path']).read_text())
        original['inputHashes'][str(self.root/contract['path'])] = contract['sha256']
        second['record'] = self.save('changed-second-original.json', original)
        second['originalContract'] = contract
        with self.assertRaisesRegex(ValueError, 'ORACLE'):
            verify_original_record(review, second, seen)

    def test_copied_current_record_cannot_claim_shared_physical_execution(self):
        review, first, second = self.shared_rows()
        seen = set()
        verify_original_record(review, first, seen)
        alias = self.save('current-alias.json', json.loads((self.root/'current-record.json').read_text()))
        manifest = self.save('alias-observations.json', dict(records=[dict(mode='managed',
            record=alias, contract=self.ref(self.root/'current-contract.json'))]))
        proof = dict(status='verified-original-generic-observation-set', manifest=manifest,
            records=[dict(record=alias, caseIds=['one'])])
        second['currentExecutionRecord'] = alias
        second['proofs'] = [self.save('alias-proof.json', proof)]
        review.verify_proof = lambda _: proof
        with self.assertRaisesRegex(ValueError, 'SHARED_BUILD'):
            verify_original_record(review, second, seen)

    def test_unrelated_green_record_does_not_supply_current_membership(self):
        review, row = self.setup_review()
        row['currentExecutionRecord'] = self.save('unrelated.json', {})
        with self.assertRaisesRegex(ValueError, 'RECORD_NOT_IN_PROOF'):
            verify_original_record(review, row, set())

    def test_old_contract_must_be_pinned_by_original_execution(self):
        review, row = self.setup_review()
        row['originalContract'] = self.save('other-contract.json', dict(cases=[self.old_case]))
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_CONTRACT'):
            verify_original_record(review, row, set())

    def test_missing_original_case_is_rejected(self):
        review, row = self.setup_review()
        row['proofs'][0]['selectedCaseIds'] = []
        with self.assertRaisesRegex(ValueError, 'SELECTION|INCOMPLETE'):
            verify_original_record(review, row, set())

    def test_one_green_case_does_not_replace_two_original_cases(self):
        second = dict(self.old_case, id='two')
        review, row = self.setup_review(old_cases=[self.old_case, second])
        with self.assertRaisesRegex(ValueError, 'INCOMPLETE'):
            verify_original_record(review, row, set())

    def test_stronger_no_llvm_assertion_is_allowed(self):
        self.current_case['requireNoLlvm'] = True
        review, row = self.setup_review()
        self.assertEqual(verify_original_record(review, row, set())['cases'], 1)

    def test_unused_generator_metadata_can_be_removed(self):
        self.file('generator.json', '{}')
        review, row = self.setup_review(old_extra={'runtimeInputFiles': ['generator.json']},
                                        kind={'metadataOnlyInputs': ['generator.json']})
        self.assertEqual(verify_original_record(review, row, set())['cases'], 1)

    def test_json_input_is_not_implicitly_unused_metadata(self):
        self.file('generator.json', '{}')
        review, row = self.setup_review(old_extra={'runtimeInputFiles': ['generator.json']})
        with self.assertRaisesRegex(ValueError, 'RUNTIME_INPUT'):
            verify_original_record(review, row, set())

    def test_actual_runtime_data_cannot_be_called_metadata(self):
        self.file('data.bin', 'payload')
        review, row = self.setup_review(old_extra={'runtimeInputFiles': ['data.bin']},
                                        kind={'metadataOnlyInputs': ['data.bin']})
        with self.assertRaisesRegex(ValueError, 'RUNTIME_INPUT'):
            verify_original_record(review, row, set())

    def test_file_reading_program_cannot_drop_json_runtime_input(self):
        self.file('generator.json', '{}')
        source = 'import sys.file as file\nmain { "generator.json" -> file.readAll }'
        self.old_source = self.file('old.slg', source)
        self.current_source = self.file('current.slg', source)
        review, row = self.setup_review(old_extra={'runtimeInputFiles': ['generator.json']},
                                        kind={'metadataOnlyInputs': ['generator.json']})
        with self.assertRaisesRegex(ValueError, 'RUNTIME_INPUT'):
            verify_original_record(review, row, set())

    def test_pure_byte_borrow_does_not_read_a_runtime_file(self):
        self.file('generator.json', '{}')
        source = 'import sys.file as file\nmain { [1, 2; ~] -> file.borrowBytes -> len -> println }'
        self.old_source = self.file('old.slg', source)
        self.current_source = self.file('current.slg', source)
        review, row = self.setup_review(old_extra={'runtimeInputFiles': ['generator.json']},
                                        kind={'metadataOnlyInputs': ['generator.json']})
        self.assertEqual(verify_original_record(review, row, set())['cases'], 1)

    def test_qualified_file_read_cannot_hide_behind_no_import(self):
        self.file('generator.json', '{}')
        source = 'main { ("generator" + ".json") -> sys.file.readAll }'
        self.old_source = self.file('old.slg', source)
        self.current_source = self.file('current.slg', source)
        review, row = self.setup_review(old_extra={'runtimeInputFiles': ['generator.json']},
                                        kind={'metadataOnlyInputs': ['generator.json']})
        with self.assertRaisesRegex(ValueError, 'RUNTIME_INPUT'):
            verify_original_record(review, row, set())

    def test_partial_preview_cannot_bypass_full_scope_gate(self):
        review, row = self.setup_review()
        other = self.save('unproved.json', {})
        references = self.save('references.json', {'records': [row['record'], other]})
        index = self.save('index.json', dict(records=[row, dict(record=other, proofs=[])],
            completedRecords=1, totalIdentifiedRecords=2, referenceInventory=references,
            remainingDirectRecords=[]))
        preview = review.current_original_record_projections(index)
        self.assertEqual((preview['completedRecords'], preview['totalRecords'], preview['genericCases']), (1, 2, 1))
        self.assertEqual(preview['phaseCompletionCredit'], 0)
        review.manifest['requiredOriginalScopeBindings'] = self.save('binding.json', {
            'directReferenceInventory': references, 'directAdmissionIndex': index})
        with patch.object(review, 'source_and_original_admission', return_value={}):
            with self.assertRaisesRegex(ValueError, 'DIRECT_SCOPE_INCOMPLETE'):
                review.all_original_admission()

    def test_preview_pins_reader_code_without_parsing_it_as_json(self):
        review, row = self.setup_review()
        references = self.save('references.json', {'records': [row['record']]})
        reader = self.file('reader.py', 'def check():\n    return True\n')
        index = self.save('index.json', dict(records=[row], completedRecords=1,
            totalIdentifiedRecords=1, referenceInventory=references, projectionConsumer=reader))
        self.assertEqual(review.current_original_record_projections(index)['genericCases'], 1)

    def test_preview_rejects_changed_reader_code(self):
        review, row = self.setup_review()
        references = self.save('references.json', {'records': [row['record']]})
        reader = self.file('reader.py', 'original')
        index = self.save('index.json', dict(records=[row], completedRecords=1,
            totalIdentifiedRecords=1, referenceInventory=references, projectionConsumer=reader))
        self.file('reader.py', 'changed')
        with self.assertRaisesRegex(ValueError, 'CONSUMER_CHANGED'):
            review.current_original_record_projections(index)

    def test_full_gate_rejects_changed_reader_before_projection(self):
        review, row = self.setup_review()
        references = self.save('references.json', {'records': [row['record']]})
        reader = self.file('reader.py', 'original')
        index = self.save('index.json', dict(records=[row], completedRecords=1,
            totalIdentifiedRecords=1, remainingDirectRecords=[], projectionConsumer=reader))
        review.manifest['requiredOriginalScopeBindings'] = self.save('binding.json', {
            'directReferenceInventory': references, 'directAdmissionIndex': index})
        self.file('reader.py', 'changed')
        with patch.object(review, 'source_and_original_admission', return_value={}):
            with self.assertRaisesRegex(ValueError, 'CONSUMER_CHANGED'):
                review.all_original_admission()

    def test_full_gate_consumes_projection_and_still_requires_canonical_records(self):
        review, row = self.setup_review()
        references = self.save('references.json', {'records': [row['record']]})
        index = self.save('index.json', dict(records=[row], completedRecords=1,
            totalIdentifiedRecords=1, remainingDirectRecords=[]))
        evidence = row['proofs'][0]
        units = {name: dict(evidence=evidence['path'], sha256=evidence['sha256'], completed=1, total=1)
                 for name in ('placement-llvm', 'recursive-sdk', 'recursive-native-positive6', 'static-alias')}
        transitive = self.save('transitive.json', dict(units=units, remaining=[]))
        review.manifest['requiredOriginalScopeBindings'] = self.save('binding.json', {
            'directReferenceInventory': references, 'directAdmissionIndex': index,
            'transitiveAdmission': transitive})
        with patch.object(review, 'source_and_original_admission', return_value={}):
            result = review.all_original_admission()
        self.assertEqual(result['completedDirectRecords'], 1)
        self.assertIn('managed-first-source-comparison-and-paired-canonical-records', result['remaining'])

    def production_review(self, *, allow=True, reviewed=True, pinned=True, production=True, branches='branches'):
        name = 'selfhost/semantic/production.slg' if production else 'fixture.slg'
        self.old_additional_pins[name] = self.file(name, 'namespace test\nvalue: -> Int { 1 }')['sha256']
        current = self.file(name, 'namespace test\nvalue: -> Int { 2 }')
        self.old_case['additionalSources'] = [name]
        self.current_case['additionalSources'] = [name]
        binary = self.file('native.exe', 'native-binary')
        birth = self.save('birth.json', dict(status='passed', inputsStable=True, processesStopped=True,
            compilerSha256=binary['sha256'], inputHashes={str(self.root/name): current['sha256'] if pinned else '0'*64}))
        review_ref = self.save('source-review.json', dict(sourceHashes={name: current['sha256']},
            completeReviewLineages={name: dict(current=current['sha256'] if reviewed else '0'*64)},
            structure='structure', branches=branches, logic='logic', diagnostics='diagnostics'))
        return self.setup_review(kind={'productionDependencies': [name] if allow else []},
            manifest_extra=dict(productionSourceComparison=review_ref, selfhostActualBuild=birth,
                                compilerBinaries={'selfhost': binary})), self.root/name

    def test_changed_production_dependency_requires_build_and_review(self):
        (review, row), source = self.production_review()
        with patch('phase_compiler_preflight.current_build_inputs', return_value=[source]):
            self.assertEqual(verify_original_record(review, row, set())['cases'], 1)

    def test_production_change_without_explicit_role_is_rejected(self):
        (review, row), _ = self.production_review(allow=False)
        with self.assertRaisesRegex(ValueError, 'SOURCE_CHANGED'):
            verify_original_record(review, row, set())

    def test_production_review_preserves_structured_branch_text(self):
        (review, row), source = self.production_review(branches=['normal branch', 'failure branch'])
        with patch('phase_compiler_preflight.current_build_inputs', return_value=[source]):
            self.assertEqual(verify_original_record(review, row, set())['cases'], 1)

    def test_production_review_boolean_is_not_review_text(self):
        (review, row), source = self.production_review(branches=[True])
        with patch('phase_compiler_preflight.current_build_inputs', return_value=[source]):
            with self.assertRaisesRegex(ValueError, 'PRODUCTION_REVIEW'):
                verify_original_record(review, row, set())

    def test_ordinary_fixture_cannot_be_declared_production(self):
        (review, row), _ = self.production_review(production=False)
        with self.assertRaisesRegex(ValueError, 'SOURCE_CHANGED'):
            verify_original_record(review, row, set())

    def test_production_review_must_cover_current_bytes(self):
        (review, row), source = self.production_review(reviewed=False)
        with patch('phase_compiler_preflight.current_build_inputs', return_value=[source]):
            with self.assertRaisesRegex(ValueError, 'PRODUCTION_REVIEW'):
                verify_original_record(review, row, set())

    def test_production_build_must_pin_current_bytes(self):
        (review, row), source = self.production_review(pinned=False)
        with patch('phase_compiler_preflight.current_build_inputs', return_value=[source]):
            with self.assertRaisesRegex(ValueError, 'PRODUCTION_REVIEW'):
                verify_original_record(review, row, set())

    def test_weaker_no_llvm_assertion_is_rejected(self):
        self.old_case['requireNoLlvm'] = True
        review, row = self.setup_review()
        with self.assertRaisesRegex(ValueError, 'NO_LLVM'):
            verify_original_record(review, row, set())

    def test_unknown_projection_is_rejected(self):
        review, row = self.setup_review(kind={'kind': 'trust-a-passed-flag'})
        with self.assertRaisesRegex(ValueError, 'PROJECTION_KIND'):
            verify_original_record(review, row, set())

    def superset(self, *, mutate_call=False, mutate_helper=False, mutate_value=False, helper_override=None):
        helper = helper_override or 'answer: -> Int { 1 }\n'
        old = helper + 'main {\n "a" -> println\n answer() -> println\n "END" -> println\n}\n'
        new = helper + 'main {\n "extra" -> println\n answer() -> println\n "a" -> println\n answer() -> println\n}\n'
        if mutate_call:
            new = new.replace('"a" -> println\n answer()', '"a" -> println\n other()')
        if mutate_helper:
            new = new.replace('-> Int { 1 }', '-> Int { 2 }')
        self.old_source = self.file('old.slg', old)
        self.current_source = self.file('current.slg', new)
        self.old_case['stdout'] = 'a\n1\nEND'
        self.current_case['stdout'] = 'extra\n1\na\n' + ('2' if mutate_value else '1')
        return self.setup_review(kind={'kind': 'labelled-call-superset-v1', 'terminalMarker': 'END'})

    def test_labelled_superset_requires_matching_helpers_calls_and_values(self):
        review, row = self.superset()
        self.assertEqual(verify_original_record(review, row, set())['cases'], 1)

    def test_intrinsic_named_local_is_not_an_external_declaration(self):
        review, row = self.superset(helper_override='answer: -> Int {\n 1 => intrinsic\n intrinsic\n}\n')
        self.assertEqual(verify_original_record(review, row, set())['cases'], 1)

    def test_actual_intrinsic_declaration_cannot_hide_io(self):
        review, row = self.superset(helper_override='answer: -> Int = intrinsic\n')
        with self.assertRaisesRegex(ValueError, 'RUNTIME_INPUT'):
            verify_original_record(review, row, set())

    def test_native_library_declaration_cannot_hide_io(self):
        helper = 'native hidden from "library" { }\nanswer: -> Int { 1 }\n'
        review, row = self.superset(helper_override=helper)
        with self.assertRaisesRegex(ValueError, 'RUNTIME_INPUT'):
            verify_original_record(review, row, set())

    def test_superset_cannot_keep_label_and_change_call(self):
        review, row = self.superset(mutate_call=True)
        with self.assertRaisesRegex(ValueError, 'SUPERSET_CALL'):
            verify_original_record(review, row, set())

    def test_superset_cannot_change_helper(self):
        review, row = self.superset(mutate_helper=True)
        with self.assertRaisesRegex(ValueError, 'SUPERSET_HELPER'):
            verify_original_record(review, row, set())

    def test_superset_cannot_change_expected_value(self):
        review, row = self.superset(mutate_value=True)
        with self.assertRaisesRegex(ValueError, 'SUPERSET_VALUE'):
            verify_original_record(review, row, set())


if __name__ == '__main__':
    unittest.main()
