"""Reject scope reduction independently of successful focused observations."""
import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from verification_required_scope import required_scope_bindings, phase_scope_preflight


class RequiredScope(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent.parent / 'artifacts/scratch')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source_file = self.root / 'source.cs'
        self.source_file.write_text('class Source {}')
        self.digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest().upper()
        def save(name, value):
            p = self.root / name
            p.write_text(json.dumps(value))
            return {'path': name, 'sha256': self.digest(p)}
        self.save = save
        decisions = [dict(id=x, managedSources=['source.cs'], selfhostSources=['source.slg']) for x in ('original', 'special')]
        inv = save('inventory.json', {'phase': 'semantic-analysis', 'decisionInventory': {
            'requiredDecisionIds': ['original', 'special'], 'decisions': decisions}})
        contract_bytes = json.dumps({'cases': [{'id': 'positive'}, {'id': 'negative'}]}).encode()
        with zipfile.ZipFile(self.root / 'preserved.zip', 'w') as archive:
            archive.writestr('old-contract.json', contract_bytes)
        cohort = dict(decisionIds=['original'], contract='old-contract.json',
            contractReference={'archive': 'preserved.zip', 'entry': 'old-contract.json'},
            contractSha256=hashlib.sha256(contract_bytes).hexdigest().upper(), profile={'jobs': 4}, caseIds=['positive', 'negative'],
            executionKeys=['a', 'b'], origin='original-full')
        original = save('original.json', {'cohorts': [cohort]})
        qual = save('qualification.json', {'status': 'passed'})
        special = save('special.json', {'qualificationProviders': {'qualification.json': ['special']}})
        record = save('record.json', {'status': 'passed', 'cases': ['runtime', 'diagnostic']})
        proof = save('proof.json', {'status': 'verified', 'wholeRecordVerified': 2})
        binding = dict(record=record, proofs=[proof])
        refs = save('references.json', {'records': [dict(**record,
            declaredBy=[dict(provider='qualification.json', decisionIds=['special'])])]})
        admitted = save('admitted.json', {'records': [binding]})
        transitive = save('transitive.json', {'status': 'verified'})
        association = save('association.json', {'sourceInventory': inv,
            'sources': [{'source': 'source.cs', 'sha256': self.digest(self.source_file)}]})
        self.value = dict(schemaVersion=1, phase='semantic-analysis', phaseCompletionCredit=0,
            completed=2, total=2, sourceInventory=inv, fullOriginalIntake=original,
            specializedIntake=special, directReferenceInventory=refs, directAdmissionIndex=admitted,
            transitiveAdmission=transitive, currentSourceAssociation=association, rows=[
                dict(decisionId='original', originalCohorts=[{k: v for k, v in cohort.items() if k != 'decisionIds'}],
                     specializedProviders=[], managedSources=['source.cs'], selfhostSources=['source.slg'], wholeDecisionPromoted=False),
                dict(decisionId='special', originalCohorts=[], specializedProviders=[{
                    'qualification': qual, 'directRecordBindings': [copy.deepcopy(binding)]}],
                     managedSources=['source.cs'], selfhostSources=['source.slg'], wholeDecisionPromoted=False)])

    def verify(self):
        p = self.root / 'scope.json'
        p.write_text(json.dumps(self.value))
        return required_scope_bindings(p, root=self.root)

    def test_complete_scope(self):
        self.assertEqual(self.verify()['completed'], 2)

    def test_positive_subset_cannot_replace_original_scope(self):
        self.value['rows'][0]['originalCohorts'][0]['caseIds'] = ['positive']
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_COHORT_OMITTED_OR_CHANGED'):
            self.verify()

    def test_original_profile_cannot_change(self):
        self.value['rows'][0]['originalCohorts'][0]['profile']['jobs'] = 1
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_COHORT_OMITTED_OR_CHANGED'):
            self.verify()

    def test_missing_provider(self):
        self.value['rows'][1]['specializedProviders'] = []
        with self.assertRaisesRegex(ValueError, 'PROVIDER_OMITTED_OR_CHANGED'):
            self.verify()

    def test_missing_record(self):
        self.value['rows'][1]['specializedProviders'][0]['directRecordBindings'] = []
        with self.assertRaisesRegex(ValueError, 'DIRECT_BINDINGS_CHANGED'):
            self.verify()

    def test_missing_decision(self):
        self.value['rows'].pop()
        self.value['completed'] = self.value['total'] = 1
        with self.assertRaisesRegex(ValueError, 'DECISION_INVENTORY'):
            self.verify()

    def test_duplicate_decision(self):
        self.value['rows'][1]['decisionId'] = 'original'
        with self.assertRaisesRegex(ValueError, 'DECISION_INVENTORY'):
            self.verify()

    def test_changed_source(self):
        self.source_file.write_text('changed')
        with self.assertRaisesRegex(ValueError, 'SOURCE_CHANGED'):
            self.verify()

    def test_registered_candidate_uses_its_sources_and_preserves_original_membership(self):
        self.verify()
        candidate = self.root / 'candidate'
        candidate.mkdir()
        source = candidate / 'source.cs'
        source.write_text('class Current {}')
        association = {
            'sourceInventory': self.value['sourceInventory'],
            'sources': [{'source': 'source.cs', 'sha256': self.digest(source)}],
        }
        ref = self.save('candidate/association.json', association)
        ref['path'] = 'association.json'
        worktrees = SimpleNamespace(returncode=0,
            stdout=f'worktree {self.root}\0\0worktree {candidate}\0\0')
        with patch('verification_required_scope.subprocess.run', return_value=worktrees):
            result = required_scope_bindings(self.root / 'scope.json', root=self.root,
                current_source_root=candidate, current_source_association=ref)
            self.assertEqual(result['completed'], 2)
            self.assertEqual(result['phaseCompletionCredit'], 0)
            self.assertEqual(result['currentSourceRoot'], str(candidate))

            association['sources'] = []
            ref['sha256'] = self.save('candidate/association.json', association)['sha256']
            with self.assertRaisesRegex(ValueError, 'SOURCE_MEMBERSHIP_CHANGED'):
                required_scope_bindings(self.root / 'scope.json', root=self.root,
                    current_source_root=candidate, current_source_association=ref)

        with patch('verification_required_scope.subprocess.run', return_value=SimpleNamespace(
                returncode=0, stdout=f'worktree {self.root}\0\0')):
            with self.assertRaisesRegex(ValueError, 'SOURCE_WORKTREE_BOUNDARY'):
                required_scope_bindings(self.root / 'scope.json', root=self.root,
                    current_source_root=candidate, current_source_association=ref)

    def test_changed_provider(self):
        (self.root / 'qualification.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'REFERENCE_CHANGED'):
            self.verify()

    def test_no_phase_credit(self):
        self.value['phaseCompletionCredit'] = 1
        with self.assertRaisesRegex(ValueError, 'CANNOT_PROMOTE_PHASE'):
            self.verify()

    def test_archived_original_contract_changed(self):
        with zipfile.ZipFile(self.root / 'preserved.zip', 'w') as archive:
            archive.writestr('old-contract.json', '{}')
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_CONTRACT_CHANGED'):
            self.verify()

    def test_semantic_phase_preflight_complete(self):
        self.verify()
        p = self.root / 'scope.json'
        contract = {'phase': 'semantic-analysis', 'decisionIds': ['original', 'special'],
                    'requiredOriginalScopeBindings': {'path': 'scope.json', 'sha256': self.digest(p)}}
        self.assertEqual(phase_scope_preflight(self.root, contract)['completed'], 2)

    def test_semantic_phase_without_scope_rejected(self):
        with self.assertRaisesRegex(ValueError, 'SEMANTIC_PHASE_REQUIRED_SCOPE_MISSING'):
            phase_scope_preflight(self.root, {'phase': 'semantic-analysis'})

    def test_phase_subset_rejected(self):
        self.verify()
        p = self.root / 'scope.json'
        contract = {'phase': 'semantic-analysis', 'decisionIds': ['original'],
                    'requiredOriginalScopeBindings': {'path': 'scope.json', 'sha256': self.digest(p)}}
        with self.assertRaisesRegex(ValueError, 'SEMANTIC_PHASE_REQUIRED_DECISIONS_CHANGED'):
            phase_scope_preflight(self.root, contract)

    def test_other_phase_has_existing_contract(self):
        self.assertIsNone(phase_scope_preflight(self.root, {'phase': 'expression-lowering'}))

    def closure_input(self, semantic_inventory):
        from source_phase_context import authority
        rows, phases = [], []
        for name, scope in authority.PHASE_SCOPES.items():
            semantic = name == 'semantic-analysis'
            inventory = dict(status='reviewed' if semantic else 'pending', sourceScopes=scope,
                             requiredDecisionIds=[], decisions=[])
            if name == 'parsing':
                inventory['sharedDependencies'] = authority.PARSING_SHARED_DEPENDENCIES
            if semantic:
                inventory.update(semantic_inventory)
                # The source-hash preflight precedes scope admission. Supply a
                # valid independent source record so these tests reach the
                # intended missing/complete scope boundary.
                self.save('source-comparison.json', dict(status='compared', phase=name,
                    sourceHashes={self.source_file.name: self.digest(self.source_file)}))
                inventory['sourceComparisonRecord'] = 'source-comparison.json'
            rows.append(dict(phase=name, status='complete' if semantic else 'partial', decisionInventory=inventory))
            phases.append(dict(phase=name, aligned='complete' if semantic else 'partial-behavior'))
        return dict(schemaVersion=2, phaseProgress=rows, promotionRequirements=dict(
            decisionFields=['structure', 'branches', 'logic', 'diagnostics'], compiledProofMode='phase-exhaustive',
            sourceExtensions={'managed': '.cs', 'selfhost': '.slg'})), phases

    def test_actual_canonical_gate_rejects_before_loading_records(self):
        from source_phase_context import authority
        detail, phases = self.closure_input(dict(requiredDecisionIds=['original', 'special'], decisions=[
            dict(id='original', status='complete'), dict(id='special', status='complete')]))
        with self.assertRaisesRegex(ValueError, 'SEMANTIC_PHASE_REQUIRED_SCOPE_MISSING'):
            authority.validate_phase_closure(detail, phases, self.root)

    def test_actual_inventory_shape_cannot_omit_scope(self):
        from source_phase_context import authority
        detail, phases = self.closure_input(dict(requiredDecisionIds=['original'], decisions=[dict(id='original', status='complete')]))
        with self.assertRaisesRegex(ValueError, 'SEMANTIC_PHASE_REQUIRED_SCOPE_MISSING'):
            authority.validate_phase_closure(detail, phases, self.root)

    def test_valid_scope_proceeds_to_real_record_validation(self):
        from source_phase_context import authority
        self.verify()
        p = self.root / 'scope.json'
        inventory = {'requiredDecisionIds': ['original', 'special'],
                     'decisions': [dict(id='original', status='complete'), dict(id='special', status='complete')],
                     'requiredOriginalScopeBindings': {'path': 'scope.json', 'sha256': self.digest(p)},
                     'managedFirstRecord': 'managed.json', 'pairedRecord': 'paired.json'}
        detail, phases = self.closure_input(inventory)
        # The complete scope passes the new guard and reaches real record loading.
        with self.assertRaisesRegex(authority.PhaseClosureError, 'missing file: managed.json'):
            authority.validate_phase_closure(detail, phases, self.root)

    def test_changed_execution_consumer_rejected_in_cheap_preflight(self):
        from source_phase_context import authority
        runner = self.root / 'runner.py'; runner.write_text('original')
        runner_ref = {'path': 'runner.py', 'sha256': self.digest(runner)}
        contract_ref = self.save('contract.json', {})
        self.save('paired.json', {'executionInputs': {'runner': runner_ref, 'contract': contract_ref}})
        rows = [{'phase': 'parsing', 'status': 'complete', 'decisionInventory': {
            'status': 'reviewed', 'decisions': [{'id': 'source'}],
            'managedFirstRecord': 'paired.json', 'pairedRecord': 'paired.json'}}]
        self.assertEqual(authority.preflight_phase_record_inputs(rows, self.root), 2)
        runner.write_text('changed')
        with self.assertRaisesRegex(authority.PhaseClosureError, 'case execution input changed'):
            authority.preflight_phase_record_inputs(rows, self.root)

    def test_unit_selection_excludes_only_the_separate_full_closure(self):
        import importlib.util
        p = Path(__file__).with_name('test-structural-phase-closure.py')
        spec = importlib.util.spec_from_file_location('structural_selection_test', p)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        def ids(suite):
            result = set()
            for test in suite:
                result.update(ids(test) if isinstance(test, unittest.TestSuite) else [test.id()])
            return result
        full = ids(unittest.defaultTestLoader.loadTestsFromModule(module))
        module.UNIT_ONLY = True
        units = ids(unittest.defaultTestLoader.loadTestsFromModule(module))
        self.assertEqual(len(full - units), 1)
        self.assertTrue(next(iter(full - units)).endswith('.PhaseClosureTests.test_repository_declared_phase_closure_is_reproducible'))
        self.assertEqual(len(units), len(full) - 1)


if __name__ == '__main__':
    unittest.main()
