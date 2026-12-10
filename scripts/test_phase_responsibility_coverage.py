import copy
import unittest
from pathlib import Path

from phase_responsibility_coverage import (SOURCE_KIND, RUNTIME_KIND, partition,
                                         reader_command, complete_proof)


class ResponsibilityCoverageTests(unittest.TestCase):
    def setUp(self):
        self.ids = ['control-flow.source'+str(i) for i in range(11)]
        self.ids += ['control-flow.runtime'+str(i) for i in range(11)]
        self.inventory = {'phase': 'control-flow', 'requiredDecisionIds': self.ids}
        self.units = [{'decisionId': identity, 'kind': SOURCE_KIND if i < 11 else RUNTIME_KIND,
                       'completed': 1, 'total': 1, 'phaseCompletionCredit': 0}
                      for i, identity in enumerate(self.ids)]
        self.sources = self.ids[:11]

    def check(self):
        return partition(self.inventory, self.units, self.sources)

    def test_complete_frozen_partition(self):
        self.assertEqual(self.check(), (22, 11))

    def test_missing_and_duplicate_do_not_preserve_coverage(self):
        self.units.pop()
        with self.assertRaises(ValueError):
            self.check()
        self.units.append(copy.deepcopy(self.units[-1]))
        with self.assertRaises(ValueError):
            self.check()

    def test_runtime_cannot_be_reclassified_as_source(self):
        self.units[-1]['kind'] = SOURCE_KIND
        with self.assertRaises(ValueError):
            self.check()

    def test_boolean_and_partial_completion_rejected(self):
        for bad in (True, 0):
            self.units[0]['completed'] = bad
            with self.assertRaises(ValueError):
                self.check()

    def test_subproof_cannot_close_phase_or_defect(self):
        for key in ('phaseCompletionCredit', 'compilerDefectClosureCredit'):
            self.units[0][key] = 1
            with self.assertRaises(ValueError):
                self.check()
            self.units[0][key] = 0

    def test_unsupported_phase_rejected(self):
        self.inventory['phase'] = 'ownership'
        with self.assertRaises(ValueError):
            self.check()

    def test_only_explicit_output_argument_can_be_projected(self):
        root = str(Path.cwd())
        old = {'executable': 'python', 'cwd': root, 'label': 'read',
               'args': ['-X', 'utf8', 'reader.py', '--output', str(Path(root)/'old.json')]}
        new = copy.deepcopy(old)
        new['label'] = '기존 근거 재검증: read'
        new['args'][-1] = str(Path(root)/'fresh.json')
        job = {'projection': 'output-argument-only', 'expected': {'path': 'old.json'},
               'refreshed': 'fresh.json', 'command': new}
        reader_command(old, job)
        job['command']['args'][2] = 'compiler.py'
        with self.assertRaises(ValueError):
            reader_command(old, job)

    def test_readonly_reader_body_cannot_be_replaced(self):
        old = {'executable': 'python', 'cwd': str(Path.cwd()), 'label': 'read',
               'args': ['-X', 'utf8', '-c', 'validate_original_scope()']}
        job = {'projection': 'unchanged-read-only-reader',
               'command': {**old, 'label': '기존 근거 재검증: read'}}
        reader_command(old, job)
        job['command'] = {**job['command'], 'args': ['-X', 'utf8', '-c', 'print("passed")']}
        with self.assertRaises(ValueError):
            reader_command(old, job)

    def test_complete_original_scope_not_sample_or_bool(self):
        proof = {'decisionIds': ['a', 'b'], 'status': 'verified-original-scopes',
                 'completed': 2, 'total': 2, 'phaseCompletionCredit': 0,
                 'claimsGoalComplete': False}
        complete_proof(proof, ['a', 'b'])
        for change in ({'decisionIds': ['a']}, {'completed': True}, {'completed': 1},
                       {'phaseCompletionCredit': 1}, {'claimsGoalComplete': True}):
            with self.assertRaises(ValueError):
                complete_proof({**proof, **change}, ['a', 'b'])


if __name__ == '__main__':
    unittest.main()
