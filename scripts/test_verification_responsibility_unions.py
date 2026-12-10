import copy
import unittest

from verification_responsibility_unions import exact_union


class OriginalUnionControls(unittest.TestCase):
    def setUp(self):
        self.a = {'schemaVersion': 1, 'harnessBuildOptimization': '-O1', 'harnessBuildJobs': 4,
                  'expectedManagedDllSha256': 'old', 'cases': [{'id': 'a', 'stdout': '7'}]}
        self.b = {**self.a, 'cases': [{'id': 'a', 'stdout': '7'}, {'id': 'b', 'stdout': '8'}]}
        self.current = copy.deepcopy(self.b)
        self.current['expectedManagedDllSha256'] = 'current'

    def test_only_fully_identical_duplicates_merge(self):
        self.assertEqual(len(exact_union([self.a, self.b], self.current)), 2)

    def test_conflicting_duplicate_rejected(self):
        self.b['cases'][0]['stdout'] = '9'
        with self.assertRaisesRegex(ValueError, 'CONFLICTING_DUPLICATE_CASE'):
            exact_union([self.a, self.b], self.current)

    def test_omitted_case_rejected(self):
        self.current['cases'].pop()
        with self.assertRaisesRegex(ValueError, 'CASE_CHANGED_OR_OMITTED'):
            exact_union([self.a, self.b], self.current)

    def test_additional_unrequested_case_rejected(self):
        self.current['cases'].append({'id': 'extra'})
        with self.assertRaisesRegex(ValueError, 'CASE_CHANGED_OR_OMITTED'):
            exact_union([self.a, self.b], self.current)

    def test_changed_allocation_oracle_rejected(self):
        self.current['cases'][0]['expectedAllocations'] = 0
        with self.assertRaisesRegex(ValueError, 'CASE_CHANGED_OR_OMITTED'):
            exact_union([self.a, self.b], self.current)

    def test_changed_optimization_or_jobs_rejected(self):
        for field, value in [('harnessBuildOptimization', '-O0'), ('harnessBuildJobs', 1)]:
            current = {**self.current, field: value}
            with self.assertRaisesRegex(ValueError, 'PROFILE_CHANGED'):
                exact_union([self.a, self.b], current)


if __name__ == '__main__':
    unittest.main()
