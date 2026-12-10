import copy
import json
import unittest

from verification_type_registry import ALLOCATION, allocation_observation, exporter_case_mapping


class TypeRegistryControls(unittest.TestCase):
    def setUp(self):
        names = ['text-literal-escaped', *['case-'+str(i) for i in range(77)]]
        self.old = {'cases': [{'id': n, 'passed': True} for n in names]}
        current = ['text-quoted-literal-parses-exactly', *names[1:], *['extra-'+str(i) for i in range(13)]]
        self.current = {'cases': [{'id': n, 'passed': True} for n in current]}
        self.mapping = {'originalNamedCases': names, 'canonicalCaseMigration': {
            'old': 'text-literal-escaped', 'current': 'text-quoted-literal-parses-exactly'}}

    def test_exact_allocation_trajectory_is_checked_from_stdout(self):
        self.assertEqual(allocation_observation(json.dumps(ALLOCATION), ALLOCATION), ALLOCATION)

    def test_recorded_pass_cannot_cover_wrong_actual_allocation(self):
        wrong = {**ALLOCATION, 'repeated': 7}
        with self.assertRaisesRegex(ValueError, 'ALLOCATION_ORACLE_CHANGED'):
            allocation_observation(json.dumps(wrong), ALLOCATION)

    def test_original_cases_map_with_one_explicit_migration(self):
        self.assertEqual(exporter_case_mapping(self.old, self.current, self.mapping)['unchanged'], 77)

    def test_equal_count_with_omitted_original_case_is_rejected(self):
        self.current['cases'][1]['id'] = 'replacement'
        with self.assertRaisesRegex(ValueError, 'EXPORTER_CASE_OMITTED'):
            exporter_case_mapping(self.old, self.current, self.mapping)

    def test_migration_cannot_authorize_arbitrary_replacement(self):
        self.mapping['canonicalCaseMigration']['current'] = 'extra-0'
        with self.assertRaisesRegex(ValueError, 'EXPORTER_CASE_OMITTED'):
            exporter_case_mapping(self.old, self.current, self.mapping)

    def test_failed_current_case_is_rejected(self):
        self.current['cases'][0]['passed'] = False
        with self.assertRaisesRegex(ValueError, 'EXPORTER_FAILED'):
            exporter_case_mapping(self.old, self.current, self.mapping)

    def test_duplicate_current_case_is_rejected(self):
        self.current['cases'][1] = copy.deepcopy(self.current['cases'][0])
        with self.assertRaisesRegex(ValueError, 'EXPORTER_INVENTORY'):
            exporter_case_mapping(self.old, self.current, self.mapping)


if __name__ == '__main__':
    unittest.main()
