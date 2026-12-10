import unittest

from verification_policy_catalog import paired_contract_records


class CatalogPairScopeControls(unittest.TestCase):
    def setUp(self):
        self.policy = {'path': 'policy-contract.json', 'sha256': 'A'}
        self.storage = {'path': 'storage-contract.json', 'sha256': 'B'}
        self.manifest = {'records': [
            {'contract': contract, 'mode': mode, 'record': {'path': 'type-policy-catalog/'+name}}
            for name, contract in [('policy', self.policy), ('storage', self.storage)]
            for mode in ['managed', 'paired']]}

    def test_shared_directory_name_does_not_mix_different_contracts(self):
        rows = paired_contract_records(self.manifest, self.policy)
        self.assertEqual([r['contract'] for r in rows], [self.policy, self.policy])

    def test_two_managed_records_cannot_replace_a_compiler_pair(self):
        self.manifest['records'][1]['mode'] = 'managed'
        with self.assertRaisesRegex(ValueError, 'CONTRACT_PAIR_SCOPE'):
            paired_contract_records(self.manifest, self.policy)

    def test_same_filename_with_changed_hash_does_not_match(self):
        with self.assertRaisesRegex(ValueError, 'CONTRACT_PAIR_SCOPE'):
            paired_contract_records(self.manifest, {**self.policy, 'sha256': 'changed'})


if __name__ == '__main__':
    unittest.main()
