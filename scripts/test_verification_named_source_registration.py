import copy
import unittest

from verification_named_source_registration import original_registration, review_detail_hashes, qualified_provider_rows


class NamedSourceRegistrationTests(unittest.TestCase):
    def setUp(self):
        self.decision = {'id': 'control-flow.provider',
            'structure': 'complete structure', 'branches': 'all branches',
            'logic': 'original logic', 'diagnostics': 'unchanged diagnostics',
            'managedSources': ['compiler.cs'], 'selfhostSources': ['compiler.slg'],
            'supportingSources': ['support.slg']}
        self.original = {'decisions': [{**self.decision, 'id': 'provider'}],
            'sourceHashes': {'compiler.cs': 'OLD1', 'compiler.slg': 'OLD2', 'support.slg': 'OLD3'},
            'compilerExecutions': 0}
        self.combined = {'compiler.cs': 'CURRENT1', 'compiler.slg': 'CURRENT2', 'support.slg': 'CURRENT3'}

    def test_named_original_zero_execution_registration(self):
        key, hashes = original_registration(self.decision, self.original, self.combined)
        self.assertEqual(key, 'provider')
        self.assertEqual(hashes, self.combined)

    def test_historical_compiler_count_cannot_become_source_only(self):
        for count in (1, False, None, '0'):
            original = {**self.original, 'compilerExecutions': count}
            with self.subTest(count=count), self.assertRaisesRegex(ValueError, 'EXECUTION_SCOPE_NOT_ZERO'):
                original_registration(self.decision, original, self.combined)

    def test_missing_execution_declaration_is_not_zero(self):
        original = {k: v for k, v in self.original.items() if k != 'compilerExecutions'}
        with self.assertRaisesRegex(ValueError, 'EXECUTION_SCOPE_NOT_ZERO'):
            original_registration(self.decision, original, self.combined)

    def test_any_nonzero_execution_counter_blocks_admission(self):
        original = {**self.original, 'compilerExecutionsThisIntake': 0,
                    'additionalExecutionsForSourceRegistration': 2}
        with self.assertRaisesRegex(ValueError, 'EXECUTION_SCOPE_NOT_ZERO'):
            original_registration(self.decision, original, self.combined)

    def test_missing_or_changed_comparison_field_blocks_admission(self):
        for field in ('structure', 'branches', 'logic', 'diagnostics'):
            decision = {**self.decision, field: 'changed scope'}
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'COMPARISON_CHANGED'):
                original_registration(decision, self.original, self.combined)

    def test_duplicate_original_row_is_ambiguous(self):
        original = {**self.original, 'decisions': self.original['decisions'] * 2}
        with self.assertRaisesRegex(ValueError, 'COMPARISON_CHANGED'):
            original_registration(self.decision, original, self.combined)

    def test_omitted_original_or_current_support_source_is_rejected(self):
        for original, combined in (({**self.original, 'sourceHashes': {}}, self.combined),
                                   (self.original, {k: v for k, v in self.combined.items() if k != 'support.slg'})):
            with self.assertRaisesRegex(ValueError, 'SOURCE_OMITTED'):
                original_registration(self.decision, original, combined)

    def test_historical_final_value_row_alias_is_explicit(self):
        decision = {**self.decision, 'id': 'control-flow.canonical-final-value-input-provider'}
        original = copy.deepcopy(self.original)
        original['decisions'][0]['id'] = 'canonical-final-value-provider'
        self.assertEqual(original_registration(decision, original, self.combined)[0],
                         'canonical-final-value-provider')

    def test_existing_complete_review_schemas(self):
        for details in ({'before': 'OLD', 'after': 'NEW'},
                        {'source': 'file.slg', 'sourceHashes': {'file.slg': 'NEW'},
                         'baselineSourceSha256': 'OLD', 'currentSourceSha256': 'NEW'},
                        {'baseline': 'OLD', 'current': 'NEW'}):
            with self.subTest(details=details):
                self.assertEqual(review_detail_hashes('file.slg', details), ('OLD', 'NEW'))

    def test_original_single_decision_requires_same_comparison_and_zero_execution(self):
        original = {**self.original, 'decision': self.original['decisions'][0]}
        del original['decisions']
        self.assertEqual(original_registration(self.decision, original, self.combined)[0], 'provider')
        del original['compilerExecutions']
        with self.assertRaisesRegex(ValueError, 'EXECUTION_SCOPE_NOT_ZERO'):
            original_registration(self.decision, original, self.combined)

    def test_ambiguous_declaration_shapes_are_rejected(self):
        original = {**self.original, 'decision': self.original['decisions'][0]}
        with self.assertRaisesRegex(ValueError, 'DECLARATION_SCHEMA'):
            original_registration(self.decision, original, self.combined)

    def test_partial_schema_cannot_fall_back_to_other_fields(self):
        with self.assertRaisesRegex(ValueError, 'UNKNOWN_REVIEW_SCHEMA'):
            review_detail_hashes('file.slg', {'before': 'OLD', 'baseline': 'OLD', 'current': 'NEW'})

    def test_source_specific_review_cannot_substitute_another_source(self):
        details = {'source': 'other.slg', 'sourceHashes': {'other.slg': 'NEW'},
                   'baselineSourceSha256': 'OLD', 'currentSourceSha256': 'NEW'}
        with self.assertRaisesRegex(ValueError, 'REVIEW_SOURCE_CHANGED'):
            review_detail_hashes('file.slg', details)

    def provider_fixture(self):
        row = {'id': self.decision['id'], 'decision': self.decision,
               'originalCompilerExecutions': 0}
        provider = {'schemaVersion': 1, 'phase': 'control-flow',
            'status': 'current-original-source-scopes-qualified-pending-phase-admission',
            'sourceOnly': True, 'claimsGoalComplete': False,
            'originalRuntimeExecutionsRequired': 0, 'newCompilerInvocations': 0,
            'newRuntimeExecutions': 0, 'phaseCompletionCredit': 0,
            'decisionIds': [self.decision['id']], 'completed': 1, 'total': 1,
            'currentSourceComparison': 'comparison'}
        comparison = {'completed': 1, 'total': 1, 'rows': [row],
            'claimsGoalComplete': False, 'newCompilerInvocations': 0,
            'newRuntimeExecutions': 0, 'phaseCompletionCredit': 0}
        return provider, comparison

    def check_provider(self, provider, comparison, count=1):
        records = {'provider': provider, 'comparison': comparison}
        return qualified_provider_rows(['provider'] * count,
            {'phase': 'control-flow', 'decisions': [self.decision]}, records.__getitem__)

    def test_explicit_source_provider_retains_original_scope(self):
        provider, comparison = self.provider_fixture()
        self.assertEqual(set(self.check_provider(provider, comparison)), {self.decision['id']})

    def test_runtime_or_boolean_declaration_cannot_become_source_only(self):
        for value in (1, False):
            provider, comparison = self.provider_fixture()
            provider['originalRuntimeExecutionsRequired'] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'NOT_SOURCE_ONLY'):
                self.check_provider(provider, comparison)

    def test_provider_duplicate_or_missing_row_is_rejected(self):
        provider, comparison = self.provider_fixture()
        with self.assertRaisesRegex(ValueError, 'DUPLICATE_OR_UNKNOWN'):
            self.check_provider(provider, comparison, 2)
        comparison['rows'] = []
        with self.assertRaisesRegex(ValueError, 'PROVIDER_SCOPE'):
            self.check_provider(provider, comparison)

    def test_provider_cannot_change_comparison_or_claim_phase_credit(self):
        provider, comparison = self.provider_fixture()
        comparison['rows'][0]['decision'] = {**self.decision, 'logic': 'different'}
        with self.assertRaisesRegex(ValueError, 'COMPARISON_CHANGED'):
            self.check_provider(provider, comparison)
        provider, comparison = self.provider_fixture()
        comparison['phaseCompletionCredit'] = 1
        with self.assertRaisesRegex(ValueError, 'COMPARISON_CREDIT'):
            self.check_provider(provider, comparison)


if __name__ == '__main__':
    unittest.main()
