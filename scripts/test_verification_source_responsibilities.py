"""Source-only evidence cannot silently remove original runtime obligations."""
import unittest

from verification_source_responsibilities import FIELDS, SOURCE_ONLY_TYPE_IDS, source_row, validate_source_only_inventory


class SourceResponsibilityControls(unittest.TestCase):
    def setUp(self):
        self.identity = 'type-commit.constant-expansion-type-consumer'
        self.original_ref = {'path': 'original.json', 'sha256': 'A'*64}
        self.qualified_ref = {'path': 'qualified.json', 'sha256': 'B'*64}
        self.proof_ref = {'path': 'source.json', 'sha256': 'C'*64}
        self.fields = {k: 'Reviewed '+k for k in FIELDS}
        self.original = {'id': self.identity, 'status': 'source-compared-complete',
            'newRuntimeExecutions': 0, 'managedSources': ['A.cs'], 'selfhostSources': ['B.slg'], **self.fields}
        self.qualified = {'decisionIds': [self.identity], 'claimsGoalComplete': False,
            'phaseCompletionCredit': 0, 'newRuntimeExecutions': 0, 'newCompilerInvocations': 0,
            'observations': self.proof_ref}
        self.sources = {'A.cs': 'D'*64, 'B.slg': 'E'*64}
        self.proof = {'rows': [{'decisionId': self.identity,
            'originalSourceComparison': self.original_ref, 'sourceRoles': dict(self.fields),
            'sources': [{'source': k, 'sha256': v} for k, v in self.sources.items()]}]}
        self.values = {'original.json': self.original, 'qualified.json': self.qualified, 'source.json': self.proof}
        self.binding = {'decisionId': self.identity, 'kind': 'source-role-row',
            'originalDeclaration': self.original_ref, 'currentQualification': self.qualified_ref,
            'sourceRecord': self.proof_ref}
        self.decision = {'id': self.identity, 'managedSources': ['A.cs'], 'selfhostSources': ['B.slg'], **self.fields}

    def run_row(self):
        return source_row(self.binding, self.decision, self.sources, lambda ref: self.values[ref['path']])

    def test_original_source_scope_keeps_zero_runtime_and_phase_credit(self):
        row = self.run_row()
        self.assertEqual(row['sourceHashes'], self.sources)
        self.assertEqual(row['newRuntimeExecutions'], 0)
        self.assertEqual(row['phaseCompletionCredit'], 0)

    def test_runtime_responsibility_cannot_be_reclassified_by_plan(self):
        self.binding['decisionId'] = self.decision['id'] = 'type-commit.async-suspension-source-identity'
        with self.assertRaisesRegex(ValueError, 'RUNTIME_CANNOT_BECOME_SOURCE_ONLY'):
            self.run_row()

    def test_original_runtime_requirement_rejected(self):
        self.original['newRuntimeExecutions'] = 1
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_SCOPE'):
            self.run_row()

    def test_boolean_false_is_not_a_recorded_zero(self):
        self.original['newRuntimeExecutions'] = False
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_SCOPE'):
            self.run_row()

    def test_other_original_decision_rejected(self):
        self.original['id'] = 'other'
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_SCOPE'):
            self.run_row()

    def test_missing_original_comparison_rejected(self):
        del self.original['diagnostics']
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_SCOPE'):
            self.run_row()

    def test_missing_current_logic_rejected(self):
        self.proof['rows'][0]['sourceRoles']['logic'] = ''
        with self.assertRaisesRegex(ValueError, 'COMPARISON_MISSING'):
            self.run_row()

    def test_source_hash_change_rejected(self):
        self.proof['rows'][0]['sources'][0]['sha256'] = '0'*64
        with self.assertRaisesRegex(ValueError, 'SOURCE_SCOPE_OR_HASH_CHANGED'):
            self.run_row()

    def test_required_source_omission_rejected(self):
        self.proof['rows'][0]['sources'].pop()
        with self.assertRaisesRegex(ValueError, 'SOURCE_SCOPE_OR_HASH_CHANGED'):
            self.run_row()

    def test_source_outside_current_phase_rejected(self):
        self.proof['rows'][0]['sources'].append({'source': 'unknown.slg', 'sha256': 'F'*64})
        with self.assertRaisesRegex(ValueError, 'SOURCE_SCOPE_OR_HASH_CHANGED'):
            self.run_row()

    def test_other_current_record_rejected(self):
        self.binding['sourceRecord'] = self.original_ref
        with self.assertRaisesRegex(ValueError, 'RECORD_SUBSTITUTED'):
            self.run_row()

    def test_original_source_omission_rejected(self):
        self.original['selfhostSources'].append('original-extra.slg')
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_SOURCE_OMITTED'):
            self.run_row()

    def test_complete_phase_claim_cannot_be_accepted_as_scope_evidence(self):
        self.qualified['phaseCompletionCredit'] = 1
        with self.assertRaisesRegex(ValueError, 'QUALIFICATION_SCOPE'):
            self.run_row()

    def test_final_value_qualification_schema_keeps_original_identity(self):
        self.binding['kind'] = 'source-qualification'
        self.binding['sourceRecord'] = self.qualified_ref
        self.qualified['originalSourceRecords'] = [self.original_ref]
        self.qualified['sources'] = [{'path': k, 'sha256': v} for k, v in self.sources.items()]
        self.assertEqual(self.run_row()['decisionId'], self.identity)

    def registered_source_scope(self):
        identity = 'type-commit.backend-function-symbol-rendering-boundary'
        self.binding['decisionId'] = self.decision['id'] = identity
        self.binding['kind'] = 'source-registration-with-supplemental-controls'
        declaration = {**self.original, 'id': identity, 'status': 'complete',
            'currentSourceIntake': {'sourceOnly': True, 'compilerExecutions': 0}}
        self.original.clear()
        self.original.update(status='reviewed-scoped-provider-boundaries', compilerExecutions=0,
                             decisions=[declaration])
        self.qualified.update(decisionIds=[identity], newRuntimeExecutions=2, newCompilerInvocations=2,
            sourceComparison=self.proof_ref, originalSourceRecords=[self.original_ref],
            sources=[{'path': k, 'sha256': v} for k, v in self.sources.items()])
        self.proof.clear()
        self.proof.update(status='compared-before-slg-edit', phaseCompletionCredit=0,
                          claimsGoalComplete=False, sourceHashes=dict(self.sources))

    def test_supplemental_runtime_does_not_expand_original_source_only_scope(self):
        self.registered_source_scope()
        result = self.run_row()
        self.assertEqual(result['newRuntimeExecutions'], 0)
        self.assertEqual(result['phaseCompletionCredit'], 0)

    def test_registration_requires_explicit_original_source_only_intake(self):
        self.registered_source_scope()
        self.original['decisions'][0]['currentSourceIntake']['sourceOnly'] = False
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_SCOPE'):
            self.run_row()

    def test_registration_still_checks_unchanged_current_source_comparison(self):
        self.registered_source_scope()
        self.proof['sourceHashes']['A.cs'] = '0'*64
        with self.assertRaisesRegex(ValueError, 'SOURCE_SCOPE_OR_HASH_CHANGED'):
            self.run_row()

    def test_new_structured_source_only_intake_requires_explicit_scope_review(self):
        extra = 'type-commit.new-source-boundary'
        inventory = {'requiredDecisionIds': [*SOURCE_ONLY_TYPE_IDS, extra],
            'decisions': [{'id': extra, 'currentSourceIntake': {'sourceOnly': True}}]}
        with self.assertRaisesRegex(ValueError, 'SOURCE_ONLY_INVENTORY_REVIEW_REQUIRED'):
            validate_source_only_inventory(inventory)

    def test_current_structured_source_only_intake_is_covered(self):
        inventory = {'requiredDecisionIds': list(SOURCE_ONLY_TYPE_IDS),
            'decisions': [{'id': 'type-commit.backend-function-symbol-rendering-boundary',
                           'currentSourceIntake': {'sourceOnly': True}}]}
        validate_source_only_inventory(inventory)


if __name__ == '__main__':
    unittest.main()
