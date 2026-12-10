import copy
import unittest

from verification_cross_phase_responsibilities import original_scope_subset, approved_role_graph


class OriginalCrossPhaseScopeTests(unittest.TestCase):
    def setUp(self):
        self.target = {'id': 'control-flow.collection-exchange-bitset-values',
            'directJson': ['source-comparison', 'runtime', 'llvm-helper'],
            'linkedJson': ['negative-control'], 'contractCandidates': ['original.json']}
        self.source = {**copy.deepcopy(self.target),
                       'id': 'expression-lowering.collection-exchange-bitset-values'}
        self.contract = {'reference': {'sha256': 'A'*64}, 'schema': 'compile-run',
                         'orderedCaseIds': ['positive', 'negative'], 'caseCount': 2,
                         'caseFieldSets': [['id', 'stdout'], ['id', 'stderr']],
                         'profile': {'optimization': 'O1', 'jobs': 4, 'timeout': 180}}
        self.census = {'original.json': {**copy.deepcopy(self.contract),
                         'decisionIds': [self.source['id']]}}

    def check(self, target=None, source=None, census=None):
        return original_scope_subset(self.target if target is None else target,
            self.source if source is None else source, {'original.json': self.contract},
            self.census if census is None else census)

    def test_complete_original_graph_and_contract_pass(self):
        self.assertEqual(len(self.check()), 1)

    def test_stronger_source_scope_may_cover_exact_target(self):
        source = copy.deepcopy(self.source)
        source['directJson'].append('additional-allocation-fault-controls')
        self.check(source=source)

    def test_matching_contract_cannot_hide_missing_auxiliary_observation(self):
        for field in ('directJson', 'linkedJson', 'contractCandidates'):
            source = copy.deepcopy(self.source)
            source[field] = []
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'AUXILIARY_SCOPE_MISSING'):
                self.check(source=source)

    def test_changed_order_or_profile_or_hash_is_rejected(self):
        for field, value in [('orderedCaseIds', ['negative', 'positive']),
                             ('profile', {'optimization': 'O0'}),
                             ('reference', {'sha256': 'B'*64}), ('caseCount', 1)]:
            census = copy.deepcopy(self.census)
            census['original.json'][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'CONTRACT_OR_PROFILE_CHANGED'):
                self.check(census=census)

    def test_unreviewed_role_pair_is_not_admitted_by_name_similarity(self):
        source = {**self.source, 'id': 'expression-lowering.checked-box-allocation-provider-consumer'}
        with self.assertRaisesRegex(ValueError, 'UNREVIEWED_ROLE_PAIR'):
            self.check(source=source)

    def test_another_responsibility_cannot_lend_its_contract(self):
        census = copy.deepcopy(self.census)
        census['original.json']['decisionIds'] = ['expression-lowering.unrelated']
        with self.assertRaisesRegex(ValueError, 'CONTRACT_OR_PROFILE_CHANGED'):
            self.check(census=census)

    def test_no_discovered_contract_does_not_establish_source_only(self):
        target = {**self.target, 'contractCandidates': []}
        with self.assertRaisesRegex(ValueError, 'AUXILIARY_SCOPE_MISSING'):
            self.check(target=target)

    def test_reviewed_ownership_role_retains_whole_original_graph(self):
        target = {**self.target, 'id': 'ownership.collection-exchange-bitset-values'}
        self.assertEqual(len(self.check(target=target)), 1)
        source = {**self.source, 'linkedJson': []}
        with self.assertRaisesRegex(ValueError, 'AUXILIARY_SCOPE_MISSING'):
            self.check(target=target, source=source)

    def test_ownership_name_similarity_does_not_authorize_unreviewed_coroutine(self):
        target = {**self.target, 'id': 'ownership.cooperative-coroutine-diagnostics-and-affine-payload'}
        source = {**self.source, 'id': 'expression-lowering.cooperative-coroutine-diagnostics-and-affine-payload'}
        with self.assertRaisesRegex(ValueError, 'UNREVIEWED_ROLE_PAIR'):
            self.check(target=target, source=source)

    def test_unrelated_phase_cannot_borrow_reviewed_pair(self):
        with self.assertRaisesRegex(ValueError, 'UNREVIEWED_ROLE_PAIR'):
            self.check(target={**self.target, 'id': 'llvm-generation.collection-exchange-bitset-values'})

    def test_approved_phase_reuse_requires_complete_graph_and_profile(self):
        target = {**self.target, 'id': 'ownership.example'}
        source = {**self.source, 'id': 'type-commit.original'}
        pairs = {'example': 'original'}
        original = {'original.json': self.contract}
        approved_role_graph(target, source, 'type-commit', pairs, original, original)
        with self.assertRaisesRegex(ValueError, 'AUXILIARY_SCOPE_MISSING'):
            approved_role_graph(target, {**source, 'linkedJson': []}, 'type-commit', pairs, original, original)
        with self.assertRaisesRegex(ValueError, 'CONTRACT_OR_PROFILE_CHANGED'):
            approved_role_graph(target, source, 'type-commit', pairs, original,
                                {'original.json': {**self.contract, 'caseCount': 1}})

    def test_approved_phase_reuse_cannot_substitute_role_or_source_phase(self):
        with self.assertRaisesRegex(ValueError, 'UNREVIEWED_ROLE_PAIR'):
            approved_role_graph({**self.target, 'id': 'ownership.example'},
                {**self.source, 'id': 'expression-lowering.original'},
                'type-commit', {'example': 'original'}, {}, {})


if __name__ == '__main__':
    unittest.main()
